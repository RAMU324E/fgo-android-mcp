from tc_loop import same, locate, state
from tc_run import guard, cap, tap, log
import time
import tc_run


def candidate(a):
    for base in ["top4", "friends"]:
        y0 = 150 if base == "top4" else 0
        for y in (0, 150, 300):
            rect = (342, 143 + y, 544, min(540, 293 + y))
            if rect[3] - rect[1] < 26:
                continue
            pt = locate(a, base, (358, 397 - y0, 182, 22), rect, 0.89)
            if not pt:
                continue
            x, cy = pt
            if cy < 239 or cy > 506:
                continue

            def ok(u, v, w, h, th):
                k = cy - 397
                return locate(
                    a,
                    base,
                    (u, v - y0, w, h),
                    (u - 5, v + k - 4, u + w + 5, v + k + h + 4),
                    th,
                )

            if (
                all(
                    ok(*b)
                    for b in [(617, 397, 102, 28, 0.80), (528, 398, 11, 21, 0.79)]
                )
                and (
                    ok(71, 301, 78, 22, 0.8)
                    or locate(
                        a, "top4", (71, 151, 78, 22), (64, cy - 101, 158, cy - 68), 0.84
                    )
                )
                and (
                    ok(164, 320, 112, 42, 0.82)
                    or locate(
                        a,
                        "top4",
                        (164, 170, 112, 42),
                        (155, cy - 83, 284, cy - 29),
                        0.83,
                    )
                )
            ):
                return cy - 27


def choose(a):
    if same(a, "s7b", (265, 213, 435, 79), 14):
        tap(480, 423, 1)
    for _ in range(2):
        tc_run.video.swipe(690, 202, 654, 0.24)
    time.sleep(0.55)
    a = cap()
    for d in range(50):
        y = candidate(a)
        if y:
            log("selected NP5 Aesc", y)
            tap(472, y, 3.3)
            return True
        if d < 2:
            time.sleep(0.9)
        elif d % 5 == 3:
            tap(697, 99, 0.85)
            a = cap()
            if same(a, "s7b", (265, 213, 435, 79), 14):
                tap(480, 423, 5.5)
                a = cap()
                continue
            if not same(a, "refresh", (263, 218, 445, 64), 14):
                return False
            tap(629, 423, 5.4)
        else:
            guard()
            tc_run.video.swipe(740, 598, 302)
            time.sleep(0.6)
        a = cap()
        if state(a) != "support":
            time.sleep(1.8)
            a = cap()
            if state(a) != "support":
                return False
    return False
