"""First-turn direct NP gains from an unmodified Laplace document, offline."""

from account_combat import team
from account_growth import checked, servant


def _three(values, field):
    if not isinstance(values, list) or len(values) != 3:
        raise ValueError(f"{field} 需要三个值")
    return values


def _np_order(cards):
    if not isinstance(cards, list) or len(cards) > 3:
        raise ValueError("首回合指令卡格式异常")
    order = []
    for card in cards:
        if type(card.get("isTD")) is not bool or card.get("anyServant"):
            raise ValueError("首回合选卡或宝具未明确")
        if card["isTD"]:
            order.append(checked(card["svt"], 0, 2, "宝具位置") + 1)
    if not order:
        raise ValueError("首回合没有指定宝具")
    return order


def _estimate(doc, initial_np, melusine_form):
    front = _three(doc["team"]["onFieldSvts"], "前排")
    if initial_np is not None:
        _three(initial_np, "初始 NP")
    # Zero is the additive baseline for computing skill gains only.
    slots = []
    for s in front:
        sid = checked(s["svtId"], 1, 99999999, "从者 ID")
        slot = dict(
            id=sid,
            initial_np=0,
            support=s.get("supportType") in ("friend", "fixed", "npc"),
        )
        if sid == 304800:
            slot["ascension_form"] = checked(
                melusine_form, 1, 3, "枪妖兰需明确展示再临 melusine_form"
            )
        slots.append(slot)
    casts = []
    used = set()
    warnings = []
    for action in doc["actions"]:
        if action["type"] == "attack":
            order = _np_order(action.get("attacks"))
            break
        if action["type"] != "skill" or action.get("actor"):
            raise ValueError("首回合换人、退场或特殊动作无法估算")
        pos = action.get("svt")
        skill = checked(action["skill"], 0, 2, "技能位置")
        if pos is not None:
            checked(pos, 0, 2, "从者位置")
        if (pos, skill) in used:
            raise ValueError("首回合重复施放同一技能，未模拟冷却重置")
        used.add((pos, skill))
        if pos is None:
            code = (doc["team"].get("mysticCode") or {}).get("mysticCodeId")
            if skill == 2 and (
                not code
                or code in (20, 210, 440)
                or (doc.get("delegate") or {}).get("replaceMemberIndexes")
            ):
                raise ValueError("首回合可能换人，未模拟换位")
            warnings.append(f"忽略御主技能 {skill + 1}，需另核充能或特殊效果")
            continue
        sid = slots[pos]["id"]
        if sid == 505300 and skill == 2:
            raise ValueError("梣三技能开场锁定，不能按首回合可用估算")
        member = front[pos]
        skill_id = _three(member.get("skillIds"), "模板 skillIds")[skill]
        level = _three(member.get("skillLvs"), "模板 skillLvs")[skill]
        if (
            type(skill_id) is not int
            or servant(sid)["skills"].get(str(skill_id), {}).get("slot") != skill + 1
        ):
            raise ValueError(f"{pos + 1} 号位技能 {skill + 1} 的 ID 与国服快照不符")
        cast = dict(slot=pos + 1, skill_id=skill_id, level=level)
        target = (action.get("options") or {}).get("playerTarget")
        if target is not None:
            cast["target"] = checked(target, 0, 2, "技能目标") + 1
        casts.append(cast)
    else:
        raise ValueError("缺少首回合攻击")
    result = team(None, slots, casts, order, 0)
    if result["warnings"]:
        raise ValueError("存在同目标多段条件充能，不能确定生效次数")
    gain = result["raw_charge"]
    required = [
        max(0, round(100 - n, 2)) if pos in order else None
        for pos, n in enumerate(gain, 1)
    ]
    shortfall = None
    if initial_np is not None:
        for np in initial_np:
            checked(np, 0, 300, "初始 NP")
        shortfall = [
            None if n is None else max(0, round(n - start, 2))
            for n, start in zip(required, initial_np)
        ]
    return dict(
        available=True,
        np_order=order,
        direct_gain=gain,
        required_initial=required,
        initial_np=initial_np,
        shortfall=shortfall,
        warnings=warnings,
        scope="按模板技能等级，仅算首回合直接充能；初始 NP 含礼装、追加和星图，须自行填入。未模拟扣充、随机、条件或其他特殊效果。",
    )


def estimate(doc, initial_np=None, melusine_form=None) -> dict:
    """All per-slot arrays use front-line order, NP order is one-based."""
    try:
        return _estimate(doc, initial_np, melusine_form)
    except ValueError as exc:
        return dict(available=False, reason=str(exc)[:128])
    except (KeyError, IndexError, TypeError, AttributeError, OSError, OverflowError):
        return dict(available=False, reason="缺少队伍、技能、目标或本地国服数据")
