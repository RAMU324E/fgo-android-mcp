"""Offline FP workflow tests: use temporary state and a synthetic account only."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone, timedelta

from fp_craft import run
from fp_ledger import Ledger, path, read
from fp_plan import burst, gap, make_plan
from fp_ui import parse_capacity
from fp_equip_vision import COMMON
import fp_tools

FOOD = min(COMMON[1])


def inventory():
    return dict(
        kind="equips",
        source="offline_atlas_cn_8col",
        scan_complete=True,
        catalog_complete=True,
        generated_at="2025-01-01T10:00:00+08:00",
        scan=dict(
            visible=3,
            recognition_valid=True,
            blocking=[],
            bond_owner_cards=0,
            top_confirmed=True,
            bottom_confirmed=True,
            unresolved_identity=[],
            expected_occupied=3,
        ),
        count=2,
        equips=[
            dict(
                id="42",
                name="Example",
                rarity=5,
                copies=2,
                mlb_copies=1,
                levels=[98, 1],
                flag="normal",
            ),
            dict(
                id="7",
                name="Old",
                rarity=1,
                copies=1,
                mlb_copies=0,
                levels=[1],
                flag="normal",
            ),
        ],
    )


class Sim:
    def __init__(self):
        self.slots = dict(servants=10, equips=3, codes=2)
        self.limits = dict.fromkeys(self.slots, 100)
        self.wallet = 5000
        self.observation = dict(level=98, cap=100, to_next=4000)
        self.interrupt = False
        self.paid = 0

    def at_home(self):
        pass

    def inventory(self):
        return self.slots.copy()

    def inspect_target(self, ui, target, stars=None, protected=None):
        return self.observation.copy()

    def read_balance(self, ui):
        return self.wallet

    def draw(self, ui, *, batch, count, before, reserve):
        if self.wallet - 2000 < reserve:
            return 0
        self.book.intent(
            "draw", fp=self.wallet, batch=10, cost=2000, before=self.slots.copy()
        )
        self.wallet -= 2000
        self.paid += 1
        self.slots.update(servants=12, equips=8)
        if self.interrupt:
            self.wallet += 50
            raise TimeoutError("after click")
        self.book.done(fp=self.wallet, after=self.inventory())
        return 10

    def process(self, ui, *, before, added, **kw):
        if "upgrade" in kw:
            if before != 10 or added != 2:
                raise AssertionError("lost original servant window")
            for op in ("np", "sell"):
                self.book.intent(op, before=self.slots["servants"], count=1)
                self.slots["servants"] -= 1
                self.book.done(after=self.slots["servants"])
            return {}
        if before != 3 or added != 5 or 7 not in kw["protected"]:
            raise AssertionError("lost CE baseline")
        self.book.intent("ball", base_id=FOOD, material_ids=[FOOD] * 4, count=4)
        self.slots["equips"] -= 4
        self.book.done(ball=dict(id=FOOD, rarity=1), consumed=4, **self.observation)
        self.book.intent("feed", base_id=42, material_ids=[FOOD], count=1)
        self.slots["equips"] -= 1
        self.observation.update(level=99, to_next=495000)
        self.book.done(ball=None, consumed=1, **self.observation)
        return self.observation.copy()


class CraftTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "player_equips_example.json"
        self.file.write_text(json.dumps(inventory()), encoding="utf8")
        self.sim = Sim()
        self.plan = make_plan(
            self.root, 42, 99, 3000, 10, upgrade=True, sell=True, dry_run=False
        )

    def execute(self, **kwargs):
        job = dict(craft=self.plan, run_id=("b" if kwargs else "a") * 16, **kwargs)
        sim = self.sim
        sim.book = Ledger(self.root, job, lambda scene: None)
        run(sim.book, sim, sim, sim, sim)
        return job["progress"]

    def test_full_chain_and_interrupt_after_payment(self):
        self.sim.interrupt = True
        with self.assertRaises(TimeoutError):
            self.execute()
        session = "a" * 16
        state = read(path(self.root, session))
        self.assertEqual(state["pending"]["cost"], 2000)
        arg = dict(resume_session=session, resume_revision=state["revision"])
        p = self.execute(**arg)
        self.assertEqual(
            (self.sim.paid, p["draws"], p["spent"], p["fp"]), (1, 10, 2000, 3050)
        )
        self.assertEqual(
            (p["np"], p["sold"], p["consumed"], p["remaining"]), (1, 1, 5, 0)
        )
        with self.assertRaises(ValueError):
            self.execute(**arg)

    def test_dry_and_cap_and_reserve(self):
        self.plan["dry_run"] = True
        self.assertEqual(self.execute()["remaining"], 4000)
        self.assertEqual(self.sim.paid, 0)
        self.assertEqual(
            burst(4000000, 100, self.sim.slots, self.sim.limits, 100), (10, 9)
        )
        self.assertEqual(burst(100, 0, self.sim.slots, self.sim.limits, 100), (0, 0))

    def test_ambiguous_and_incomplete(self):
        for mutation in ("duplicate", "blocking"):
            doc = inventory()
            if mutation == "duplicate":
                doc["equips"][0]["levels"] = [98, 98]
            else:
                doc["scan"]["blocking"] = [1]
            self.file.write_text(json.dumps(doc), encoding="utf8")
            with self.assertRaises(ValueError):
                make_plan(self.root, 42, 100, 0, 100)

    def test_wrong_inventory_no_input(self):
        self.sim.slots["equips"] += 1
        with self.assertRaisesRegex(ValueError, "快照"):
            self.execute()
        self.assertEqual(self.sim.paid, 0)

    def test_gap(self):
        self.assertEqual(gap(1, 100, 100, 100), 16665000)
        self.assertEqual(gap(99, 100, 32000, 100), 32000)
        self.assertEqual(gap(100, 100, 0, 100), 0)
        with self.assertRaises(ValueError):
            gap(99, 100, 495001, 100)

    def test_three_columns_required(self):
        rows = [
            (868, 25, "灵基一览"),
            (74, 108, "12/100"),
            (215, 108, "3/200"),
            (355, 108, "2/100"),
        ]
        self.assertEqual(parse_capacity(rows)[1]["equips"], 200)
        with self.assertRaises(ValueError):
            parse_capacity(rows[:-1])

    def interrupted(self, phase, **updates):
        sim = self.sim
        sim.book = Ledger(
            self.root, dict(craft=self.plan, run_id="a" * 16), lambda _: None
        )
        s = sim.book.s
        s.update(
            phase=phase,
            slots=sim.inventory(),
            baseline=sim.inventory(),
            limits=sim.limits,
            window_start=0,
            consumed_start=0,
            fp=sim.wallet,
            size=10,
            batches=1,
        )
        sim.book.observe(sim.observation)
        s.update(updates)
        sim.book.save("interrupted")
        return s

    def resume(self, s):
        return self.execute(resume_session=s["session"], resume_revision=s["revision"])

    def test_last_done_still_requires_inventory(self):
        s = self.interrupted(
            "equip",
            remaining=0,
            draws=10,
            target=dict(self.plan["target"], level=99, to_next=495000),
        )
        self.sim.slots["equips"] += 1
        with self.assertRaisesRegex(ValueError, "背包"):
            self.resume(s)
        self.assertEqual(self.sim.paid, 0)

    def test_free_draw_in_doubt_never_replayed(self):
        s = self.interrupted("draw")
        self.sim.book.intent(
            "draw", batch=10, fp=5000, cost=0, before=self.sim.inventory()
        )
        self.sim.slots["servants"] += 2
        with self.assertRaisesRegex(ValueError, "免费抽"):
            self.resume(s)
        self.assertEqual(self.sim.paid, 0)

    def test_reconciled_sale_or_np_does_not_reenter_servants(self):
        s = self.interrupted("servants", draws=10)
        s["slots"].update(servants=12, equips=8)
        self.sim.book.intent("np", before=12, count=1)
        self.sim.slots.update(servants=11, equips=8)
        p = self.resume(s)
        self.assertEqual((p["phase"], p["np"], p["sold"]), ("complete", 1, 0))

    def test_rebase_goal_met_only_closes_pending(self):
        s = self.interrupted("equip", draws=10)
        s["slots"]["equips"] += 1
        self.sim.book.intent("feed", count=1, base_id=42, material_ids=[FOOD])
        doc = inventory()
        doc["equips"][0]["levels"][0] = 99
        with (
            patch.multiple(fp_tools, ROOT=self.root, JOBS=self.root),
            patch("jobs_api.JOBS", self.root),
        ):
            with self.assertRaisesRegex(ValueError, "完整快照"):
                fp_tools.preview_fp_resume(s["session"], True)
            doc["generated_at"] = (
                datetime.now(timezone.utc) + timedelta(seconds=1)
            ).isoformat()
            self.file.write_text(json.dumps(doc), encoding="utf8")
            self.assertFalse(fp_tools.preview_fp_craft(42, 99, 3000, 10)["ready"])
            plan = fp_tools.preview_fp_resume(s["session"], True)
            self.assertEqual(plan["max_fp"], 0)
            plan["run_id"] = "c" * 16
            b = Ledger(self.root, plan, lambda _: None)
            run(b, None, None, None, None)
            out = fp_tools.fp_checkpoint(s["session"])
            self.assertEqual(
                (out["phase"], out["pending"], out["draws"]), ("complete", None, 10)
            )

    def test_rebase_uncertain_cost_counts_against_limit(self):
        s = self.interrupted("draw")
        self.sim.book.intent(
            "draw", batch=10, fp=5000, cost=2000, before=self.sim.inventory()
        )
        doc = inventory()
        doc["generated_at"] = (
            datetime.now(timezone.utc) + timedelta(seconds=1)
        ).isoformat()
        self.file.write_text(json.dumps(doc), encoding="utf8")
        self.plan = make_plan(
            self.root, 42, 99, 3000, 10, upgrade=True, sell=True, dry_run=False
        )
        with self.assertRaisesRegex(ValueError, "抽数上限"):
            self.execute(
                resume_session=s["session"], resume_revision=s["revision"], rebase=True
            )
        self.assertEqual(self.sim.paid, 0)
        self.assertEqual(self.sim.book.s["draws"], 10)
        self.assertEqual(self.sim.book.s["unverified_fp"], 2000)
        self.assertEqual(self.sim.book.s["spent"], 0)

    def test_cross_day_requires_scan(self):
        s = self.interrupted("draw", date="2000-01-01")
        with self.assertRaisesRegex(ValueError, "跨日"):
            self.resume(s)

    def test_keep_servants_resume_preserves_original_draws(self):
        s = self.interrupted("servants", draws=10)
        self.sim.slots.update(servants=12, equips=8)
        s["slots"] = self.sim.inventory()
        self.sim.book.save("drawn")
        p = self.execute(
            resume_session=s["session"],
            resume_revision=s["revision"],
            keep_servants=True,
        )
        self.assertEqual(
            (p["phase"], p["draws"], p["np"], p["sold"], p["slots"]["servants"]),
            ("complete", 10, 0, 0, 12),
        )

    def test_no_progress_stops_before_second_draw(self):
        self.plan.update(max_draws=100, reserve=0, upgrade=False, sell=False)
        self.sim.process = lambda *args, **kwargs: self.sim.observation
        with self.assertRaisesRegex(ValueError, "无可用礼装"):
            self.execute()
        self.assertEqual(self.sim.paid, 1)

    def test_resume_after_partial_feed_can_finish_round(self):
        s = self.interrupted("equip", draws=10, consumed=3)
        self.sim.slots["equips"] += 1
        s["slots"] = self.sim.inventory()
        self.sim.book.save("post-feed")
        self.sim.process = lambda *a, **kw: dict(
            self.sim.observation, reason="none left"
        )
        with self.assertRaisesRegex(ValueError, "抽数上限"):
            self.resume(s)
        self.assertEqual(self.sim.paid, 0)

    def test_ledger_rejects_protected_id_and_over_budget(self):
        self.plan["protected"].append(FOOD)
        s = self.interrupted("equip", draws=10)
        s["slots"]["equips"] += 2
        with self.assertRaisesRegex(ValueError, "受保护"):
            self.sim.book.intent("feed", count=1, base_id=42, material_ids=[FOOD])
        s["phase"] = "draw"
        with self.assertRaisesRegex(ValueError, "抽数"):
            self.sim.book.intent(
                "draw", batch=10, fp=5000, cost=2000, before=s["slots"]
            )
        self.assertIsNone(s["pending"])
