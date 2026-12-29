"""Offline tests. All writes go to disposable local directories."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import battle_bridge as bridge
import community as c


DEMO = dict(
    servant_0_name="摩根",
    servant_1_name="梅林",
    servant_2_name="诸葛孔明〔埃尔梅罗Ⅱ世〕",
    assistIdx=1,
    assistMode="仅从者",
    master_equip=8,
    round1_turns=1,
    round1_turn0_skill=[1, [6, 1]],
    round1_turn0_np=[1],
    round2_turns=1,
    round2_turn0_np=[2, 1],
)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(c, "ROOT", self.root))
        (self.root / "bbc").mkdir()
        self.path = self.root / "bbc" / "demo.json"
        self.write(DEMO)

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8-sig")

    def test_scope(self):
        for name in ("../demo.json", "sub/demo.json", "abc:demo.json", "demo.py"):
            with self.assertRaises(ValueError):
                c.preview_bbc(name)
        self.write({"server": "JP"})
        with self.assertRaisesRegex(ValueError, "CN"):
            c.preview_bbc(self.path.name)
        self.path.write_bytes(b" " * (bridge.MAX_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "2 MB"):
            c.preview_bbc(self.path.name)

    def test_unknown_warnings_and_empty_plan(self):
        doc = json.loads(bridge._read_recipe("preset/grand_archer.json")[0])
        doc.update(_source="bbc", _bbcWaveTurns=[], actions=[])
        with patch.object(c, "_convert", return_value=(doc, ["new warning"])):
            info = c.preview_bbc(self.path.name)
            self.assertEqual(len(info["blockers"]), 2)
            with self.assertRaises(ValueError):
                c.save_bbc(self.path.name, info["review_digest"])
            self.assertFalse((self.root / "recipes").exists())

    @unittest.skipUnless(
        (c.PROJECT / "agent/chaldea/bbc_importer.py").is_file(),
        "requires Android mirror",
    )
    def test_native_roundtrip(self):
        info = c.preview_bbc(self.path.name)
        self.assertEqual(info["blockers"], [])
        self.assertEqual(info["empty_slots"], [4, 5, 6])
        self.assertEqual(info["support"]["slot"], 2)
        self.assertEqual(info["bbc"]["wave_turns"], [1, 1])
        self.assertEqual(info["np_order"], [[1], [2, 1]])
        self.assertFalse((self.root / "recipes").exists())
        args = (self.path.name, info["review_digest"])
        saved = c.save_bbc(*args)
        self.assertEqual(saved, c.save_bbc(*args))
        with (
            patch.object(bridge, "ROOT", self.root),
            patch("jobs_api.JOBS", self.root),
            patch.object(bridge, "compile_battle", return_value=("direct", {})),
        ):
            preview = bridge.preview_battle(saved["recipe"], equip=False)
            self.assertEqual(preview["digest"], saved["digest"])
            self.assertEqual(preview["bbc"], info["bbc"])
            self.assertTrue(any("fixed turns" in msg for msg in preview["notice"]))
        dest = self.root / "recipes" / Path(saved["recipe"]).name
        self.assertEqual(
            json.loads(dest.read_bytes())["actions"][1]["options"]["playerTarget"], 0
        )
        dest.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "overwrite"):
            c.save_bbc(*args)
        self.assertEqual(dest.read_bytes(), b"other")
        self.write(dict(DEMO, onlyFriendAssist=1))
        with self.assertRaisesRegex(ValueError, "changed"):
            c.save_bbc(*args)
        restricted = c.preview_bbc(self.path.name)
        with self.assertRaisesRegex(ValueError, "仅好友"):
            c.save_bbc(self.path.name, restricted["review_digest"])
        self.write(dict(DEMO, round1_turn0_condition=[{}]))
        with self.assertRaisesRegex(ValueError, "条件分支"):
            c.preview_bbc(self.path.name)


class RelayTests(unittest.TestCase):
    def setUp(self):
        self.rows = [list(range(n, n + 3)) for n in range(1, 31, 3)]

    def test_conflicts_and_countdown(self):
        self.rows[9][2] = 1
        ces = [[0, 0, 0] for _ in self.rows]
        ces[1][1] = ces[6][0] = 9400480
        result = c.relay_check(self.rows, ces, 10, [2, 3, 2])
        self.assertFalse(result["roster_ok"])
        self.assertEqual([e["again"] for e in result["errors"]], [[10, 3], [7, 1]])
        self.assertEqual(result["budget"]["margin"], -1)
        self.assertFalse(result["budget"]["reserve_met"])

    def test_unknown_inventory_and_invalid_slots(self):
        with patch.object(
            c,
            "latest_roster_scan",
            return_value=("dated", [("100", "example", '{"collection_no":30}')]),
        ):
            result = c.relay_check(self.rows, check_inventory=True)
        self.assertEqual(result["checked"], ["servant"])
        self.assertEqual(
            result["inventory"]["servant"]["unconfirmed"], list(range(1, 30))
        )
        with self.assertRaises(ValueError):
            c.relay_check(self.rows[:-1])
        with self.assertRaises(ValueError):
            c.relay_check(self.rows, remaining_turns=10)
        self.rows[0] = [True, 0, -1]
        self.assertEqual(len(c.relay_check(self.rows)["errors"]), 3)
