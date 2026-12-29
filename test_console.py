"""Offline checks. Fixtures are isolated from the configured device and job data."""

import json
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import build_opener, ProxyHandler

import cv2
import numpy as np
import console_plan as plan
import console_templates as vision
import console_data as data
from console_tools import Handler, ThreadingHTTPServer


class OfflineConsoleTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.jobs = self.root / "fgo-runs"
        self.jobs.mkdir()
        self.now = datetime(2026, 12, 28, 17, 10, tzinfo=plan.CN)
        for p in (
            patch.object(plan, "SCOPE", self.jobs / "console"),
            patch.object(plan, "local_now", side_effect=lambda: self.now),
            patch.multiple(
                data, JOBS=self.jobs, ROOT=self.root, local_now=lambda: self.now
            ),
            patch.multiple(vision, JOBS=self.jobs, ROOT=self.root),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_cn_day_and_idempotent_completion(self):
        plan.calendar_set("daily", "领取", "03:58", 1)
        plan.calendar_set("event", "阶段目标", "2026-12-29 13:59", 1)
        self.assertEqual(
            plan.daily_brief()["tasks"][0]["due_at"], "2026-12-29T03:58+08:00"
        )
        for k in ("daily", "event", "daily"):
            plan.calendar_progress(k, 1)
        self.now = self.now.replace(day=29, hour=3, minute=59)
        self.assertEqual(sum(x["left"] for x in plan.daily_brief()["tasks"]), 0)
        self.now += timedelta(minutes=1)
        self.assertEqual([x["left"] for x in plan.daily_brief()["tasks"]], [1, 0])
        plan.calendar_progress("daily", 0, "archive")
        self.assertEqual(plan.daily_brief()["total"], 1)

    def test_farm_ceiling_and_reset(self):
        plan.calendar_set("quest", "钻研", "2026-12-29 13:59", 28, 40, 1, 150)
        result = plan.farm_schedule(60, 6, 3190, 21, gold_limit=8)
        self.assertEqual(
            [
                result[k]
                for k in ("scheduled", "free_pods", "green_left", "buy_pods", "quartz")
            ],
            [28, 3, 3000, 19, 0],
        )
        result = plan.farm_schedule(60, 6, 3300, 21, gold_limit=8, buy_limit=18)
        self.assertEqual(result["remaining"], 1)
        self.assertEqual(result["plan"][0]["reason"], "风暴罐不足或绿方块达预留线")
        self.assertEqual(plan.farm_schedule(0, 6, 3300, 20)["gold"], 0)
        self.now = self.now.replace(day=29, hour=13, minute=58)
        self.assertEqual(plan.farm_schedule(90, 9, 4000, 22)["scheduled"], 0)

    def test_exact_cutoff_and_reminder_boundaries(self):
        self.now = self.now.replace(hour=3, minute=58, second=59)
        plan.calendar_set(
            "reset", "每日", "04:00", seconds_per_run=60, remind_minutes=1
        )
        plan.calendar_set("once", "一次", "2026-12-28 04:00", seconds_per_run=60)
        self.assertEqual(plan.daily_brief()["tasks"][1]["state"], "pending")
        self.now += timedelta(seconds=1)
        self.assertEqual(plan.daily_brief()["tasks"][1]["state"], "soon")
        self.assertEqual(plan.farm_schedule(0, 0, 0, 0)["scheduled"], 1)
        plan.calendar_progress("reset", 1)
        self.now += timedelta(minutes=1)
        once, daily = plan.daily_brief()["tasks"]
        self.assertEqual(once["state"], "overdue")
        self.assertEqual(
            (daily["due_at"], daily["done"]), ("2026-12-29T04:00+08:00", 0)
        )
        self.assertEqual(plan.farm_schedule(0, 0, 0, 0)["expired"], 1)

    def test_impossible_run_does_not_commit_wait(self):
        self.now = self.now.replace(hour=3, minute=59)
        plan.calendar_set("a", "需罐和体力", "2026-12-28 04:01", 1, 40, 1, 60)
        plan.calendar_set("b", "可立即完成", "2026-12-28 04:01", seconds_per_run=120)
        result = plan.farm_schedule(0, 0, 0, 0)
        self.assertEqual([r["scheduled"] for r in result["plan"]], [0, 1])
        self.assertEqual(result["plan"][1]["from_cn"], self.now.isoformat())
        self.assertEqual(result["free_pods"], 3)

    def test_pod_batches_reset_and_cap(self):
        self.now = self.now.replace(hour=3, minute=58)
        plan.calendar_set("run", "跨日", "2026-12-28 04:20", 15, 0, 1, 60)
        result = plan.farm_schedule(0, 0, 3120, 20)
        self.assertEqual(result["plan"][0]["buy_batches"], [2, 9, 1])
        self.assertEqual(result["green_left"], 3000)
        plan.calendar_set("run", "跨日", "2026-12-28 04:20", 1, 0, 1, 120)
        result = plan.farm_schedule(0, 9, 3120, 20)
        self.assertEqual(
            (result["free_pods"], result["lost_to_cap"], result["pods_left"]), (1, 2, 9)
        )
        with self.assertRaises(ValueError):
            plan.farm_schedule(0, 10, 3120, 20)

    def test_wait_for_ap_before_one_refill(self):
        plan.calendar_set("quest", "体力", "17:16", 1, 146, 0, 60)
        result = plan.farm_schedule(0, 0, 0, 0, gold_limit=1)
        self.assertEqual(
            (result["scheduled"], result["gold"], result["ap_left"]), (1, 1, 0)
        )
        self.assertEqual(result["plan"][0]["until_cn"], "2026-12-28T17:16:00+08:00")

    def test_repeated_events_not_recounted(self):
        rid = "0123456789abcdef"
        job = {
            "run_id": rid,
            "status": "blocked",
            "wins": 1,
            "count": 5,
            "updated": self.now.timestamp(),
        }
        (self.jobs / "active").write_text(rid)
        (self.jobs / (rid + ".json")).write_text(json.dumps(job))
        events = [
            job,
            dict(job, scene="victory", drops={"box": 2}),
            dict(job, drops={"box": 2}),
        ]
        (self.jobs / "events.jsonl").write_text(
            "\n".join(map(json.dumps, events)) + '\n{"partial":'
        )
        state = data.job_summary()
        self.assertEqual(state["observed_wins"], 1)
        self.assertEqual(state["recent_drops"]["items"], [("box", 2)])
        self.assertEqual(state["recent_drops"]["observed_runs"], 1)
        self.assertEqual(state["job"]["status"], "blocked")

    def test_per_run_scope_and_staleness_with_subsecond_timestamps(self):
        rid, other = "a" * 16, "b" * 16
        self.now = self.now.replace(microsecond=750000)
        job = dict(
            run_id=rid,
            status="running",
            updated=self.now.timestamp() - 150,
            wins=1,
            count=2,
            mode="battle",
            source="direct",
        )
        earlier = dict(
            job,
            run_id=other,
            updated=job["updated"] - 0.25,
            source="formation",
            status="complete",
            wins=False,
        )
        (self.jobs / "active").write_text(rid)
        for record in (job, earlier):
            (self.jobs / (record["run_id"] + ".json")).write_text(json.dumps(record))
        events = [
            dict(job, drops={"box": 1}),
            dict(job, wins=True, drops={"box": 99}),
            dict(job, run_id="c" * 16, drops={"other": 2}),
        ]
        (self.jobs / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
        state = data.job_summary()
        self.assertEqual(state["observed_wins"], 1)
        self.assertEqual(state["recent_drops"]["observed_runs"], 2)
        self.assertEqual(state["runs"][1]["source"], "formation")
        self.assertNotIn("stale", state["job"])
        self.now += timedelta(milliseconds=1)
        state = data.job_summary(rid)
        self.assertTrue(state["job"]["stale"])
        self.assertEqual(state["recent_drops"]["items"], [("box", 1)])

    def test_inventory_deltas_only_for_comparable_items(self):
        for n, counts in enumerate([{"x": 20, "y": 10}, {"x": 17, "z": 7}]):
            (self.jobs / "material-scan.json").write_text(
                json.dumps({"as_of": f"2026-12-2{n} 13:00", "items": counts})
            )
            data.comparison()
        self.assertEqual(data.comparison()["items"], [["x", 17, -3], ["z", 7, None]])
        self.assertEqual(data.job_summary()["recent_drops"]["observed_runs"], 0)

    def test_invalid_inventory_is_not_a_new_observation(self):
        file = self.jobs / "material-scan.json"
        scan = {
            "as_of": "2026-12-28T09:00:00Z",
            "items": {"x": 5, "y": 4},
            "review": ["y"],
        }
        file.write_text(json.dumps(scan))
        self.assertEqual(data.comparison()["items"], [["x", 5, None]])
        for extra in (
            {"as_of": "bad"},
            {"as_of": "2027-01-01"},
            {"review": None},
            {"scan_complete": False},
        ):
            file.write_text(json.dumps({**scan, "as_of": "2026-12-28 17:05", **extra}))
            self.assertIsNone(data.comparison()["previous"])
        file.write_text(
            json.dumps({"as_of": "2026-12-28 17:06", "items": {"x": 2, "y": 4}})
        )
        self.assertEqual(data.comparison()["items"], [["x", 2, -3], ["y", 4, None]])

    def test_template_positive_negative_and_new_position(self):
        a = np.zeros((540, 960, 3), np.uint8)
        cv2.circle(a, (150, 150), 32, (200, 10, 206), -1)
        cv2.imwrite(str(self.root / "tc-yes.png"), a)
        cv2.imwrite(str(self.root / "tc-no.png"), np.zeros_like(a))
        cv2.imwrite(str(self.jobs / "latest.jpg"), np.roll(a, 7, axis=1))
        with self.assertRaises(ValueError):
            vision.template_learn(
                "test", "tc-yes", [100, 100, 100, 100], negative="tc-yes"
            )
        with self.assertRaises(ValueError):
            vision.template_learn("test", "tc-yes", [0, 0, 40, 40])
        with self.assertRaises(ValueError):
            vision.template_learn("test", "../tc-yes", [0, 0, 40, 40])
        vision.template_learn("test", "tc-yes", [100, 100, 100, 100], negative="tc-no")
        self.assertEqual(vision.template_match("latest", "test")["results"][0]["dx"], 7)
        self.assertEqual(vision.template_match("tc-no")["matched"], 0)
        refs = self.jobs / "references"
        refs.mkdir()
        for name in ("latest", "tc-yes", "invalid id", "empty"):
            (refs / (name + ".png")).touch()
        catalog = vision.template_list()
        self.assertEqual(catalog["templates"][0]["roi"], [100, 100, 100, 100])
        self.assertEqual(catalog["sources"], ["latest", "tc-no", "tc-yes", "empty"])
        with self.assertRaises(ValueError):
            vision.template_match("empty")

    def test_http_read_only_on_loopback(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{httpd.server_port}/"
                get = build_opener(ProxyHandler({})).open
                with get(url, timeout=4) as r:
                    self.assertIn("素材仓库", r.read().decode("utf8"))
                with get(url + "api", timeout=4) as r:
                    self.assertEqual(json.load(r)["total"], 0)
            finally:
                httpd.shutdown()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
