"""Guarded CE processing on the CN five-column enhancement screen."""

import cv2 as cv
import numpy as np

import fp_equip_vision as v
from fp_plan import gap, require


def _same(card, ref):
    return all(card[k] == ref[k] for k in ("id", "rarity", "level", "cap"))


def _open(ui):
    ui.navigate("强化")
    for i in range(7):
        rows = ui.read()
        p = [(x, y) for x, y, s in rows if 120 < y < 460 and "概念礼装强化" in s]
        if len(p) == 1:
            ui.tap(*p[0], 1.56)
            break
        require(any(s == "强化" and y < 58 for x, y, s in rows), "未识别强化菜单")
        # CE enhancement sits below the servant entries. Reset once first.
        if i == 0:
            ui.slide(1005, 185, 585, 0.28, 0.9)
        else:
            ui.slide(985, 547, 248, 0.58, 0.75)
    f = ui.frame()
    if "通过强化" in ui.text(f, 175, 0, 549, 38) and v.heading(ui, f):
        return v.list_count(ui, f, False)
    require(
        v.heading(ui, f)
        and any("请先选择想要强化的概念礼装" in s for _, _, s in ui.read(f)),
        "请从空白礼装强化页开始",
    )
    ui.tap(143, 375, 1.12)
    return v.list_count(ui, ui.frame(), False)


def _back(ui):
    f = ui.frame()
    if "通过强化" in ui.text(f, 175, 0, 549, 38):
        ui.tap(81, 31, 1.2)
        f = ui.frame()
    for _ in range(8):  # a mission banner can cover the title after max level
        if v.heading(ui, f):
            break
        ui.wait(0.55)
        f = ui.frame()
    require(v.heading(ui, f), "未确认礼装强化页，未返回")
    ui.tap(81, 31, 1.55)
    ui.home()


def _filter(ui, stars, material):
    ui.hit("筛选", 0.82)
    ui.hit("回到初始设定", 0.55)
    ui.slide(983, 163, 558, 0.47, 0.68)
    rows = ui.read()
    require(any(s == "稀有度" and y < 149 for x, y, s in rows), "礼装筛选不明")
    for star in stars:
        x = (0, 762, 622, 481, 340, 199)[star]
        require(
            any(
                abs(u - x) < 14 and 155 < y < 195 and str(star) in s for u, y, s in rows
            ),
            "礼装星级筛选坐标变化",
        )
        ui.tap(x, 176, 0.29)
    if any(
        s == "对象不存在" and 755 < x < 830 and 455 < y < 505 for x, y, s in ui.read()
    ):
        ui.hit("取消", 1.1, 550, 680)
        v.list_count(ui, ui.frame(), material)
        return False
    ui.hit("决定", 1.18)
    v.list_count(ui, ui.frame(), material)
    return True


def _art(f, x, y):
    return f[y - 55 : y - 24, x - 66 : x + 66].copy()


def _detail(ui, x, y, material, target=None, *, eligible=None):
    f = ui.frame()
    v.list_count(ui, f, material)
    art = _art(f, x, y)
    ui.slide(x, y, y, 1.5, 0.67)
    card = v.detail(ui, ui.frame(), target, eligible=eligible)
    ui.tap(29, 31, 0.85)
    g = ui.frame()
    v.list_count(ui, g, material)
    require(v.score(_art(g, x, y), art) >= 0.94, "长按返回后卡位变化")
    return card


