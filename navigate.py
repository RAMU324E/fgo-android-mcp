"""Named non-spending destinations only; no raw tap or shell MCP."""

import time
from tc_run import cap, tap
from tc_ocr import lines
from tc_loop import state
from typing import Literal


def texts(a):
    return [(x, y, s) for x, y, s in lines(a) if len(s) >= 2]


def until(words, region, seconds=12):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        a = cap()
        left, t, r, b = region
        found = [
            (x, y, s)
            for x, y, s in texts(a)
            if left < x < r and t < y < b and s in words
        ]
        if len(found) == 1:
            return found[0]
        time.sleep(0.35)
    raise ValueError("destination not identified: " + str(words))


def navigate(destination: Literal["终端", "编队", "强化", "商店", "个人空间"]):
    """Open a named main menu destination. Stops on ambiguity. No confirm buttons."""
    a = cap()
    if state(a) in [
        "battle",
        "confirm",
        "party",
        "restrict",
        "support",
        "drop",
        "repeat",
        "need_ap",
        "fruit",
        "gold",
    ]:
        raise ValueError("unsafe to navigate")
    if not any(s == destination and y > 452 for x, y, s in texts(a)):
        x, y, _ = until(["菜单"], (810, 446, 958, 537), 3)
        tap(x, y, 0.95)
    x, y, _ = until([destination], (12, 452, 949, 519), 3)
    tap(x, y, 1.5)
    for i in range(20):
        a = cap()
        if a.mean() > 32 and len(texts(a)) >= 4:
            break
        time.sleep(0.5)
    return {"selected": destination, "visible": texts(a)[:20]}
