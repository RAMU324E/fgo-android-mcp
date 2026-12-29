"""Whitelisted job projections and independently captured inventory deltas."""

import csv
from datetime import datetime
import json
import re
from console_plan import CN, db, daily_brief, local_now, remember_scan
from settings import JOBS, ROOT

RUN = re.compile(r"[a-f0-9]{16}")
FIELDS = "run_id mode action source status scene reason".split()
COUNTS = "wins count pages items conflicts quantity starts extra".split()
ACTIVE = {"running", "starting", "stopping"}


def load(file):
    try:
        obj = json.loads(file.read_text(encoding="utf-8-sig"))
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def tail(file, limit=65536):
    try:
        with file.open("rb") as f:
            f.seek(max(0, f.seek(0, 2) - limit))
            return f.read(limit).decode("utf8", "replace").splitlines()
    except OSError:
        return []


def timestamp(ts):
    try:
        when = datetime.fromtimestamp(float(ts), CN)
        return when.strftime("%m/%d %H:%M:%S")
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def project(d):
    row = {k: d[k][:140] for k in FIELDS if isinstance(d.get(k), str)}
    for name in COUNTS:
        value = d.get(name)
        if type(value) is int and value >= 0:
            row[name] = value
    updated = d.get("updated")
    if type(updated) in (int, float) and updated >= 0 and timestamp(updated):
        row["updated"] = updated
    row["stamp"] = timestamp(row.get("updated"))
    return row


def history():
    try:
        active = (JOBS / "active").read_text().strip()
    except (OSError, UnicodeError):
        active = ""
    records = []
    for file in JOBS.glob("????????????????.json"):
        if not RUN.fullmatch(file.stem):
            continue
        d = load(file)
        if d.get("run_id") == file.stem and isinstance(d.get("status"), str):
            records.append(project(d))
    records.sort(key=lambda r: r.get("updated", 0), reverse=True)
    job = next((r for r in records if r["run_id"] == active), {})
    if (
        job.get("status") in ACTIVE
        and local_now().timestamp() - job.get("updated", 0) > 150
    ):
        job["stale"] = True
    return job, records


def events():
    out = []
    for line in tail(JOBS / "events.jsonl", 1024 * 1024):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if (
            isinstance(d, dict)
            and isinstance(d.get("run_id"), str)
            and RUN.fullmatch(d["run_id"])
        ):
            out.append(d)
    return out


def drops(data):
    evidence = {}
    for d in data:
        win = d.get("wins")
        if type(win) is not int or win <= 0 or not isinstance(d.get("drops"), dict):
            continue
        valid = {
            k: v
            for k, v in d["drops"].items()
            if k and len(k) <= 48 and type(v) is int and v > 0
        }
        if valid:
            evidence[(d["run_id"], win)] = valid
    counts = {}
    for row in evidence.values():
        for item, count in row.items():
            counts[item] = counts.get(item, 0) + count
    return {
        "observed_runs": len(evidence),
        "items": sorted(counts.items(), key=lambda r: -r[1])[:20],
    }


def job_summary(run_id: str = "", offset: int = 0) -> dict:
    """Read recent batches, one run's transitions, and observed drops only. No screen or raw logs."""
    job, records = history()
    if offset < 0:
        raise ValueError("negative offset")
    if run_id:
        if not RUN.fullmatch(run_id):
            raise ValueError("invalid run")
        job = next((r for r in records if r["run_id"] == run_id), None)
        if not job:
            raise ValueError("unknown job")
    stream = events()
    logs = [project(e) for e in stream if e["run_id"] == job.get("run_id")]
    if job and not logs:
        for event in tail(JOBS / (job["run_id"] + ".log")):
            if re.match(r"^\d{2}:\d{2}:\d{2}\s", event):
                logs.append({"stamp": event[:8], "scene": event[9:125]})
    return {
        "job": job,
        "total": len(records),
        "runs": records[offset : offset + 8],
        "events": logs[-10:],
        "observed_wins": sum(r.get("wins", 0) for r in records),
        "recent_drops": drops(e for e in stream if not run_id or e["run_id"] == run_id),
    }


def comparison():
    scan = load(JOBS / "material-scan.json")
    current = remember_scan(scan)
    with db() as conn:
        recent = conn.execute(
            "SELECT * FROM scans ORDER BY stamp DESC LIMIT 2"
        ).fetchall()
    if not recent:
        return {"as_of": None, "previous": None, "items": [], "review": []}
    latest = recent[0]["stamp"]
    values = json.loads(recent[0]["payload"])
    prior = {}
    ref = None
    if len(recent) > 1:
        ref = recent[1]["stamp"]
        prior = json.loads(recent[1]["payload"])
    else:
        for path in sorted(ROOT.glob("库存实扫-*.csv"), reverse=True)[:12]:
            try:
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    rows = csv.reader(stream)
                    cols = next(rows, [])
                    if len(cols) < 3 or not (
                        latest in cols[2]
                        or (current == latest and scan["as_of"] in cols[2])
                    ):
                        continue
                    prior = {
                        row[0]: int(row[1])
                        for row in rows
                        if len(row) >= 3 and row[1].isdecimal()
                    }
                    ref = cols[1]
                    break
            except (ValueError, OSError, csv.Error):
                continue
    items = []
    for name, v in values.items():
        if type(v) is not int:
            continue
        diff = v - prior[name] if type(prior.get(name)) is int else None
        items.append([name, v, diff])
    items.sort(key=lambda t: (t[2] is None, -abs(t[2] or 0), t[1]))
    return {
        "as_of": latest,
        "previous": ref,
        "items": items,
        "review": scan.get("review", [])[:18] if latest == current else [],
    }


def inventory_changes(query: str = "", offset: int = 0) -> dict:
    """Archive the latest finished scan and compare matching item counts; net movement is not a drop."""
    if offset < 0:
        raise ValueError("negative offset")
    result = comparison()
    found = [r for r in result["items"] if query in r[0]]
    return dict(result, items=found[offset : offset + 16], matched=len(found))


def snapshot():
    return dict(
        job_summary(),
        inventory=comparison(),
        calendar=daily_brief(),
        server_time=local_now().isoformat(timespec="seconds"),
    )
