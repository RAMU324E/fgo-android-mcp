"""Append-only account snapshots. Only explicitly dated observations are facts."""

from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import hashlib
import json
import sqlite3
from pathlib import Path

CN = timezone(timedelta(hours=8))
KINDS = ("servants", "equips", "materials")


def timestamp(value=None):
    dt = datetime.fromisoformat(value) if value else datetime.now(CN)
    if not dt.tzinfo:
        dt = dt.replace(tzinfo=CN)
    return dt.astimezone(CN).isoformat(timespec="seconds")


def encode(x):
    return json.dumps(
        x, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False
    )


@contextmanager
def connect(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(directory / "account.sqlite3", timeout=8)
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS snapshot(
          seq INTEGER PRIMARY KEY,kind TEXT NOT NULL,stamp TEXT NOT NULL,
          source TEXT NOT NULL,digest TEXT NOT NULL UNIQUE,size INTEGER NOT NULL,meta TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS snapshot_timeline ON snapshot(kind, stamp DESC,seq DESC);
        CREATE TABLE IF NOT EXISTS entry(
          seq INTEGER NOT NULL REFERENCES snapshot(seq), code TEXT NOT NULL,
          label TEXT NOT NULL, payload TEXT NOT NULL,PRIMARY KEY(seq,code));
        CREATE INDEX IF NOT EXISTS entry_timeline ON entry(code,seq);
        CREATE TABLE IF NOT EXISTS observation(
          seq INTEGER PRIMARY KEY,kind TEXT NOT NULL,code TEXT NOT NULL,copy TEXT NOT NULL,
          stamp TEXT NOT NULL,source TEXT NOT NULL,payload TEXT NOT NULL,
          UNIQUE(kind,code,copy,stamp,source,payload));
        CREATE INDEX IF NOT EXISTS observation_timeline ON observation(kind,code,copy,stamp DESC,seq DESC);
        """)
        with db:
            yield db
    finally:
        db.close()


def read_scan(path, kind):
    data = json.loads(path.read_bytes())
    if kind not in KINDS:
        raise ValueError("unsupported scan kind")
    if kind == "materials":
        if data.get("scan_complete", True) is not True:
            raise ValueError("incomplete material scan")
        stamp = data["as_of"]
        review = data.get("review", [])
        if not isinstance(review, list) or not all(isinstance(x, str) for x in review):
            raise ValueError("expected list of unresolved material names")
        review = set(review)
        if not isinstance(data["items"], dict):
            raise ValueError("expected material counts")
        entries = []
        for label, count in data["items"].items():
            if type(count) is not int or count < 0:
                raise ValueError("invalid count")
            if label not in review:
                entries.append((label, label, encode({"count": count})))
        meta = {"review": sorted(review)}
    else:
        if (
            data.get("kind") != kind
            or data.get("scan_complete") is not True
            or data.get("scan", {}).get("recognition_valid", True) is not True
        ):
            raise ValueError("incomplete scan")
        stamp = data["generated_at"]
        rows = data[kind]
        if not isinstance(rows, list) or data.get("count", len(rows)) != len(rows):
            raise ValueError("count mismatch")
        entries = [(str(r["id"]), r["name"], encode(r)) for r in rows]
        if not all(k.isdigit() for k, _, _ in entries):
            raise ValueError("bad record id")
        meta = {k: v for k, v in data.items() if k != kind}
    if (
        not isinstance(stamp, str)
        or not stamp
        or not entries
        or any(
            not isinstance(label, str) or not label.strip() for _, label, _ in entries
        )
        or len({k for k, _, _ in entries}) != len(entries)
    ):
        raise ValueError("empty, undated or duplicate records")
    stamp = timestamp(stamp)
    if stamp > timestamp():
        raise ValueError("future scans are not facts")
    return stamp, entries, meta


def import_scan(db, path, kind):
    stamp, entries, meta = read_scan(path, kind)
    digest = hashlib.sha256(
        encode([kind, stamp, sorted(entries), meta]).encode()
    ).hexdigest()
    cur = db.execute(
        "INSERT OR IGNORE INTO snapshot(kind,stamp,source,digest,size,meta) VALUES(?,?,?,?,?,?)",
        (kind, stamp, path.name, digest, len(entries), encode(meta)),
    )
    if cur.rowcount:
        db.executemany(
            "INSERT INTO entry VALUES(?,?,?,?)", ((cur.lastrowid, *e) for e in entries)
        )
    return bool(cur.rowcount)


def scan_paths(root, maa, kind):
    if kind == "materials":
        return [root / "fgo-runs" / "material-scan.json"]
    filename = f"player_{kind}.json"
    return dict.fromkeys(
        [
            root / "backup-1223" / filename,
            maa / "config/Inventory" / filename,
            root / "maa68-runtime/config/Inventory" / filename,
            root / filename,
            *sorted(root.glob(f"player_{kind}_*.json")),
            *sorted(maa.parent.glob(f"player_{kind}_*.json")),
        ]
    )


SCAN_ERRORS = (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError)


def sync(db, root, maa):
    added = 0
    skipped = []
    for kind in KINDS:
        for path in scan_paths(root, maa, kind):
            if not path.is_file():
                continue
            try:
                added += import_scan(db, path, kind)
            except SCAN_ERRORS as err:
                skipped.append({"file": path.name, "reason": str(err)[:80]})
    return {
        "added": added,
        "skipped": skipped[:6],
        "latest": {k: latest(db, k) for k in KINDS},
    }


def latest(db, kind):
    row = db.execute(
        "SELECT seq,stamp,source,size FROM snapshot WHERE kind=? ORDER BY stamp DESC,seq DESC LIMIT 1",
        (kind,),
    ).fetchone()
    return dict(row) if row else None


def entries(db, kind, query="", offset=0, copy="main"):
    if kind not in KINDS or offset < 0:
        raise ValueError("bad kind or offset")
    cur = latest(db, kind)
    if not cur:
        return {"kind": kind, "snapshot": None, "items": []}
    sql = " FROM entry WHERE seq=? AND (instr(label,?)>0 OR code=?)"
    params = (cur["seq"], query, query)
    total = db.execute("SELECT count(*)" + sql, params).fetchone()[0]
    result = []
    for r in db.execute(
        "SELECT *" + sql + " ORDER BY label,code LIMIT 12 OFFSET ?", (*params, offset)
    ):
        raw = json.loads(r["payload"])
        item = {"id": r["code"], "name": r["label"]}
        if kind == "materials":
            item.update(raw)
        else:
            item.update(
                {
                    k: raw[k]
                    for k in ("rarity", "class", "collection_no", "match_score")
                    if k in raw
                }
            )
            if raw.get("limit_break_known") is True:
                item["limit_break"] = raw.get("limit_break")
        current = history(db, kind, r["code"], copy)
        if current["observations"]:
            item["latest_values"] = current["values"]
        result.append(item)
    return dict(kind=kind, snapshot=cur, total=total, items=result)


def history(db, kind, code, copy="main"):
    if (
        not isinstance(copy, str)
        or not copy.strip()
        or (kind == "materials" and copy != "main")
    ):
        raise ValueError("nonempty copy required; materials use main only")
    scans = []
    for r in db.execute(
        """SELECT s.stamp,s.source,e.payload FROM snapshot s JOIN entry e ON e.seq=s.seq
       WHERE s.kind=? AND e.code=? ORDER BY s.stamp DESC,s.seq DESC LIMIT 8""",
        (kind, code),
    ):
        raw = json.loads(r["payload"])
        scans.append(
            {
                "as_of": r["stamp"],
                "source": r["source"],
                **{
                    k: raw[k]
                    for k in (
                        "count",
                        "name",
                        "match_score",
                        "limit_break_known",
                        "limit_break",
                    )
                    if k in raw
                },
            }
        )
    if kind == "materials" and len(scans) > 1:
        scans[0]["delta"] = scans[0]["count"] - scans[1]["count"]
    seen = latest(db, kind)
    in_latest = bool(
        seen
        and db.execute(
            "SELECT 1 FROM entry WHERE seq=? AND code=?", (seen["seq"], code)
        ).fetchone()
    )
    observations = []
    values = {}
    provenance = {}
    for r in db.execute(
        """SELECT * FROM observation WHERE kind=? AND code=? AND copy=?
             ORDER BY stamp DESC,seq DESC""",
        (kind, code, copy),
    ):
        fields = json.loads(r["payload"])
        if len(observations) < 8:
            observations.append(
                {"as_of": r["stamp"], "source": r["source"], "fields": fields}
            )
        for k, v in fields.items():
            if k not in values:
                values[k] = v
                provenance[k] = [r["stamp"], r["source"]]
    if kind == "materials" and seen:
        if not in_latest and "count" in provenance:
            # A manual-only item (e.g. QP) may never appear in the OCR list.
            # An explicit conflict still invalidates it, even after later omissions.
            manual_stamp = provenance["count"][0]
            if manual_stamp < seen["stamp"] and (
                scans
                or any(
                    code in json.loads(row["meta"])["review"]
                    for row in db.execute(
                        "SELECT meta FROM snapshot WHERE kind='materials' AND stamp>?",
                        (manual_stamp,),
                    )
                )
            ):
                values.clear()
                provenance.clear()
        if in_latest and scans[0]["as_of"] > provenance.get("count", [""])[0]:
            values["count"] = scans[0]["count"]
            provenance["count"] = [scans[0]["as_of"], scans[0]["source"]]
    return dict(
        kind=kind,
        id=code,
        copy=copy,
        in_latest_scan=in_latest,
        values=values,
        provenance=provenance,
        observations=observations,
        scans=scans,
    )


def record(db, kind, code, fields, source, copy="main", observed_at=None):
    if (
        kind not in KINDS
        or not code.strip()
        or not source.strip()
        or not copy.strip()
        or not fields
        or max(map(len, [code, source, copy])) > 120
    ):
        raise ValueError("kind, id, copy, evidence and nonempty fields required")
    if kind != "materials" and not code.isdigit():
        raise ValueError("numeric servant/equip id required")
    if kind == "materials" and copy != "main":
        raise ValueError("materials use main only")
    if kind == "servants" and copy != "main" and "coins" in fields:
        raise ValueError("coins are shared by servant ID; record them on main")
    bounds = {
        "level": (1, 120),
        "np": (1, 5),
        "bond": (0, 20),
        "bond_limit": (0, 20),
        "ascension": (0, 4),
        "coins": (0, 99999),
        "grails": (0, 40),
        "fou_atk": (0, 2000),
        "fou_hp": (0, 2000),
        "grand_nodes": (0, 16),
        "grand": (0, 1),
        "atk": (0, 99999),
    }
    if kind == "equips":
        bounds = {
            "level": (1, 100),
            "limit_break": (0, 4),
            "copies": (1, 9999),
            "atk": (0, 9999),
        }
    if kind == "materials":
        bounds = {"count": (0, 10**12)}
    for k, v in fields.items():
        if kind == "servants" and k in ("skills", "append"):
            if v is not None and (
                not isinstance(v, list)
                or len(v) != (3 if k == "skills" else 5)
                or not all(
                    n is None or (type(n) is int and int(k == "skills") <= n <= 10)
                    for n in v
                )
            ):
                raise ValueError("skills: 3 x 1..10; append: 5 x 0..10; null=unknown")
        elif k not in bounds or (
            v is not None
            and (type(v) is not int or not bounds[k][0] <= v <= bounds[k][1])
        ):
            raise ValueError("unsupported field/value: " + k)
    stamp = timestamp(observed_at)
    if stamp > timestamp():
        raise ValueError("future observations are not facts")
    db.execute(
        "INSERT OR IGNORE INTO observation(kind,code,copy,stamp,source,payload) VALUES(?,?,?,?,?,?)",
        (kind, code, copy, stamp, source, encode(fields)),
    )
    return history(db, kind, code, copy)["values"]
