"""Green prisms only. Select quantity on the game's own bounded selector."""

import time
import re
import tc_run as device
from tc_run import cap, tap, guard
from tc_loop import same
from tc_ocr import lines, word
from navigate import navigate, until


def purchase(qty, emit):
    if not 1 <= qty <= 9:
        raise ValueError("quantity")
    a = cap()
    if not same(a, "shop", (677, 350, 185, 42), 15):
        navigate("商店")
    x, y, _ = until(["魔力棱镜交换"], (557, 121, 930, 473))
    tap(x, y, 2.2)
    for _ in range(14):
        a = cap()
        if not same(a, "prism", (26, 418, 280, 96), 20):
            raise ValueError("not the green shop")
        target = [
            (x, y)
            for x, y, s in lines(a)
            if s == "风暴罐" and 535 < x < 775 and 80 < y < 423
        ]
        if target:
            x, y = target[0]
            tap(x + 38, y + 22, 0.85)
            break
        guard()
        device.video.swipe(886, 548, 176, 0.52)
        time.sleep(0.7)
    else:
        raise ValueError("pods missing")
    a = cap()
    if (
        word(a[75:112, 325:499]) != "风暴罐"
        or word(a[159:198, 674:723]) != "10"
        or word(a[343:377, 649:713]) != "1个"
    ):
        raise ValueError("check unit price")
    for _ in range(qty - 1):
        tap(684, 247, 0.17)
    time.sleep(0.45)
    a = cap()
    if not (
        word(a[75:112, 325:499]) == "风暴罐"
        and word(a[159:198, 674:723]) == "10"
        and word(a[343:377, 649:713]) == str(qty) + "个"
        and "魔力棱镜" in word(a[285:321, 230:417])
        and same(a, "buy7", (538, 431, 137, 43), 16)
    ):
        raise ValueError("quantity or currency mismatch")
    emit("verified green cost " + str(10 * qty), a)
    tap(608, 452, 2)
    for _ in range(16):
        a = cap()
        receipt = word(a[185:220, 348:604])
        if re.search("风暴罐[×xX]" + str(qty), receipt):
            emit("receipt " + receipt, a)
            tap(480, 424, 1)
            return
        time.sleep(0.5)
    raise ValueError("verify purchase receipt; do not retry")
