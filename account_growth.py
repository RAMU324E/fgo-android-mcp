"""Projection only: Atlas materials at each attained step, not a game action."""

from __future__ import annotations
from collections import Counter
from functools import lru_cache
import gzip
import json
from pathlib import Path
from account_db import history


@lru_cache(maxsize=1)
def atlas():
    source = Path(__file__).with_name("account_atlas.json.gz")
    data = json.loads(gzip.decompress(source.read_bytes()))
    if data["schema"] != 1 or data["region"] != "CN":
        raise ValueError("unexpected Atlas schema")
    return data


def servant(sid):
    s = atlas()["servants"].get(str(sid))
    if not s:
        raise ValueError(f"Atlas CN: unknown servant {sid}")
    return s


def checked(n, lo, hi, field):
    if type(n) is not int or not lo <= n <= hi:
        raise ValueError(f"{field}: need integer {lo}..{hi}")
    return n


def next_cost(table, step):
    if str(step) not in table:
        raise ValueError(
            f"no material row for {step}: special progression; verify in game"
        )
    return table[str(step)]


def one(db, req):
    if not isinstance(req, dict) or req.keys() - {
        "id",
        "copy",
        "start",
        "goal",
        "xp_into_level",
    }:
        raise ValueError("use id, optional copy/start/xp_into_level and goal")
    sid = str(req["id"])
    copy = req.get("copy", "main")
    sv = servant(sid)
    seen = history(db, "servants", sid, copy)
    start = req.get("start", {})
    target = req["goal"]
    keys = {"level", "ascension", "skills", "append"}
    if (
        not isinstance(start, dict)
        or start.keys() - keys - {"grails"}
        or not isinstance(target, dict)
        or not target
        or target.keys() - keys
    ):
        raise ValueError(
            "growth fields: level, ascension, skills, append; current grails if levelling"
        )
    current = {**seen["values"], **start}
    evidence = {
        k: ("scenario" if k in start else seen["provenance"].get(k))
        for k in current
        if k in keys | {"grails"}
    }
    costs = Counter()
    exp = 0
    steps = []
    notes = []
    if not seen["in_latest_scan"]:
        notes.append("not seen in latest scan")
    if "level" in target or "ascension" in target:
        max_level = len(sv["exp"])
        level = checked(current.get("level"), 1, max_level, "current level")
        asc = checked(current.get("ascension"), 0, 4, "current ascension")
        goal = checked(target.get("level", level), level, max_level, "goal level")
        requested_asc = target.get("ascension")
        aim = checked(
            requested_asc if requested_asc is not None else asc,
            asc,
            4,
            "goal ascension",
        )
        limits = sv["limits"]
        if (asc and level < limits[str(asc - 1)]) or (
            asc < 4 and level > limits[str(asc)]
        ):
            raise ValueError("current level inconsistent with ascension")
        while aim < 4 and goal > limits[str(aim)]:
            if requested_asc is not None:
                raise ValueError("target level needs more ascensions")
            aim += 1
        for i in range(asc, aim):
            costs.update(next_cost(sv["asc"], i))
            goal = max(goal, limits[str(i)])
            steps.append(f"ascension:{i + 1}@{limits[str(i)]}")
        base = sv["cap"]
        current_cap = limits[str(asc)]
        if goal > base or current.get("grails"):
            g = checked(current.get("grails"), 0, 40, "grails already spent")
            rows = atlas()["grails"][str(sv["rarity"])]
            cap = base + next_cost(rows, g)["addLvMax"] if g else base
            if g:
                current_cap = cap
            if (
                g
                and (
                    asc != 4
                    or level
                    < base + (next_cost(rows, g - 1)["addLvMax"] if g > 1 else 0)
                )
            ) or level > cap:
                raise ValueError("current level, ascension and grails inconsistent")
            while goal > cap:
                g += 1
                row = next_cost(rows, g)
                costs["圣杯"] += 1
                costs["QP"] += row["qp"]
                if cap >= 100:
                    costs["coin:" + sid] += 30
                steps.append(f"grail:{g}@{cap}")
                cap = base + row["addLvMax"]
        if goal != level:
            if level == current_cap and req.get("xp_into_level", 0):
                raise ValueError("experience must be zero at the current level cap")
            xp = checked(
                req.get("xp_into_level", 0),
                0,
                sv["exp"][level] - sv["exp"][level - 1] - 1,
                "xp_into_level",
            )
            exp = sv["exp"][goal - 1] - sv["exp"][level - 1] - xp
            notes.append("EXP excludes campaign bonuses; QP excludes card feeding")
            if "xp_into_level" not in req:
                notes.append("assumes zero progress into current level")
        if "level" in target and goal > target["level"]:
            raise ValueError("target level below required ascension")
    for key, n in (("skills", 3), ("append", 5)):
        if key not in target:
            continue
        src = current.get(key)
        goal = target[key]
        if not all(isinstance(a, list) and len(a) == n for a in (src, goal)):
            raise ValueError(
                f"{key} requires {n} starting and target levels; null skips slot"
            )
        for i, (old, new) in enumerate(zip(src, goal), 1):
            if new is None:
                continue
            old = checked(old, int(key == "skills"), 10, "current " + key)
            new = checked(new, old, 10, "target " + key)
            if old == new:
                continue
            steps.append(f"{key}:{i} {old}->{new}")
            if old == 0:
                price = sv["unlock"].get(str(i))
                if not price:
                    raise ValueError("append unlock price not available")
                costs["coin:" + sid] += price
            for step in range(max(1, old), new):
                costs.update(
                    next_cost(sv["skill" if key == "skills" else "append"], step)
                )
    return dict(
        id=sid,
        copy=copy,
        name=sv["name"],
        steps=steps,
        experience=exp,
        costs=dict(costs),
        evidence=evidence,
        notes=notes,
    )


