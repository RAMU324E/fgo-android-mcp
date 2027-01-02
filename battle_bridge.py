"""Bounded local Chaldea jobs. No interactive Android actions in the MCP process."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from typing import Literal
from settings import HERE, JOBS, MAA, ROOT

PROJECT = ROOT / "maa68-runtime"
SOURCES = {
    "direct": "直接bbc战斗",
    "formation": "Chaldea 自动编队",
    "daily": "日常战斗",
    "grand": "冠位戴冠战",
    "gate": "迦勒底之门",
}
MAX_BYTES = 2_000_000
GRAND_CLASSES = {
    "剑": {"saber"},
    "弓": {"archer"},
    "枪": {"lancer"},
    "骑": {"rider"},
    "术": {"caster"},
    "杀": {"assassin"},
    "狂": {"berserker"},
    "EX1": {"ruler", "avenger", "moonCancer", "shielder"},
    "EX2": {
        "alterEgo",
        "foreigner",
        "pretender",
        "beast",
        "beastEresh",
        "unBeastOlgaMarie",
    },
}


def _roots():
    return {
        "preset": HERE / "recipes",
        "local": ROOT / "recipes",
        "android": PROJECT / "config/Battle",
        "desktop": MAA / "config/Battle",
    }


def _paths():
    yield "preset/1228_caster.json", HERE / "1228_caster.json"
    for family, directory in _roots().items():
        for path in sorted(directory.glob("*.json")):
            if path.is_file() and path.resolve().parent == directory.resolve():
                yield family + "/" + path.name, path


def list_battles(query: str = "", offset: int = 0) -> dict:
    """Local Chaldea recipes; return the exact key to preview_battle. Never fetch a URL."""
    if offset < 0:
        raise ValueError("offset")
    names = [key for key, _ in _paths() if query.casefold() in key.casefold()]
    return {"total": len(names), "recipes": names[offset : offset + 12]}


def _read_recipe(key):
    path = next((p for k, p in _paths() if k == key), None)
    if path is None or path.stat().st_size > MAX_BYTES:
        raise ValueError("use an exact list_battles key (local JSON <=2 MB)")
    raw = path.read_bytes()
    doc = json.loads(raw.decode("utf-8-sig"))
    return raw, hashlib.sha256(raw).hexdigest(), describe_recipe(doc)


def describe_recipe(doc):
    if not isinstance(doc, dict) or not isinstance(doc.get("team"), dict):
        raise ValueError("expected Chaldea BattleShareData.team")
    team = doc["team"]
    slots = []
    for field in ("onFieldSvts", "backupSvts"):
        members = team.get(field)
        if (
            not isinstance(members, list)
            or len(members) != 3
            or any(m is not None and not isinstance(m, dict) for m in members)
        ):
            raise ValueError(f"{field} must have three slots, with null for blanks")
        slots.extend(members)
    if not isinstance(doc.get("actions", []), list):
        raise ValueError("expected actions[]")
    roles = [
        i
        for i, m in enumerate(slots)
        if m and str(m.get("supportType")).lower() in ("friend", "fixed", "npc")
    ]
    if len(roles) != 1:
        raise ValueError("exactly one support slot is required")
    role = roles[0]
    sup = slots[role]
    if type(sup.get("svtId")) is not int or sup["svtId"] <= 0:
        raise ValueError("select a specific support servant")
    strategy = doc.get("maaAdvancedStrategy") or {}
    if not isinstance(strategy, dict):
        raise ValueError("invalid strategy")
    value = strategy.get("preferredAttacker")
    if type(value) is int and value not in (1, 2, 3):
        raise ValueError(
            "preferredAttacker is 1-based (1..3); use the corrected preset"
        )
    info = {
        "party": [(m or {}).get("svtId") for m in slots],
        "backline_ce": [
            (m or {}).get("equip1")
            or (
                {"id": m["ceId"], "limitBreak": m.get("ceLimitBreak")}
                if m and m.get("ceId")
                else None
            )
            for m in slots[3:]
        ],
        "support": {
            "slot": role + 1,
            **{
                k: sup[k]
                for k in (
                    "svtId",
                    "lv",
                    "tdLv",
                    "skillLvs",
                    "appendLvs",
                    "grandSvt",
                    "classBoardData",
                    "equip1",
                    "equip3",
                )
                if k in sup
            },
        },
        "mystic_code": (team.get("mysticCode") or {}).get("mysticCodeId"),
        "np_order": [
            [
                "any" if n.get("anyServant") is True else n["svt"] + 1
                for n in action.get("attacks", [])
                if n.get("isTD") is True
                and (n.get("anyServant") is True or type(n.get("svt")) is int)
            ]
            for action in doc.get("actions", [])
            if action.get("type") == "attack"
        ][:8],
    }
    if doc.get("_source") == "bbc" or "_bbcWaveTurns" in doc or "_conversionWarnings" in doc:
        waves = doc.get("_bbcWaveTurns", [])
        warnings = doc.get("_conversionWarnings", [])
        if (not isinstance(waves, list) or len(waves) > 30
                or any(type(n) is not int or not 0 <= n <= 100 for n in waves)
                or not isinstance(warnings, list)
                or any(not isinstance(w, str) for w in warnings)):
            raise ValueError("invalid BBC conversion metadata")
        info["bbc"] = {
            "wave_turns": waves,
            "fixed_turns": len([a for a in doc.get("actions", []) if a.get("type") == "attack"]),
            "warning_count": len(warnings),
            "warnings": [w[:260] for w in warnings[:10]],
        }
    return info


def _check_grand(job, info):
    if job["source"] != "grand":
        return
    from account_growth import servant

    region = job["region"]
    if info["support"].get("grandSvt") is not True:
        raise ValueError("grand requires grand support; use direct for unlock quests")
    for slot, sid in enumerate(info["party"], 1):
        if sid is not None and servant(sid)["className"] not in GRAND_CLASSES.get(
            region, ()
        ):
            raise ValueError(f"grand {region}: slot {slot} has the wrong class")


def _merge(dst, incoming):
    """PI option fragments share attach/action parameters with earlier selections."""
    for k, v in incoming.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = copy.deepcopy(v)


def _values(obj, replacements):
    if isinstance(obj, dict):
        return {k: _values(v, replacements) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_values(v, replacements) for v in obj]
    return replacements.get(obj, obj) if isinstance(obj, str) else obj


def compile_battle(job, source_file, catalog=None):
    """Translate bounded arguments using the installed Android PI task/option definitions."""
    if catalog is None:
        from catalog import catalog as load_catalog

        catalog = load_catalog()
    route = job["source"]
    if route not in SOURCES:
        raise ValueError("unknown battle source")
    count = job["count"]
    if job.get("skip_story") and (route != "direct" or count != 1):
        raise ValueError("story skipping requires one direct quest")
    if (
        type(count) is not int
        or not 1 <= count <= 99
        or (route == "formation" and count != 1)
    ):
        raise ValueError("1..99 runs; formation only accepts 1")
    task = next(t for t in catalog["task"] if t["name"] == SOURCES[route])
    ov = copy.deepcopy(task.get("pipeline_override", {}))
    opts = catalog["option"]

    def case(name, choice):
        option = opts.get(name, {})
        selected = next(
            (item for item in option.get("cases", []) if item["name"] == choice), None
        )
        if not selected:
            raise ValueError(f"unknown {name}={choice}; query inspect_task({name})")
        _merge(ov, selected.get("pipeline_override", {}))
        return selected.get("option", [])

    def input_(name, key, value):
        _merge(ov, _values(opts[name]["pipeline_override"], {"{" + key + "}": value}))

    region, quest, level = job["region"], job["quest"], job["level"]
    if route in ("formation", "direct") and any((region, quest, level)):
        raise ValueError(
            "direct/formation use the current game screen; omit navigation"
        )
    if route == "daily":
        if level or region not in case("chapter", region):
            raise ValueError("daily: select a chapter with a map quest")
        case(region, quest)
    if route == "grand":
        if level or quest not in ("100⭐⭐", "100⭐⭐⭐"):
            raise ValueError(
                "grand: choose 100⭐⭐ or 100⭐⭐⭐, never an unstable list position"
            )
        if region == "枪" and quest != "100⭐⭐":
            raise ValueError("lancer cap: VI")
        case("选择冠位职介", region)
        case("选择冠位难度", quest)
    if route == "gate":
        children = case("chaldea_gate_quest_type", region)
        if region == "QP" and level:
            raise ValueError("QP: use quest=LV60, omit level")
        for k in children:
            if k.startswith("chaldea_gate_"):
                case(k, level if k.endswith("_level") else quest)
    if route in ("grand", "gate", "daily"):
        ov["执行队伍选择"] = {"enabled": False}
    formation = job["formation"]
    if formation not in ("auto", "manual"):
        raise ValueError("formation")
    if route == "formation" and formation != "auto":
        raise ValueError("formation-only requires formation=auto")
    input_("Chaldea导入手动输入", "chaldea_import_source", str(source_file))
    case("自动编队助战替代", "No")
    case("自动编队礼装开关", "Yes" if job["equip"] else "No")
    case("自动补齐从者和羁绊礼装", "No")
    if route == "formation":
        ov["执行自动编队"]["next"] = ["自动编队完成"]
        ov["自动编队完成"] = {"next": []}
        return task["entry"], ov
    case("battle_mode", "native")
    input_("原生自动战斗次数", "battle_count", count)
    for name, value in [
        ("原生自动战斗使用Chaldea队伍", "Yes"),
        ("原生自动战斗-启用方案助战方式", "使用Chaldea配置"),
        ("Chaldea编队方式", "自动" if formation == "auto" else "手动"),
        ("多次查找失败随机选择助战", "No"),
        ("满羁绊自动喂梦火", "No"),
        ("满羁绊自动换人", "off"),
        ("原生自动战斗是否使用茶壶", "No"),
        ("原生自动战斗高级策略", "editor"),
        ("原生自动战斗跳过剧情", "Yes" if job.get("skip_story") is True else "No"),
        ("吃苹果", "none"),
    ]:
        case(name, value)
    if count > 1 and formation == "manual":
        # Continuous sorties can flash the start button while auto-entering battle.
        # Recheck on a fresh frame before committing to the manual formation action.
        ov["进本-编队处理"].update(
            post_delay=1200,
            timeout=30000,
            next=["进本-战斗主界面已出现", "执行手动编队检查"],
        )
        ov["执行手动编队检查"]["recognition"] = {
            "type": "And", "param": {"all_of": ["进本-队伍确认"]}
        }
    # v2.0.68 StopTask can report success. Defeat must never advance to retreat.
    for node in (
        "战斗失败",
        "战斗失败_不回主界面",
        "失败2",
        "失败2_不回主界面",
        "撤退",
    ):
        ov[node] = {"action": {"type": "StopTask"}, "next": [], "on_error": []}
    ov["全局-吃体力选择石头"] = {"enabled": False}
    ov["全局-战前吃体力"] = {"next": ["全局-体力不足"]}
    ov["原生自动战斗入口"]["on_error"] = []
    ov["原生自动战斗_多次入口"]["on_error"] = []
    ov["其他异常"] = {"action": {"type": "StopTask"}, "next": [], "on_error": []}
    return task["entry"], ov


def preview_battle(
    recipe: str,
    count: int = 1,
    source: Literal["direct", "formation", "daily", "gate", "grand"] = "direct",
    formation: Literal["manual", "auto"] = "manual",
    equip: bool = True,
    region: str = "",
    quest: str = "",
    level: str = "",
    skip_story: bool = False,
) -> dict:
    """Local recipe. Direct: current support/party/battle. Formation: party editor only, use auto. Daily: chapter/quest. Gate: 种火, 修炼场 or QP + subtype/level. Grand: class + exact 100⭐⭐/100⭐⭐⭐ (枪: VI only). Manual may reorder and save; auto may rebuild the party and change mystic code. No refills."""
    from jobs_api import preview

    raw, digest, info = _read_recipe(recipe)
    if recipe.startswith("local/chaldea-"):
        from team_match import match_team

        doc = json.loads(raw)
        if "_chaldea" in doc:
            info["chaldea"] = doc["_chaldea"]
            info["match"] = match_team(doc)
    job = dict(
        mode="battle",
        recipe=recipe,
        digest=digest,
        count=count,
        source=source,
        formation=formation,
        equip=equip,
        skip_story=skip_story,
        region=region,
        quest=quest,
        level=level,
        gold_left=0,
    )
    _check_grand(job, info)
    entry, _ = compile_battle(job, "preview.json")
    notice = (
        [
            "auto may rebuild the party and change mystic code even with equip=False; preset grand CEs in game"
        ]
        if formation == "auto"
        else ["manual may reorder and save party slots; does not verify own CE or NP"]
    )
    party = info["party"]
    if "chaldea" in info:
        notice.append("Chaldea: check match.missing/unknown, actual quest and phase. Test one run before repeats.")
        if info["chaldea"].get("face_cards") or info["chaldea"].get("critical"):
            notice.append("Depends on face cards or critical hits; the simulated draw is not guaranteed.")
    if skip_story:
        notice.append("Maa may skip story scenes and choose dialogue options for this quest.")
    size = sum(bool(sid) for sid in party)
    empty_backline = [i for i, sid in enumerate(party[3:], 4) if not sid]
    if empty_backline:
        notice.append(
            f"Recipe {size}/6: unspecified backline slots {empty_backline}; "
            "auto may leave them empty. Check reserves and bond slots before starting."
        )
    elif size == 6:
        notice.append("Recipe 6/6 including support. Verify actual party COST in game.")
    if "bbc" in info:
        notice.append("BBC uses waves; native actions follow fixed turns. Check bbc.warnings and test one run first.")
        if not info["bbc"]["fixed_turns"]:
            notice.append("No fixed attacks: native auto strategy, not a scripted rotation.")
    if recipe in ("preset/archer_bond.json", "preset/lancer_bond.json"):
        from account_growth import servant

        if [
            ce.get("id") if isinstance(ce, dict) else None for ce in info["backline_ce"]
        ] == [9401970, 9403990, 9403520]:
            own_cost = sum(
                servant(sid)["cost"]
                for i, sid in enumerate(party, 1)
                if sid and i != info["support"]["slot"]
            )
            notice.append(
                f"Planned COST {own_cost} + 36 = {own_cost + 36} excluding front CEs. "
                "Verify all three MLB bond CEs; only auto with equip=True attempts to equip them."
            )
        notice.append(
            "Support filter: Lv100+, NP2+, 10/10/10; no Black Grail requirement."
        )
    if not (ROOT / "tc-defeat.png").is_file():
        notice.append(
            "Missing FGO_DATA/tc-defeat.png; execution blocked until restored."
        )
    if recipe.endswith(("grand_lancer.json", "lancer_bond.json")):
        notice.append(
            "Use stages I–VI only; Melusine must start ascension I/II, confirm center boss and upgraded Enkidu S3."
        )
    if recipe.endswith(("grand_archer.json", "archer_bond.json")):
        notice.append("Own Gilgamesh starts with >=70% NP; confirm S3 is upgraded.")
    if source == "direct":
        notice.append(
            "Confirm the current quest before starting; recipe quest ID does not navigate."
        )
    return {
        **preview(job),
        **info,
        "party_size": size,
        "empty_backline_slots": empty_backline,
        "entry": entry,
        "notice": notice,
        "quartz": 0,
        "refills": 0,
        "starts_quest": source != "formation",
    }


def register(mcp):
    from community import preview_bbc, save_bbc, relay_check

    for fn in (list_battles, preview_battle, preview_bbc, save_bbc, relay_check):
        mcp.add_tool(fn)


def execute(job, emit):
    from battle_runtime import run

    raw, digest, info = _read_recipe(job["recipe"])
    if digest != job["digest"]:
        raise ValueError("recipe has changed; preview again")
    _check_grand(job, info)
    # The bridge only supplies a local path generated from a checked recipe.
    staging = JOBS / "battle"
    staging.mkdir(exist_ok=True)
    source = staging / (digest + ".json")
    tmp = source.with_suffix(".tmp")
    tmp.write_bytes(raw)
    os.replace(tmp, source)
    entry, ov = compile_battle(job, source)
    run(job, emit, entry, ov, json.loads(raw.decode("utf-8-sig")))
