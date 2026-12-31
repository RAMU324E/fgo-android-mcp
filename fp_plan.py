"""FP crafting: offline planning and inventory invariants. No device imports."""

import json
from hashlib import sha256
from datetime import datetime

SLOTS = ("servants", "equips", "codes")
MAX_DRAWS = 20000


def require(ok, message):
    if not ok:
        raise ValueError(message)


def integer(value, lo, hi, label):
    require(type(value) is int and lo <= value <= hi, f"{label}: {lo}..{hi}")
    return value


def gap(level, cap, to_next, goal):
    """EXP to reach goal given the ACTUAL remaining EXP to the next level."""
    integer(cap, 1, 100, "cap")
    integer(level, 1, cap, "level")
    integer(goal, 1, cap, "goal")
    if level >= goal:
        return 0
    integer(to_next, 1, level * (level + 1) * 50, "距下一级经验")
    return to_next + sum(i * (i + 1) * 50 for i in range(level + 1, goal))


def validate_slots(slots, limits):
    require(isinstance(slots, dict) and isinstance(limits, dict), "缺背包数据")
    for key in SLOTS:
        cap = integer(limits.get(key), 1, 9999, key + " capacity")
        integer(slots.get(key), 0, cap, key)
    return {k: slots[k] for k in SLOTS}


def burst(remaining, available, slots, limits, batch):
    """Return batch size and count. Forecast only; live balance is checked on each draw."""
    validate_slots(slots, limits)
    free = min(limits[k] - slots[k] for k in SLOTS)
    if remaining <= 0 or min(available, free) < 10:
        return 0, 0
    size = (
        10 if batch == 10 or remaining < 100000 or min(free, available) < 100 else 100
    )
    # Approximate only. Actual EXP varies with celebration bonuses and protected rarities.
    count = max(1, remaining // (size * 1500))
    return size, min(10, count, available // size, free // size)


def fingerprint(doc):
    return sha256(json.dumps(doc, sort_keys=True, allow_nan=False).encode()).hexdigest()


def latest(root):
    scans = []
    for file in root.glob("player_equips*.json"):
        with file.open(encoding="utf-8-sig") as src:
            data = json.load(src)
        if data.get("kind") == "equips" and data.get("source", "").startswith(
            "offline_atlas_cn_8col"
        ):
            stamp = datetime.fromisoformat(data["generated_at"])
            require(stamp.tzinfo is not None, "快照缺时区")
            scans.append((stamp.timestamp(), file.name, data))
    require(scans, "缺完整主包扫描：请先用全星级识别导出 player_equips_*.json")
    newest, name, doc = max(scans)
    require(
        all(data == doc for stamp, _, data in scans if stamp == newest),
        "同时生成的全量快照存在冲突",
    )
    scan = doc["scan"]
    rows = doc["equips"]
    require(
        doc.get("scan_complete") is True
        and scan.get("recognition_valid") is True
        and scan.get("blocking") == []
        and doc.get("catalog_complete") is True
        and scan.get("top_confirmed") is True
        and scan.get("bottom_confirmed") is True
        and scan.get("unresolved_identity") == [],
        "最新礼装扫描未完成或有待核实项",
    )
    require(
        all(
            type(e["copies"]) is int
            and e["copies"] > 0
            and type(e["rarity"]) is int
            and 0 <= e["rarity"] <= 5
            for e in rows
        )
        and len(rows) == doc["count"] == len({int(e["id"]) for e in rows})
        and sum(e["copies"] for e in rows) == scan["visible"]
        and scan["visible"] - scan["bond_owner_cards"] == scan["expected_occupied"],
        "礼装快照张数不符",
    )
    return name, doc


def make_plan(
    root,
    equip_id,
    goal,
    reserve,
    max_draws,
    batch=100,
    stars=None,
    protected=None,
    upgrade=False,
    sell=False,
    to_next=None,
    dry_run=True,
):
    integer(equip_id, 1, 999999999, "equip_id")
    integer(reserve, 0, 999999999, "reserve")
    integer(max_draws, 0, MAX_DRAWS, "max_draws")
    require(
        max_draws % 10 == 0 and type(batch) is int and batch in (10, 100),
        "仅支持十连或百连",
    )
    require(all(type(v) is bool for v in (upgrade, sell, dry_run)), "开关需为布尔值")
    require(not sell or upgrade, "变还须同时开启补宝具核对")
    stars = [1, 2] if stars is None else stars
    require(
        type(stars) is list
        and stars in ([1, 2], [1, 2, 3])
        and all(type(s) is int for s in stars),
        "可用星级为 [1,2] 或 [1,2,3]",
    )
    protected = [] if protected is None else protected
    require(type(protected) is list and len(protected) <= 3000, "保护名单不合法")
    keep = {integer(k, 1, 999999999, "protected") for k in protected}
    name, doc = latest(root)
    rows = doc["equips"]
    row = next((r for r in rows if int(r["id"]) == equip_id), None)
    require(row is not None, "主包未识别该礼装，请核实原生礼装 ID")
    require(
        row["rarity"] in (4, 5)
        and row.get("mlb_copies", 0) > 0
        and not row.get("bond_owner")
        and row["flag"] not in ("svtEquipFriendShip", "svtEquipExp"),
        "首版仅升已满破四、五星普通可强化目标，不自动开锁或突破目标",
    )
    cap = row["rarity"] * 20
    levels = row["levels"]
    require(
        levels
        and len(levels) == row["copies"]
        and all(type(v) is int and 1 <= v <= cap for v in levels),
        "缺逐张等级",
    )
    level = max(levels)
    require(levels.count(level) == 1, "同名最高等级不唯一，不自动选卡")
    integer(goal, 1, cap, "goal")
    keep.update(int(r["id"]) for r in rows if r["rarity"] <= 3)
    target = dict(
        id=equip_id, name=row["name"], rarity=row["rarity"], level=level, cap=cap
    )
    low = gap(level, cap, 1, goal)
    high = gap(level, cap, level * (level + 1) * 50, goal)
    if to_next is not None:
        low = high = gap(level, cap, to_next, goal)
    return dict(
        target=target,
        goal=goal,
        snapshot=name,
        stamp=doc["generated_at"],
        digest=fingerprint(doc),
        occupied=doc["scan"]["expected_occupied"],
        protected=sorted(keep),
        reserve=reserve,
        max_draws=max_draws,
        batch=batch,
        stars=stars,
        upgrade=upgrade,
        sell=sell,
        dry_run=dry_run,
        exp_range=[low, high],
    )
