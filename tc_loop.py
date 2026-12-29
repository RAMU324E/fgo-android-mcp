from tc_run import read, ready, diff
import cv2

from functools import lru_cache


@lru_cache(None)
def ref(n):
    return read(n)


def same(a, n, box, th=22):
    return diff(a, ref(n), *box) < th


def locate(a, n, box, rect=(0, 0, 960, 540), th=0.85):
    x, y, w, h = box
    left, t, r, b = rect
    _, m, _, (u, v) = cv2.minMaxLoc(
        cv2.matchTemplate(
            a[t:b, left:r], ref(n)[y : y + h, x : x + w], cv2.TM_CCOEFF_NORMED
        )
    )
    return (u + left, v + t) if m >= th else None


def state(a):
    if same(a, "nopods", (316, 175, 320, 119), 13) and same(
        a, "nopods", (394, 401, 170, 40), 16
    ):
        return "no_pods"

    if same(a, "repeat", (319, 62, 330, 102), 15) and same(
        a, "repeat", (545, 420, 180, 37), 19
    ):
        return "repeat"
    if same(a, "mclevel", (573, 92, 132, 37), 14) and same(
        a, "mclevel", (548, 179, 156, 46), 18
    ):
        return "exp"
    for n in ("card2", "list3"):
        if same(a, n, (360, 58, 238, 308), 32):
            return n
    if same(a, "ap2", (290, 136, 353, 49), 12) and same(
        a, "ap2", (533, 405, 191, 39), 12
    ):
        return "need_ap"
    if same(a, "gold", (343, 140, 269, 89), 10) and same(
        a, "gold", (570, 407, 130, 33), 12
    ):
        return "gold"
    if same(a, "fruit", (314, 205, 308, 68), 13) and same(
        a, "fruit", (305, 91, 135, 41), 14
    ):
        return "fruit"
    if same(a, "refresh", (263, 218, 445, 64), 14):
        return "refresh"
    if same(a, "support", (292, 128, 360, 60), 12) and same(
        a, "support", (553, 407, 154, 34), 10
    ):
        return "confirm"
    if same(a, "party", (388, 50, 174, 51), 13) and same(
        a, "party", (413, 435, 130, 31), 15
    ):
        return "restrict"
    if same(a, "party2", (845, 4, 100, 44), 20) and same(
        a, "party2", (821, 481, 112, 44), 20
    ):
        return "party"
    if same(a, "friends", (777, 5, 160, 48), 16) and same(
        a, "friends", (220, 70, 421, 48), 17
    ):
        return "support"
    if same(a, "live", (736, 4, 208, 56), 17) and same(
        a, "live", (70, 97, 300, 255), 18
    ):
        return "list"
    if same(a, "after7", (54, 114, 242, 42), 15) and same(
        a, "after7", (88, 190, 98, 102), 16
    ):
        return "bond"
    if same(a, "exp", (395, 21, 164, 50), 17) and same(
        a, "exp", (481, 132, 163, 48), 16
    ):
        return "exp"
    if same(a, "drop", (45, 18, 286, 44), 22) and same(
        a, "drop", (807, 458, 136, 38), 24
    ):
        return "drop"
    if same(a, "reward", (114, 46, 319, 96), 24) and same(
        a, "reward", (342, 430, 255, 25), 30
    ):
        return "reward"
    if same(a, "q2", (349, 38, 250, 370), 20):
        return "card"
    if ready(a) and same(a, "ready", (770, 396, 134, 110), 36):
        return "battle"
    return "unknown"
