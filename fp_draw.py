"""CN friend summons. Only Maa's navigation graph runs without a local spend check."""

import re
from functools import lru_cache

import cv2
import numpy as np

from fp_plan import SLOTS as KEYS, validate_slots

NAV = "友情召唤-导航到友情池"
OVERRIDES = {
    "每日免费友情-菜单": {
        "recognition": {"param": {"roi": [1070, 590, 210, 130], "order_by": "Score"}},
        "next": ["每日免费友情-召唤"],
        "on_error": [],
    },
    "每日免费友情-召唤": {"next": ["友情召唤-寻找友情池"], "on_error": []},
    "友情召唤-已到友情池": {"next": [], "on_error": []},
    "友情召唤-识别失败": {"next": [], "on_error": []},
    "友情召唤-点击抽取": {"enabled": False},
}
FORBIDDEN = re.compile(
    r"圣晶|聖晶|呼符|召[唤喚]券|付费|付費|有偿|有償|quartz|ticket", re.I
)
NUMBER = re.compile(r"(?:[1-9]\d{0,2}(?:,\d{3})+|0|[1-9]\d*)")


def _has(rows, x, y, pattern, dx=22, dy=12):
    return any(
        abs(u - x) < dx and abs(v - y) < dy and re.fullmatch(pattern, s)
        for u, v, s in rows
    )


def _balance(ui, frame, rows):
    top = [s.replace("，", ",") for x, y, s in rows if 610 < x < 745 and 15 < y < 50]
    crop = ui.text(frame, 813, 21, 968, 63).replace("，", ",")
    if top != [crop] or not NUMBER.fullmatch(crop):
        raise ValueError("友情点余额不清晰或复读不一致")
    return int(crop.replace(",", ""))


def _pool(rows, batch):
    if not (
        _has(rows, 480, 299, "友情点召唤")
        and _has(rows, 450, 437, "消耗友情点")
        and _has(rows, 873, 24, "灵基召唤")
        and _has(rows, 889, 492, "菜单")
    ):
        raise ValueError("未确认国服友情点召唤页")
    if _has(rows, 480, 390, "免费召唤10次"):
        return 10, 0, 480
    x = 650 if batch == 100 else 480
    if not _has(rows, x, 390, f"召唤[×xX]{batch}次?"):
        raise ValueError("未确认指定抽数的友情点按钮")
    return batch, 200 * batch, x


def _confirm(rows, batch, fp, cost):
    body = "".join(s for x, y, s in rows if 75 < y < 400)
    if FORBIDDEN.search(body):
        raise ValueError("出现非友情点召唤文字，拒绝确认")
    if not (
        _has(rows, 480, 352, "自动变还设定")
        and _has(rows, 627, 426, "决定")
        and _has(rows, 331, 426, "关闭")
        and _has(rows, 475, 177, "是否开始召唤[？?]", dy=36)
    ):
        raise ValueError("未确认友情召唤对话框")
    if cost == 0:
        ok = (
            batch == 10
            and "使用" not in body
            and "消耗" not in body
            and _has(rows, 474, 165, "每日可免费召唤1次[。.]?")
            and _has(rows, 475, 239, "AM0[：:]00过后[，,]将可以再次免费召唤[。.]?")
        )
    else:
        # Exact cost + old/new wallet; allow the alternate CN event dialogue
        # without an explicit pull count only after identifying the pool button.
        text = [
            s.replace("，", ",").replace("：", ":").rstrip("。.")
            for x, y, s in rows
            if 240 < x < 720 and 79 < y < 320 and "友情点" in s
        ]
        standard = [
            f"使用{cost:,}友情点数进行{batch}召唤",
            f"持有友情点数:{fp:,}点",
            f"召唤后持有友情点数:{fp - cost:,}点",
        ]
        event = [
            f"使用友情点{cost:,}点进行召唤",
            f"持有友情点:{fp:,}点",
            f"召唤后持有友情点:{fp - cost:,}点",
        ]
        ok = cost == batch * 200 and fp >= cost and text in (standard, event)
    if not ok:
        raise ValueError("友情点消耗、抽数或扣除前后余额不符")


