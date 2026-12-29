"""Offline acceptance: remote results cannot start a job or alter a reviewed file."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import battle_bridge
import chaldea_plans as p
import community


def recipe():
    return {
        "quest": {"id": 10001, "phase": 1},
        "team": {
            "onFieldSvts": [
                {"svtId": 704000},
                {"svtId": 704700},
                {"svtId": 704700, "supportType": "friend"},
            ],
            "backupSvts": [None] * 3,
        },
        "actions": [
            {
                "type": "attack",
                "attacks": [
                    {"svt": 1, "isTD": False, "cardType": 1, "critical": True},
                    {"svt": 2, "isTD": True},
                    {"svt": 1, "isTD": True},
                ],
            }
        ],
        "isCritTeam": False,
    }


def meta(i):
    return dict(id=i, quest_id=10001, phase=1, created_at=1700000000, up=21, down=2)


class Review(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.box = {
            "as_of": {},
            "servants": {704000: {}, 704700: {}},
            "equips": {},
            "facts": {},
        }
        self.enterContext(patch.object(community, "ROOT", self.tmp))
        self.enterContext(patch.object(p, "load_box", return_value=self.box))
        self.enterContext(patch("team_match.load_box", return_value=self.box))
        self.doc = recipe()
        self.enterContext(
            patch.object(
                p.chaldea_search,
                "fetch_team",
                side_effect=lambda i: (meta(i), deepcopy(self.doc)),
            )
        )
        self.validate = self.enterContext(
            patch.object(p.chaldea_native, "validate", return_value={"turns": 1})
        )

    def test_damage_uses_template_values(self):
        self.doc["team"]["onFieldSvts"][1].update(lv=120, tdLv=5, tdId=704701)
        scenario = dict(
            slot=2,
            hp=5000000,
            enemy_class="saber",
            enemy_attribute="star",
            bonus_atk=6500,
            attack=1000,
            card=2200,
            power=2000,
            np_buff=1200,
            trait_hit=True,
            extra_multiplier=1400,
        )
        damage = p.preview_chaldea(6, damage=scenario)["template_damage"]
        self.assertEqual(damage["minimum"], 6388655)
        with self.assertRaises(ValueError):
            p.preview_chaldea(6, damage=dict(scenario, np_id=300802))

    def test_original_and_override(self):
        with self.assertRaisesRegex(ValueError, "改写"):
            p.preview_chaldea(6, 2)
        self.doc["team"]["onFieldSvts"][2].pop("supportType")
        result = p.preview_chaldea(6)
        self.assertTrue(result["blockers"])
        self.validate.assert_not_called()
        fixed = p.preview_chaldea(6, 2)
        self.assertEqual(fixed["support"]["slot"], 2)
        self.assertEqual(fixed["cards"], [["2蓝暴", "3宝", "2宝"]])
        self.assertTrue(fixed["critical"])
        with self.assertRaisesRegex(ValueError, "位置变化"):
            p.save_chaldea(6, fixed["review_digest"], 3)
        self.assertFalse((self.tmp / "recipes").exists())

    def test_receipt_and_source_change(self):
        result = p.preview_chaldea(6)
        with self.assertRaisesRegex(ValueError, "变化"):
            p.save_chaldea(7, result["review_digest"])
        saved = p.save_chaldea(6, result["review_digest"])
        self.assertEqual(saved["digest"], result["review_digest"])
        self.assertFalse(list(self.tmp.glob("preview-*")))
        with (
            patch.object(battle_bridge, "ROOT", self.tmp),
            patch.object(battle_bridge, "compile_battle", return_value=("task", {})),
            patch("jobs_api.JOBS", self.tmp),
        ):
            job = battle_bridge.preview_battle(saved["recipe"], equip=False)
            self.assertTrue(job["chaldea"]["critical"])
            self.assertEqual(job["match"]["empty_slots"], [4, 5, 6])
            self.assertEqual(job["digest"], saved["digest"])
        self.doc["actions"][0]["attacks"].reverse()
        with self.assertRaisesRegex(ValueError, "变化"):
            p.save_chaldea(6, result["review_digest"])
        self.assertEqual(len(list((self.tmp / "recipes").iterdir())), 1)

    def test_untrusted_and_lossy_recipes(self):
        for updates in [
            {"maaAdvancedStrategy": {}},
            {"actions": []},
            {"actions": [{"type": "retreat"}]},
        ]:
            self.doc = {**recipe(), **updates}
            with self.assertRaises(ValueError):
                p.preview_chaldea(6)
        self.validate.assert_not_called()
        self.doc = recipe()
        self.validate.side_effect = ValueError("missing template")
        with self.assertRaisesRegex(ValueError, "missing template"):
            p.save_chaldea(6, "0" * 64)
        self.assertFalse((self.tmp / "recipes").exists())

    def test_bad_support_conditions_and_unsupported_delegates(self):
        for data in (
            {"equip1": {"id": 4, "limitBreak": 1}},
            {"equip1": {"id": 4}, "ceId": 5},
            {"equip1": {"id": 4, "limitBreak": False}, "ceLimitBreak": True},
            {"classBoardData": {"grandBondEquipSkillChange": "true"}},
        ):
            self.doc = recipe()
            self.doc["team"]["onFieldSvts"][2].update(data)
            with self.assertRaises(ValueError):
                p.preview_chaldea(6)
        self.doc = recipe()
        self.doc["delegate"] = {"unsupported": [1]}
        with self.assertRaises(ValueError):
            p.preview_chaldea(6)
        self.validate.assert_not_called()

    def test_unseen_is_separate_from_shortfall(self):
        self.doc["team"]["onFieldSvts"][1]["ceId"] = 42
        page = {"total": 1, "teams": [meta(1)]}
        with patch.object(
            p.chaldea_search, "search_page", return_value=(page, {1: self.doc})
        ):
            self.assertEqual(
                p.search_chaldea(10001, hide_shortfalls=True)["teams"][0][
                    "unconfirmed_equips"
                ],
                1,
            )
            self.assertEqual(p.search_chaldea(10001, require_owned=True)["teams"], [])

    def test_independent_rows_and_filter(self):
        bad = recipe()
        bad["team"]["onFieldSvts"][0]["lv"] = 110
        self.box["facts"]["servants", 704000] = {"level": 90}
        page = {"total": 4, "teams": [meta(i) for i in (1, 2, 3)]}
        with patch.object(
            p.chaldea_search,
            "search_page",
            return_value=(page, {1: bad, 2: {"team": {}}, 3: self.doc}),
        ):
            result = p.search_chaldea(10001)
            self.assertEqual([r["id"] for r in result["teams"]], [3, 1, 2])
            self.assertEqual(result["next_offset"], 3)
            filtered = p.search_chaldea(10001, hide_shortfalls=True)
            self.assertEqual(filtered["hidden"], 2)
            self.assertEqual(filtered["next_offset"], 3)
            self.validate.assert_not_called()
