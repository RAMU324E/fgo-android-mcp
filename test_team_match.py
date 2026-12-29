"""Synthetic inventory and formations only; no network, account or phone."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from account_db import connect, import_scan, record
import team_match as tm


class ComparisonTests(TestCase):
    def setUp(self):
        self.own = {"svtId": 704000}
        self.support = {
            "svtId": 704000,
            "supportType": "friend",
            "tdLv": 5,
            "ceId": 999,
            "grandSvt": True,
        }
        self.other = {"svtId": 200200}
        self.doc = {
            "team": {
                "onFieldSvts": [self.own, self.support, self.other],
                "backupSvts": [None, {}, None],
            }
        }
        self.ce = dict(
            name="Example",
            copies=2,
            mlb_copies=1,
            levels=[60, 1],
            limit_break_known=True,
        )
        self.box = dict(
            as_of={},
            servants={704000: {"name": "A"}, 200200: {"name": "B"}},
            equips={101: self.ce},
            facts={},
        )

    def match(self):
        return tm.match_team(self.doc, self.box)

    def test_no_double_count_support_or_aliases(self):
        self.own.update(
            ceId=101, ceLimitBreak=True, equip1={"id": 101, "limitBreak": True}
        )
        self.other.update(ceId=101)
        result = self.match()
        self.assertEqual(result["empty_slots"], [4, 5, 6])
        self.assertEqual(result["servant_cost"], 32)
        self.assertEqual(result["missing"] + result["unknown"], [])
        self.other.update(ceLimitBreak=True)
        self.assertIn("满破1<2", self.match()["missing"][0])
        self.own.update(equip1={"id": 101, "limitBreak": False})
        self.assertEqual(self.match()["missing"], [])

    def test_grand_and_unpaired_level(self):
        self.own.update(
            grandSvt=True,
            equip1={"id": None, "lv": 0, "limitBreak": False},
            equip2={"id": 102},
            equip3={"id": 101, "lv": 50, "limitBreak": True},
        )
        self.box["facts"]["servants", 704000] = {"grand": 1}
        result = self.match()
        self.assertEqual(result["missing"], [])
        self.assertEqual(len(result["unknown"]), 2)
        self.assertIn("未确认持有", result["unknown"][0])
        self.assertIn("逐张", result["unknown"][1])
        self.other.update(ceId=101, ceLv=10)
        self.assertIn("等级", self.match()["missing"][0])
        self.other.update(equip2={"id": 101})
        self.assertIn("张数2<3", self.match()["missing"][0])

    def test_unknown_absent_and_clear(self):
        self.own.update(
            lv=100, tdLv=2, skillLvs=[10, 10, 10], appendLvs=[0, 10, 0, 0, 0]
        )
        self.other.update(svtId=99999999)
        self.box["facts"]["servants", 704000] = dict(
            level=90,
            np=None,
            skills=[10, 9, None],
            append=[0, 0, 0, 0, 0],
            bond=10,
            bond_limit=10,
        )
        result = self.match()
        self.assertIsNone(result["servant_cost"])
        self.assertEqual(len(result["missing"]), 1)
        for error in ("Lv90<100", "S2:9<10", "A2:0<10"):
            self.assertIn(error, result["missing"][0])
        self.assertIn("宝2", result["unknown"][0])
        self.assertIn("S3:10", result["unknown"][0])
        self.assertIn("99999999", result["unknown"][1])
        self.assertIn("羁绊", result["notes"][0])

    def test_unsupported_and_malformed(self):
        self.support.update(supportType="none")
        self.assertTrue(any("重复" in v for v in self.match()["unknown"]))
        for changes in (
            {"svtId": True},
            {"tdLv": 6},
            {"equip1": {"id": 55}, "ceId": 99},
            {"ceId": 101, "ceLimitBreak": 1},
            {"skillLvs": [10] * 4},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                tm.match_team(
                    {
                        "team": dict(
                            self.doc["team"],
                            onFieldSvts=[
                                dict(self.own, **changes),
                                self.support,
                                self.other,
                            ],
                        )
                    },
                    self.box,
                )

    def test_latest_scan_and_main_observations(self):
        jobs = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tm, "JOBS", jobs))
        self.enterContext(
            patch.object(tm, "latest_roster_scan", return_value=(None, []))
        )
        self.assertEqual(tm.load_box()["facts"], {})
        self.assertFalse((jobs / "account.sqlite3").exists())
        path = jobs / "sample.json"
        path.write_text(
            json.dumps(
                dict(
                    kind="equips",
                    scan_complete=True,
                    generated_at="2024-12-15",
                    equips=[dict(self.ce, id=101)],
                )
            )
        )
        with connect(jobs) as db:
            import_scan(db, path, "equips")
            record(db, "equips", "101", {"copies": 1}, "old", observed_at="2024-01-01")
            record(db, "servants", "704000", {"level": 90, "np": 3}, "first")
            record(db, "servants", "704000", {"np": None}, "clear")
            record(db, "servants", "704000", {"level": 1}, "alt", copy="second")
        box = tm.load_box()
        self.assertEqual(box["facts"]["servants", 704000], {"level": 90, "np": None})
        self.assertEqual(box["facts"]["equips", 101], {})
        self.assertEqual(box["equips"][101]["copies"], 2)