def _keep_equips(frame, rows):
    if not (
        _has(rows, 481, 82, "自动变还的对象设定")
        and _has(rows, 189, 328, "概念礼装")
        and _has(rows, 331, 414, "关闭")
        and _has(rows, 628, 414, "决定")
    ):
        raise ValueError("未确认自动变还设置页")
    # In the CN client blue means NOT selected for automatic burning.
    for x in (428, 640, 853):
        b, g, r = np.median(frame[419:457, x - 55 : x + 55], axis=(0, 1))
        if not (143 <= b <= 248 and 69 <= g <= 171 and 38 <= r <= 114 and b - r > 70):
            raise ValueError("请先关闭一至三星概念礼装自动变还（三项应为蓝色）")


def _result(rows):
    return (
        _has(rows, 81, 31, "关闭")
        and _has(rows, 873, 24, "灵基召唤")
        and _has(rows, 361, 508, "强化")
        and _has(rows, 785, 508, "变还")
        and _has(rows, 174, 508, "编队")
        and not _has(rows, 480, 352, "自动变还设定")
    )


class _UnreadableCounts(ValueError):
    pass


def _counts(rows, limits):
    after = {}
    for key, center in zip(KEYS, (267, 548, 870)):
        values = [s for x, y, s in rows if abs(x - center) < 35 and 74 <= y <= 96]
        if len(values) != 1 or not re.fullmatch(r"\d+/\d+", values[0]):
            raise _UnreadableCounts("召唤结果缺少完整三栏占格")
        used, limit = map(int, values[0].split("/"))
        if limit != limits[key] or used > limit:
            raise ValueError("召唤后仓库上限与开始时不一致")
        after[key] = used
    return after


@lru_cache(maxsize=1)
def _sigils():
    from native import PROJECT

    templates = []
    for side in ("左", "右"):
        for layer in ("cn", "base"):
            path = PROJECT / f"resource/{layer}/image/友情召唤/召唤阵{side}纹.png"
            if path.is_file():
                templates.append(
                    cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
                )
                break
    return templates


def _animation(frame, rows):
    # Never tap a card or an unclassified network/confirmation dialog.
    if any(
        re.search("灵基召唤|关闭|变还|决定|重试|继续进行|菜单|取消", s)
        for x, y, s in rows
    ):
        return False
    if any(
        200 < x < 760
        and 273 <= y <= 474
        and s in ("概念礼装", "从者", "指令纹章", "COMMANDCODE", "SUMMON")
        for x, y, s in rows
    ):
        return True
    pair = _sigils()
    return len(pair) == 2 and all(
        t is not None
        and t.shape[0] <= 73
        and t.shape[1] <= 126
        and cv2.minMaxLoc(
            cv2.matchTemplate(frame[609:682, x : x + 126], t, cv2.TM_CCOEFF_NORMED)
        )[1]
        >= 0.93
        for x, t in zip((248, 906), pair)
    )


def _settle(ui, batch, expected, used, limits):
    for _ in range(100):
        frame = ui.frame()
        rows = ui.read(frame)
        if _result(rows):
            # One crop may still be animating. Retry observations, never the spend.
            for attempt in range(3):
                if attempt:
                    ui.wait(0.3)
                    frame = ui.frame()
                    rows = ui.read(frame)
                    if not _result(rows):
                        raise ValueError("召唤结果页已变化，需人工核对")
                try:
                    fp = _balance(ui, frame, rows)
                    after = _counts(rows, limits)
                except ValueError:
                    if attempt == 2:
                        raise
                    continue
                delta = [after[key] - used[key] for key in KEYS]
                income = fp - expected
                if (
                    not 0 <= income <= 600
                    or income % 5
                    or min(delta) < 0
                    or sum(delta) > batch
                ):
                    raise ValueError("友抽后三栏增量或余额变动异常，禁止重复提交")
                return fp, after, rows
        elif _animation(frame, rows):
            ui.tap(861, 73, 0.45)
        else:
            ui.wait(0.3)
    raise TimeoutError("未确认友情召唤结算，禁止重试原批次")


