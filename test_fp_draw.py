"""Synthetic UI replay: no Maa installation, account data or device required."""

import unittest

import numpy as np

import fp_draw as fp


def counts(s, e, c):
    return {"servants": s, "equips": e, "codes": c}


class Replay:
    """A CN free ten-pull can end on a continue-100 result, not continue-10."""

    def __init__(self, free=False):
        self.mode = "terminal"
        self.free = free
        self.balance = 80000
        self.buttons = []
        self.events = []
        self.used = counts(30, 20, 10)
        self.limits = counts(500, 600, 700)
        self.extra = 0
        self.keep = True
        self.dialog_extra = []

    def native(self, entry, overrides):
        if entry != fp.NAV or overrides["每日免费友情-召唤"]["next"] != [
            "友情召唤-寻找友情池"
        ]:
            raise AssertionError("navigation only")
        self.mode = "pool"

    def home(self):
        if self.mode != "pool":
            raise AssertionError(self.mode)
        self.mode = "terminal"

    def at_home(self):
        if self.mode != "terminal":
            raise ValueError("not at terminal")

    def frame(self):
        if self.mode == "settings":
            f = np.zeros((720, 1280, 3), np.uint8)
            f[416:460] = [200, 110, 60]
            if not self.keep:
                f[416:460, 555:721] = 210
            return f
        return self.mode

    def text(self, *args):
        return f"{self.balance:,}"

    def read(self, frame=None):
        top = [(873, 24, "灵基召唤"), (81, 31, "关闭"), (675, 33, self.text())]
        if self.mode == "pool":
            return top + [
                (480, 299, "友情点召唤"),
                (460, 437, "消耗友情点"),
                (889, 492, "菜单"),
                (480, 390, "免费召唤10次" if self.free else "召唤×10次"),
                (652, 390, "召唤×100"),
            ]
        if self.mode == "confirm":
            cost = self.n * 200
            body = (
                [
                    (474, 165, "每日可免费召唤1次。"),
                    (475, 239, "AM0：00过后，将可以再次免费召唤。"),
                ]
                if self.free
                else [
                    (474, 153, f"使用{cost:,}友情点数进行{self.n}召唤。"),
                    (480, 227, f"持有友情点数：{self.balance:,}点"),
                    (480, 251, f"召唤后持有友情点数：{self.balance - cost:,}点"),
                ]
            )
            return (
                top
                + body
                + self.dialog_extra
                + [
                    (475, 177, "是否开始召唤？"),
                    (480, 352, "自动变还设定"),
                    (627, 426, "决定"),
                    (331, 426, "关闭"),
                ]
            )
        if self.mode == "settings":
            return [
                (481, 82, "自动变还的对象设定"),
                (189, 328, "概念礼装"),
                (331, 414, "关闭"),
                (628, 414, "决定"),
            ]
        if self.mode == "result":
            return (
                top
                + [
                    (x, 85, f"{self.used[k]}/{self.limits[k]}")
                    for x, k in zip((268, 547, 870), fp.KEYS)
                ]
                + [
                    (785, 508, "变还"),
                    (361, 508, "强化"),
                    (174, 508, "编队"),
                    (572, 508, "继续进行100次召唤"),
                ]
            )
        raise AssertionError(self.mode)

    def tap(self, x, y, delay):
        self.buttons.append((x, y))
        if self.mode == "pool" and y == 390 and x in (480, 650):
            self.n = 10 if x == 480 else 100
            self.mode = "confirm"
        elif self.mode == "result" and (x, y) == (572, 508):
            self.n = 100
            self.mode = "confirm"
        elif self.mode == "confirm" and (x, y) == (480, 352):
            self.mode = "settings"
        elif self.mode == "settings" and (x, y) == (331, 414):
            self.mode = "confirm"
        elif self.mode == "confirm" and (x, y) == (627, 426):
            if self.events[-1][0] != "draw":
                raise AssertionError("missing intent")
            self.balance -= 0 if self.free else 200 * self.n
            self.balance += self.extra
            self.used["equips"] += self.n // 2
            self.free = False
            self.mode = "result"
        elif self.mode == "result" and (x, y) == (81, 31):
            self.mode = "pool"
        else:
            raise AssertionError((self.mode, x, y))

    def intent(self, action, **details):
        self.events.append((action, details))

    def done(self, **details):
        self.events.append(("done", details))

    def wait(self, seconds):
        pass

    def note(self, scene):
        pass

    def run(self, batch=100, count=2, reserve=0):
        return fp.draw(
            self,
            batch=batch,
            count=count,
            reserve=reserve,
            before={**self.used, "limits": self.limits.copy()},
        )


