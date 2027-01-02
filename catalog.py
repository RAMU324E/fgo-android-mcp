"""Read the deployed Android interface and dated inventory, without touching the device."""

from settings import ROOT, MAA
from account_db import read_scan, scan_paths, SCAN_ERRORS
from account_growth import protected_amount
import json
from functools import lru_cache


@lru_cache(1)
def catalog():
    return json.loads((ROOT / "maa68-interface.json").read_text(encoding="utf-8-sig"))


def inspect_task(query: str = "", offset: int = 0) -> dict:
    """Browse Android MaaFGO tasks/labels or resolve an option by exact key."""
    d = catalog()
    if query in d["option"]:
        o = d["option"][query]
        cases = o.get("cases", [])
        return dict(
            key=query,
            type=o.get("type"),
            default=o.get("default"),
            total=len(cases),
            cases=[
                (c["name"], c.get("label"), c.get("option", [])[:10])
                for c in cases[offset : offset + 10]
            ],
        )
    tasks = [
        (t["name"], t.get("label", ""), t.get("option", [])[:8])
        for t in d["task"]
        if query.lower() in (t["name"] + t.get("label", "")).lower()
    ]
    options = [k for k in d["option"] if query and query in k]
    return dict(
        interface=d["version"],
        total=len(tasks),
        tasks=tasks[offset : offset + 12],
        options=options[offset : offset + 10],
    )


def materials():
    path = MAA.parent / "FGO素材库存档案.md"
    if not path.is_file():
        raise ValueError("no material inventory; run a materials scan first")
    text = path.read_text(encoding="utf-8-sig")
    out = {}
    for row in text.partition("### 1. 铜素材")[2].splitlines():
        if not row.startswith("|"):
            continue
        c = [
            x.strip().replace("*", "").replace(",", "")
            for x in row.strip("|").split("|")
        ]
        if len(c) == 8:
            for i in (0, 4):
                if c[i + 2].isdigit():
                    out[c[i].replace("肖泣之铁桩", "宵泣之铁桩")] = int(c[i + 2])
        if len(c) == 6 and c[1].isdigit():
            for k, v in zip(["辉石", "魔石", "秘石", "银棋", "金像"], c[1:]):
                out[
                    c[0].replace("杀（暗）", "暗")
                    + ("阶" if k in ("银棋", "金像") else "之")
                    + k
                ] = int(v)
    if not out:
        raise ValueError("unrecognized manual inventory; run a materials scan first")
    return out


def snapshot():
    scan = ROOT / "fgo-runs/material-scan.json"
    if scan.exists():
        stamp, rows, _ = read_scan(scan, "materials")
        return {k: json.loads(raw)["count"] for k, _, raw in rows}, stamp
    return materials(), None


def latest_roster_scan(kind):
    if kind not in ("servants", "equips"):
        raise ValueError("servants or equips")
    stamp, rows = None, []
    for path in scan_paths(ROOT, MAA, kind):
        if not path.is_file():
            continue
        try:
            when, data, _ = read_scan(path, kind)
        except SCAN_ERRORS:
            continue
        if not stamp or when >= stamp:
            stamp, rows = when, data
    return stamp, rows


def inventory(kind: str = "materials", query: str = "", offset: int = 0) -> dict:
    """Dated materials, servants or equips. Search name/ID, page 16, no guessed levels."""
    if offset < 0:
        raise ValueError("negative offset")
    if kind == "materials":
        stock, stamp = snapshot()
        records = sorted(stock.items(), key=lambda p: p[1])
    else:
        if kind not in ("servants", "equips"):
            raise ValueError("materials, servants, equips")
        stamp, rows = latest_roster_scan(kind)
        if not stamp:
            raise ValueError(f"no complete dated {kind} scan")
        records = [
            (x["id"], x["name"], x.get("rarity"), x.get("class"))
            for x in (json.loads(raw) for _, _, raw in rows)
        ]
    matches = [r for r in records if query.casefold() in str(r).casefold()]
    return dict(
        as_of=stamp,
        kind=kind,
        records=len(records),
        matches=len(matches),
        items=matches[offset : offset + 16],
    )


def budget(costs: dict[str, int]) -> dict:
    """Check costs against dated stock and reserved materials. Unknown stock blocks."""
    if (
        not costs
        or len(costs) > 25
        or any(type(n) is not int or n < 0 for n in costs.values())
    ):
        raise ValueError("invalid costs")
    stock, stamp = snapshot()
    remain = {
        k: stock[k] - protected_amount(k, stock[k]) - n if k in stock else None
        for k, n in costs.items()
    }
    return {
        "as_of": stamp,
        "free_after_reserve": remain,
        "fits_snapshot": all(v is not None and v >= 0 for v in remain.values()),
    }