def _target(ui, target, count):
    require(_filter(ui, [target["rarity"]], False), "目标星级筛选为空")
    for _ in range(3):
        ui.slide(982, 208, 647, 0.21, 1.11)
    for _ in range(min(140, count // 5 + 3)):
        f = ui.frame()
        require(v.list_count(ui, f, False) == count, "选目标时占格变化")
        point = v.locate(ui, f, target)
        if point:
            card = _detail(ui, *point, False, target)
            require(
                card["locked"] and _same(card, target),
                "目标必须已锁，ID、等级、上限须匹配",
            )
            require(v.locate(ui, ui.frame(), target) == point, "目标位置变化")
            ui.click(*point, 1.05)
            values = v.current(ui, ui.frame(), target["name"])
            require(
                all(values[k] == target[k] for k in ("level", "cap")),
                "所选礼装不是预期目标",
            )
            return values
        ui.slide(983, 608, 361, 0.69, 0.62)
        if v.score(ui.frame()[209:561, 70:986], f[209:561, 70:986]) > 0.991:
            break
    raise ValueError("未定位锁定目标，请检查等级排序、五列布局及礼装模板")


def inspect_target(ui, target, stars=None, protected=None):
    if stars is not None:
        require(v.allowed(stars, protected or []), "所有可用素材种类均受保护")
    require(
        target["rarity"] in (4, 5) and target["cap"] == target["rarity"] * 20,
        "目标须为满破四、五星礼装",
    )
    count = _open(ui)
    result = _target(ui, target, count)
    _back(ui)
    return result


def _cells(ui, f):
    # Only complete rows. Derive vertical offset after each scroll from level labels.
    ys = [
        round(y * 4 / 3) + 69
        for x, y, s in ui.read(f)
        if 76 < x < 745 and 145 < y < 437 and v.pair(s)
    ]
    rows = []
    for y in sorted(ys):
        if not rows or y - rows[-1] > 8:
            rows.append(y)
    require(all(abs(b - a - 200) <= 8 for a, b in zip(rows, rows[1:])), "礼装行距不符")
    for y in rows:
        for x in v.X:
            lv = v.pair(ui.text(f, x - 42, y - 86, x + 87, y - 49))
            if lv and not v.marked(f, x, y):
                yield x, y, lv


class _Batch:
    def __init__(self, ui, target, goal, before, added, stars, protected):
        self.ui, self.target, self.goal = ui, dict(target), goal
        self.count, self.before = before + added, before
        self.stars = stars
        self.allow = v.allowed(stars, protected)
        self.learned = {}

    def candidates(self, material, *, base=False, ball=None):
        # Many low-star CEs lack Maa image assets. Learn a face only after an
        # exact name/level/unlocked detail observation in this run.
        ui = self.ui
        for _ in range(20):
            f = ui.frame()
            require(
                v.list_count(ui, f, material) == self.count - int(material),
                "礼装张数与本轮不一致",
            )
            picked = []
            for x, y, lv in _cells(ui, f):
                if ball:
                    if lv != (ball["level"], ball["cap"]):
                        continue
                elif lv[0] != 1 or lv[1] not in (
                    [10] if base else [v.CAP[k] for k in self.stars]
                ):
                    continue
                art = _art(f, x, y)
                known = [
                    c
                    for ref, c in self.learned.values()
                    if not ball
                    and (c["level"], c["cap"]) == lv
                    and v.score(art, ref) > 0.955
                ]
                if len(known) == 1:
                    card = known[0]
                else:
                    card = _detail(ui, x, y, material, eligible=self.allow)
                    if card is None or card["locked"] or card["marked"]:
                        continue
                    require((card["level"], card["cap"]) == lv, "列表和详情等级不一致")
                    if not ball:
                        self.learned[card["id"]] = art, card
                if card["id"] not in self.allow or card["id"] not in v.COMMON.get(
                    card["rarity"], ()
                ):
                    continue
                if ball:
                    if not _same(card, ball):
                        continue
                    card = ball
                else:
                    if (
                        lv != (1, v.CAP[card["rarity"]])
                        or card["rarity"] not in self.stars
                    ):
                        continue
                    card = dict(card, to_next=100)
                picked.append((x, y, art, card))
                if base or ball:
                    break
            if picked:
                return picked
            ui.slide(983, 608, 380, 0.7, 0.59)
            if v.score(ui.frame()[209:561, 70:986], f[209:561, 70:986]) > 0.99:
                break
        return []

    def prepare(self, base, *, ball=None):
        ui = self.ui
        ui.click(467, 226, 1.06)
        available = _filter(ui, [1] if ball else self.stars, True)
        require(ui.text(ui.frame(), 581, 110, 666, 149) == "0/20", "强化页已有选中素材")
        choices = self.candidates(True, ball=ball) if available else []
        if not choices:
            require(not ball, "未找到本轮丸子，禁止选择其他素材")
            ui.tap(81, 31, 1.06)
            return []
        count_limit = min(20, self.count - self.before - int(base["rarity"] == 1))
        require(count_limit > 0, "超出新增礼装数量")
        choices = _select(base, choices[:count_limit], self.goal)
        if not choices:
            ui.tap(81, 31, 1.06)
            return []
        for x, y, art, card in choices:
            f = ui.frame()
            require(
                v.score(art, _art(f, x, y)) > 0.92 and not v.marked(f, x, y),
                "素材移位或有标记，停止选择",
            )
            ui.click(x, y, 0.23)
        ui.wait(0.4)
        f = ui.frame()
        require(
            v.list_count(ui, f, True) == self.count - 1
            and ui.text(f, 581, 110, 666, 149) == f"{len(choices)}/20",
            "选择数量不符",
        )
        ui.click(1150, 676, 0.93)
        return choices

    def commit(self, base, choices, *, ball=None):
        ui = self.ui
        making = base["rarity"] == 1
        food = [c for _, _, _, c in choices]
        require(food and all(c["id"] in self.allow for c in food), "非本轮素材")
        if ball:
            require(not making and food == [ball], "只能单独合成本轮丸子")
        else:
            require(
                all(c["level"] == 1 and c["cap"] == v.CAP[c["rarity"]] for c in food),
                "普通素材须为未强化初始卡",
            )
        cap = _cap(base, food)
        for attempt in range(3):
            f = ui.frame()
            try:
                basic, carried, qp = v.check_preview(ui, f, base, food)
                preview = v.pair(ui.text(f, 844, 430, 1032, 474))
                require(preview and preview[1] == cap, "预览等级上限有误")
                break
            except ValueError:
                if attempt == 2:
                    raise
                ui.wait(0.36)
        ui.click(1136, 674, 0.87)
        if ball:
            _warning(ui, choices[0][2])
        v.confirm(ui, ui.frame(), qp, limit_broken=bool(ball and ball["cap"] > 10))
        ui.intent(
            "ball" if making else "feed",
            count=len(food),
            base_id=base["id"],
            base_level=base["level"],
            base_cap=base["cap"],
            material_ids=[c["id"] for c in food],
            goal=self.goal,
            qp=qp,
            exp=basic + carried,
        )
        ui.click(839, 592, 1.2)
        values = _result(ui, base, cap)
        consumed = len(food)
        if values["level"] == cap:
            # At cap excess material may be refunded; re-read actual slots.
            _back(ui)
            consumed = self.count - _open(ui)
            require(1 <= consumed <= len(food), "满级实际消耗张数有误")
        gained = v.xp_of(values) - v.xp_of(base)
        require(
            0 < gained <= carried + 3 * basic
            and (values["level"] == cap or gained >= carried + basic),
            "合成经验增量异常",
        )
        base.update(values)
        self.count -= consumed
        ui.done(
            ball=base.copy() if making else None,
            consumed=consumed,
            **{k: self.target[k] for k in ("level", "cap", "to_next")},
        )


def _cap(base, food):
    if base["rarity"] != 1:
        return base["cap"]
    return min(50, base["cap"] + 10 * sum(c["id"] == base["id"] for c in food))


def _select(base, choices, goal):
    # Extend the ball first, allow for super success, never split carried EXP.
    selected, food, total = [], [], 0
    making = base["rarity"] == 1
    for item in sorted(choices, key=lambda item: item[3]["id"] != base["id"]):
        card = item[3]
        xp = v.EXP[card["rarity"]] + v.xp_of(card) + 10 * (card["level"] - 1)
        if making:
            cap = _cap(base, [*food, card])
            if (total + xp) * 3 >= gap(base["level"], cap, base["to_next"], cap):
                continue
        total += xp
        selected.append(item)
        food.append(card)
        if not making and total >= gap(
            base["level"], base["cap"], base["to_next"], goal
        ):
            break
    return selected


def _warning(ui, art):
    f = ui.frame()
    if "完成强化" not in ui.text(f, 405, 351, 887, 397):
        return  # reminders may be off; final QP confirmation still mandatory
    require(
        ui.text(f, 415, 26, 851, 76) == "强化用素材的灵基确认"
        and v.score(f[106:159, 165:293], cv.resize(art, (94, 22))) > 0.72,
        "已强化素材警告与本轮丸子不符",
    )
    if np.median(f[613:645, 751:914]) <= 170:
        ui.slide(369, 523, 523, 0.52, 0.66, x2=993)
        f = ui.frame()
    require(
        np.median(f[613:645, 751:914]) > 170
        and ui.text(f, 777, 598, 901, 659) == "决定",
        "未解锁丸子确认按钮",
    )
    ui.click(839, 630, 0.83)


def _result(ui, base, cap):
    dismissed = False
    for i in range(40):
        f = ui.frame()
        if "请点击游戏界面" in ui.text(f, 373, 611, 899, 701) and "强化结果" in ui.text(
            f, 387, 411, 707, 466
        ):
            level = v.pair(ui.text(f, 840, 448, 1023, 503))
            if level and level[1] == cap and level[0] == cap:
                require(
                    any(
                        s == base["name"].replace(" ", "")
                        and 45 < x < 275
                        and 410 < y < 460
                        for x, y, s in ui.read(f)
                    ),
                    "满级结果名称不符",
                )
                ui.tap(480, 506, 1.25)
                return dict(level=cap, cap=cap, to_next=0)
            if level and level[1] == cap:
                ui.tap(480, 506, 1.25)
                continue
        if v.heading(ui, f) and "请选择" in ui.text(f, 273, 110, 1092, 145):
            values = v.current(ui, f, base["name"])
            require(values["cap"] == cap, "实际等级上限不符")
            return values
        if i % 4 == 0 and not dismissed:
            rows = ui.read(f)
            text = "".join(s for _, _, s in rows)
            if (
                "经验值溢出" in text
                and "并未使用" in text
                and any(
                    abs(x - 480) < 35 and abs(y - 425) < 22 and s == "关闭"
                    for x, y, s in rows
                )
            ):
                ui.tap(480, 425, 0.9)
                dismissed = True
                continue
        ui.wait(0.38)
    raise ValueError("未确认强化结果，禁止自动重复提交")


def process(ui, *, target, goal, before, added, stars, protected, ball=None):
    batch = _Batch(ui, target, goal, before, added, stars, protected)
    t = batch.target
    remaining = gap(t["level"], t["cap"], t["to_next"], goal)
    require(
        added > 0
        and remaining
        and t["rarity"] in (4, 5)
        and t["cap"] == t["rarity"] * 20,
        "无新增礼装或目标不符",
    )
    if ball:
        require(
            ball["id"] in batch.allow.intersection(v.COMMON[1])
            and ball["rarity"] == 1
            and ball["level"] > 1
            and ball["cap"] in (10, 20, 30, 40, 50),
            "断点丸子异常",
        )
    require(_open(ui) == batch.count, "礼装占格与友抽结算不符")
    if (
        not ball
        and added >= 25
        and remaining > 180000
        and batch.allow.intersection(v.COMMON[1])
    ):
        bases = batch.candidates(False, base=True) if _filter(ui, [1], False) else []
        if bases:
            x, y, art, base = bases[0]
            require(v.score(_art(ui.frame(), x, y), art) > 0.94, "丸子底卡位置变化")
            ui.click(x, y, 1.05)
            values = v.current(ui, ui.frame(), base["name"])
            require(values == dict(level=1, cap=10, to_next=100), "丸子底卡非初始一星")
            while (
                batch.count > before + 1
                and v.xp_of(base) < remaining
                and base["level"] < base["cap"]
            ):
                choices = batch.prepare(base)
                if not choices:
                    break
                batch.commit(base, choices)
                ball = base
            _back(ui)
            require(_open(ui) == batch.count, "丸子完成后张数变化")
    values = _target(ui, t, batch.count)
    require(values["to_next"] == t["to_next"], "目标礼装经验已变化")
    while batch.count > before and t["level"] < goal:
        choices = batch.prepare(t, ball=ball)
        if not choices:
            break
        batch.commit(t, choices, ball=ball)
        ball = None
    _back(ui)
    result = {k: t[k] for k in ("level", "cap", "to_next")}
    if batch.count == before + added:
        result["reason"] = "本轮未找到可确认的普通礼装"
    return result
