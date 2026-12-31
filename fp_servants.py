"""CN friend-pool servants. A single, same-day acquisition window per call.

Only locked mains observed during this uninterrupted worker session, or
observed just upgraded, can authorize a burn. Every irreversible click uses
the same parent session journal and is reconciled against the servant count.
"""

from collections import Counter, defaultdict
import re

import cv2 as cv

from fp_ledger import today
import fp_servant_vision as vision
from fp_servant_vision import need


def _press(ui, rows, text, delay=1.2):
    points = [(x, y) for x, y, s in rows if s == text]
    need(len(points) == 1, "未定位：" + text)
    ui.tap(*points[0], delay)


def _menu_item(ui, page, text):
    ui.navigate(page)
    for index in range(8):
        rows = ui.read()
        need(any(x > 800 and y > 446 and s == "菜单" for x, y, s in rows), "非菜单画面")
        points = [(x, y) for x, y, t in rows if 105 < y < 453 and text in t]
        if len(points) == 1:
            ui.tap(*points[0], 1.65)
            return
        if index == 0:
            ui.slide(985, 185, 585, 0.28, 0.9)
        else:
            ui.slide(985, 547, 248, 0.58, 0.75)
    raise ValueError("找不到 " + text)


def _leave(ui, page):
    for _ in range(4):
        rows = ui.read()
        if any(x > 800 and y > 446 and t == "菜单" for x, y, t in rows):
            ui.home()
            return
        need(
            any(page in t and x > 755 and y < 46 for x, y, t in rows)
            and any(
                x < 130 and y < 52 and t in ("关闭", "返回强化") for x, y, t in rows
            ),
            "未确认离开：" + page,
        )
        ui.tap(81, 31, 1.33)
    raise ValueError("无法返回终端")


def _order(ui):
    return ui.text(ui.frame(), 1054, 108, 1195, 146)


def _sort(ui, label):
    ui.tap(844, 98, 0.79)
    rows = ui.read()
    need(any(t == "筛选设定" for _, _, t in rows), "排序画面不明")
    # This toggle demotes marked cards; it does not pin the current selection.
    toggles = [(x, y) for x, y, t in rows if t == "选择排序"]
    if toggles:
        need(len(toggles) == 1, "选择排序不唯一")
        x, y = toggles[0]
        x += 124
        states = [
            t
            for u, v, t in rows
            if abs(u - x) < 30 and abs(v - y) < 21 and t in ("开", "关")
        ]
        if not states:
            states = [
                ui.text(
                    ui.frame(),
                    round(x * 4 / 3) - 28,
                    round(y * 4 / 3) - 29,
                    round(x * 4 / 3) + 28,
                    round(y * 4 / 3) + 29,
                )
            ]
        need(states in (["开"], ["关"]), "无法确认选择排序开关")
        if states[0] == "开":
            ui.tap(x, y, 0.41)
    if not any(label == s and y < 450 for _, y, s in rows):
        raise ValueError("未找到排序标签")
    _press(ui, rows, label, 0.38)
    ui.hit("决定", 1.09)
    need(_order(ui) == label, "切换排序失败")


def _reset(ui, servants_only=False):
    ui.hit("筛选", 0.85)
    ui.hit("回到初始设定", 0.68)
    if servants_only:
        for i in range(9):
            rows = ui.read()
            options = [
                (x, y)
                for x, y, t in rows
                if t == "从者" and 290 < x < 350 and 108 < y < 425
            ]
            if len(options) == 1:
                x, y = options[0]
                if {"经验值", "芙芙"} <= {s for _, v, s in rows if abs(v - y) < 12}:
                    ui.tap(x, y, 0.45)
                    break
            need(any("筛选设定" in s for _, _, s in rows), "未确认筛选弹窗")
            if not i:
                ui.slide(983, 180, 562, 0.23, 0.7)
            else:
                ui.slide(983, 503, 293, 0.65, 0.6)
        else:
            raise ValueError("未找到从者种类筛选")
    ui.hit("决定", 1.25)


