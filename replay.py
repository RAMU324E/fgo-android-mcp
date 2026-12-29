"""Offline regression check: no Android calls. Compare 42 archived pages to audited counts."""

from settings import MAA
from catalog import materials
from operations import items
from tc_loop import state, read
from tc_farm import candidate
import cv2
import numpy as np
from collections import defaultdict


def regression():
    for n, s in {
        "friends": "support",
        "party2": "party",
        "seven": "list",
        "ap2": "need_ap",
        "fruit": "fruit",
        "gold": "gold",
        "repeat": "repeat",
        "t6": "battle",
        "exp": "exp",
        "after7": "bond",
        "drop": "drop",
        "mclevel": "exp",
        "refresh": "refresh",
        "support": "confirm",
    }.items():
        assert state(read(n)) == s, (n, state(read(n)))
    assert candidate(read("friends")) and candidate(read("top4"))
    assert not candidate(read("sup4"))


def archive():
    data = defaultdict(set)
    for p in sorted(
        (MAA.parent / "inventory_screenshots/2026-12-27_2057").glob("*.png")
    ):
        a = cv2.imdecode(np.fromfile(p, np.uint8), 1)
        if a.shape[:2] != (1440, 3200):
            continue
        try:
            for k, v in items(
                cv2.resize(a[:, 372:2932], (960, 540), interpolation=cv2.INTER_AREA)
            ):
                data[k].add(v)
        except ValueError:
            print("not recognized", p.name)
    known = materials()
    ok = [k for k, v in known.items() if data.get(k) == {v}]
    bad = [(k, data[k], v) for k, v in known.items() if k in data and data[k] != {v}]
    print(
        "matched",
        len(ok),
        "of",
        len(known),
        "wrong",
        bad,
        "missing",
        [k for k in known if k not in data],
    )
    print("review", [k for k in data if k not in known][:50])


if __name__ == "__main__":
    regression()
    archive()
