"""Grand training coordinator: one verified quest per isolated Maa worker."""

from __future__ import annotations
import argparse
import contextlib
import ctypes
import hashlib
import json
import msvcrt
import re
import time
import unicodedata
import cv2
import numpy as np
import tc_run as dev
from tc_loop import state, same
from tc_ocr import word
from settings import ROOT, JOBS
from engine import commit

CLASSES = {
    "assassin": ("暗匿者", "暗杀者", "暗殺者"),
    "archer": ("弓兵",),
    "lancer": ("枪兵",),
    "caster": ("魔术师",),
}
STOP = ROOT / "tc.stop"


def clean(s):
    return unicodedata.normalize("NFKC", s).replace(" ", "").upper()


def levels(kind, start, end, seven_done=0):
    if not 1 <= start <= end <= (6 if kind == "lancer" else 7):
        raise ValueError("invalid range: lancer ends at VI")
    if not 0 <= seven_done <= 4 or seven_done and start != 7:
        raise ValueError("invalid prior VII count")
    return [*range(start, min(end + 1, 7))] + (
        [7] * (5 - seven_done) if end == 7 else []
    )


def formation_options(args, wins):
    """First means first *confirmed victory* of this chain, including on resume."""
    formation = (
        ("auto" if not wins else "manual") if args.auto_first else args.formation
    )
    return dict(formation=formation, equip=args.equip and formation == "auto")