RESERVE = {
    "遗灵盒": 15,
    "黄昏的仪式剑": 260,
    "大骑士勋章": 105,
    "光银之冠": 55,
    "天命圣水": 30,
    "剑之秘石": 51,
    "赦免的小钟": 12,
    "兽之足迹": 88,
    "兽之足迹〔剑士〕": 37,
    "魔力棱镜": 3000,
}


def protected_amount(name, stock, extra=0):
    return max(RESERVE.get(name, 0), extra, stock if name == "遗灵盒" else 0)


def growth(db, plans, reserve=None):
    if not 1 <= len(plans) <= 6:
        raise ValueError("plan 1..6 servants")
    rows = [one(db, r) for r in plans]
    if len({(x["id"], x["copy"]) for x in rows}) != len(rows):
        raise ValueError("duplicate servant; merge goals or provide a distinct copy")
    costs = Counter()
    unknown = []
    shortfall = {}
    source = {}
    available = {}
    for r in rows:
        costs.update(r["costs"])
    floor = RESERVE.copy()
    for k, v in (reserve or {}).items():
        floor[k] = max(floor.get(k, 0), checked(v, 0, 10**12, "reserve"))
    for k, v in sorted(costs.items()):
        if not v:
            continue
        if k.startswith("coin:"):
            h = history(db, "servants", k[5:])
            field = "coins"
        else:
            h = history(db, "materials", k)
            field = "count"
        have = h["values"].get(field)
        if have is None:
            unknown.append(k)
            continue
        if k in floor:
            floor[k] = protected_amount(k, have, floor[k])
        source[k] = h["provenance"][field][0]
        available[k] = max(0, have - floor.get(k, 0))
        if v > available[k]:
            shortfall[k] = v - available[k]
    return dict(
        source="Atlas CN scenario",
        plans=rows,
        total=dict(costs),
        experience=sum(x["experience"] for x in rows),
        stock_as_of=source,
        protected={k: floor[k] for k in costs if k in floor},
        available=available,
        unknown=unknown,
        shortfall=shortfall,
        covered_listed_costs=not unknown and not shortfall,
        executes=False,
    )
