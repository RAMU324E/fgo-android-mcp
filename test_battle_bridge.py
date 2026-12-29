"""Offline only: python -B test_battle_bridge.py [--replay]. Never sends ADB."""

import json
import os
import sys
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import cv2
import battle_bridge as bridge
import battle_runtime as runtime
import native
from settings import ROOT, HERE

REPLAY = "--replay" in sys.argv
if REPLAY:
    sys.argv.remove("--replay")


class ConfirmedResults(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(runtime, "_defeat_reference"))

    def test_halted_cannot_accept_late_victory(self):
        job = dict(source="direct", count=1, wins=0)
        monitor = runtime.Events(job)
        self.assertTrue(monitor.started())
        monitor.stop("defeat")
        self.assertFalse(
            monitor.finished(SimpleNamespace(ok=True, reason="victory", turns=2))
        )
        self.assertFalse(monitor.started())
        monitor.drain(lambda event: None)
        self.assertEqual(job["wins"], 0)

    def test_no_green_tick_for_defeat(self):
        job = dict(source="direct", count=1, wins=0)
        monitor = runtime.Events(job)
        self.assertTrue(monitor.started())
        self.assertFalse(
            monitor.finished(SimpleNamespace(ok=True, reason="defeat", turns=3))
        )
        monitor.drain(lambda event: None)
        self.assertEqual(job["wins"], 0)
        with self.assertRaises(RuntimeError):
            monitor.verify(True)

    def test_partial_run_preserves_only_verified_wins(self):
        job = dict(source="direct", count=2, wins=0)
        monitor = runtime.Events(job)
        self.assertTrue(monitor.started())
        self.assertTrue(
            monitor.finished(SimpleNamespace(ok=True, reason="victory", turns=4))
        )
        monitor.drain(lambda event: None)
        self.assertEqual(job["wins"], 1)
        with self.assertRaises(RuntimeError):
            monitor.verify(True)

    def test_no_external_sources(self):
        for name in ("https://example.com", "../other.json", "local/../other.json"):
            with self.assertRaises(ValueError):
                bridge._read_recipe(name)

    def test_guarded_activation(self):
        with self.assertRaises(ValueError):
            bridge.compile_battle(dict(source="formation", count=2), "abc", {})

    def test_grand_class_and_limit(self):
        job = dict(source="grand", region="枪", quest="100⭐⭐", level="", count=1)
        _, _, lance = bridge._read_recipe("preset/grand_lancer.json")
        bridge._check_grand(job, lance)
        for recipe in ("grand_archer", "unlock_lancer", "1228_caster"):
            _, _, info = bridge._read_recipe(f"preset/{recipe}.json")
            with self.assertRaises(ValueError):
                bridge._check_grand(job, info)
        with self.assertRaisesRegex(ValueError, "lancer cap"):
            bridge.compile_battle(
                dict(job, quest="100⭐⭐⭐"),
                "renamed.json",
                {"task": [{"name": "冠位戴冠战"}], "option": {}},
            )

    def test_preview_order_and_party_notice(self):
        with (
            patch("jobs_api.preview", return_value={}),
            patch.object(bridge, "compile_battle", return_value=("direct", {})),
        ):
            preview = bridge.preview_battle("preset/unlock_lancer.json")
        self.assertEqual(preview["np_order"], [[1, "any"]])
        self.assertIn("reorder and save", preview["notice"][0])
        self.assertEqual(preview["party_size"], 3)
        self.assertEqual(preview["empty_backline_slots"], [4, 5, 6])
        self.assertIn("3/6", " ".join(preview["notice"]))

    def test_bond_presets(self):
        import share
        from hashlib import sha256

        for name, region, backline, cost in [
            ("archer_bond", "弓", [202000, 202700, 203400], 99),
            ("lancer_bond", "枪", [301300, 300400, 300900], 100),
        ]:
            key = f"recipes/{name}.json"
            raw = (HERE / key).read_bytes().replace(b"\r\n", b"\n")
            self.assertEqual(sha256(raw).hexdigest(), share.PINNED[key])
            with (
                patch("jobs_api.preview", return_value={}) as save,
                patch.object(bridge, "compile_battle", return_value=("grand", {})),
            ):
                preview = bridge.preview_battle(
                    f"preset/{name}.json",
                    source="grand",
                    region=region,
                    quest="100⭐⭐",
                )
            self.assertEqual(preview["party_size"], 6)
            self.assertEqual(preview["empty_backline_slots"], [])
            self.assertEqual(preview["party"][3:], backline)
            self.assertEqual(
                preview["backline_ce"],
                [{"id": ce, "limitBreak": True} for ce in (9401970, 9403990, 9403520)],
            )
            self.assertIn(f"= {cost} excluding front CEs", " ".join(preview["notice"]))
            self.assertEqual(save.call_args.args[0]["formation"], "manual")
            self.assertNotIn("backline_ce", save.call_args.args[0])

    @patch.object(native, "tc_run")
    def test_escape_is_scoped(self, device):
        monitor = runtime.Events({})
        monitor.can_input = Mock(return_value=True)
        device.video.display = 3
        self.assertFalse(native._escape(111, False, monitor))
        monitor.popup = True
        self.assertFalse(native._escape(4, False, monitor))
        self.assertFalse(native._escape(111, True, monitor))
        device.guard.assert_not_called()
        monitor.can_input.return_value = False
        self.assertFalse(native._escape(111, False, monitor))
        device.video.ctrl.sendall.assert_not_called()
        monitor.popup = True
        monitor.can_input.return_value = True
        self.assertTrue(native._escape(111, False, monitor))
        device.guard.assert_called_with(force=True)
        self.assertFalse(native._escape(111, False, monitor))
        device.guard.side_effect = RuntimeError("FGO focus lost")
        monitor.popup = True
        self.assertFalse(native._escape(111, False, monitor))
        self.assertTrue(monitor.halted)
        monitor.popup = True
        self.assertFalse(native._escape(111, False, monitor))
        device.video.ctrl.sendall.assert_called_once()


