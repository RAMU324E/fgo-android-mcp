"""Offline financial and damage regressions. Does not instantiate a device or use a live account."""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch
from account_db import connect, record, import_scan, history, sync, entries
from account_growth import growth, atlas
from account_combat import damage_calibration, np_damage, team


class AccountTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = self.enterContext(connect(self.folder))

    def scan(self, stamp, stock):
        p = self.folder / "scan.json"
        p.write_text(json.dumps({"as_of": stamp, "items": stock}), encoding="utf8")
        return import_scan(self.db, p, "materials")

    def test_missing_not_zero_and_no_duplicate_import(self):
        self.assertTrue(self.scan("2025-01-01", {"圣杯": 10, "传承结晶": 3}))
        self.assertFalse(self.scan("2025-01-01", {"圣杯": 10, "传承结晶": 3}))
        self.scan("2025-01-02", {"圣杯": 5})
        self.assertEqual(history(self.db, "materials", "圣杯")["scans"][0]["delta"], -5)
        self.assertNotIn("count", history(self.db, "materials", "传承结晶")["values"])

    def test_refuse_incomplete_scan(self):
        p = self.folder / "player_servants.json"
        p.write_text(json.dumps({"kind": "servants", "scan_complete": False}))
        info = sync(self.db, self.folder, self.folder / "maa")
        self.assertEqual(len(info["skipped"]), 1)
        self.assertIsNone(info["latest"]["servants"])

    def servant_scan(self, name, stamp, **extra):
        p = self.folder / name
        p.parent.mkdir(exist_ok=True, parents=True)
        scan = dict(
            kind="servants",
            scan_complete=True,
            generated_at=stamp,
            servants=[dict(id="604200", name="test")],
        )
        p.write_text(json.dumps({**scan, **extra}), encoding="utf8")
        return p

    def test_invalid_sources_do_not_replace_good_scan(self):
        self.servant_scan("player_servants.json", "2025-01-01")
        self.servant_scan(
            "player_servants_bad.json", "2025-01-02", servants=[dict(id="1", name=None)]
        )
        self.servant_scan("player_servants_future.json", "2099-01-01")
        info = sync(self.db, self.folder, self.folder / "maa")
        self.assertEqual((info["added"], len(info["skipped"])), (1, 2))
        self.assertTrue(history(self.db, "servants", "604200")["in_latest_scan"])

    def test_list_respects_copy_and_shared_coins(self):
        p = self.servant_scan("player_servants.json", "2025-01-01")
        import_scan(self.db, p, "servants")
        record(self.db, "servants", "604200", {"level": 90}, "test")
        record(self.db, "servants", "604200", {"level": 50}, "test", copy="alt")
        item = entries(self.db, "servants", copy="alt")["items"][0]
        self.assertEqual(item["latest_values"]["level"], 50)
        with self.assertRaises(ValueError):
            record(self.db, "servants", "604200", {"coins": 50}, "test", copy="alt")

    def test_catalog_uses_scan_dates_and_shared_reserves(self):
        with (
            patch.dict("sys.modules"),
            patch.dict("os.environ", FGO_DATA=str(self.folder)),
        ):
            import catalog
        self.servant_scan("player_servants.json", "2025-01-02")
        self.servant_scan(
            "maa68-runtime/config/Inventory/player_servants.json", "2025-01-01"
        )
        jobs = self.folder / "fgo-runs"
        jobs.mkdir(exist_ok=True)
        scan = {
            "as_of": "2025-01-02",
            "items": {"魔力棱镜": 3001, "圣杯": 9},
            "review": ["圣杯"],
        }
        (jobs / "material-scan.json").write_text(json.dumps(scan), encoding="utf8")
        with patch.multiple(catalog, ROOT=self.folder, MAA=self.folder / "maa"):
            self.assertEqual(
                catalog.inventory("materials")["items"], [("魔力棱镜", 3001)]
            )
            self.assertFalse(catalog.budget({"魔力棱镜": 2})["fits_snapshot"])
            self.assertTrue(catalog.budget({"魔力棱镜": 1})["fits_snapshot"])
            self.assertTrue(
                catalog.inventory("servants")["as_of"].startswith("2025-01-02")
            )

    def test_impossible_start_cannot_save_materials(self):
        with self.assertRaises(ValueError):
            growth(
                self.db,
                [
                    dict(
                        id=604200, start=dict(ascension=4, level=1), goal=dict(level=90)
                    )
                ],
            )
        with self.assertRaises(ValueError):
            growth(
                self.db,
                [
                    dict(
                        id=604200,
                        start=dict(ascension=0, level=50),
                        goal=dict(level=51),
                        xp_into_level=1,
                    )
                ],
            )

    def test_review_blocks_older_manual_value_until_reconfirmed(self):
        record(
            self.db,
            "materials",
            "圣杯",
            {"count": 8},
            "verified",
            observed_at="2025-01-01",
        )
        p = self.folder / "scan.json"
        p.write_text(
            json.dumps({"as_of": "2025-01-02", "items": {"银": 2}, "review": ["圣杯"]}),
            encoding="utf8",
        )
        import_scan(self.db, p, "materials")
        self.scan("2025-01-03", {"银": 3})
        self.assertNotIn("count", history(self.db, "materials", "圣杯")["values"])
        record(
            self.db,
            "materials",
            "圣杯",
            {"count": 7},
            "verified",
            observed_at="2025-01-04",
        )
        self.assertEqual(history(self.db, "materials", "圣杯")["values"]["count"], 7)

    def test_reserve_cannot_drop_below_requested_floor(self):
        self.scan("2025-01-01", {"遗灵盒": 20})
        plan = growth(
            self.db,
            [
                dict(
                    id=2801200,
                    start=dict(skills=[8, 8, 8]),
                    goal=dict(skills=[9, None, None]),
                )
            ],
            {"遗灵盒": 40},
        )
        self.assertEqual(plan["protected"]["遗灵盒"], 40)
        self.assertEqual(plan["shortfall"]["遗灵盒"], 15)

    def test_double_servant_requires_support(self):
        slot = dict(id=604200, initial_np=100)
        with self.assertRaises(ValueError):
            team(self.db, [slot, slot], [], [1], 0)
        result = team(self.db, [slot, dict(slot, support=True)], [], [1], 0)
        self.assertEqual(result["cost"], 16)

    def test_evidence_by_time_and_by_copy(self):
        for stamp, fields in [
            ("2025-01-02", {"np": 2}),
            ("2025-01-01", {"np": 1, "level": 90}),
        ]:
            record(self.db, "servants", "604200", fields, "test", observed_at=stamp)
        self.assertEqual(
            history(self.db, "servants", "604200")["values"], {"np": 2, "level": 90}
        )
        record(self.db, "servants", "604200", {"np": None}, "correction")
        self.assertIsNone(history(self.db, "servants", "604200")["values"]["np"])
        self.assertFalse(history(self.db, "servants", "604200", "alt")["values"])

    def test_five_star_grails(self):
        self.scan("2025-01-01", {"圣杯": 15})
        plan = growth(
            self.db,
            [
                dict(
                    id=s,
                    start=dict(level=90, ascension=4, grails=0),
                    goal=dict(level=100),
                )
                for s in (604200, 200200, 304800)
            ],
        )
        self.assertEqual(plan["total"], {"圣杯": 15, "QP": 165000000})
        self.assertEqual(plan["experience"], 24489000)
        self.assertEqual(plan["unknown"], ["QP"])
        self.assertFalse(plan["covered_listed_costs"])

    def test_already_grailed(self):
        plan = growth(
            self.db,
            [
                dict(
                    id=200200,
                    start=dict(level=100, ascension=4, grails=6),
                    goal=dict(level=104),
                )
            ],
        )
        self.assertEqual(plan["total"], {"圣杯": 1, "QP": 15000000, "coin:200200": 30})

    def test_card_requirements_aggregated(self):
        self.scan("2025-01-01", {"传承结晶": 3, "QP": 999999999})
        plan = growth(
            self.db,
            [
                dict(
                    id=604200,
                    start=dict(skills=[9, 9, 10], append=[None, 0, None, None, None]),
                    goal=dict(
                        skills=[10, 10, None], append=[None, 1, None, None, None]
                    ),
                )
            ],
            {"传承结晶": 2},
        )
        self.assertEqual(
            plan["total"], {"传承结晶": 2, "QP": 40000000, "coin:604200": 120}
        )
        self.assertEqual(plan["shortfall"], {"传承结晶": 1})
        self.assertIn("coin:604200", plan["unknown"])

    def test_ascension_and_exp(self):
        plan = growth(
            self.db,
            [dict(id=604200, start=dict(ascension=0, level=50), goal=dict(level=51))],
        )
        self.assertEqual(plan["total"], {"暗阶银棋": 5, "QP": 100000})
        self.assertGreater(plan["experience"], 0)

    def test_unknowns_do_not_become_facts(self):
        with self.assertRaises(ValueError):
            growth(self.db, [dict(id=604200, goal={"skills": [10] * 3})])
        with self.assertRaises(ValueError):
            record(self.db, "servants", "604200", {"np": 0}, "test")
        with self.assertRaises(ValueError):
            growth(
                self.db,
                [
                    dict(
                        id=604200,
                        start=dict(ascension=4, level=90),
                        goal=dict(level=100),
                    )
                ],
            )

    def test_melusine_and_support(self):
        cast = [dict(slot=1, skill_id=888550, level=10)]
        slot = dict(id=304800, initial_np=0, ascension_form=1)
        self.assertEqual(team(self.db, [slot], cast, [1], 0)["raw_charge"], [100])
        slot["ascension_form"] = 3
        with self.assertRaises(ValueError):
            team(self.db, [slot], cast, [1], 0)
        self.assertEqual(
            team(self.db, [slot], [dict(slot=1, skill_id=888575, level=10)], [1], 0)[
                "short_slots"
            ],
            [1],
        )
        check = team(
            self.db,
            [
                dict(id=602500, initial_np=50, support=True),
                dict(id=604200, initial_np=0),
            ],
            [
                dict(slot=1, skill_id=2203650, level=10),
                dict(slot=2, skill_id=905550, level=10, target=1),
            ],
            [1],
            114,
        )
        self.assertEqual(check["raw_charge"], [130, 0])
        self.assertEqual(check["cost"], 16)

    def test_guide_calibration(self):
        self.assertGreaterEqual(len(atlas()["servants"]), 400)
        result = damage_calibration()
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["anchors"]), 3)
        for row in result["anchors"]:
            self.assertLessEqual(abs(row["computed"] - row["target"]), 2)

    def test_np_oc_and_unsupported_effect(self):
        spec = dict(
            servant_id=300800,
            np_id=300802,
            level=120,
            np_level=5,
            enemy_class="caster",
            enemy_attribute="human",
            oc=4,
        )
        base = np_damage(spec)
        self.assertEqual(base["rolls"], 200)
        self.assertEqual(base["pre_effects_not_auto_applied"][0]["value"], 450)
        self.assertEqual(np_damage({**spec, "hp": base["minimum"]})["miss_pct"], 0)
        self.assertEqual(
            np_damage({**spec, "hp": base["maximum"] + 1})["miss_pct"], 100
        )
        with self.assertRaises(ValueError):
            np_damage({**spec, "np_id": 300801, "trait_hit": True})
        with self.assertRaises(ValueError):
            np_damage({**spec, "servant_id": 4000100, "np_id": 4000101})


if __name__ == "__main__":
    unittest.main()
