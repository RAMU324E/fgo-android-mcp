"""Compile a narrow allowlist using the installed 2.0.68 project options."""

from catalog import catalog
from settings import JOBS
from tc_ocr import lines, word
import re
import time


def compile_job(action, targets):
    option = catalog()["option"]

    def case(k, v):
        return next(c for c in option[k]["cases"] if c["name"] == v).get(
            "pipeline_override", {}
        )

    if action == "materials":
        return "materials", {}
    if action in ("inventory", "equips_all"):
        ov = case(
            "个人库存构建范围", "仅礼装" if action == "equips_all" else "从者和礼装"
        )
        import copy

        ov = copy.deepcopy(ov)
        # Android's ordinary preset reopens the just-reset filter and selects four/five stars.
        # Exit after reset to scan every rarity, including craft fodder.
        if action == "equips_all":
            ov["个人库存-礼装筛清空点决定"] = {"next": []}
            ov["个人库存-执行构建"]["attach"]["bond_equips_only"] = False
        return "构建个人从者礼装库", ov
    if action == "sell_exp":
        if not targets or not set(targets) <= set([3, 4, 5]):
            raise ValueError("EXP rarity 3..5 only")
        from exp_sale import _overrides

        if len(targets) != 1:
            raise ValueError("one star level only")
        return "整理礼物盒完成", _overrides(targets[0])
    if action == "level":
        if len(targets) != 1 or not 1 <= targets[0] <= 120:
            raise ValueError("level 1..120")
        return "执行强化从者", {
            "执行强化从者": {
                "attach": {
                    "target_level": targets[0],
                    "use_current_servant": True,
                    "tidy_giftbox": False,
                },
                "next": [],
                "on_error": [],
            }
        }
    if action not in ["skills", "append"]:
        raise ValueError("unknown maintenance task")
    extra = action == "append"
    if (
        len(targets) != (5 if extra else 3)
        or any(not 0 <= t <= 10 for t in targets)
        or not any(targets)
    ):
        raise ValueError("one target per slot; 0 skips")
    if extra and any(t for slot, t in enumerate(targets, 1) if slot != 2):
        raise ValueError("仅限已解锁的追加二（魔力装填），禁止解锁或强化其他追加")
    prefix = "追加强化" if extra else "自动强化"
    seq = []
    ov = {}
    for i, t in enumerate(targets, 1):
        if t:
            ov.update(case(("追加" if extra else "") + f"技能{i}等级", str(t)))
            seq.append(f"[JumpBack]{prefix}-技能{i}")
        if extra:
            suffix = f"（技能{i}）" if i > 1 else ""
            ov["追加强化-需要先解放技能" + suffix] = {"enabled": False}
            ov["追加强化-识别未解锁时不强化" + suffix] = {"enabled": True}
    ov[prefix + "-判断是否在强化界面"] = {"next": seq + [prefix + "-完成"]}
    return ("自动强化从者追加技能" if extra else "自动强化从者技能"), ov


def items(a, *, names=(), review=None):
    from difflib import get_close_matches

    data = lines(a)
    if not any("持有道具一览" in s for x, y, s in data if y < 60):
        raise ValueError("open owned items list")
    offset = next(x for x, y, s in data if "持有道具一览" in s and y < 60) - 807
    for x, y, s in data:
        if not (131 < y < 518 and (300 < x - offset < 430 or 635 < x - offset < 763)):
            continue
        m = re.fullmatch(r"([0-9,]+)个", s)
        if not m or not m[1].strip(","):
            continue
        start = (211 if x < 480 else 545) + offset
        strip = a[y - 71 : y - 34, start : start + 207]
        label = word(strip[2:-2])
        if len(label) < 2 or "所持" in label:
            continue
        if review is not None and label not in names:
            matches = get_close_matches(label, names, n=1, cutoff=0.74)
            if matches:
                # Similarity triggers OCR only. Both crops must read the exact name.
                candidate = matches[0]
                if word(strip[4:-4]) != candidate or word(strip) != candidate:
                    review.add(label)
                    continue
                label = candidate
        yield label, int(m[1].replace(",", ""))


def collect(job, emit):
    import tc_run as dev
    from engine import wait, commit
    from account_growth import atlas

    # Scanning must also work before the first inventory exists.
    names = {
        name
        for servant in atlas()["servants"].values()
        for field in ("asc", "skill", "append")
        for cost in servant[field].values()
        for name in cost
    }
    found = {}
    conflicts = set()
    last = None
    stable = 0
    for i in range(65):
        a = dev.cap()
        page = {}
        for k, v in items(a, names=names, review=conflicts):
            page[k] = v
            if k in found and found[k] != v:
                conflicts.add(k)
            else:
                found[k] = v
        if i == 0 and not any(k.startswith("圣晶石") for k in page):
            raise ValueError("start at the top")
        stable = (
            stable + 1
            if last
            and len(page) >= 3
            and len(set(last.items()) & set(page.items()))
            >= max(len(last), len(page)) - 1
            else 0
        )
        commit(
            JOBS / "material-partial.json",
            {"pages": i + 1, "items": found, "review": list(conflicts)},
        )
        job.update(pages=i + 1, items=len(found), conflicts=len(conflicts))
        emit("materials", a)
        if stable >= 2:
            if len(found) < 60:
                raise ValueError("incomplete scan; start at the top")
            commit(
                JOBS / "material-scan.json",
                {
                    "as_of": time.strftime("%F %T"),
                    "items": {k: v for k, v in found.items() if k not in conflicts},
                    "review": list(conflicts),
                },
            )
            return
        last = page
        dev.guard()
        dev.video.swipe(600, 589, 278, 0.86)
        wait(0.62)
    raise RuntimeError("page limit")


def execute_native(job, emit):
    import native
    import tc_run as dev
    from engine import wait

    if job["action"] == "sell_exp":
        import exp_sale

        exp_sale.execute(job, emit)
        return
    entry, ov = compile_job(job["action"], job["targets"])
    if job.get("single_step"):
        prefix = "追加强化" if job["action"] == "append" else "自动强化"
        (slot,) = [i for i, t in enumerate(job["targets"], 1) if t]
        key = "通用" if slot == 1 else f"技能{slot}"
        ov[f"{prefix}-点击强化按钮（{key}）"] = {"max_hit": 1}
        ov[prefix + "-确定"] = {"max_hit": 1}
    if entry == "materials":
        return collect(job, emit)
    t, r, c = native.setup()
    a = dev.cap()
    emit("ready", a)
    if job.get("name") and not any(job["name"] in s for _, _, s in lines(a)):
        raise ValueError("target name not visible")
    emit(entry, a)
    op = t.post_task(entry, ov)
    end = time.monotonic() + 1200
    try:
        while not op.done:
            if time.monotonic() > end:
                raise TimeoutError(entry)
            wait(0.6)
            if time.time() - job["updated"] > 15:
                emit(entry, dev.cap())
    finally:
        if not op.done:
            t.post_stop().wait()
    if not op.succeeded:
        raise RuntimeError("Maa task failed")
    emit("Maa finished; verify result", dev.cap())
