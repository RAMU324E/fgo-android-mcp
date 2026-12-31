"""Offline servant workflow checks: synthetic frames, no account or Maa dependency."""

from collections import Counter
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

import fp_servant_vision as vision
import fp_servants as flow


class ServantTests(TestCase):
    def setUp(self):
        self.ui = Mock()
        self.ui.frame.return_value = object()
        self.cat = self.stub(
            vision, "catalog", {"A": {"rarity": 2}, "B": {"rarity": 3}}
        )
        self.stub(flow, "today", "2030-01-02")

    def stub(self, module, name, value=None):
        p = patch.object(module, name, return_value=value)
        self.addCleanup(p.stop)
        return p.start()

    def test_per_batch_np_then_only_surplus(self):
        self.stub(flow, "_available", Counter(A=3, B=1, new=1))
        self.stub(flow, "_mains", dict(A=3, B=5))
        self.stub(flow, "_np_list")
        self.stub(flow, "_is_np_list", True)
        self.stub(vision, "bases", [dict(sid="A", np=3)])
        upgrade = self.stub(flow, "_upgrade", 2)
        sell = self.stub(flow, "_sell", 2)
        out = flow.process(self.ui, before=10, added=5, upgrade=True, sell=True)
        upgrade.assert_called_once()
        sell.assert_called_once_with(self.ui, 13, 3, "2030/01/02", dict(A=1, B=1))
        self.assertEqual(out, dict(np_used=2, sold=2, retained=1, upgrades={"A": 5}))

    def test_no_burn_if_failed_to_prove_upgrade(self):
        self.stub(flow, "_available", Counter(A=2, other=3))
        self.stub(flow, "_mains", dict(A=4))
        self.stub(flow, "_np_list")
        self.stub(flow, "_is_np_list", True)
        self.stub(vision, "bases", [dict(sid="A", np=4)])
        self.stub(flow, "_upgrade", 0)
        sell = self.stub(flow, "_sell")
        out = flow.process(self.ui, before=10, added=5, upgrade=True, sell=True)
        sell.assert_not_called()
        self.assertEqual(out["retained"], 5)

    def test_refresh_new_cards_but_not_locked_mains_in_one_worker(self):
        fresh = self.stub(flow, "_available")
        fresh.side_effect = [Counter(A=1), Counter(B=1), Counter(B=1)]
        scan = self.stub(flow, "_mains")
        scan.side_effect = [dict(A=5, B=5), dict(B=4)]
        self.stub(flow, "_np_list")
        self.stub(flow, "_is_np_list", True)
        self.stub(vision, "bases", [])
        self.stub(flow, "_leave")
        sale = self.stub(flow, "_sell", 1)
        cache = {}
        for worker in [cache, cache, {}]:
            flow.process(
                self.ui, before=10, added=1, upgrade=True, sell=True, mains=worker
            )
        self.assertEqual(scan.call_count, 2)
        self.assertEqual(fresh.call_count, 3)
        self.assertEqual(
            [c.args[-1] for c in sale.call_args_list], [{"A": 1}, {"B": 1}]
        )

    def test_day_and_permission(self):
        for kwargs in (
            dict(sell=True, upgrade=False),
            dict(sell=True, upgrade=True, acquired_on="2030-01-01"),
        ):
            with self.assertRaises(ValueError):
                flow.process(self.ui, before=10, added=2, **kwargs)
        flow.process(self.ui, before=10, added=0, upgrade=True, sell=True)
        self.assertEqual([], self.ui.mock_calls)

    def test_conflicting_np_observations(self):
        self.stub(vision, "locked", [(0, 0), (1, 1), (2, 2)])
        self.stub(vision, "identify", ["A", "A", "B"])
        self.ui.text.side_effect = [f"宝具等级{n}/5" for n in (5, 5, 4, 4, 5, 3)]
        self.assertEqual(vision.np_levels(self.ui, None), {"A": {4, 5}})

    def test_animated_inventory_bottom(self):
        for y, expected in ((174, False), (618, False), (639, True)):
            f = np.zeros((720, 1280, 3), np.uint8)
            f[y : y + 70, 1228:1252] = 240
            self.assertEqual(vision.inventory_bottom(f), expected)

    def test_same_day_unprotected_recognized_only(self):
        self.stub(vision, "identify", ["A", None, "A", "B"])
        self.stub(vision, "protected").side_effect = [False, True, False]
        self.ui.text.side_effect = ["2030/01/02", "2030/01/01"]
        self.assertEqual(
            vision.acquired(self.ui, None, [(0, 0)] * 4, "2030/01/02"), {0: "A"}
        )

    def test_np_reject_old_extra_or_trained(self):
        base = dict(sid="A", level=65, np=4)
        self.ui.text.return_value = "3/3"
        self.assertEqual(vision.material_points(self.ui, None, base, 1), [])
        self.stub(vision, "identify", ["A", "A"] + [None] * 8)
        self.stub(vision, "locked", [(76, 195)])
        self.stub(vision, "protected", False)
        card = self.stub(vision, "_np_card")
        for lv, np_level, expected in [(1, 1, [(346, 285)]), (2, 1, []), (1, 2, [])]:
            self.ui.text.side_effect = ["2/2", "强化对象", ""]
            card.side_effect = [base, dict(sid="A", level=lv, np=np_level, cap=25)]
            self.assertEqual(vision.material_points(self.ui, None, base, 1), expected)

    def test_level_sort_checks_identity_and_selection(self):
        self.stub(vision, "identify", ["A"])
        selected = self.stub(vision, "_selected", True)
        self.stub(vision, "protected", False)
        self.ui.text.return_value = "等级1/25"
        self.assertEqual(vision.verify_level(self.ui, None, [(0, 0)]), ["A"])
        self.ui.text.side_effect = ["美级1/25", "级1/25", "剪级1/25"]
        self.assertEqual(vision.verify_level(self.ui, None, [(0, 0)]), ["A"])
        self.ui.text.side_effect = ["等级1/25", "级11/25", "等级1/25"]
        with self.assertRaises(ValueError):
            vision.verify_level(self.ui, None, [(0, 0)])
        self.ui.text.side_effect = None
        for level in ("等级2/25", "等级11/25", "等级1/30", ""):
            self.ui.text.return_value = level
            with self.assertRaises(ValueError):
                vision.verify_level(self.ui, None, [(0, 0)])
        selected.return_value = False
        with self.assertRaises(ValueError):
            vision.verify_selected(None, [(0, 0)], 7, {7: "A"})

    def test_sale_receipt_math(self):
        for qp, rare in (("1,500", 0), ("1,500", 1), ("1,700", 0)):
            self.ui.text.side_effect = [
                "即将变还选中从者",
                "变还",
                f"量子:{qp}量子",
                "魔力棱镜：3个",
                f"稀有魔力棱镜：{rare}个",
            ]
            if rare or qp != "1,500":
                with self.assertRaises(ValueError):
                    vision.preview_sale(self.ui, None, ["A", "B"])
            else:
                self.assertEqual(
                    vision.preview_sale(self.ui, None, ["A", "B"]), (1500, 3)
                )

    def test_ambiguous_selection_never_reaches_sale(self):
        for name in ("_open_sale", "_sort", "_reset", "_leave"):
            self.stub(flow, name)
        self.stub(vision, "sale_pages", [(None, 0, [(77, 184)])])
        self.stub(vision, "verify_selected")
        self.stub(vision, "sale_header")
        self.stub(vision, "acquired", {0: "A"})
        self.stub(vision, "identify", ["A"])
        self.stub(vision, "protected", False)
        self.stub(flow, "_verify_sale_levels").side_effect = ValueError("unconfirmed")
        preview = self.stub(vision, "preview_sale")
        self.assertEqual(flow._sell(self.ui, 27, 1, "2030/01/02", {"A": 1}), 0)
        self.ui.hit.assert_called_once_with("清除全部选择", 1.2)
        self.ui.intent.assert_not_called()
        preview.assert_not_called()

    def test_selected_cards_interspersed_and_overlapping(self):
        pages = [
            ("a", 0, [(0, 0), (1, 0)]),
            ("b", 1, [(1, 0), (2, 0)]),
            ("c", 2, [(2, 0), (3, 0)]),
        ]
        self.stub(vision, "sale_pages", pages)
        self.stub(vision, "sale_header")
        self.stub(vision, "_selected").side_effect = lambda f, x, y: x in (1, 3)
        read = self.stub(vision, "verify_level")
        read.side_effect = [["A"], ["A"], ["B"]]
        flow._verify_sale_levels(self.ui, 4, Counter(A=1, B=1))
        self.assertEqual(read.call_count, 3)
        read.side_effect = [["A"], ["B"]]
        with self.assertRaisesRegex(ValueError, "身份变化"):
            flow._verify_sale_levels(self.ui, 4, Counter(A=1, B=1))
        read.side_effect = [["A"], ["A"], ["A"]]
        with self.assertRaisesRegex(ValueError, "清单不符"):
            flow._verify_sale_levels(self.ui, 4, Counter(A=1, B=1))

    def test_selection_flip_rejects_duplicate_even_if_counts_agree(self):
        self.stub(
            vision,
            "sale_pages",
            [("a", 0, [(0, 0), (1, 0)]), ("b", 1, [(1, 0), (2, 0)])],
        )
        self.stub(vision, "sale_header")
        self.stub(vision, "_selected").side_effect = [False, True, False, True]
        self.stub(vision, "verify_level", ["A"])
        with self.assertRaisesRegex(ValueError, "选中状态"):
            flow._verify_sale_levels(self.ui, 3, Counter(A=2))

    def test_stalled_inventory_cannot_authorize_sale(self):
        for name in ("_reset", "_sort", "_leave"):
            self.stub(flow, name)
        self.stub(vision, "np_levels", {"A": {5}})
        self.stub(vision, "inventory_bottom", False)
        self.ui.frame.return_value = np.zeros((720, 1280, 3), np.uint8)
        self.ui.text.side_effect = [
            "降序",
            "灵基一览",
            "从者",
            "30/100",
            "宝具等级顺序",
            "降序",
        ]
        self.assertEqual(flow._mains(self.ui, 30), {})

    def test_wrong_final_np(self):
        self.ui.text.side_effect = ["3→4", "宝具强化", "是否进行强化合成", "决定"]
        with self.assertRaises(ValueError):
            flow._np_confirm(self.ui, None, 3, 2)

    def test_mismatched_inventory_leaves_one_pending_np_without_retry(self):
        self.stub(flow, "_leave")
        self.stub(vision, "material_points", [(10, 20)])
        self.stub(vision, "preview_ok", True)
        confirm = ["4→5", "宝具强化", "是否进行强化合成", "决定"]
        self.ui.text.side_effect = [
            "宝具强化",
            "请选择强化宝具所使用的卡牌",
            "请选择想在强化时使用的卡牌",
            "0/4",
            "1/4",
            "请点击强化按钮",
            *confirm,
            *confirm,
            "宝具等级提升",
            "请点击游戏界面",
            "等级4",
            "等级5",
        ]
        self.ui.inventory.return_value = {"servants": 11}
        with self.assertRaisesRegex(ValueError, "数量不符"):
            flow._upgrade(self.ui, 11, {"A": 1}, dict(sid="A", np=4, x=12, y=30))
        self.ui.intent.assert_called_once_with(
            "np", before=11, count=1, servant="A", old=4, new=5
        )
        actions = [
            name
            for name, args, _ in self.ui.mock_calls
            if name == "intent" or (name == "tap" and args[0] == 630)
        ]
        self.assertEqual(actions, ["intent", "tap"])
        self.ui.done.assert_not_called()

    def test_scroll_overlap_or_abort(self):
        rng = np.random.default_rng(4)
        f = rng.integers(0, 256, (720, 1280, 3), dtype=np.uint8)
        after = np.roll(f, -213, axis=0)
        self.assertEqual(vision._shift(f, after, 610), 213)
        after[280:332] = f[639:691]
        with self.assertRaises(ValueError):
            vision._shift(f, after, 610)