def _leave_result(ui):
    if not _result(ui.read()):
        raise ValueError("召唤结果已变化，无法退出")
    ui.tap(81, 31, 1.3)
    for _ in range(8):
        rows = ui.read()
        if _has(rows, 889, 492, "菜单") and not _result(rows):
            return rows
        ui.wait(0.4)
    raise ValueError("关闭结果后未识别菜单")


def _navigate(ui):
    ui.native(NAV, OVERRIDES)
    ui.wait(0.7)


def read_balance(ui) -> int:
    """Inspect the FP wallet without opening a summon dialog."""
    ui.at_home()
    _navigate(ui)
    frame = ui.frame()
    rows = ui.read(frame)
    _pool(rows, 10)
    balance = _balance(ui, frame, rows)
    ui.home()
    return balance


def draw(ui, *, batch: int, count: int, reserve: int, before: dict) -> int:
    """Up to count batches; an available free ten-pull counts as one batch."""
    if (
        type(batch) is not int
        or batch not in (10, 100)
        or type(count) is not int
        or not 1 <= count <= 100
        or type(reserve) is not int
        or reserve < 0
    ):
        raise ValueError("友抽参数不合法")
    limits = before.get("limits", getattr(ui, "limits", None))
    used = validate_slots(before, limits)
    if min(limits[k] - used[k] for k in KEYS) < 10:
        return 0
    ui.at_home()
    ui.note("导航到友情点召唤")
    _navigate(ui)
    total, on_result, rows = 0, False, []
    for _ in range(count):
        if on_result and not _has(rows, 572, 508, f"继续进行{batch}次召唤"):
            # E.g. a free ten-pull may leave a 100-pull button on the results page.
            rows = _leave_result(ui)
            on_result = False
            if not _has(rows, 480, 299, "友情点召唤"):
                _navigate(ui)
        frame = ui.frame()
        rows = ui.read(frame)
        if on_result:
            # Only retry a missing label, never a changed count or an input.
            for attempt in range(3):
                if attempt:
                    ui.wait(0.3)
                    frame = ui.frame()
                    rows = ui.read(frame)
                if not _result(rows) or not _has(rows, 572, 508, f"继续进行{batch}次召唤"):
                    raise ValueError("友抽结果页与上次结算不一致")
                try:
                    observed = _counts(rows, limits)
                    break
                except _UnreadableCounts:
                    if attempt == 2:
                        raise
            if observed != used or _balance(ui, frame, rows) != fp:
                raise ValueError("友抽结果页与上次结算不一致")
            n, cost, x = batch, batch * 200, 572
        else:
            n, cost, x = _pool(rows, batch)
            fp = _balance(ui, frame, rows)
        if not on_result and not total and n == 100 and fp - cost < reserve:
            # Use the already verified pool rather than leaving and navigating back.
            batch, count = 10, 1
            n, cost, x = _pool(rows, batch)
        if (cost and fp - cost < reserve) or min(limits[k] - used[k] for k in KEYS) < n:
            break
        ui.tap(x, 508 if on_result else 390, 0.9)
        if not total:
            _confirm(ui.read(), n, fp, cost)
            ui.tap(480, 352, 0.85)
            settings = ui.frame()
            _keep_equips(settings, ui.read(settings))
            ui.tap(331, 414, 0.85)  # 关闭, never edit any auto-sale switch
        frame = ui.frame()
        rows = ui.read(frame)
        _confirm(rows, n, fp, cost)
        if _balance(ui, frame, rows) != fp:
            raise ValueError("确认时友情点余额已变化")
        ui.intent("draw", batch=n, fp=fp, cost=cost, before=used.copy())
        ui.tap(627, 426, 1.45)
        fp, used, rows = _settle(ui, n, fp - cost, used, limits)
        ui.done(fp=fp, after=used.copy())
        on_result = True
        total += n
        if count == 1:
            break
    if on_result:
        _leave_result(ui)
    ui.home()
    return total