class MissingReference(unittest.TestCase):
    def test_no_device_without_defeat_guard(self):
        with (
            TemporaryDirectory() as temp,
            patch.object(runtime, "ROOT", Path(temp)),
            patch.object(native, "setup") as setup,
        ):
            for missing in (True, False):
                if not missing:
                    (Path(temp) / "tc-defeat.png").write_bytes(b"corrupt image")
                with self.assertRaisesRegex(ValueError, "tc-defeat.png"):
                    runtime.run({}, None, None, None, None)
            setup.assert_not_called()


@unittest.skipUnless(REPLAY, "explicit local replay only")
class AndroidReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(
            (ROOT / "maa68-interface.json").read_text(encoding="utf-8-sig")
        )
        cls.fixture = None
        cls.monitor = runtime.Events(dict(source="direct", count=1, wins=0))
        tmp = HERE / "__pycache__" / "battle_check"
        tmp.mkdir(parents=True, exist_ok=True)
        cls.prev = os.getcwd()
        os.chdir(tmp)
        native.ROOT = tmp
        sys.path.insert(0, str(native.PROJECT / "agent/custom"))
        import mfaalog

        mfaalog._diagnostic_handler = False
        cls.t, cls.r, cls.c = native.setup(
            battle=True,
            offline=True,
            replay=lambda: cls.fixture.copy(),
            events=cls.monitor,
        )

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls.prev)

    def test_documents(self):
        for f in [HERE / "1228_caster.json", *(HERE / "recipes").glob("*.json")]:
            raw, _, _ = bridge._read_recipe("preset/" + f.name)
            criteria, plan = runtime.validate_document(json.loads(raw))
            self.assertEqual(
                criteria["support_type"],
                "normal" if f.stem.startswith("unlock") else "grand",
            )
            self.assertTrue(plan.turns)

    def test_bbc_fixed_turns(self):
        from community import _convert
        from test_community import DEMO

        doc, _ = _convert(DEMO)
        criteria, plan = runtime.validate_document(doc)
        self.assertEqual(criteria["support_type"], "normal")
        self.assertEqual([tuple(t.np_order) for t in plan.turns], [(1,), (2, 1)])
        skill = plan.turns[0].skill_sequence[1]
        self.assertEqual((skill.servant_slot, skill.skill_index, skill.target_ally), (2, 3, 1))

    def test_entries(self):
        for source, region, quest, level in [
            ("direct", "", "", ""),
            ("formation", "", "", ""),
            ("daily", "冬木", "宅邸残迹", ""),
            ("gate", "修炼场", "剑80", "80"),
            ("gate", "种火", "弓术60", "60"),
            ("gate", "QP", "LV60", ""),
            ("grand", "枪", "100⭐⭐", ""),
        ]:
            job = dict(
                count=1,
                formation="auto",
                equip=True,
                source=source,
                region=region,
                quest=quest,
                level=level,
            )
            entry, ov = bridge.compile_battle(job, "offline.json", self.data)
            if source == "formation":
                self.assertEqual(ov["执行自动编队"]["next"], ["自动编队完成"])
                self.assertEqual(ov["自动编队完成"]["next"], [])
            self.assertTrue(self.r.get_node_data(entry))
            self.assertTrue(all(self.r.get_node_data(n) for n in ov))
            self.assertTrue(self.r.override_pipeline(ov))
        self.assertFalse(self.r.get_node_data("全局-吃体力选择石头")["enabled"])
        self.assertEqual(
            self.r.get_node_data("战斗失败_不回主界面")["action"]["type"], "StopTask"
        )
        self.assertEqual(
            self.r.get_node_data("冠位戴冠战-职介")["recognition"]["param"]["template"],
            ["grand/grand_lancer.png"],
        )

    def test_real_frames(self):
        for scene in (
            "friends",
            "party2",
            "battle5",
            "missions2",
            "defeat",
            "drop",
            "ap2",
        ):
            a = cv2.imread(str(ROOT / f"tc-{scene}.png"))
            self.assertIsNotNone(a, scene)
            type(self).fixture = cv2.resize(a, (1280, 720))
            if scene == "party2":
                runtime.guard_start(self.t, "formation")
            if scene in ("defeat", "drop", "ap2"):
                with self.assertRaises(ValueError):
                    runtime.guard_start(self.t, "direct")
            else:
                runtime.guard_start(
                    self.t, "daily" if scene == "missions2" else "direct"
                )
            probe = runtime.Events(dict(count=1, source="direct"))
            self.assertEqual(probe.can_input(self.fixture), scene != "defeat")

    def test_offline_controller_denies_input(self):
        with patch.object(native, "tc_run") as device:
            self.monitor.popup = True
            self.assertFalse(self.c.click_key(111))
            self.assertFalse(self.c.click(20, 20))
            self.assertFalse(self.c.swipe(20, 20, 40, 40, 120))
            device.guard.assert_not_called()
            device.video.ctrl.sendall.assert_not_called()
            self.monitor.popup = False

    def test_popup_callback_scope(self):
        type(self).fixture = cv2.resize(self.monitor.defeat, (1280, 720))
        calls = []

        def record(key, offline, events):
            calls.append((key, offline, events.popup))
            return True

        with patch.object(native, "_escape", side_effect=record):
            self.assertTrue(
                self.t.post_task("自动编队-关闭冠位礼装弹窗").wait().succeeded
            )
        self.assertEqual(calls, [(111, True, True)])
        self.assertFalse(self.monitor.popup)


if __name__ == "__main__":
    unittest.main()