def seven_batch(prior, observed, stock, ap_text):
    if not 0 <= prior < 5 or observed != prior:
        raise ValueError("VII clear count is unknown or mismatched")
    ap = re.fullmatch(r"(\d{1,3})/\d{2,3}", ap_text)
    if not ap or int(ap[1]) < 40:
        raise ValueError("cannot verify AP for VII")
    return min(5 - prior, stock, int(ap[1]) // 40) if prior else 1


def roman_title(a):
    # OCR often drops the last I. Count tall vertical strokes around the V in
    # the confirmation title, which has the same font for every class.
    bw = cv2.cvtColor(a[77:100, 560:699], cv2.COLOR_BGR2GRAY) > 158
    idx = np.flatnonzero(bw.sum(axis=0) > 1)
    if not idx.size:
        return None
    gaps = np.flatnonzero(np.diff(idx) >= 9)
    start = idx[gaps[-1] + 1] if gaps.size else idx[0]
    end = idx[-1] + 1
    if start < 21 or end - start > 30:
        return None
    patch = bw[:, start:end]
    vertical = patch.sum(axis=0) > 15
    groups = np.flatnonzero(np.diff(np.r_[0, vertical, 0].astype(int)) == 1)
    if not len(groups) and end - start < 10:
        return None
    residual = patch[:, ~vertical]
    if residual.sum() < 15:
        return len(groups) if 1 <= len(groups) <= 3 else None
    if end - start < 10 or residual.sum() < 40:
        return None
    if len(groups) == 0:
        return 5
    if len(groups) == 1:
        return 4 if groups[0] < 5 else 6
    if len(groups) == 2 and groups[0] >= 6:
        return 7
    return None


def check_quest(a, kind, level):
    name = clean(word(a[64:110, 279:695]))
    if "冠位钻研战" not in name or not any(c in name for c in CLASSES[kind]):
        raise ValueError("unverified class: " + name)
    actual = roman_title(a)
    if actual != level:
        raise ValueError(f"wrong stage: {name}, shape={actual}, expected={level}")
    ap = word(a[194:226, 540:590])
    cost = word(a[258:290, 592:649])
    stock = word(a[287:317, 592:648])
    if ap != "40" or cost != "1" or not re.fullmatch("[1-9]", stock):
        raise ValueError(f"cost or stock mismatch: AP={ap} pods={cost}, stock={stock}")
    return int(stock)


def list_rows(a, kind):
    if not same(a, "live", (736, 4, 208, 56), 24):
        return []
    # The 通关次数 glyph is present on unlocked cards, not on locked ones.
    ref = dev.read("q3")[174:195, 725:805]
    scores = cv2.matchTemplate(a[73:508, 713:817], ref, cv2.TM_CCOEFF_NORMED)
    rows = []
    for _ in range(5):
        _, v, _, (_, pos) = cv2.minMaxLoc(scores)
        if v < 0.80:
            break
        scores[max(0, pos - 64) : pos + 65] = -1
        y = pos + 73 - 32
        if not 85 <= y <= 453:
            continue
        title = clean(word(a[y - 14 : y + 12, 564:785]))
        if "冠位钻研战" not in title or not any(c in title for c in CLASSES[kind]):
            continue
        if clean(word(a[y + 43 : y + 72, 578:647])) != "AP40":
            continue
        count = word(a[y + 46 : y + 75, 788:827])
        if count in ("O", "o"):
            count = "0"
        if not re.fullmatch(r"\d+", count):
            continue
        rows.append((y, title, int(count)))
    return sorted(rows)


def classify(a):
    if all(
        same(a, "defeat", box, 23)
        for box in ((426, 72, 110, 43), (432, 287, 98, 37), (378, 340, 204, 41))
    ) or all(same(a, "defeat", (x - 55, 223, 110, 36), 18) for x in (247, 483, 717)):
        return "defeat"
    s = state(a)
    if s == "unknown" and same(a, "live", (736, 4, 208, 56), 24):
        return "list"
    return s


def disconnect():
    if dev.video:
        dev.video.close()
        dev.video = None
        dev.last_guard = 0


def exited(pid):
    if not pid:
        return False
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    k.OpenProcess.restype = ctypes.c_void_p
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = k.OpenProcess(0x100000, False, pid)
    if not handle:
        return ctypes.get_last_error() == 87
    try:
        return k.WaitForSingleObject(handle, 0) == 0
    finally:
        k.CloseHandle(handle)


@contextlib.contextmanager
def ownership():
    with (JOBS / "grand-chain.lock").open("a+b") as f:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def check_stop():
    if STOP.exists():
        raise InterruptedError("tc.stop")


def verify_recipe(bridge, kind, key):
    _, digest, info = bridge._read_recipe(key)
    bridge._check_grand(
        {
            "source": "grand",
            "region": {"assassin": "杀", "archer": "弓", "lancer": "枪"}[kind],
        },
        info,
    )
    return digest


def restriction_retry(job, already_retried):
    if (
        already_retried
        or job.get("status") != "blocked"
        or job.get("starts") != 0
        or job.get("wins") != 0
    ):
        return False
    if job.get("scene") not in ("执行手动编队检查", "执行自动编队"):
        return False
    if not re.fullmatch(r"[0-9a-f]{16}", job.get("run_id", "")):
        return False
    path = JOBS / (job["run_id"] + ".log")
    if not path.exists():
        return False
    with path.open("rb") as handle:
        handle.seek(max(0, path.stat().st_size - 32768))
        return b"not_on_formation_page:" in handle.read()


def checked_restriction(a, kind):
    return (
        classify(a) == "restrict"
        and word(a[49:96, 399:565]) == "编制限制"
        and word(a[431:470, 405:551]) == "关闭"
        and any(c in word(a[249:289, 311:638]) for c in CLASSES[kind])
    )


class Chain:
    def __init__(self, args):
        self.args = args
        self.file = JOBS / ("chain-" + args.id + ".json")
        self.logfile = self.file.with_suffix(".jsonl")
        self.todo = levels(args.kind, args.from_stage, args.through, args.seven_done)
        cfg = dict(
            kind=args.kind,
            recipe=args.recipe,
            todo=self.todo,
            gold=args.gold,
            formation=args.formation,
            seven_done=args.seven_done,
            auto_first=args.auto_first,
            equip=args.equip,
        )
        if args.resume:
            self.record = json.loads(self.file.read_text(encoding="utf8"))
            # Old checkpoints were always equip=False and used a fixed formation.
            self.record["config"].setdefault("auto_first", False)
            self.record["config"].setdefault("equip", False)
            if self.record["config"] != cfg:
                raise ValueError("resume arguments changed; keep original budgets")
            if args.at_ready and not self.record["run_id"]:
                self.record["ready"] = True
        else:
            if self.file.exists():
                raise ValueError("existing id; use --resume")
            self.record = dict(
                config=cfg,
                wins=0,
                attempt=0,
                gold_used=0,
                run_id="",
                settling=args.after_win,
                ready=args.at_ready,
                verified=False,
                selected=False,
            )

    def note(self, event, **extra):
        self.record.update(event=event, updated=time.time())
        commit(self.file, self.record)
        line = dict(
            time=time.strftime("%F %T"),
            event=event,
            wins=self.record["wins"],
            gold_used=self.record["gold_used"],
            run_id=self.record["run_id"],
            **extra,
        )
        with self.logfile.open("a", encoding="utf8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        print(line, flush=True)

    def ready(self, level):
        r = self.record
        last = None
        repeat = 0
        tries = 0
        last_unknown = 0
        for _ in range(80):
            check_stop()
            a = dev.cap()
            s = classify(a)
            if s != last:
                self.note("screen", screen=s, target=level)
                last = s
                repeat = 0
            else:
                repeat += 1
            if s == "defeat":
                raise ValueError("defeat: no revive/retreat")
            if r.get("restriction_pending"):
                if not checked_restriction(a, self.args.kind):
                    raise ValueError(
                        "not_on_formation_page but no verified class popup"
                    )
                r.update(restriction_pending=False, party_only=True, ready=True)
                self.note("close verified restriction")
                dev.tap(480, 450, 1.6)
                continue
            if r.get("party_only") and s != "party":
                raise ValueError("not on party page after restriction")
            if s == "unknown":
                if not repeat:
                    last_unknown = time.monotonic()
                if time.monotonic() - last_unknown > 27:
                    raise ValueError("unknown screen")
                time.sleep(0.7)
                continue
            if s == "no_pods":
                if r["settling"]:
                    dev.tap(480, 424, 2)
                if level is None:
                    return False
                raise ValueError("no pods")
            if (
                s
                in ("bond", "exp", "drop", "reward", "card", "card2", "list3", "repeat")
                and r["settling"]
            ):
                if repeat >= 4:
                    raise ValueError("stuck settlement " + s)
                if s == "repeat":
                    dev.tap(330, 440, 2)
                elif s == "drop":
                    dev.tap(850, 480, 2)
                else:
                    dev.tap(480, 477, 1.75)
                continue
            if s == "list":
                r.update(settling=False, ready=False, verified=False, selected=False)
                if level is None:
                    return False
                rows = list_rows(a, self.args.kind)
                expected = (
                    self.args.seven_done + self.todo[: r["wins"]].count(7)
                    if level == 7
                    else 0
                )
                targets = [row for row in rows if row[2] == expected]
                if expected and targets:
                    targets = [
                        row for row in targets if row[1].endswith(("V", "VI", "VII"))
                    ]
                if level == 7 and len(targets) != 1:
                    raise ValueError(
                        f"cannot verify VII clear count {expected}: {rows}"
                    )
                if len(targets) != 1:
                    if tries >= 3:
                        raise ValueError(f"cannot verify next unlocked row: {rows}")
                    tries += 1
                    if tries > 1:
                        if not rows:
                            raise ValueError("no verified class rows")
                        dev.guard()
                        dev.video.swipe(920, 567, 343, 0.6)
                    time.sleep(1)
                    continue
                y, title, n = targets[0]
                if level == 7:
                    # A second, narrower digit crop must agree. Never infer a
                    # pending repeat from a missing, partial or non-numeric label.
                    check = word(a[y + 46 : y + 75, 799:827])
                    if check != str(expected):
                        raise ValueError(f"ambiguous VII clear count: {n} vs {check!r}")
                if repeat >= 2:
                    raise ValueError("quest selection did not transition")
                r["selected"] = True
                r["clear_count"] = n
                self.note("select", title=title, completed=n)
                dev.tap(667, y + 24, 1.15)
                continue
            if not level:
                raise ValueError("unexpected final scene " + s)
            if s in ("need_ap", "confirm"):
                if repeat > 0:
                    raise ValueError("no confirmation transition")
                stock = check_quest(a, self.args.kind, level)
                if not r.get("selected"):
                    if r["settling"]:
                        raise ValueError("unexpected confirm after settlement")
                    self.note("return to verify clear count")
                    dev.tap(331, 424, 1.15)
                    continue
                if s == "need_ap" and r["gold_used"] >= self.args.gold:
                    raise ValueError("gold limit")
                # Only batch repeat runs after the first clear. Never assume AP or refill a native job.
                prior = self.args.seven_done + self.todo[: r["wins"]].count(7)
                if level == 7 and r.get("clear_count") != prior:
                    raise ValueError("VII needs a fresh list check")
                r["batch"] = 1
                if level == 7 and s == "confirm":
                    r["batch"] = seven_batch(
                        prior, r["clear_count"], stock, word(a[219:254, 481:587])
                    )
                    if self.args.auto_first and not r["wins"]:
                        r["batch"] = 1
                r["verified"] = True
                self.note("quest checked", level=level, pods=stock, screen=s)
                dev.tap(631, 425, 2.8 if s == "confirm" else 1.15)
                continue
            if s in ("fruit", "gold") and r["verified"]:
                if r["gold_used"] >= self.args.gold or repeat > 0:
                    raise ValueError("gold limit or repeated dialog")
                if s == "fruit":
                    if (
                        clean(word(a[200:239, 332:438])).replace("黃", "黄")
                        != "黄金果实"
                    ):
                        raise ValueError("not gold row")
                    dev.tap(476, 254, 0.9)
                else:
                    if (
                        clean(word(a[141:181, 338:618])).replace("黃", "黄")
                        != "消耗1个黄金果实"
                    ):
                        raise ValueError("not gold confirmation")
                    r["gold_used"] += 1
                    self.note("gold reserved")
                    dev.tap(632, 423, 2.5)
                continue
            if s in ("support", "party", "restrict") and (r["verified"] or r["ready"]):
                if level == 7:
                    prior = self.args.seven_done + self.todo[: r["wins"]].count(7)
                    if prior and (not r["verified"] or r.get("clear_count") != prior):
                        raise ValueError("VII repeats require a verified list count")
                if s == "restrict":
                    if repeat or not checked_restriction(a, self.args.kind):
                        raise ValueError("restriction dialog unchanged or unverified")
                    dev.tap(480, 450, 1.2)
                    continue
                return True
            raise ValueError("unverified entry: " + s)
        raise TimeoutError("navigation timed out")

    def monitor(self, server):
        r = self.record
        end = time.monotonic() + 650 + 810 * r.get("batch", 1)
        previous = None
        while True:
            j = server.get_run(r["run_id"])
            if j.get("scene") != previous:
                previous = j.get("scene")
                self.note("worker", scene=previous)
            if not server.busy(j):
                if not exited(j.get("pid")):
                    if time.time() - j["updated"] > 20:
                        raise RuntimeError("cannot verify worker exit")
                else:
                    break
            if time.monotonic() > end:
                server.stop_run(r["run_id"])
                raise TimeoutError("worker timed out; requested stop")
            time.sleep(0.9)
        if j.get("wins") and 0 < j["wins"] <= r.get("batch", 1):
            r["wins"] += j["wins"]
            r.update(
                settling=True,
                verified=False,
                ready=False,
                run_id="",
                selected=False,
                batch=1,
                restriction_attempted=False,
                party_only=False,
            )
            self.note("won", worker_status=j["status"], reason=j.get("reason"))
            if STOP.exists() or j["status"] in ("interrupted", "stopped"):
                raise InterruptedError("worker stopped")
            if j["wins"] != j["count"]:
                raise RuntimeError("partial repeat batch; check screen before resume")
        else:
            if restriction_retry(j, r.get("restriction_attempted", False)):
                r.update(
                    run_id="", restriction_attempted=True, restriction_pending=True
                )
                self.note("verify restrict for single retry", failed_run=j["run_id"])
                return
            r.update(
                run_id="",
                ready=False,
                verified=False,
                selected=False,
                batch=1,
                party_only=False,
            )
            self.note("worker stopped", reason=j.get("reason"))
            raise RuntimeError(j.get("reason", "no confirmed victory"))

    def run(self):
        import server
        import battle_bridge

        r = self.record
        self.note("start")
        while True:
            if r["run_id"]:
                self.monitor(server)
            check_stop()
            target = self.todo[r["wins"]] if r["wins"] < len(self.todo) else None
            if not target and not r["settling"]:
                self.note("complete")
                return
            if target:
                digest = verify_recipe(battle_bridge, self.args.kind, self.args.recipe)
                if r.setdefault("digest", digest) != digest:
                    raise ValueError("recipe changed; stop to inspect")
            with server.lock():
                current = server.current()
                if (
                    server.busy(current)
                    or current.get("pid")
                    and not exited(current["pid"])
                ):
                    raise RuntimeError("another worker owns the device")
                try:
                    ready = self.ready(target)
                except Exception:
                    if dev.video and not STOP.exists():
                        with contextlib.suppress(Exception):
                            cv2.imwrite(
                                str(self.file.with_suffix(".jpg")), dev.cap(), [1, 84]
                            )
                    raise
                finally:
                    disconnect()
            if not ready:
                self.note("complete")
                return
            check_stop()
            options = formation_options(self.args, r["wins"])
            ticket = battle_bridge.preview_battle(
                self.args.recipe,
                count=r.get("batch", 1),
                source="direct",
                **options,
            )
            if ticket["digest"] != r["digest"]:
                raise ValueError("recipe changed during navigation")
            r["attempt"] += 1
            request = "grand-chain:" + self.args.id + ":" + str(r["attempt"])
            r["run_id"] = hashlib.sha256(request.encode()).hexdigest()[:16]
            self.note("dispatch", level=target, plan_id=ticket["plan_id"], **options)
            result = server.start_run(ticket["plan_id"], request)
            if result["run_id"] != r["run_id"]:
                raise RuntimeError("unexpected run id")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("kind", choices=("assassin", "archer", "lancer"))
    p.add_argument("--from-stage", type=int, required=True)
    p.add_argument("--through", type=int, default=6)
    p.add_argument("--seven-done", type=int, default=0)
    p.add_argument("--gold", type=int, choices=range(5), default=0)
    p.add_argument("--formation", choices=("auto", "manual"), default="manual")
    p.add_argument(
        "--equip",
        action="store_true",
        help="Set ordinary CEs during automatic formation only",
    )
    p.add_argument(
        "--auto-first",
        action="store_true",
        help="Override --formation: auto for the first win, then manual",
    )
    p.add_argument("--recipe")
    p.add_argument("--id", required=True)
    p.add_argument("--at-ready", action="store_true")
    p.add_argument("--after-win", action="store_true")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--run", action="store_true")
    a = p.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,52}", a.id):
        p.error("unsafe id")
    a.recipe = a.recipe or "preset/grand_" + a.kind + ".json"
    with ownership():
        c = Chain(a)
        if not a.run:
            print(c.record)
            return
        try:
            c.run()
        except Exception as exc:
            c.note("blocked", reason=str(exc))
            raise


if __name__ == "__main__":
    main()
