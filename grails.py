"""Bounded 90→100 loop. Require the selected servant, exact levels and Grail prompt."""

import time
import sys
import tc_run as dev
from tc_ocr import lines
from tc_loop import same
from settings import ROOT

NAMES = {
    "604200": "光之高扬斯卡娅",
    "200200": "吉尔伽美什",
    "304800": "妖精骑士兰斯洛特",
}


def inspect(a):
    return [(x, y, s.replace(" ", "")) for x, y, s in lines(a)]


def matches(d, name):
    if any(s == name and x < 283 and 445 < y < 495 for x, y, s in d):
        return True
    # Third ascension may display the true name independently of battle form.
    return (
        name == NAMES["304800"]
        and any(s == "梅柳齐娜" and 90 < x < 215 and 468 < y < 490 for x, y, s in d)
        and any(s in ("Lancer", "ancer", "枪兵") and 85 < x < 220 and 447 < y < 468 for x, y, s in d)
    )


def find(pattern, seconds=12):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        a = dev.cap()
        d = inspect(a)
        if pattern(d):
            return a, d
        time.sleep(0.45)
    raise ValueError([s for x, y, s in d if x < 300 or y < 178 or y > 412][:20])


def execute(job, emit):
    import native
    from engine import wait

    t, r, c = native.setup()
    sid = job["servant"]
    name = NAMES[sid]
    first = job["start_level"]
    target = job["target_level"]
    if first not in range(90, 100, 2) or target not in range(first + 2, 101, 2):
        raise ValueError("level range")
    for lv in range(first, target, 2):
        cur = f"{lv}/{lv}"
        nxt = f"{lv}/{lv + 2}"

        def at(d, label, level):
            return (
                matches(d, name)
                and any(s == label and x > 756 and y < 57 for x, y, s in d)
                and any(level in s and 270 < x < 515 for x, y, s in d)
            )

        a, d = find(
            lambda d: at(d, "从者强化", cur)
            or at(d, "圣杯转临", cur)
            or at(d, "圣杯转临", nxt)
            or at(d, "从者强化", nxt)
        )
        if at(d, "从者强化", cur):
            dev.tap(789, 419, 1.3)
            a, d = find(lambda d: at(d, "圣杯转临", cur))
        if at(d, "圣杯转临", cur):
            if not any(nxt in s and x > 546 for x, y, s in d):
                raise ValueError("cap mismatch")
            dev.tap(855, 502, 0.82)
            a, d = find(lambda d: any("圣杯转临所需道具" in s for _, _, s in d))
            if (
                not same(a, "gconfirm", (388, 383, 182, 29), 16)
                or not same(a, "gconfirm", (556, 425, 142, 32), 16)
                or not same(a, "gconfirm", (493, 246, 61, 24), 15)
            ):
                raise ValueError("check grail")
            emit("grail " + str(lv + 2), a)
            dev.tap(630, 441, 3.5)
            for _ in range(29):
                a = dev.cap()
                d = inspect(a)
                if at(d, "圣杯转临", nxt):
                    break
                if any("上限突破" in s or "点击游戏" in s for _, _, s in d):
                    dev.tap(480, 312, 0.7)
                time.sleep(0.47)
            else:
                raise ValueError("check cap after grail")
        if at(d, "圣杯转临", nxt):
            dev.tap(792, 214, 1.55)
            a, d = find(lambda d: at(d, "从者强化", nxt))
        emit("level " + str(lv + 2), a)
        node = "执行强化从者"
        op = t.post_task(
            node,
            {
                node: {
                    "attach": {
                        "target_level": lv + 2,
                        "use_current_servant": True,
                        "tidy_giftbox": False,
                    },
                    "next": [],
                    "on_error": [],
                }
            },
        )
        try:
            for _ in range(230):
                if op.done:
                    break
                wait(0.5)
        finally:
            if not op.done:
                t.post_stop().wait()
        if not op.succeeded:
            raise RuntimeError("Maa enhancement failed")
        a, d = find(lambda d: at(d, "从者强化", f"{lv + 2}/{lv + 2}"))
        job.update(verified_level=lv + 2)
        emit("verified " + str(lv + 2), a)


if __name__ == "__main__":
    import cv2

    def log(s, a):
        dev.log(s)
        cv2.imwrite(str(ROOT / "field.png"), a)

    execute(
        {"servant": sys.argv[1], "start_level": int(sys.argv[2]), "target_level": 100},
        log,
    )
