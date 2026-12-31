"""CN CE observations. Native 1280x720 pixels, never personal screenshots."""

from functools import lru_cache
import json
import re

import cv2 as cv
import numpy as np

from fp_plan import gap, require

X = (158, 345, 533, 720, 907)
EXP = {1: 1000, 2: 3000, 3: 6000}
CAP = {1: 10, 2: 15, 3: 20}
# Positive list of ordinary FP fodder. In particular no old discontinued
# low rarities, event CE, Dragon's Meridian, utility taunts or bond cards.
COMMON = {
    1: set(range(9403040, 9403090, 10)),
    2: set(range(9403090, 9403140, 10)),
    3: {
        9400110,
        9400120,
        9400130,
        9400140,
        9400150,
        9400160,
        9400170,
        9400190,
        9400200,
        9400420,
        9400630,
        9400870,
        9400920,
        9400930,
        9401600,
    },
}


def allowed(stars, protected):
    require(stars in ([1, 2], [1, 2, 3]), "素材星级须为一二星，或一二三星")
    return set.union(*(COMMON[k] for k in stars)) - set(protected)


@lru_cache(maxsize=1)
def catalog():
    from settings import MAA

    path = MAA / "agent/custom/expball_catalog.json"
    rows = json.loads(path.read_text(encoding="utf-8-sig"))["equips"]
    return {int(row["id"]): row for row in rows}


@lru_cache(maxsize=24)
def template(name):
    from settings import MAA

    for folder in ("cn", "base"):
        path = MAA / "resource" / folder / "image" / name
        if path.is_file():
            image = cv.imdecode(
                np.frombuffer(path.read_bytes(), np.uint8), cv.IMREAD_COLOR
            )
            if image is not None:
                return image
    raise ValueError("当前 MaaFGO 资源缺少：" + name)


def score(image, ref):
    return cv.minMaxLoc(cv.matchTemplate(image, ref, cv.TM_CCOEFF_NORMED))[1]


def quantity(text):
    text = text.replace("，", ",")
    require(
        re.fullmatch(r"0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+", text), "数值未读清：" + text
    )
    return int(text.replace(",", ""))


def pair(text):
    m = re.search(r"(?<!\d)(\d{1,3})/(\d{1,3})$", text.replace("／", "/"))
    if m and 1 <= int(m[1]) <= int(m[2]) <= 100:
        return int(m[1]), int(m[2])
    return None


def heading(ui, f):
    return "概念礼装强化" in ui.text(f, 690, 1, 1258, 69)


def list_count(ui, f, material):
    header = ui.text(f, 175, 0, 549, 38)
    expected = "作为强化素材" if material else "通过强化"
    require(
        expected in header
        and heading(ui, f)
        and ui.text(f, 1214, 77, 1278, 128) == "降序"
        and "等级顺序" in ui.text(f, 1028, 104, 1225, 151),
        "请用国服礼装强化、等级降序列表",
    )
    m = re.fullmatch(r"(\d{1,4})/(\d{1,4})", ui.text(f, 190, 103, 382, 148))
    require(m and int(m[1]) <= int(m[2]), "礼装占格不明")
    return int(m[1])


def current(ui, f, name, *, preview=False):
    if preview:
        return _read_current(ui, f, name, preview=True)
    for attempt in range(3):
        try:
            return _read_current(ui, f, name, preview=preview)
        except ValueError:
            if attempt == 2:
                raise
            ui.wait(0.36)
            f = ui.frame()


def _read_current(ui, f, name, *, preview=False):
    prompt = ui.text(f, 273, 110, 1092, 145)
    require(
        heading(ui, f)
        and ("请点击" if preview else "请选择") in prompt
        and "强化" in prompt,
        "未确认所选概念礼装的强化页面",
    )
    require(
        ui.text(f, 1, 578, 383, 647) == name.replace(" ", "")
        or ui.text(f, 75, 596, 317, 634) == name.replace(" ", "")
        or ui.text(f, 82, 596, 310, 634) == name.replace(" ", "")
        or any(
            s == name.replace(" ", "")
            for x, y, s in ui.read(f)
            if 55 < x < 260 and 430 < y < 485
        ),
        "强化对象名称不符",
    )
    lv = pair(ui.text(f, 395, 435, 568, 489)) or pair(ui.text(f, 374, 435, 566, 488))
    require(lv is not None, "等级或上限不明")
    level, cap = lv
    left = 0 if level == cap else quantity(ui.text(f, 675, 457, 811, 497))
    gap(level, cap, left, cap)
    return dict(level=level, cap=cap, to_next=left)