def _open_sale(ui, total):
    _menu_item(ui, "商店", "灵基变还")
    rows = ui.read()
    need(any(s == "灵基变还" and y < 50 for _, y, s in rows), "未到灵基变还页")
    need(ui.text(ui.frame(), 804, 108, 921, 150) == "0/999", "已有选择，不触碰")
    ui.tap(74, 87, 0.86)
    _reset(ui)
    _sort(ui, "获得顺序")
    if ui.text(ui.frame(), 1221, 86, 1271, 118) in ("从旧到新", "从日到新"):
        ui.tap(935, 104, 0.83)
    f = ui.frame()
    vision.sale_header(ui, f, total, 0)
    need(vision.at_top(f), "变还列表未回到顶部")


def _available(ui, total, added, day):
    _open_sale(ui, total)
    fresh = Counter()
    seen = set()
    for f, offset, points in vision.sale_pages(ui, added):
        vision.sale_header(ui, f, total, 0)
        for i, sid in vision.acquired(ui, f, points, day).items():
            if offset + i not in seen:
                fresh[sid] += 1
                seen.add(offset + i)
    _leave(ui, "灵基变还")
    return fresh


def _mains(ui, total):
    ui.navigate("编队")
    ui.hit("灵基一览", 1.56)
    ui.tap(74, 86, 0.85)
    _reset(ui, servants_only=True)
    _sort(ui, "宝具等级顺序")
    if ui.text(ui.frame(), 1221, 86, 1271, 118) == "升序":
        ui.tap(935, 104, 0.84)
    levels = defaultdict(set)
    at_end = complete = False
    for page in range(1 + total // 8):
        if page % 12 == 0:
            ui.note(f"核对锁定本体宝具等级，第 {page + 1} 屏")
        f = ui.frame()
        need(
            ui.text(f, 1050, 7, 1267, 54) == "灵基一览"
            and ui.text(f, 40, 102, 167, 128) == "从者"
            and vision._qty(ui.text(f, 35, 128, 156, 161)) == total
            and ui.text(f, 1054, 108, 1195, 146) == "宝具等级顺序"
            and ui.text(f, 1221, 86, 1271, 118) == "降序",
            "未确认从者宝具降序库存",
        )
        obs = vision.np_levels(ui, f)
        for sid, values in obs.items():
            levels[sid].update(values)
        # A second locked copy can be far below the NP5 one. Do not stop at
        # the first match or first NP1: conflicting copies must be retained.
        if vision.inventory_bottom(f):
            if at_end:
                complete = True
                break
            at_end = True
            ui.wait(0.62)
            continue
        at_end = False
        ui.slide(1203, 575, 270, 0.81, 0.52)
        if cv.absdiff(f, ui.frame())[193:616, 80:1160].mean() < 2:
            break
    _reset(ui)
    _leave(ui, "灵基一览")
    if not complete:
        ui.note("未确认库存到底，本次保留从者")
        return {}
    return {sid: min(values) for sid, values in levels.items() if len(values) == 1}


def _np_list(ui):
    _menu_item(ui, "强化", "宝具强化")
    rows = ui.read()
    need(any(t == "宝具强化" and y < 52 for _, y, t in rows), "未进入宝具强化")
    if any("请先选择想要强化的从者" in s for _, _, s in rows):
        ui.tap(147, 376, 1.24)
    need(_is_np_list(ui, ui.frame()), "未确认宝具强化本体列表")
    if _order(ui) != "宝具等级顺序":
        _sort(ui, "宝具等级顺序")
    if ui.text(ui.frame(), 1221, 86, 1271, 118) == "升序":
        ui.tap(935, 104, 0.85)


def _is_np_list(ui, f):
    return ui.text(
        f, 1050, 7, 1267, 54
    ) == "宝具强化" and "请选择想要强化宝具的从者" in ui.text(f, 132, 12, 550, 47)


def _np_confirm(ui, f, old, count):
    change = ui.text(f, 455, 367, 721, 426).replace(" ", "")
    need(
        ui.text(f, 255, 85, 964, 149) == "宝具强化"
        and "是否进行强化合成" in ui.text(f, 500, 515, 798, 558)
        and ui.text(f, 796, 586, 884, 629) == "决定"
        and re.fullmatch(f"{old}[>→＞]+{old + count}", change),
        "宝具强化确认页不符",
    )


def _upgrade(ui, total, fresh, base):
    sid, old = base["sid"], base["np"]
    ui.click(base["x"], base["y"], 1.13)
    f = ui.frame()
    need(
        ui.text(f, 1050, 7, 1267, 54) == "宝具强化"
        and "强化宝具所使用" in ui.text(f, 255, 85, 964, 149),
        "选中宝具对象不符",
    )
    ui.click(463, 512, 1.18)
    f = ui.frame()
    need(
        "请选择想在强化时使用" in ui.text(f, 132, 12, 550, 47)
        and ui.text(f, 525, 104, 648, 149) == "0/4",
        "未确认空素材栏",
    )
    points = vision.material_points(ui, f, base, fresh[sid])
    if not points:
        _leave(ui, "宝具强化")
        return 0
    n = len(points)
    for x, y in points:
        ui.click(x, y, 0.32)
    ui.wait(0.36)
    need(ui.text(ui.frame(), 525, 104, 648, 149) == f"{n}/4", "宝具素材数不符")
    ui.click(1155, 669, 1.06)
    f = ui.frame()
    need(
        "请点击" in ui.text(f, 255, 85, 964, 149) and vision.preview_ok(ui, f, base, n),
        "未确认宝具本体及素材预览",
    )
    ui.click(1137, 674, 0.98)
    _np_confirm(ui, ui.frame(), old, n)
    ui.intent("np", before=total, count=n, servant=sid, old=old, new=old + n)
    _np_confirm(ui, ui.frame(), old, n)
    ui.tap(630, 455, 1.35)
    for _ in range(35):
        f = ui.frame()
        if (
            ui.text(f, 613, 164, 1020, 211) == "宝具等级提升"
            and ui.text(f, 481, 643, 811, 698) == "请点击游戏界面"
        ):
            break
        ui.wait(0.48)
    else:
        raise ValueError("宝具提交后未确认结算，禁止重试")
    need(
        ui.text(f, 524, 365, 647, 407) == f"等级{old}"
        and ui.text(f, 523, 504, 626, 544) == f"等级{old + n}",
        "宝具结算等级不符",
    )
    ui.tap(480, 506, 1.58)
    _leave(ui, "宝具强化")
    after = ui.inventory()["servants"]
    need(after == total - n, "宝具提交后数量不符")
    ui.done(after=after, servant=sid, np=old + n)
    return n


def _clear_unverified(ui, total, n, order, exc):
    # Verification failed before the transaction. Only clear a selection
    # proven to be ours; if this is not the same screen, stop instead.
    vision.sale_header(ui, ui.frame(), total, n, order)
    ui.note(f"保留本轮副本：{exc}")
    if n:
        ui.hit("清除全部选择", 1.2)
    for i in range(5):
        try:
            vision.sale_header(ui, ui.frame(), total, 0, order)
            break
        except ValueError:
            if i == 4:
                raise
            ui.wait(0.45)
    _reset(ui)
    _leave(ui, "灵基变还")
    return 0


def _sell(ui, total, added, day, allowed):
    _open_sale(ui, total)
    selected = {}
    counts = Counter()
    try:
        for f, offset, points in vision.sale_pages(ui, added):
            vision.sale_header(ui, f, total, len(selected))
            vision.verify_selected(f, points, offset, selected)
            candidates = vision.acquired(ui, f, points, day)
            for i, sid in candidates.items():
                if offset + i in selected or counts[sid] >= allowed.get(sid, 0):
                    continue
                x, y = points[i]
                cur = ui.frame()
                need(
                    vision.identify(cur, "sale", [(x, y)]) == [sid]
                    and not vision.protected(cur, "sale", x, y),
                    "拟变还副本已变化",
                )
                ui.click(x + 58, y + 59, 0.16)
                selected[offset + i] = sid
                counts[sid] += 1
            ui.wait(0.39)
            cur = ui.frame()
            vision.sale_header(ui, cur, total, len(selected))
            vision.verify_selected(cur, points, offset, selected)
            if len(selected) >= 300:
                break
    except ValueError as exc:
        return _clear_unverified(ui, total, len(selected), "获得顺序", exc)
    n = len(selected)
    if not n:
        _leave(ui, "灵基变还")
        return 0
    _sort(ui, "等级顺序")
    if ui.text(ui.frame(), 1221, 86, 1271, 118) == "降序":
        ui.tap(935, 104, 0.85)
    _reset(ui, servants_only=True)
    try:
        _verify_sale_levels(ui, total, counts)
    except ValueError as exc:
        return _clear_unverified(ui, total, n, "等级顺序", exc)
    vision.sale_header(ui, ui.frame(), total, n, "等级顺序")
    ui.tap(865, 507, 0.97)
    ids = list(selected.values())
    qp, green = vision.preview_sale(ui, ui.frame(), ids)
    ui.intent(
        "sell", before=total, count=n, duplicates=dict(counts), qp=qp, green=green
    )
    vision.preview_sale(ui, ui.frame(), ids)
    ui.tap(630, 474, 1.74)
    for _ in range(18):
        f = ui.frame()
        if "已变还对象" in ui.text(f, 461, 213, 810, 269):
            break
        ui.wait(0.46)
    else:
        raise ValueError("未确认变还结算，禁止重试")
    ui.hit("关闭", 1.59, 350, 605)
    vision.sale_header(ui, ui.frame(), total - n, 0, "等级顺序")
    ui.done(after=total - n)
    _reset(ui)
    _sort(ui, "获得顺序")
    _leave(ui, "灵基变还")
    return n


def _verify_sale_levels(ui, total, counts):
    n = sum(counts.values())
    verified = {}
    flags = {}
    for f, offset, points in vision.sale_pages(ui, total):
        vision.sale_header(ui, f, total, n, "等级顺序")
        marked = []
        for i, xy in enumerate(points, offset):
            flag = bool(vision._selected(f, *xy))
            need(flags.setdefault(i, flag) == flag, "重叠页选中状态变化")
            if flag:
                marked.append((i, xy))
        if not marked:
            continue
        ids = vision.verify_level(ui, f, [xy for _, xy in marked])
        for (i, _), sid in zip(marked, ids, strict=True):
            need(verified.setdefault(i, sid) == sid, "副本位置或身份变化")
        need(not Counter(verified.values()) - counts, "选中副本与原清单不符")
        if len(verified) == n:
            return
    raise ValueError("副本等级未核全")


def _plan(fresh, levels):
    return (
        {sid for sid in fresh if 1 <= levels.get(sid, 0) < 5},
        {sid: count for sid, count in fresh.items() if levels.get(sid) == 5},
    )


def process(ui, *, before, added, upgrade, sell, acquired_on=None, mains=None):
    """Call on terminal immediately after the confirmed draw(s), without intervening edits."""
    need(
        type(before) is int
        and type(added) is int
        and before >= 0
        and 0 <= added <= 1000,
        "从者增量不合法",
    )
    need(
        type(upgrade) is bool and type(sell) is bool and (not sell or upgrade),
        "必须先补宝具再变还",
    )
    day = acquired_on if acquired_on is not None else today()
    need(day == today(), "跨日友抽需要重新核对")
    result = dict(np_used=0, sold=0, retained=added, upgrades={})
    if not added or not upgrade:
        return result
    total = before + added
    ui.at_home()
    ui.note("核对友抽新增从者")
    fresh = _available(ui, total, added, day.replace("-", "/"))
    if not fresh:
        return result
    # Reuse only this run's locked mains. Fresh copies and sale previews are
    # always recognized again. New/unknown IDs stay excluded until a new scan.
    if mains is None:
        mains = {}
    if "levels" not in mains:
        mains["levels"] = _mains(ui, total)
    levels = mains["levels"]
    todo, _ = _plan(fresh, levels)
    while todo:
        ui.note("核对同名宝具素材")
        _np_list(ui)
        for _ in range(14):
            f = ui.frame()
            need(_is_np_list(ui, f), "宝具列表变化")
            found = next(
                (q for q in vision.bases(ui, f, todo) if q["np"] == levels[q["sid"]]),
                None,
            )
            if found:
                break
            ui.slide(984, 563, 254, 0.58, 0.66)
        else:
            _leave(ui, "宝具强化")
            break
        sid = found["sid"]
        todo.remove(sid)
        n = _upgrade(ui, total, fresh, found)
        if n:
            fresh[sid] -= n
            levels[sid] += n
            total -= n
            result["upgrades"][sid] = levels[sid]
            result["np_used"] += n
    _, allowed = _plan(+fresh, levels)
    if sell and allowed:
        ui.note("核对本轮新增、已有满宝且未培养的副本")
        result["sold"] = _sell(
            ui, total, total - before, day.replace("-", "/"), allowed
        )
    result["retained"] = added - result["np_used"] - result["sold"]
    return result
