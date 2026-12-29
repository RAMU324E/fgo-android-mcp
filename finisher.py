from tc_loop import same, state
from tc_run import tap, cap, log
import cv2
import numpy as np
import time
from tc_ocr import word


def pct(a, x):
    s = (
        word(a[487:513, x - 41 : x + 33])
        .replace("10.0%", "100%")
        .replace(".", "")
        .strip("%")
    )
    return int(s) if s.isdigit() and int(s) <= 300 else 0


def chain(a):
    if state(a) != "battle" or not same(a, "t6", (398, 9, 145, 22), 32):
        raise RuntimeError("not caster")
    merlin = same(a, "t73a", (65, 520, 150, 19), 17)
    for x in (55, 182, 120, 418, 597, 662) if merlin else (418, 182, 597, 662):
        if a[418:452, x - 20 : x + 20].mean() >= 112:
            tap(x, 434, 0.68)
            if x in (597, 662) or (merlin and x == 182):
                tap(479, 266, 3.1)
            else:
                time.sleep(2.45)
            for _ in range(18):
                time.sleep(0.3)
                a = cap()
                if same(a, "t73", (377, 120, 207, 51), 15):
                    tap(480, 265, 3)
                if state(a) == "battle":
                    break
            if state(a) != "battle":
                raise RuntimeError("skill not finished")
    p = [pct(a, x) for x in (195, 433, 674)]
    log("charges", p)
    tap(851, 445, 1.32)
    a = cap("finishcards")
    if state(a) == "battle" or not same(a, "hand", (810, 22, 80, 52), 30):
        raise RuntimeError("check cards")
    moves = [((301, 480, 660)[i], 148) for i in (2, 0, 1) if p[i] >= 100]
    score = []
    for x in (95, 287, 480, 673, 866):
        h = cv2.cvtColor(a[356:427, x - 66 : x + 66], cv2.COLOR_BGR2HSV)

        def ratio(lo, hi):
            return np.mean((h[:, :, 0] >= lo) & (h[:, :, 0] <= hi) & (h[:, :, 1] > 100))

        score.append(
            (round(float(ratio(97, 134) * 3 + ratio(0, 9) + ratio(167, 179)), 3), x)
        )
    moves.extend((x, 360) for _, x in sorted(score, reverse=True))
    log("chain", moves[:3])
    for x, y in moves[:3]:
        tap(x, y, 0.32)
