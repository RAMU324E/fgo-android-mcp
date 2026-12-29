"""Local schedules, not game input. The CN service day starts at 04:00 UTC+8."""

from contextlib import contextmanager
from datetime import datetime, time, timedelta, timezone
import json
import re
import sqlite3
from typing import Literal

from settings import JOBS

CN = timezone(timedelta(hours=8))
RESET = timedelta(hours=4)
SCOPE = JOBS / "console"
IDENT = re.compile(r"[a-zA-Z0-9_-]{1,48}")


def local_now():
    return datetime.now(CN)


def service_day(dt):
    return (dt.astimezone(CN) - RESET).date()


def key(value):
    if not IDENT.fullmatch(value):
        raise ValueError("ID: 1–48 ASCII letters, digits, underscore or hyphen")
    return value


@contextmanager
def db():
    SCOPE.mkdir(exist_ok=True, parents=True)
    conn = sqlite3.connect(SCOPE / "console.sqlite", timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
              id TEXT PRIMARY KEY, title TEXT NOT NULL, due TEXT NOT NULL,
              runs INTEGER NOT NULL, ap INTEGER NOT NULL, pods INTEGER NOT NULL,
              seconds INTEGER NOT NULL, notify INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS progress (
              task TEXT, day TEXT, done INTEGER NOT NULL,
              PRIMARY KEY(task,day)
            );
            CREATE TABLE IF NOT EXISTS templates (
              id TEXT PRIMARY KEY, source TEXT NOT NULL, roi TEXT NOT NULL,
              created TEXT NOT NULL, reference BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS scans (
              stamp TEXT PRIMARY KEY, payload TEXT NOT NULL
            );
            """)
            yield conn
    finally:
        conn.close()


def detime(due, now):
    if re.fullmatch(r"\d{2}:\d{2}", due):
        hour = time.fromisoformat(due)
        day = service_day(now)
        deadline = datetime.combine(day, hour, CN)
        # A daily cutoff at reset closes the current day, not the previous one.
        if hour <= time(4):
            deadline += timedelta(days=1)
        return deadline, day.isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", due):
        raise ValueError("due: YYYY-MM-DD HH:MM (one-off) or HH:MM (daily), CN time")
    return datetime.fromisoformat(due).replace(tzinfo=CN), "once"


def calendar_set(
    task_id: str,
    title: str,
    due: str,
    runs: int = 1,
    ap_per_run: int = 0,
    pods_per_run: int = 0,
    seconds_per_run: int = 180,
    remind_minutes: int = 60,
) -> dict:
    """Save/update one local checklist item, never start gameplay. CN YYYY-MM-DD HH:MM or HH:MM daily (04:00 reset). Existing progress retained; cannot change recurrence or reduce below progress."""
    key(task_id)
    if (
        not 1 <= len(title.strip()) <= 80
        or not 1 <= runs <= 999
        or not 0 <= ap_per_run <= 200
        or pods_per_run not in (0, 1)
        or not 1 <= seconds_per_run <= 3600
        or not 0 <= remind_minutes <= 10080
    ):
        raise ValueError("task parameters out of range")
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _, day = detime(due, local_now())
        old = conn.execute("SELECT due FROM tasks WHERE id=?", (task_id,)).fetchone()
        if old and (len(old["due"]) == 5) != (day != "once"):
            raise ValueError("use a new id for a different recurrence")
        done = conn.execute(
            "SELECT done FROM progress WHERE task=? AND day=?", (task_id, day)
        ).fetchone()
        if done and done["done"] > runs:
            raise ValueError("already recorded more runs")
        conn.execute(
            "INSERT OR REPLACE INTO tasks VALUES(?,?,?,?,?,?,?,?)",
            (
                task_id,
                title.strip(),
                due,
                runs,
                ap_per_run,
                pods_per_run,
                seconds_per_run,
                remind_minutes,
            ),
        )
    return {"id": task_id, "due_cn": due, "runs": runs, "local_only": True}


def calendar_progress(
    task_id: str, completed: int, action: Literal["set", "archive"] = "set"
) -> dict:
    """Record an absolute completed count for this service day, or archive the task locally with archive + completed=0."""
    key(task_id)
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        item = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if (
            not item
            or action not in ("archive", "set")
            or not 0 <= completed <= item["runs"]
        ):
            raise ValueError("unknown task or invalid number of completions")
        if action == "archive":
            if completed:
                raise ValueError("archive requires completed=0")
            conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
            conn.execute("DELETE FROM progress WHERE task=?", (task_id,))
            return {"archived": task_id}
        _, day = detime(item["due"], local_now())
        conn.execute(
            "INSERT OR REPLACE INTO progress VALUES(?,?,?)", (task_id, day, completed)
        )
        return {"id": task_id, "done": completed, "day": day}


def entries(now):
    with db() as conn:
        records = conn.execute(
            """SELECT tasks.*,COALESCE(p.done,0) AS done FROM tasks
        LEFT JOIN progress p ON p.task=tasks.id AND p.day=CASE WHEN length(tasks.due)=5 THEN ? ELSE 'once' END""",
            (service_day(now).isoformat(),),
        ).fetchall()
    result = []
    for r in records:
        deadline, day = detime(r["due"], now)
        left = r["runs"] - r["done"]
        seconds = (deadline - now).total_seconds()
        minutes = int(seconds // 60)
        state = (
            "done"
            if not left
            else "overdue"
            if seconds <= 0
            else "tight"
            if left * r["seconds"] > seconds
            else "soon"
            if seconds <= r["notify"] * 60
            else "pending"
        )
        result.append(
            dict(
                r,
                due_at=deadline.isoformat(timespec="minutes"),
                daily=day != "once",
                left=left,
                minutes=minutes,
                state=state,
            )
        )
    return sorted(result, key=lambda r: (not r["left"], r["due_at"], r["id"]))


def daily_brief(offset: int = 0) -> dict:
    """CN service day checklist, due/late reminders and remaining AP/pods. Local only; no phone or background scheduler."""
    if offset < 0:
        raise ValueError("negative offset")
    now = local_now()
    rows = entries(now)
    return {
        "time_cn": now.isoformat(timespec="minutes"),
        "service_day": str(service_day(now)),
        "total": len(rows),
        "alerts": sum(r["state"] in ("soon", "overdue", "tight") for r in rows),
        "pending_ap": sum(r["ap"] * r["left"] for r in rows),
        "pending_pods": sum(r["pods"] * r["left"] for r in rows),
        "tasks": rows[offset : offset + 10],
    }


def farm_schedule(
    ap: int,
    pods: int,
    green: int,
    remaining_shop: int,
    gold_limit: int = 0,
    green_floor: int = 3000,
    max_ap: int = 145,
    pod_price: int = 10,
    minutes_per_ap: int = 5,
    buy_limit: int | None = None,
) -> dict:
    """Simulate checklist by deadline. 04:00 +3 pods, cap 9; buy_limit caps total purchases. Each buy_batches entry starts from empty stock. No execution."""
    if not (
        1 <= max_ap <= 300
        and 0 <= ap <= 999
        and 0 <= pods <= 9
        and 0 <= green
        and 0 <= remaining_shop <= 999
        and 0 <= gold_limit <= 999
        and (buy_limit is None or 0 <= buy_limit <= 999)
        and green_floor >= 0
        and pod_price > 0
        and 1 <= minutes_per_ap <= 60
    ):
        raise ValueError("invalid resource limits")
    if buy_limit is not None:
        remaining_shop = min(remaining_shop, buy_limit)
    start = clock = local_now()
    reset = datetime.combine(service_day(start) + timedelta(days=1), time(4), CN)
    tick = timedelta(minutes=minutes_per_ap)
    gained = spent = used = expired = wasted = 0
    initial_pods = pods
    phase = timedelta()
    rows = [r for r in entries(start) if r["left"]]
    if len(rows) > 32 or sum(r["left"] for r in rows) > 5000:
        raise ValueError("limit: 32 pending tasks / 5000 runs")

    def advance(t):
        nonlocal reset, clock, gained, pods, ap, phase, wasted
        if ap < max_ap:
            elapsed = phase + (t - clock)
            ap = min(max_ap, ap + elapsed // tick)
            phase = elapsed % tick if ap < max_ap else timedelta()
        else:
            phase = timedelta()
        while reset <= t:
            credit = min(3, 9 - pods)
            gained += credit
            wasted += 3 - credit
            pods += credit
            reset += timedelta(days=1)
        clock = t

    plan = []
    for r in rows:
        due = datetime.fromisoformat(r["due_at"])
        duration = timedelta(seconds=r["seconds"])
        expired += int(due <= start)
        first = None
        done = 0
        reason = ""
        before = spent, used
        batches = []
        batch_reset = None
        for _ in range(r["left"]):
            if clock + duration > due:
                reason = "已过期" if due <= start else "时间不足"
                break
            # Check both resources before committing a wait. An impossible
            # run must not delay another task that could start immediately.
            ready = clock
            if (
                r["pods"]
                and not pods
                and (
                    spent >= remaining_shop
                    or green - (spent + 1) * pod_price < green_floor
                )
            ):
                if reset + duration > due:
                    reason = "风暴罐不足或绿方块达预留线"
                    break
                ready = reset
            can_refill = used < gold_limit
            target = r["ap"] - (max_ap if can_refill else 0)
            if ap < target:
                ready = max(ready, clock + tick * (target - ap) - phase)
                if ready + duration > due or target > max_ap:
                    reason = "单次回体不足" if can_refill else "AP 不足"
                    break
            if ready > clock:
                advance(ready)
            if ap < r["ap"]:
                ap += max_ap
                phase = timedelta()
                used += 1
            if r["pods"] and not pods:
                # Only combine purchases that are consumed before the same
                # reset; otherwise pre-buying could displace free pods.
                if batch_reset != reset or batches[-1] == 9:
                    batches.append(0)
                    batch_reset = reset
                batches[-1] += 1
                spent += 1
                pods += 1
            if not first:
                first = clock
            ap -= r["ap"]
            pods -= r["pods"]
            advance(clock + duration)
            done += 1
        plan.append(
            {
                "id": r["id"],
                "scheduled": done,
                "remaining": r["left"] - done,
                "due_cn": r["due_at"],
                "from_cn": first.isoformat(timespec="seconds") if first else None,
                "until_cn": clock.isoformat(timespec="seconds") if first else None,
                "buy_pods": spent - before[0],
                "buy_batches": batches,
                "gold": used - before[1],
                "reason": reason,
            }
        )
    return {
        "as_of": start.isoformat(timespec="seconds"),
        "strategy": "最早执行，先用现有罐，按需兑换；不为省果或省罐主动延后",
        "scheduled": sum(r["scheduled"] for r in plan),
        "remaining": sum(r["remaining"] for r in plan),
        "expired": expired,
        "buy_pods": spent,
        "free_pods": gained,
        "lost_to_cap": wasted,
        "use_before_next_reset": max(0, initial_pods - 6),
        "green_cost": spent * pod_price,
        "gold": used,
        "quartz": 0,
        "ap_left": ap,
        "pods_left": pods,
        "green_left": green - spent * pod_price,
        "plan": plan,
    }


def remember_scan(scan):
    """Archive snapshots by dated content; never change a previous observation."""
    stamp = scan.get("as_of")
    items = scan.get("items")
    review = scan.get("review", [])
    if (
        not isinstance(stamp, str)
        or not isinstance(items, dict)
        or not isinstance(review, list)
        or not all(isinstance(k, str) for k in review)
        or scan.get("scan_complete", True) is not True
    ):
        return
    try:
        observed = datetime.fromisoformat(stamp)
        if not observed.tzinfo:
            observed = observed.replace(tzinfo=CN)
        observed = observed.astimezone(CN)
    except (ValueError, OverflowError):
        return
    confirmed = {
        k: v
        for k, v in items.items()
        if isinstance(k, str)
        and k.strip()
        and k not in review
        and type(v) is int
        and v >= 0
    }
    if not confirmed or observed > local_now():
        return
    stamp = observed.replace(tzinfo=None).isoformat(sep=" ")
    with db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO scans VALUES(?,?)",
            (stamp, json.dumps(confirmed, ensure_ascii=False)),
        )
    return stamp