def detail(ui, f, target=None, *, eligible=None):
    """Read a long-pressed card. A name without a positive lock state is insufficient."""
    rows = ui.read(f)
    require(
        any(x < 79 and y < 60 and s == "关闭" for x, y, s in rows)
        and any("概念礼装" in s and x > 730 and y < 95 for x, y, s in rows),
        "未进入礼装详情",
    )
    titles = {s for x, y, s in rows if x > 450 and y < 42}
    ids = [k for k, row in catalog().items() if row["name"].replace(" ", "") in titles]
    # Some Maa titles remain Japanese. Only the target already matched by
    # its face may use the CN scan's title. Never infer fodder this way.
    if not ids and target and target["name"].replace(" ", "") in titles:
        require(target["id"] in catalog(), "Maa 图鉴缺目标礼装")
        ids = [target["id"]]
    # New CN cards may be absent from the local catalog. Only a candidate
    # scan can skip a card; never narrow ambiguous IDs using the allowlist.
    if target is None and eligible is not None and (
        len(ids) != 1 or ids[0] not in eligible
    ):
        return None
    require(len(ids) == 1, "礼装详情名称不唯一")
    lv = pair(ui.text(f, 760, 240, 905, 300))
    if lv is None:
        # A moving background can obscure the slash in the wide crop.
        # Require the tighter crop and the full-page reading to agree.
        narrow = pair(ui.text(f, 780, 250, 910, 300))
        labels = [pair(s) for x, y, s in rows if 580 < x < 675 and 188 < y < 220]
        if narrow and labels == [narrow]:
            lv = narrow
    require(lv is not None, "详情等级不明")
    a, b = (
        score(f[115:230, :95], template("友情召唤/详情" + state + "锁定.png"))
        for state in ("已", "未")
    )
    require(max(a, b) > 0.9 and abs(a - b) > 0.12, "未核实锁定状态")
    k = ids[0]
    return dict(
        id=k,
        name=catalog()[k]["name"],
        rarity=catalog()[k]["rarity"],
        level=lv[0],
        cap=lv[1],
        locked=a > b,
        marked=score(f[280:520, :100], template("搓丸子/卡片已标记.png")) > 0.78,
    )


def locate(ui, f, target):
    """Find matching art and current level in a five-column list, not a saved slot."""
    ref = template(f"EquipFaces/list/f_{target['id']}0.png")
    require(ref.shape == (56, 147, 3), "不支持的礼装卡面尺寸")
    found = []
    for x in X:
        matches = cv.matchTemplate(f[179:681, x - 82 : x + 87], ref[:36, 6:142], 5)
        while True:
            _, v, _, (dx, dy) = cv.minMaxLoc(matches)
            if v < 0.85:
                break
            matches[max(0, dy - 65) : dy + 65] = 0
            y = 179 + dy + 59
            if not (abs(dx - 20) <= 5 and 267 <= y <= 667):
                continue
            lv = pair(ui.text(f, x - 42, y - 86, x + 87, y - 49))
            if lv == (target["level"], target["cap"]):
                found.append((x, y))
    require(len(found) <= 1, "同屏存在多个相同目标")
    return found[0] if found else None


def marked(f, x, y):
    icon = template("搓丸子/卡片已标记.png")
    region = f[y - 92 : min(720, y + 92), x - 106 : x + 82]
    return any(
        score(region, cv.resize(icon, (size, size))) >= 0.74
        for size in (19, 23, 26, 28)
    )


def xp_of(card):
    level = card["level"]
    if level == card["cap"]:
        return sum(i * (i + 1) * 50 for i in range(1, level))
    return sum(i * (i + 1) * 50 for i in range(1, level + 1)) - card["to_next"]


def check_preview(ui, f, base, food):
    values = current(ui, f, base["name"], preview=True)
    require(all(base[k] == v for k, v in values.items()), "强化预览的底卡发生变化")
    basic = quantity(ui.text(f, 1134, 487, 1266, 530))
    carried = quantity(ui.text(f, 1110, 520, 1266, 563))
    require(
        basic == sum(EXP[c["rarity"]] + 10 * (c["level"] - 1) for c in food)
        and carried == sum(xp_of(c) for c in food),
        "预览基础经验或累计经验不符",
    )
    qp = quantity(ui.text(f, 724, 636, 886, 672))
    require(qp > 0, "未读到本批强化费用")
    return basic, carried, qp


def confirm(ui, f, qp, *, limit_broken=False):
    require(
        ui.text(f, 365, 102, 803, 149) == "概念礼装强化"
        and "强化合成" in ui.text(f, 478, 510, 820, 560)
        and ui.text(f, 802, 564, 886, 621) == "决定",
        "礼装确认弹窗或 QP 费用不符",
    )
    # With a limit-broken ball the normal cost row shows the wallet instead.
    if limit_broken:
        require(
            ui.text(f, 360, 451, 900, 510).rstrip("!！") == "包含限界突破状态的素材"
            and "持有量子" in ui.text(f, 385, 371, 640, 415),
            "未确认本轮丸子的限界突破提示",
        )
        y = 339
    else:
        y = 371
    require(
        "强化所需" in ui.text(f, 385, y, 640, y + 44)
        and quantity(ui.text(f, 645, y, 861, y + 41)) == qp,
        "礼装确认弹窗或 QP 费用不符",
    )