class DrawTests(unittest.TestCase):
    def test_continue_retries_only_an_unreadable_capacity(self):
        for glitch in ("once", "persistent", "changed"):
            class Glitch(Replay):
                glitches = 0

                def read(self, frame=None):
                    rows = super().read(frame)
                    if self.mode == "result" and len(self.events) == 2:
                        self.glitches += 1
                        if glitch == "changed":
                            rows[3] = (268, 85, "31/500")
                        elif glitch == "persistent" or self.glitches == 1:
                            rows.pop(3)
                    return rows

            ui = Glitch()
            if glitch == "once":
                self.assertEqual(ui.run(), 200)
                self.assertEqual(ui.glitches, 2)
                self.assertEqual(ui.buttons.count((627, 426)), 2)
            else:
                with self.assertRaises(ValueError):
                    ui.run()
                self.assertEqual(ui.glitches, 3 if glitch == "persistent" else 1)
                self.assertNotIn((572, 508), ui.buttons)
                self.assertEqual(ui.buttons.count((627, 426)), 1)

    def test_balance_read_only(self):
        for free in (True, False):
            ui = Replay(free)
            self.assertEqual(fp.read_balance(ui), 80000)
            self.assertFalse(ui.events or ui.buttons)
            self.assertEqual(ui.mode, "terminal")

    def test_free_then_ten_never_uses_continue_hundred(self):
        ui = Replay(free=True)
        self.assertEqual(ui.run(batch=10), 20)
        self.assertNotIn((572, 508), ui.buttons)
        self.assertEqual([v["cost"] for t, v in ui.events if t == "draw"], [0, 2000])
        self.assertEqual(ui.mode, "terminal")

    def test_live_wallet_and_intent_order(self):
        ui = Replay()
        ui.extra = 50
        self.assertEqual(ui.run(count=5, reserve=40000), 200)
        self.assertEqual([t for t, v in ui.events], ["draw", "done"] * 2)
        self.assertEqual(ui.events[2][1]["fp"], 60050)
        self.assertEqual(ui.events[2][1]["before"], counts(30, 70, 10))
        self.assertEqual(ui.events[-1][1]["after"], counts(30, 120, 10))

    def test_capacity_blocks_spend(self):
        ui = Replay()
        ui.used["codes"] = 601
        self.assertEqual(ui.run(), 0)
        self.assertFalse(ui.buttons)
        ui.used["codes"] = 600
        ui.used["equips"] = 490
        self.assertEqual(ui.run(), 100)

    def test_small_balance_uses_ten_on_same_pool(self):
        ui = Replay()
        self.assertEqual(ui.run(batch=100, count=3, reserve=74000), 10)
        self.assertEqual(ui.balance, 78000)
        self.assertEqual(ui.events[0][1]["cost"], 2000)

    def test_reject_mixed_currency_and_auto_burn(self):
        for label in ("圣晶石", "呼符", "召唤券", "自动变还"):
            ui = Replay()
            if label == "自动变还":
                ui.keep = False
            else:
                ui.dialog_extra = [(480, 159, label)]
            with self.assertRaises(ValueError):
                ui.run()
            self.assertFalse(ui.events)
            self.assertNotIn((627, 426), ui.buttons)

    def test_uncertain_result_leaves_intent_for_reconciliation(self):
        ui = Replay()
        ui.extra = -200
        with self.assertRaises(ValueError):
            ui.run()
        self.assertEqual([e[0] for e in ui.events], ["draw"])
        self.assertEqual(ui.buttons.count((627, 426)), 1)

    def test_wrong_pool_amount_or_size(self):
        ui = Replay()
        ui.mode = "pool"
        with self.assertRaises(ValueError):
            fp._pool([r for r in ui.read() if r[2] != "友情点召唤"], 100)
        ui.mode, ui.n = "confirm", 100
        for batch, wallet, cost in (
            (10, 80000, 2000),
            (100, 81000, 20000),
            (100, 80000, 2000),
        ):
            with self.assertRaises(ValueError):
                fp._confirm(ui.read(), batch, wallet, cost)


if __name__ == "__main__":
    unittest.main()
