"""One worker owns the entire video/control session for a batch."""

import json
import time
import os
from settings import ROOT, plan
from tc_loop import state, same, locate
from tc_run import cap, tap, guard
from tc_farm import choose
from finisher import chain
from tc_ocr import word


def commit(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    os.replace(tmp, path)


def wait(seconds):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if (ROOT / "tc.stop").exists():
            raise InterruptedError("stop")
        time.sleep(0.1)


def battle(a):
    seq, np_order = plan()
    if (
        state(a) != "battle"
        or not same(a, "battle5", (46, 12, 79, 18), 28)
        or not same(a, "battle5", (415, 12, 127, 17), 29)
    ):
        raise ValueError("not Solomon and Logres")
    if not same(a, "battle5", (114, 490, 316, 22), 28):
        raise ValueError("check starting charge")
    for slot, skill, target in seq:
        guard()
        if slot:
            tap(
                ((55, 120, 182), (294, 358, 418), (532, 597, 662))[slot - 1][skill - 1],
                433,
                3.05,
            )
        else:
            tap(896, 231, 0.55)
            tap(750, 231, 0.65)
            tap(480, 265, 3.15)
    a = cap()
    if state(a) != "battle" or not same(a, "before", (68, 481, 365, 21), 24):
        raise ValueError("check NP")
    tap(853, 440, 1.4)
    if not same(cap(), "cards", (241, 90, 114, 93), 43):
        raise ValueError("hand mismatch")
    for slot in np_order:
        tap([306, 479, 657][slot - 1], 150, 0.32)
    tap(95, 345, 0.32)


def quest(a, mode):
    if state(a) != "list":
        raise ValueError("not caster list")
    if mode == "repeat7":
        if (
            not same(a, "seven", (471, 111, 310, 95), 22)
            or not same(a, "seven", (470, 262, 400, 77), 13)
            or not same(a, "seven", (820, 157, 83, 62), 20)
        ):
            raise ValueError("VII repeat row not verified")
        return 676, 169
    pt = locate(a, "q3", (487, 121, 68, 68), (460, 70, 590, 486), 0.90)
    if pt:
        _, y = pt
        if locate(
            a, "q3", (579, 183, 132, 29), (552, y + 42, 770, y + 105), 0.88
        ) and locate(a, "q3", (481, 195, 84, 21), (460, y + 59, 592, y + 108), 0.88):
            return 676, y + 42
    raise ValueError("no new open caster row")


def execute(job, emit):
    fired = False
    started = job["mode"] == "turn"
    last = None
    deadline = 0
    previous = ""
    retries = 0
    while True:
        a = cap()
        s = state(a)
        if s != previous:
            previous = s
            emit(s, a)
        if s == "unknown":
            if not deadline:
                deadline = time.monotonic() + (105 if started else 38)
            if time.monotonic() > deadline:
                raise TimeoutError("unrecognized scene")
            wait(0.45)
            continue
        deadline = 0
        retries = retries + 1 if last == s else 0
        if retries > 3 or (
            retries
            and s not in ("battle", "bond", "exp", "card", "card2", "list3", "reward")
        ):
            raise RuntimeError("transition failed: " + s)
        last = s
        if job["mode"] == "turn" and s not in (
            "battle",
            "bond",
            "exp",
            "drop",
            "repeat",
            "list",
            "reward",
            "card",
            "card2",
            "list3",
        ):
            raise ValueError("turn mode cannot start another quest")
        if s == "no_pods":
            tap(480, 424, 2)
            if job["wins"] >= job["count"]:
                return
            raise ValueError("out of pods")
        if s == "list":
            if job["wins"] >= job["count"] or job["mode"] == "turn":
                return
            tap(*quest(a, job["mode"]), 0.85)
        elif s == "repeat":
            if job["wins"] >= job["count"]:
                tap(330, 440, 2)
                return
            if job["mode"] == "turn":
                tap(330, 440, 2)
                return
            if job["mode"] != "repeat7":
                raise ValueError("check repeat")
            tap(630, 440, 2.8)
        elif s == "need_ap":
            if not job["gold_left"]:
                raise RuntimeError("AP limit")
            tap(631, 425, 0.9)
        elif (
            s == "fruit" and job["gold_left"] and "金果实" in word(a[200:239, 332:438])
        ):
            tap(476, 254, 0.8)
        elif (
            s == "gold" and job["gold_left"] and "黄金果实" in word(a[141:181, 338:618])
        ):
            job["gold_left"] -= 1
            emit("gold committed", a)
            tap(632, 423, 2.3)
        elif s == "confirm":
            if job["wins"] >= job["count"] or "冠位钻研战" not in word(
                a[64:110, 302:676]
            ):
                raise ValueError("check quest")
            tap(631, 425, 2.7)
        elif s == "support":
            if job["wins"] >= job["count"]:
                return
            if not choose(a):
                raise ValueError("support unavailable")
            started = True
        elif s == "restrict":
            tap(478, 450, 1)
        elif s == "party":
            wait(0.8)
            a = cap()
            if state(a) == "restrict":
                tap(478, 450, 1.2)
                a = cap()
            if state(a) != "party" or not all(
                same(a, "party2", b, 30)
                for b in [
                    (36, 128, 106, 113),
                    (331, 124, 110, 131),
                    (199, 401, 96, 39),
                    (48, 330, 86, 62),
                ]
            ):
                raise ValueError("party mismatch")
            if job["starts"] >= job["count"]:
                raise ValueError("limit reached")
            job["starts"] += 1
            emit("enter", a)
            tap(874, 500, 0.5)
            started = True
            wait(6)
        elif s == "battle" and started and not fired:
            battle(a)
            fired = True
            emit("double NP", cap())
            wait(30)
        elif s == "battle" and started and fired:
            job["extra"] = job.get("extra", 0) + 1
            if job["extra"] > job["count"] * 6:
                raise ValueError("turn limit")
            chain(a)
            last = None
            wait(14)
        elif s in ("bond", "exp"):
            tap(480, 485, 1.65)
        elif s == "drop":
            job["wins"] += 1
            started = fired = False
            emit("victory", a)
            tap(851, 480, 2)
        elif s in ("reward", "card", "card2", "list3"):
            tap(480, 472, 1.35)
        else:
            raise ValueError("review: " + s)
