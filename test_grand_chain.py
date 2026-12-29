"""No device: simulate starts, retries, gold and settlement from archived frames."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock
import cv2
import grand_chain as gc


def private_frame(name):
    return unittest.skipUnless(
        (gc.ROOT / f"tc-{name}.png").is_file(),
        f"requires local calibration tc-{name}.png in FGO_DATA",
    )


class ChainTest(unittest.TestCase):
    def test_routes(self):
        self.assertEqual(gc.levels("assassin", 2, 7), [2, 3, 4, 5, 6, 7, 7, 7, 7, 7])
        self.assertEqual(gc.levels("archer", 7, 7, 3), [7, 7])
        with self.assertRaises(ValueError):
            gc.levels("lancer", 1, 7)
        with self.assertRaises(ValueError):
            gc.levels("archer", 7, 7, 5)

    def test_formation_choices(self):
        args = SimpleNamespace(formation="manual", auto_first=False, equip=False)
        self.assertEqual(
            gc.formation_options(args, 0), dict(formation="manual", equip=False)
        )
        args.formation = "auto"
        self.assertEqual(
            gc.formation_options(args, 3), dict(formation="auto", equip=False)
        )
        args.auto_first = True
        args.equip = True
        self.assertEqual(
            gc.formation_options(args, 0), dict(formation="auto", equip=True)
        )
        self.assertEqual(
            gc.formation_options(args, 1), dict(formation="manual", equip=False)
        )
        args.auto_first = False
        self.assertEqual(
            gc.formation_options(args, 2), dict(formation="auto", equip=True)
        )

    def test_resume_policy(self):
        import json
        from pathlib import Path

        args = SimpleNamespace(
            kind="assassin",
            id="stub",
            from_stage=1,
            through=2,
            seven_done=0,
            recipe="test",
            gold=1,
            formation="manual",
            auto_first=False,
            equip=False,
            resume=True,
            at_ready=False,
        )
        legacy = {
            "config": dict(
                kind=args.kind,
                recipe=args.recipe,
                todo=[1, 2],
                gold=1,
                formation="manual",
                seven_done=0,
            ),
            "wins": 1,
        }
        with patch.object(Path, "read_text", return_value=json.dumps(legacy)):
            self.assertEqual(gc.Chain(args).record["wins"], 1)
            args.equip = True
            with self.assertRaises(ValueError):
                gc.Chain(args)
            args.equip = False
            args.auto_first = True
            with self.assertRaises(ValueError):
                gc.Chain(args)
            legacy["config"]["auto_first"] = True
        with patch.object(Path, "read_text", return_value=json.dumps(legacy)):
            self.assertEqual(
                gc.formation_options(args, gc.Chain(args).record["wins"])["formation"],
                "manual",
            )

    @private_frame("defeat")
    def test_both_defeat_layouts(self):
        for scene in ("defeat", "defeat2"):
            a = gc.dev.read(scene)
            self.assertEqual(gc.classify(a), "defeat")
            with self.assertRaisesRegex(ValueError, "defeat"):
                self.nav(self.chain(), [scene])
            self.tap.assert_not_called()

    def test_seven_limits(self):
        self.assertEqual(gc.seven_batch(0, 0, 9, "320/145"), 1)
        self.assertEqual(gc.seven_batch(1, 1, 9, "320/145"), 4)
        self.assertEqual(gc.seven_batch(2, 2, 4, "81/145"), 2)
        self.assertEqual(gc.seven_batch(3, 3, 1, "130/145"), 1)
        for inputs in [
            (1, None, 8, "100/145"),
            (2, 1, 8, "130/145"),
            (1, 1, 8, ""),
            (5, 5, 8, "150/145"),
        ]:
            with self.assertRaises(ValueError):
                gc.seven_batch(*inputs)
    @private_frame("seven")
    def test_seven_navigation_limits(self):
        for rows in (
            [],
            [(142, "冠位钻研战〔魔术师〕VII", 2)],
            [(142, "冠位钻研战〔魔术师〕VII", 1)] * 2,
        ):
            with patch.object(gc, "list_rows", return_value=rows):
                c = self.chain("caster", 7)
                c.args.seven_done = 1
                with self.assertRaisesRegex(ValueError, "VII clear count"):
                    self.nav(c, ["seven"])
                self.tap.assert_not_called()
        c = self.chain("caster", 7)
        c.args.seven_done = 1
        c.record["ready"] = True
        with self.assertRaisesRegex(ValueError, "VII repeats"):
            self.nav(c, ["friends"])
        self.tap.assert_not_called()

    def chain(self, kind="assassin", stage=1, gold=0):
        c = gc.Chain.__new__(gc.Chain)
        c.args = SimpleNamespace(kind=kind, seven_done=0, gold=gold)
        c.note = Mock()
        c.record = dict(
            wins=0, settling=False, ready=False, gold_used=0, verified=False
        )
        c.todo = [stage]
        return c

    def nav(self, c, screens):
        frames = iter(gc.dev.read(n) for n in screens)
        with (
            patch.object(gc.dev, "cap", side_effect=lambda: next(frames)),
            patch.object(gc.dev, "tap") as tap,
            patch.object(gc, "check_stop"),
            patch.object(gc.time, "sleep"),
        ):
            self.tap = tap
            return c.ready(c.todo[0])

    @private_frame("ass-confirm")
    def test_kill(self):
        c = self.chain()
        self.assertTrue(
            self.nav(c, ["ass-confirm", "ass-list", "ass-confirm", "friends"])
        )
        self.assertEqual(
            [(x.args[0], x.args[1]) for x in self.tap.call_args_list],
            [(331, 424), (667, 131), (631, 425)],
        )

    @private_frame("after7")
    def test_previous_clear(self):
        c = self.chain("caster", 2)
        c.record["settling"] = True
        self.assertTrue(
            self.nav(
                c,
                [
                    "after7",
                    "exp",
                    "drop",
                    "reward",
                    "card2",
                    "list3",
                    "live",
                    "support",
                    "party",
                    "party2",
                ],
            )
        )
        self.assertIn(
            277, [k.args[1] for k in self.tap.call_args_list if k.args[0] == 667]
        )
        self.assertNotIn(
            136, [k.args[1] for k in self.tap.call_args_list if k.args[0] == 667]
        )

    @private_frame("ret")
    def test_gold(self):
        c = self.chain("caster", 5, 1)
        self.assertTrue(
            self.nav(c, ["ret", "ap2", "fruit", "gold", "afterfruit", "friends"])
        )
        self.assertEqual(c.record["gold_used"], 1)
        with self.assertRaises(ValueError):
            self.nav(c, ["ret", "ap2"])
        with self.assertRaises(ValueError):
            self.nav(self.chain(), ["fruit"])

    @private_frame("ass-confirm")
    def test_wrong_class_or_stage(self):
        for kind, stage in [("assassin", 2), ("caster", 1), ("archer", 1)]:
            with self.assertRaises(ValueError):
                self.nav(self.chain(kind, stage), ["ass-confirm"])
            self.tap.assert_not_called()
        with self.assertRaises(ValueError):
            self.nav(self.chain(), ["defeat"])
        self.tap.assert_not_called()

    @private_frame("ass-restrict")
    def test_restriction_retry(self):
        c = self.chain()
        c.record.update(restriction_pending=True, restriction_attempted=True)
        self.assertTrue(self.nav(c, ["ass-restrict", "party2"]))
        self.tap.assert_called_once_with(480, 450, 1.6)
        for wrong in ["party", "defeat", "ass-confirm", "party2", "reward", "gold"]:
            c = self.chain()
            c.record.update(restriction_pending=True, restriction_attempted=True)
            with self.assertRaises(ValueError):
                self.nav(c, [wrong])
            self.tap.assert_not_called()

    def test_retry_gate(self):
        job = dict(
            starts=0,
            wins=0,
            scene="执行手动编队检查",
            status="blocked",
            run_id="f" * 16,
        )
        from unittest.mock import mock_open
        from pathlib import Path

        with (
            patch.object(Path, "exists", return_value=True),
            patch.object(Path, "stat", return_value=SimpleNamespace(st_size=182)),
            patch.object(
                Path, "open", mock_open(read_data=b"not_on_formation_page: xxx")
            ),
        ):
            self.assertTrue(gc.restriction_retry(job, False))
            self.assertFalse(gc.restriction_retry(job, True))
            for change in [
                dict(starts=1),
                dict(wins=1),
                dict(status="interrupted"),
                dict(scene="Chaldea助战action"),
            ]:
                self.assertFalse(gc.restriction_retry({**job, **change}, False))
            with patch.object(Path, "open", mock_open(read_data=b"formation_mismatch")):
                self.assertFalse(gc.restriction_retry(job, False))

    @private_frame("ass-confirm")
    def test_real_numerals(self):
        for n, expected in [
            ("ass-confirm", 1),
            ("support", 2),
            ("confirm3", 3),
            ("ap2", 5),
        ]:
            self.assertEqual(gc.roman_title(gc.dev.read(n)), expected)

    def test_repeat_batch_accounting(self):
        c = self.chain("assassin", 7)
        c.record.update(batch=3, run_id="f" * 16)
        server = Mock()
        server.busy.return_value = False
        job = dict(
            pid=121, scene="victory", status="blocked", wins=2, count=3, updated=0
        )
        server.get_run.return_value = job
        with (
            patch.object(gc, "exited", side_effect=[False, True]),
            patch.object(gc.time, "time", return_value=1),
            patch.object(gc.time, "sleep"),
            patch.object(gc, "STOP") as stop,
        ):
            stop.exists.return_value = False
            with self.assertRaisesRegex(RuntimeError, "partial repeat"):
                c.monitor(server)
        self.assertEqual(c.record["wins"], 2)
        self.assertTrue(c.record["settling"])
        self.assertEqual(server.get_run.call_count, 2)

    def test_grand_class_guard(self):
        import battle_bridge

        self.assertTrue(
            gc.verify_recipe(battle_bridge, "assassin", "preset/grand_assassin.json")
        )
        for invalid in ("preset/grand_archer.json", "preset/unlock_archer.json"):
            with self.assertRaises(ValueError):
                gc.verify_recipe(battle_bridge, "assassin", invalid)

    @private_frame("ap2")
    def test_joined_v_shapes(self):
        for left, right, n in [(1, 0, 4), (0, 1, 6), (0, 2, 7)]:
            frame = gc.dev.read("ap2").copy()
            frame[76:101, 591:640] = [65, 65, 65]
            base = gc.dev.read("ap2")
            width = 16 if n == 4 else (15 if n == 6 else 12)
            frame[77:100, 601 : 601 + width] = cv2.resize(
                base[77:100, 606:624], (width, 23)
            )
            for x in [596] * left + [601 + width + i * 5 + 1 for i in range(right)]:
                frame[78:98, x : x + 2] = 255
            self.assertEqual(gc.roman_title(frame), n)


if __name__ == "__main__":
    unittest.main()
