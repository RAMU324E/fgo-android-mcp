"""Read-only community search and explicit local import; never start a job."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from typing import Literal
from pydantic import StrictInt

from account_db import CN, encode
from account_growth import atlas
from battle_bridge import MAX_BYTES, describe_recipe
import chaldea_native
import chaldea_search
from community import write_recipe
from team_match import load_box, match_team


def _members(doc, support_slot):
    team = doc["team"]
    for field in ("onFieldSvts", "backupSvts"):
        if not isinstance(team.get(field), list) or len(team[field]) != 3:
            raise ValueError("需要前后排各三个槽位")
    members = team["onFieldSvts"] + team["backupSvts"]
    marked = []
    for pos, m in enumerate(members, 1):
        if m is None:
            continue
        if (
            not isinstance(m, dict)
            or type(m.get("svtId")) is not int
            or not 1 <= m["svtId"] <= 999999999
        ):
            raise ValueError(f"{pos}号位没有有效从者 ID")
        role = m.get("supportType") or "none"
        if role not in ("none", "friend", "fixed", "npc"):
            raise ValueError("不支持的助战类型")
        if type(m.get("grandSvt", False)) is not bool:
            raise ValueError("冠位标记无效")
        board = m.get("classBoardData") or {}
        if (
            not isinstance(board, dict)
            or type(board.get("grandBondEquipSkillChange", False)) is not bool
        ):
            raise ValueError("冠位羁绊效果标记无效")
        if (
            m.get("equip1")
            and "limitBreak" in m["equip1"]
            and m.get("ceLimitBreak") is not None
            and m["equip1"]["limitBreak"] is not m["ceLimitBreak"]
        ):
            raise ValueError("新旧礼装满破标记冲突")
        if role != "none":
            marked.append(pos)
    if support_slot is not None:
        if (
            type(support_slot) is not int
            or not 1 <= support_slot <= 6
            or not members[support_slot - 1]
        ):
            raise ValueError("助战必须是已配从者的 1～6 号位")
        if marked and marked != [support_slot]:
            raise ValueError("不能改写原作业已有的助战标记")
        if not marked:
            members[support_slot - 1]["supportType"] = "friend"
    return members


def _index(value):
    return type(value) is int and 0 <= value <= 2


def _actions(doc, members):
    # The native importer can silently skip invalid skills/face cards.
    actions = doc["actions"]
    if not 1 <= len(actions) <= 300:
        raise ValueError("仅接受 1～300 个固定动作")
    code = (doc["team"].get("mysticCode") or {}).get("mysticCodeId")
    if code is not None and (type(code) is not int or code <= 0):
        raise ValueError("御主礼装 ID 无效")
    delegate = doc.get("delegate") or {}
    supported = {"replaceMemberIndexes", "tdTypeChanges", "skillActSelectSelections"}
    if not isinstance(delegate, dict) or any(
        v for k, v in delegate.items() if k not in supported
    ):
        raise ValueError("原生不支持该特殊选择")
    swaps = delegate.get("replaceMemberIndexes") or []
    if not isinstance(swaps, list) or len(swaps) > 1:
        raise ValueError("仅支持最多一次明确换人")
    for pair in swaps:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(map(_index, pair))
            or not members[3 + pair[1]]
        ):
            raise ValueError("换人索引错误或候补为空")
    rounds = []
    crit = bool(doc.get("isCritTeam"))
    nswaps = 0
    for a in actions:
        opts = a.get("options") or {}
        if "playerTarget" in opts and not _index(opts["playerTarget"]):
            raise ValueError("我方目标须为当前前排")
        enemy = opts.get("enemyTarget")
        if enemy is not None and (type(enemy) is not int or not 0 <= enemy <= 5):
            raise ValueError("敌方目标无效")
        if a.get("type") == "skill":
            if not _index(a.get("skill")):
                raise ValueError("技能序号无效")
            if a.get("svt") is None:
                if not code:
                    raise ValueError("使用御主技能但未指定御主礼装")
                nswaps += int(a["skill"] == 2 and code in (20, 210, 440))
            elif not _index(a["svt"]):
                raise ValueError("技能指向非前排")
            continue
        if a.get("type") != "attack":
            raise ValueError("仅支持原生固定技能和出卡动作")
        cards = a.get("attacks")
        if not isinstance(cards, list) or not 1 <= len(cards) <= 3:
            raise ValueError("攻击必须明确指定 1～3 张卡")
        row = []
        for card in cards:
            if not _index(card.get("svt")) or type(card.get("isTD")) is not bool:
                raise ValueError("出卡未指定前排或卡片类型")
            kind = card.get("cardType")
            if card["isTD"]:
                color = "宝"
            elif type(kind) in (int, str) and str(kind) in (
                "1",
                "2",
                "3",
                "arts",
                "buster",
                "quick",
            ):
                color = {
                    "1": "蓝",
                    "2": "红",
                    "3": "绿",
                    "arts": "蓝",
                    "buster": "红",
                    "quick": "绿",
                }[str(kind)]
            else:
                raise ValueError("面卡颜色不明确，原生可能跳过")
            crit |= bool(card.get("critical"))
            row.append(
                str(card["svt"] + 1) + color + ("暴" if card.get("critical") else "")
            )
        rounds.append(row)
    if not rounds or actions[-1]["type"] != "attack" or nswaps != len(swaps):
        raise ValueError("攻击回合或换人配置不完整")
    return {
        "turns": len(rounds),
        "cards": rounds[:8],
        "critical": crit,
        "face_cards": any("宝" not in card for row in rounds for card in row),
        "swaps": swaps,
        "special_choices": bool(
            delegate.get("tdTypeChanges") or delegate.get("skillActSelectSelections")
        ),
    }


def _check_fields(obj, depth=0):
    # Remote teams may not set any local Maa strategy, source or device options.
    if depth > 20:
        raise ValueError("嵌套过深")
    if isinstance(obj, dict):
        for k, v in obj.items():
            if (
                k.startswith("_")
                or k.lower().startswith("maa")
                or k
                in ("actor", "isAuto", "anyServant", "candidates", "supportClassFilter")
            ):
                raise ValueError("共享作业含非 Laplace 执行扩展")
            _check_fields(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _check_fields(v, depth + 1)
    elif isinstance(obj, str) and len(obj) > 200:
        raise ValueError("文本字段过长")


def _inspect(doc, box, support_slot=None):
    if doc.keys() - {
        "quest",
        "appBuild",
        "minBuild",
        "team",
        "delegate",
        "actions",
        "options",
        "isCritTeam",
    }:
        raise ValueError("不支持的共享作业扩展")
    _check_fields(doc)
    members = _members(doc, support_slot)
    party = [(m or {}).get("svtId") for m in members]
    names = [
        atlas()["servants"].get(str(sid), {}).get("name", str(sid)) if sid else None
        for sid in party
    ]
    match = match_team(doc, box)
    result = {"names": names, "match": match, "blockers": []}
    rotation = _actions(doc, members)
    result.update(rotation)
    if not all(party[:3]):
        result["blockers"].append("前排不满，不能保证动作槽位")
    if not any(
        m and m.get("supportType") in ("friend", "npc", "fixed") for m in members
    ):
        result["blockers"].append("未标助战，请预览时显式指定 support_slot")
        return result
    info = describe_recipe(doc)
    board = info["support"].get("classBoardData")
    if isinstance(board, dict):
        info["support"]["classBoardData"] = {
            "grandBondEquipSkillChange": board.get("grandBondEquipSkillChange")
        }
    result.update(info)
    own = [
        sid for i, sid in enumerate(party, 1) if sid and i != info["support"]["slot"]
    ]
    if len(own) != len(set(own)):
        result["blockers"].append("自有从者重复")
    if any(m and m.get("supportType") in ("npc", "fixed") for m in members):
        result["blockers"].append("固定助战不能按普通好友筛选")
    if any(str(sid) not in atlas()["servants"] for sid in party if sid):
        result["blockers"].append("本地国服 Atlas 未收录部分从者")
    return result


def _summary(meta, doc, box):
    if not doc:
        return {**meta, "blockers": [meta.get("error", "无法解码")]}
    try:
        result = _inspect(doc, box)
    except (
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
    ) as exc:
        return {
            **meta,
            "blockers": [
                str(exc)[:100] if isinstance(exc, ValueError) else "不支持的配置结构"
            ],
        }
    check = result["match"]
    return {
        **meta,
        "date_cn": datetime.fromtimestamp(meta["created_at"], CN).date().isoformat(),
        "team": result["names"],
        "borrow": result.get("support", {}).get("slot"),
        "turns": result["turns"],
        "critical": result["critical"],
        "face_cards": result["face_cards"],
        "missing": len(check["missing"]),
        "unconfirmed_servants": len(check["unconfirmed_servants"]),
        "unconfirmed_equips": len(check["unconfirmed_equips"]),
        "unknown": len(check["unknown"]),
        "examples": (check["missing"] or check["unknown"])[:2],
        "blockers": result["blockers"],
    }


def search_chaldea(
    quest_id: StrictInt,
    phase: StrictInt | None = None,
    sort: Literal["upvotes", "latest"] = "upvotes",
    limit: StrictInt = 5,
    offset: StrictInt = 0,
    rank_by_box: bool = True,
    hide_shortfalls: bool = False,
    require_owned: bool = False,
) -> dict:
    """Search public Chaldea quest ID, 1..10 rows. Compare the returned page locally. Missing means below template; unknown is not missing. No phone or upload."""
    page, docs = chaldea_search.search_page(quest_id, phase, sort, limit, offset)
    box = load_box()
    teams = [_summary(m, docs.get(m["id"]), box) for m in page["teams"]]
    if rank_by_box:
        # Stable sorting preserves original popularity/date order on equal fit.
        teams.sort(
            key=lambda t: (
                bool(t["blockers"]),
                t.get("unconfirmed_servants", 99),
                t.get("unconfirmed_equips", 99),
                t.get("missing", 99),
                t.get("critical", True),
                t.get("face_cards", True),
                t.get("unknown", 99),
                t.get("team", []).count(None),
            )
        )
    shown = [
        t
        for t in teams
        if (not hide_shortfalls or not (t.get("missing") or t["blockers"]))
        and (
            not require_owned
            or not (
                t["blockers"] or t["unconfirmed_servants"] or t["unconfirmed_equips"]
            )
        )
    ]
    end = offset + len(teams)
    return {
        **page,
        "teams": shown,
        "hidden": len(teams) - len(shown),
        "as_of": box["as_of"],
        "next_offset": end if end < page["total"] else None,
        "scope": "仅本页比较；不足和未知按提示条数计。未做原生校验，需 preview_chaldea。",
    }


def _damage(doc, scenario):
    """One template NP, never infer buffs, form, or enemy from a quest number."""
    from account_combat import np_damage

    params = dict(scenario)
    pos = params.pop("slot", None)
    if type(pos) is not int or not 1 <= pos <= 6:
        raise ValueError("伤害场景需指定原始编队位置 slot=1..6")
    member = (doc["team"]["onFieldSvts"] + doc["team"]["backupSvts"])[pos - 1]
    keys = {"servant_id": "svtId", "np_id": "tdId", "np_level": "tdLv", "level": "lv"}
    if not member or any(type(member.get(k)) is not int for k in keys.values()):
        raise ValueError("该位置缺少模板的从者、等级或宝具数据")
    if (
        params.keys() & keys.keys()
        or not {"hp", "enemy_class", "enemy_attribute", "bonus_atk"} <= params.keys()
    ):
        raise ValueError(
            "沿用模板等级和宝具；需提供 hp、enemy_class、enemy_attribute、bonus_atk"
        )
    params.update({k: member[v] for k, v in keys.items()})
    calc = np_damage(params)
    return {
        "template_slot": pos,
        "level": params["level"],
        "np_level": params["np_level"],
        "margin": calc["minimum"] - params["hp"],
        **calc,
    }


def _review(team_id, support_slot, initial_np=None, melusine_form=None, damage=None):
    meta, doc = chaldea_search.fetch_team(team_id)
    try:
        result = _inspect(doc, load_box(), support_slot)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError):
        raise ValueError("不支持的 Chaldea 作业结构") from None
    if not result["blockers"]:
        try:
            result["native"] = chaldea_native.validate(doc)
        except ValueError as exc:
            result["blockers"].append(str(exc)[:160])
    result["source"] = meta
    if result["blockers"]:
        return result, None
    from chaldea_estimate import estimate

    result["charge"] = estimate(doc, initial_np, melusine_form)
    if damage is not None:
        result["template_damage"] = _damage(doc, damage)
    # Keep the provenance on disk for later previews. Votes change independently.
    doc["_chaldea"] = {k: meta[k] for k in ("id", "quest_id", "phase", "created_at")}
    doc["_chaldea"].update({k: result[k] for k in ("critical", "face_cards")})
    payload = encode(doc).encode()
    if len(payload) > MAX_BYTES:
        raise ValueError("超出本地作业上限")
    digest = sha256(payload).hexdigest()
    result.update(
        review_digest=digest,
        output=f"local/chaldea-{team_id}-{digest[:16]}.json",
        notice="能保存仅代表原生转换通过。模板练度、持有、助战、再临、技能强化、星图、COST 与现场仍需核对。",
    )
    return result, payload


def preview_chaldea(
    team_id: StrictInt,
    support_slot: StrictInt | None = None,
    initial_np: list[StrictInt] | None = None,
    melusine_form: StrictInt | None = None,
    damage: dict | None = None,
) -> dict:
    """Public team ID: check inventory, cards and offline Maa conversion. support_slot 1..6 if unmarked; initial_np = three percentages. Optional damage: original slot, hp, enemy_class, enemy_attribute, bonus_atk and np_damage buffs at template level. No phone."""
    return _review(team_id, support_slot, initial_np, melusine_form, damage)[0]


def save_chaldea(
    team_id: StrictInt, review_digest: str, support_slot: StrictInt | None = None
) -> dict:
    """Re-fetch reviewed Chaldea team and create a local file only, even if below template. Repeat support_slot from preview. Never dispatches a battle."""
    result, payload = _review(team_id, support_slot)
    if result["blockers"]:
        raise ValueError("; ".join(result["blockers"]))
    if review_digest != result["review_digest"]:
        raise ValueError("作业内容或助战位置变化，请重新预览")
    return {**write_recipe(result["output"], payload), "match": result["match"]}


def register(mcp):
    for fn in (search_chaldea, preview_chaldea, save_chaldea):
        mcp.add_tool(fn)
