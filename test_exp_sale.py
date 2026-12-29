"""Device-free, synthetic EXP preview checks: never import a live controller."""

from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock
from exp_sale import InputGate, Preview, validate, _counter, _overrides


def detail(*values):
    return NS(hit=True, filtered_results=[NS(text=x) for x in values])


class Fake(Preview):
    def __init__(self, limit=1):
        self.job = {"selected_cards": 0, "sold_cards": 0}
        self.star, self.limit, self.preview_result = 4, limit, object()
        self._context = NS(tasker=NS(stopping=False), get_hit_count=lambda name: 1)
        self.taps = []
        self.guard = Mock()
        self.gate = InputGate(lambda _: False)
        self.wait = Mock()
        self.emit = Mock()
        self.small = lambda x: x
        self.count, self.capacity = 0, 999
        self._controller = NS(post_click=self.tap)
        self.available = 7
        self.ambiguous = False
        self.border = True
        self.confirm = True
        self.increment = 1

    def tap(self, x, y):
        if not self.gate.can_input(self._shot()):
            raise AssertionError("late input")
        self.taps.append((x, y))
        if y == 245:
            self.count += self.increment
        return NS(wait=lambda: NS(succeeded=True))

    def _shot(self):
        return NS(shape=(720, 1280, 3))

    def _match(self, *args, **kwargs):
        return None

    def _read(self, image, label, roi=None):
        if label == "贩卖已选数量":
            return detail(f"{self.count}/{self.capacity}")
        if label == "贩卖从者页签":
            return NS(hit=True)
        if label == "贩卖确认框":
            return NS(hit=self.confirm)
        if label == "候选已选择":
            return NS(hit=self.border and (roi[0] + 60, 245) in self.taps)
        if label == "四星经验值候选":
            return NS(hit=roi[0] < self.available * 133)
        if label == "五星经验值候选":
            return NS(hit=self.ambiguous)
        raise AssertionError(label)

    def run(self):
        return self._sell_loop(False, [False, True, False], True)


class ExpSaleTests(unittest.TestCase):
    def test_burn_button_or_bad_frame_latches_guard(self):
        frame = NS(shape=(720, 1280, 3))
        for blocked in (None, NS(shape=(540, 960, 3)), frame):
            gate = InputGate(lambda im: im is frame)
            plain = NS(shape=(720, 1280, 3))
            self.assertTrue(gate.can_input(plain))
            self.assertFalse(gate.can_input(blocked))
            self.assertFalse(gate.can_input(plain))

    def test_no_implicit_sale_or_mixed_rarity(self):
        base = dict(action="sell_exp", targets=[3])
        self.assertEqual(validate(base), (3, 1, True))
        for extra in (
            dict(targets=[3, 4]),
            dict(targets=[]),
            dict(targets=[4.0]),
            dict(targets=[2]),
            dict(max_cards=True),
            dict(max_cards=0),
            dict(max_cards=6),
            dict(dry_run=False),
            dict(dry_run="false"),
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate({**base, **extra})

    def test_filter_is_exclusive(self):
        for star in [3, 4, 5]:
            ov = _overrides(star)
            for n in (3, 4, 5):
                self.assertEqual(
                    ov[f"整理礼物盒-筛卖选{n}星"]["next"]
                    == [f"整理礼物盒-筛卖点{n}星"],
                    n == star,
                )
            self.assertNotIn("执行整理礼物盒", ov)
            self.assertFalse(ov["整理礼物盒完成"]["next"])

    def test_ocr_rejects_ambiguity(self):
        self.assertEqual(_counter(detail("0 / 999")), (0, 999))
        for bad in (
            None,
            detail(),
            detail("1/999", "2/999"),
            detail("7/5"),
            detail("0/0"),
            detail("1/999x"),
            detail("O/999"),
        ):
            with self.assertRaises(ValueError):
                _counter(bad)

    def test_stops_at_modal_and_never_taps_confirmation(self):
        for limit, available in ((1, 7), (5, 7), (5, 2)):
            task = Fake(limit)
            task.available = available
            self.assertIs(task.run(), task.preview_result)
            self.assertTrue(task.gate.halted)
            n = min(limit, available)
            self.assertEqual(
                task.taps, [(135 + 133 * i, 245) for i in range(n)] + [(1153, 671)]
            )
            self.assertEqual(
                task.job,
                dict(selected_cards=n, sold_cards=0, sale_stage="confirmation"),
            )

    def test_rejects_unproven_candidate_before_input(self):
        for key, val in (("ambiguous", True), ("count", 1), ("available", 0)):
            task = Fake()
            setattr(task, key, val)
            with self.assertRaises(ValueError):
                task.run()
            self.assertEqual(task.taps, [])
        task = Fake()
        task._context.get_hit_count = lambda _: 0
        with self.assertRaises(ValueError):
            task.run()
        self.assertEqual(task.taps, [])

    def test_selection_or_modal_failure_never_retries(self):
        for key, val, expected in (
            ("increment", 2, 1),
            ("increment", 0, 1),
            ("border", False, 1),
            ("confirm", False, 2),
        ):
            task = Fake()
            setattr(task, key, val)
            with self.assertRaises(ValueError):
                task.run()
            self.assertEqual(len(task.taps), expected)
            if key == "confirm":
                self.assertTrue(task.gate.halted)
            self.assertEqual(task.job["sold_cards"], 0)

    def test_stop_before_tap(self):
        task = Fake()
        task.guard.side_effect = InterruptedError()
        with self.assertRaises(InterruptedError):
            task.run()
        self.assertEqual(task.taps, [])


if __name__ == "__main__":
    unittest.main()
