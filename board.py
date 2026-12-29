"""Low-cost grand routes. Require the calibrated portrait and both cost fields."""

from tc_run import cap, tap, log
from tc_loop import same
from tc_ocr import word, lines
import time

ROUTE = [
    (778, 218, 40, "技指令"),
    (650, 218, 40, "迅指令"),
    (650, 345, 40, "力指令"),
    (778, 345, 40, "额外攻击"),
    (576, 142, 80, "御主技能"),
    (853, 142, 80, "每回合获得宝具值"),
    (853, 420, 80, "强化解除"),
]


def balance(a, portrait="boardcg"):
    if not same(a, portrait, (31, 78, 251, 291), 18) or not same(
        a, "boardcg", (754, 3, 174, 43), 19
    ):
        return None
    s = word(a[3:33, 656:712])
    if not s.isdigit() and word(a[4:31, 661:704]) == "0":
        return 0
    return int(s) if s.isdigit() else None


def run(skip, emit=print, portrait="boardcg", number=7):
    if number not in (7, 4) or not 0 <= skip < number:
        raise ValueError("invalid route")
    for idx, (x, y, cost, expected) in enumerate(ROUTE):
        if idx < skip or idx >= number:
            continue
        total = sum(r[2] for r in ROUTE[idx:number]) + (20 if number == 4 else 0)
        a = cap()
        if balance(a, portrait) == total:
            tap(x, y, 1)
            if balance(cap(), portrait) == total:
                time.sleep(1.4)
                tap(x, y, 1)
        else:
            raise ValueError(("balance", balance(a, portrait), total))
        a = cap()
        title = word(a[80:111, 290:601])
        fee = word(a[317:337, 491:551])
        stock = word(a[336:359, 489:558])
        emit((idx, title, fee, stock))
        if not (
            same(a, "nodec", (394, 34, 176, 32), 14)
            and same(a, "nodec", (556, 446, 150, 33), 16)
            and fee == str(cost)
            and stock == str(total)
            and expected.lower() in title.lower()
        ):
            raise ValueError(
                [(x, y, s) for x, y, s in lines(a) if 78 < y < 155 or 310 < y < 355]
            )
        tap(629, 462, 4.4)
        for _ in range(66):
            if balance(cap(), portrait) == total - cost:
                break
            time.sleep(0.5)
        else:
            raise ValueError("verify new balance")
        emit(("opened", idx + 1, total - cost))


if __name__ == "__main__":
    import sys

    run(int(sys.argv[1]), log)
