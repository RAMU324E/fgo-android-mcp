"""Compare Chaldea templates with dated scans, without syncing or changing the account."""

from collections import defaultdict
from contextlib import closing
import json
import sqlite3

from account_db import history, latest
from account_growth import atlas
from catalog import latest_roster_scan
from settings import JOBS


def load_box():
    """One reusable snapshot. A scan is not proof of a servant's training."""
    box = {"as_of": {}, "facts": {}}
    for kind in ("servants", "equips"):
        stamp, rows = latest_roster_scan(kind)
        box["as_of"][kind] = stamp
        box[kind] = {int(code): json.loads(raw) for code, _, raw in rows}
    path = JOBS / "account.sqlite3"
    if not path.is_file():
        return box
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        for kind in ("servants", "equips"):
            # Use the archived scan when an in-progress rescan replaced the file.
            saved = latest(db, kind)
            if saved and saved["stamp"] > (box["as_of"][kind] or ""):
                box["as_of"][kind] = saved["stamp"]
                box[kind] = {
                    int(code): json.loads(raw)
                    for code, raw in db.execute(
                        "SELECT code,payload FROM entry WHERE seq=?", (saved["seq"],)
                    )
                }
            for (code,) in db.execute(
                "SELECT DISTINCT code FROM observation WHERE kind=? AND copy='main'",
                (kind,),
            ):
                trace = history(db, kind, code)
                values = trace["values"]
                if kind == "equips":
                    # A later inventory can supersede a manually counted stack.
                    values = {
                        k: v
                        for k, v in values.items()
                        if trace["provenance"][k][0] >= (box["as_of"][kind] or "")
                    }
                box["facts"][kind, int(code)] = values
    return box


def _number(value, maximum, field):
    if value is None:
        return 0
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"invalid {field}")
    return value


def _training(member, facts, label, result):
    below, uncertain = [], []

    def compare(title, target, actual):
        if not target:
            return
        if actual is None:
            uncertain.append(f"{title}{target}")
        elif actual < target:
            below.append(f"{title}{actual}<{target}")

    for key, field, name, maximum in (
        ("lv", "level", "Lv", 120),
        ("tdLv", "np", "宝", 5),
        ("atkFou", "fou_atk", "攻芙", 2000),
        ("hpFou", "fou_hp", "血芙", 2000),
    ):
        want = _number(member.get(key), maximum, key)
        if want > 1 or field.startswith("fou_"):
            compare(name, want, facts.get(field))
    if member.get("grandSvt") is not None and type(member["grandSvt"]) is not bool:
        raise ValueError("invalid grandSvt")
    if member.get("grandSvt") is True:
        compare("冠位", 1, facts.get("grand"))
    for key, field, title, count in (
        ("skillLvs", "skills", "S", 3),
        ("appendLvs", "append", "A", 5),
    ):
        levels = member.get(key)
        if levels is None:
            continue
        if not isinstance(levels, list) or len(levels) > count:
            raise ValueError(f"invalid {key}")
        actual = facts.get(field) or [None] * count
        for j, level in enumerate(levels):
            compare(f"{title}{j + 1}:", _number(level, 10, key), actual[j])
    if below:
        result["missing"].append(label + " " + " ".join(below))
    if uncertain:
        result["unknown"].append(label + " " + " ".join(uncertain))
    if facts.get("bond_limit") and facts.get("bond") == facts["bond_limit"]:
        result["notes"].append(label + " 羁绊已达当前上限")


def _equipment(member):
    for slot in (1, 2, 3):
        equip = member.get(f"equip{slot}")
        if equip is None:
            equip = {}
        if not isinstance(equip, dict) or equip.get("candidates"):
            raise ValueError("expected a single CE per slot")
        legacy = member if slot == 1 else {}
        code = _number(equip.get("id"), 999999999, "CE id")
        old = _number(legacy.get("ceId"), 999999999, "ceId")
        if code and old and code != old:
            raise ValueError("conflicting equip1 and ceId")
        if not (code or old):
            continue
        mlb = equip.get("limitBreak", legacy.get("ceLimitBreak"))
        if mlb is not None and type(mlb) is not bool:
            raise ValueError("invalid CE limitBreak")
        level = _number(equip.get("lv", legacy.get("ceLv")), 100, "CE lv")
        yield code or old, mlb is True, level


