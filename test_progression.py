"""Synthetic checkpoints only. No import of server/settings/phone."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from datetime import datetime
from account_db import connect, import_scan, record
from progression import refresh, collect, CN

RID = "a5" * 8


class HandoffTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.output = self.root / "HANDOFF.md"

    def put(self, rid=RID, **kwargs):
        data = dict(
            run_id=rid,
            mode="battle",
            status="blocked",
            wins=2,
            count=4,
            updated=1785552000,
            scene="support",
        )
        data.update(kwargs)
        (self.root / (rid + ".json")).write_text(json.dumps(data))
        (self.root / "active").write_text(rid)
        return data

    def test_remain_without_replaying_events(self):
        d = self.put(recipe="preset/grand_lancer.json")
        (self.root / "events.jsonl").write_text(
            json.dumps(d) + "\n" + json.dumps(d) + "\n" + '{"run_id":'
        )
        result = refresh(self.root)
        self.assertEqual(result["checkpoint"]["unverified"], 2)
        self.assertTrue(result["warnings"])
        self.assertIn("2/4", self.output.read_text(encoding="utf8"))
        self.put(wins=4, count=4, scene="backpack")
        result = refresh(self.root)
        self.assertNotIn("unverified", result["checkpoint"])
        self.assertIn("不追加", result["checkpoint"]["next"])

    def test_transactions_and_ambiguous_progress(self):
        for case in [
            dict(mode="resources", action="pods"),
            dict(mode="maintenance", action="sell_exp"),
            dict(source="formation"),
            dict(mode="turn"),
            dict(status="complete"),
            dict(wins=5),
            dict(wins=-1),
            dict(wins=False),
        ]:
            self.put(**case)
            self.assertNotIn("unverified", refresh(self.root)["checkpoint"])
        self.put()
        (self.root / "events.jsonl").write_text(json.dumps(dict(run_id=RID, wins=3)))
        self.assertNotIn("unverified", refresh(self.root)["checkpoint"])

    def test_running_and_stale(self):
        self.put(status="running")
        _, r = collect(self.root, datetime(2026, 12, 28, tzinfo=CN))
        self.assertTrue(r["checkpoint"]["stale"])
        self.assertNotIn("unverified", r["checkpoint"])
        self.put(rid="e" * 16)
        self.assertNotIn("unverified", refresh(self.root)["checkpoint"])

    def test_no_implicit_fallback(self):
        d = self.put()
        (self.root / "active").write_text("../old")
        self.assertEqual(refresh(self.root)["checkpoint"]["status"], "unknown")
        (self.root / "active").write_text(RID)
        (self.root / (RID + ".json")).write_text("{")
        (self.root / "events.jsonl").write_text(json.dumps(d))
        result = refresh(self.root)
        self.assertIn("只有事件", result["checkpoint"]["next"])
        self.assertNotIn("unverified", result["checkpoint"])

    def test_preserve_human_documents(self):
        self.output.write_text("handwritten")
        with self.assertRaises(ValueError):
            refresh(self.root)
        self.assertEqual(self.output.read_text(), "handwritten")
        self.output.unlink()
        refresh(self.root)
        with self.output.open("a", encoding="utf8") as f:
            f.write("additional notes")
        with self.assertRaises(ValueError):
            refresh(self.root)
        self.assertTrue(
            self.output.read_text(encoding="utf8").endswith("additional notes")
        )

    def test_account_and_milestones(self):
        p = self.root / "scan.json"
        p.write_text(
            json.dumps({"as_of": "2025-01-01", "items": {"圣杯": 73, "占星茶壶": 2}})
        )
        with connect(self.root) as db:
            import_scan(db, p, "materials")
            record(db, "servants", "604200", {"level": 100}, "test")
        files = {p.name: p.read_bytes() for p in self.root.iterdir()}
        (self.root / "milestones.jsonl").write_text(
            "\n".join(
                json.dumps(d)
                for d in [
                    dict(at="2026-12-28 17:30", title="术 7/16", detail="closed | <x>"),
                    dict(at="2026-12-28T09:29:00+00:00", title="earlier"),
                    dict(at="bad", title="bad"),
                ]
            )
        )
        result = refresh(self.root)
        self.assertEqual(result["latest_milestone"]["title"], "术 7/16")
        page = self.output.read_text(encoding="utf8")
        for s in ("圣杯 73", "604200", "level=100", "&lt;x&gt;"):
            self.assertIn(s, page)
        for name, raw in files.items():
            self.assertEqual(raw, (self.root / name).read_bytes())
        self.assertNotIn("bad", page)

    def test_missing_and_bad_database(self):
        first = refresh(self.root)
        self.assertEqual(first["checkpoint"]["status"], "unknown")
        self.assertFalse((self.root / "account.sqlite3").exists())
        (self.root / "account.sqlite3").write_text("corrupt")
        self.assertTrue(refresh(self.root)["warnings"])
