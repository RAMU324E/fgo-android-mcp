"""Synthetic CE checks; no private frames, Maa install or phone required."""

import unittest
from unittest.mock import Mock, patch

import fp_equip as equip
import fp_equip_vision as v


def card(k, star=1):
    return dict(id=k, name="test", rarity=star, level=1, cap=v.CAP[star], to_next=100)


def slot(c):
    return (0, 0, None, c)


class EquipmentTests(unittest.TestCase):
    def setUp(self):
        self.first, self.other = sorted(v.COMMON[1])[:2]
        self.t = dict(id=42, name="target", rarity=5, level=99, cap=100, to_next=1500)
        self.ui = Mock()

    def test_excludes_old_types_and_unapproved_stars(self):
        usable = v.allowed([1, 2], [self.first])
        self.assertIn(self.other, usable)
        self.assertNotIn(self.first, usable)
        self.assertFalse(usable & v.COMMON[3])
        self.assertNotIn(9400180, v.allowed([1, 2, 3], []))

    def test_empty_filter_returns_without_selecting_unfiltered_cards(self):
        self.ui.read.side_effect = [
            [(480, 126, "稀有度"), (762, 176, "★1"), (622, 176, "★2")],
            [(791, 481, "对象不存在"), (614, 481, "取消")],
        ]
        self.ui.text.return_value = "0/20"
        batch = equip._Batch(self.ui, self.t, 100, 10, 1, [1, 2], [])
        with (
            patch.object(v, "list_count", return_value=10),
            patch.object(batch, "candidates") as candidates,
        ):
            self.assertEqual(batch.prepare(batch.target), [])
            candidates.assert_not_called()
        self.ui.intent.assert_not_called()

    def test_cn_title_only_for_preidentified_target(self):
        self.ui.read.return_value = [
            (29, 31, "关闭"),
            (840, 60, "概念礼装"),
            (610, 23, "本地名称"),
        ]
        self.ui.text.return_value = "等级99/100"
        with (
            patch.object(v, "catalog", return_value={42: dict(name="別名", rarity=5)}),
            patch.object(v, "template"),
            patch.object(v, "score", side_effect=[0.95, 0.1, 0.1]),
        ):
            with self.assertRaisesRegex(ValueError, "详情名称"):
                v.detail(self.ui, None)
            from unittest.mock import MagicMock

            card = v.detail(self.ui, MagicMock(), dict(self.t, name="本地名称"))
            self.assertTrue(card["locked"] and equip._same(card, self.t))

    def test_unknown_or_ambiguous_fodder_is_skipped_only_on_detail_page(self):
        rows = [(29, 31, "关闭"), (840, 60, "概念礼装"), (800, 24, "新卡")]
        self.ui.read.return_value = rows
        db = {}
        with patch.object(v, "catalog", return_value=db):
            for key in (self.other, self.first):
                self.assertIsNone(v.detail(self.ui, None, eligible={self.first}))
                db[key] = dict(name="新卡", rarity=1)
            self.assertIsNone(v.detail(self.ui, None, eligible={self.first}))
            with self.assertRaisesRegex(ValueError, "详情名称"):
                v.detail(self.ui, None, self.t, eligible={self.first})
            self.ui.read.return_value = rows[1:]
            with self.assertRaisesRegex(ValueError, "未进入"):
                v.detail(self.ui, None, eligible={self.first})
        self.ui.text.assert_not_called()

    def test_ball_detail_needs_matching_level_when_wide_crop_fails(self):
        from unittest.mock import MagicMock

        rows = [(29, 31, "关闭"), (905, 56, "概念礼装"), (898, 23, "底卡")]
        self.ui.read.return_value = rows + [(628, 204, "17/50")]
        self.ui.text.side_effect = ["17150", "17/30", "17150", "17/50"]
        with (
            patch.object(v, "catalog", return_value={self.first: dict(name="底卡", rarity=1)}),
            patch.object(v, "template"),
            patch.object(v, "score", side_effect=[0.1, 0.95, 0.1]),
        ):
            with self.assertRaisesRegex(ValueError, "详情等级"):
                v.detail(self.ui, MagicMock(), eligible={self.first})
            result = v.detail(self.ui, MagicMock(), eligible={self.first})
            self.assertEqual((result["level"], result["cap"]), (17, 50))
            self.assertFalse(result["locked"])

    def test_build_uses_same_card_first_and_preserves_headroom(self):
        base = card(self.first)
        choices = [slot(card(self.other))] * 10
        self.assertEqual(len(equip._select(base, choices, 100)), 5)
        selected = equip._select(base, choices + [slot(base)], 100)
        self.assertEqual(len(selected), 11)
        self.assertEqual(selected[0][3]["id"], self.first)
        self.assertEqual(equip._cap(base, [base] * 5), 50)
        self.assertEqual(len(equip._select(self.t, choices, 100)), 2)

    def test_preview_distinguishes_carried_exp_from_basic(self):
        ball = dict(card(self.first), level=5, cap=50, to_next=500)
        self.assertEqual(v.xp_of(ball), 3000)
        with patch.object(
            v, "current", return_value=dict(level=99, cap=100, to_next=1500)
        ):
            self.ui.text.side_effect = ["1,040", "3,000", "120"]
            self.assertEqual(
                v.check_preview(self.ui, None, self.t, [ball]), (1040, 3000, 120)
            )
            self.ui.text.side_effect = ["1,040", "4,000"]
            with self.assertRaisesRegex(ValueError, "累计经验"):
                v.check_preview(self.ui, None, self.t, [ball])

    def test_limit_break_confirmation_reads_cost_not_wallet(self):
        words = {
            (365, 102): "概念礼装强化", (478, 510): "是否进行强化合成？",
            (802, 564): "决定", (360, 451): "包含限界突破状态的素材！",
            (385, 371): "持有量子：", (645, 371): "12,345",
            (385, 339): "强化所需的量子：", (645, 339): "4,788",
        }
        self.ui.text.side_effect = lambda f, x, y, *_: words[x, y]
        v.confirm(self.ui, None, 4788, limit_broken=True)
        for broken in (True, False):
            with self.assertRaises(ValueError):
                v.confirm(self.ui, None, 12345, limit_broken=broken)
        words[360, 451] = "未知提示"
        with self.assertRaises(ValueError):
            v.confirm(self.ui, None, 4788, limit_broken=True)
        words[385, 371] = "强化所需的量子："
        v.confirm(self.ui, None, 12345)

    def test_preview_does_not_mix_frames(self):
        with patch.object(
            v, "_read_current", side_effect=[ValueError("stale"), self.t]
        ):
            with self.assertRaisesRegex(ValueError, "stale"):
                v.current(self.ui, object(), "target", preview=True)
        self.ui.frame.assert_not_called()

    def test_protected_and_unconfirmed_never_record_intent(self):
        batch = equip._Batch(self.ui, self.t, 100, 10, 2, [1, 2], [self.first])
        with self.assertRaisesRegex(ValueError, "非本轮"):
            batch.commit(batch.target, [slot(card(self.first))])
        self.ui.text.side_effect = ["等级99/100", "高稀有度"]
        with patch.object(v, "check_preview", return_value=(1000, 0, 60)):
            with self.assertRaisesRegex(ValueError, "确认弹窗"):
                batch.commit(batch.target, [slot(card(self.other))])
        self.ui.intent.assert_not_called()
        self.ui.done.assert_not_called()

    def test_super_success_refund_uses_inventory_delta(self):
        batch = equip._Batch(self.ui, self.t, 100, 10, 3, [1, 2], [])
        self.ui.text.return_value = "等级100/100"
        result = dict(level=100, cap=100, to_next=0)
        with (
            patch.object(v, "check_preview", return_value=(2000, 0, 120)),
            patch.object(v, "confirm"),
            patch.object(equip, "_result", return_value=result),
            patch.object(equip, "_back"),
            patch.object(equip, "_open", return_value=12),
        ):
            batch.commit(batch.target, [slot(card(self.first))] * 2)
        self.assertEqual(self.ui.intent.call_args.kwargs["count"], 2)
        self.ui.done.assert_called_once_with(ball=None, consumed=1, **result)

    def test_result_mismatch_leaves_confirmation_pending(self):
        batch = equip._Batch(self.ui, self.t, 100, 10, 3, [1, 2], [])
        self.ui.text.return_value = "等级99/100"
        with (
            patch.object(v, "check_preview", return_value=(1000, 0, 120)),
            patch.object(v, "confirm"),
            patch.object(equip, "_result", return_value=self.t),
        ):
            with self.assertRaisesRegex(ValueError, "经验增量"):
                batch.commit(batch.target, [slot(card(self.first))])
        self.ui.intent.assert_called_once()
        self.ui.done.assert_not_called()

    def test_protected_resume_rejected_before_device(self):
        ball = dict(card(self.first), level=5, cap=50, to_next=500)
        with self.assertRaisesRegex(ValueError, "断点丸子"):
            equip.process(
                self.ui,
                target=self.t,
                goal=100,
                before=10,
                added=3,
                stars=[1, 2],
                protected=[self.first],
                ball=ball,
            )
        self.assertFalse(self.ui.mock_calls)