def _compare_ces(code, needs, box, result):
    row = box["equips"].get(code, {})
    facts = box["facts"].get(("equips", code), {})
    label = f"礼装{code} " + str(row.get("name", ""))[:24]
    if not row and not any(v is not None for v in facts.values()):
        result["unconfirmed_equips"].append(code)
        result["unknown"].append(f"{label} 未确认持有×{len(needs)}")
        return
    copies = facts.get("copies", row.get("copies"))
    if type(copies) is not int or copies < 1:
        copies = None
    same_stack = copies == row.get("copies")
    levels = row.get("levels") if same_stack else None
    mlb = row.get("mlb_copies") if same_stack else None
    if (
        type(mlb) is not int
        or mlb < 0
        or (copies and mlb > copies)
        or row.get("limit_break_known") is False
    ):
        mlb = None
    at_least_one = False
    if mlb is None and same_stack and row.get("limit_break_known") is True:
        if row.get("limit_break") is False:
            mlb = 0
        elif row.get("limit_break") is True:
            at_least_one = True
    if "limit_break" in facts:
        at_least_one = facts["limit_break"] == 4
        mlb = (
            int(at_least_one)
            if copies == 1 and facts["limit_break"] is not None
            else None
        )
    if "level" in facts:
        levels = [facts["level"]] if copies == 1 else None

    if copies is None and len(needs) > 1:
        result["unknown"].append(f"{label} 需×{len(needs)}")
    elif copies is not None and copies < len(needs):
        result["missing"].append(f"{label} 张数{copies}<{len(needs)}")
        return
    required = sum(m for m, _ in needs)
    if required and mlb is None:
        if not (required == 1 and at_least_one):
            result["unknown"].append(f"{label} 需满破×{required}")
    elif required and mlb < required:
        result["missing"].append(f"{label} 满破{mlb}<{required}")
        return
    wanted = sorted((n for _, n in needs if n > 1), reverse=True)
    if not wanted:
        return
    if (
        not isinstance(levels, list)
        or len(levels) != copies
        or not all(type(n) is int and n > 0 for n in levels)
    ):
        result["unknown"].append(f"{label} 等级需{wanted}")
        return
    available = sorted(levels, reverse=True)
    if any(a < b for a, b in zip(available, wanted)):
        result["missing"].append(f"{label} 等级{available[: len(wanted)]} 需{wanted}")
    elif required and (mlb or int(at_least_one)) < copies and wanted[0] > min(levels):
        # Aggregate scans do not pair individual card levels with MLB status.
        result["unknown"].append(f"{label} 满破与等级须逐张核实")


def match_team(doc: dict, box=None) -> dict:
    """Only explicit template values are compared. Not a clearability prediction."""
    if box is None:
        box = load_box()
    team = doc.get("team") if isinstance(doc, dict) else None
    keys = ("onFieldSvts", "backupSvts")
    if not isinstance(team, dict) or any(
        not isinstance(team.get(k), list) or len(team[k]) != 3 for k in keys
    ):
        raise ValueError("expected two rows of three slots")
    result = dict(
        missing=[],
        unconfirmed_servants=[],
        unconfirmed_equips=[],
        unknown=[],
        empty_slots=[],
        as_of=box["as_of"],
        notes=[],
        servant_cost=0,
    )
    seen = {}
    ces = defaultdict(list)
    support = 0
    for pos, member in enumerate(team[keys[0]] + team[keys[1]], 1):
        if member is None:
            member = {}
        if not isinstance(member, dict):
            raise ValueError(f"invalid slot {pos}")
        kind = member.get("supportType")
        if kind is not None and not isinstance(kind, str):
            raise ValueError("invalid supportType")
        kind = (kind or "none").lower()
        equipment = list(_equipment(member))
        if kind in ("friend", "fixed", "npc"):
            support += 1
            continue
        if kind != "none":
            raise ValueError("invalid supportType")
        for code, mlb, level in equipment:
            ces[code].append((mlb, level))
        sid = _number(member.get("svtId"), 999999999, "svtId")
        if not sid:
            result["empty_slots"].append(pos)
            continue
        if sid in seen:
            result["unknown"].append(f"{seen[sid]}/{pos}位自有从者重复 {sid}，核对助战")
        seen[sid] = pos
        svt = atlas()["servants"].get(str(sid), {})
        if not svt or result["servant_cost"] is None:
            result["servant_cost"] = None
        else:
            result["servant_cost"] += svt["cost"]
        row = box["servants"].get(sid)
        label = f"{pos}位 " + str((row or svt).get("name", sid))[:24]
        facts = box["facts"].get(("servants", sid), {})
        if not row:
            result["unconfirmed_servants"].append(sid)
            result["unknown"].append(f"{label} ID{sid} 未在本次扫描确认")
        _training(member, facts, label, result)
    if support != 1:
        result["unknown"].append(f"已标记助战{support}位，需指定一位")
    for code, needs in ces.items():
        _compare_ces(code, needs, box, result)
    return result
