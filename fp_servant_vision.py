"""Read CN 1280x720 servant screens using the local Maa catalog; no device access."""

from collections import Counter, defaultdict
from functools import lru_cache
import json
import re

import cv2 as cv
import numpy as np

SALE_X = (77, 210, 343, 477, 610, 743, 876)
NP_X = (76, 264, 451, 639, 826)
INV_X = (83, 223, 362, 502, 642, 781, 921, 1061)
CAP = {1: 20, 2: 25, 3: 30}


def need(ok, why):
    if not ok:
        raise ValueError(why)


def _read(p):
    image = cv.imdecode(np.fromfile(p, dtype=np.uint8), 1)
    need(image is not None, "无法读取 Maa 从者卡面")
    return image


def _feat(a):
    v = cv.resize(a, (32, 20), interpolation=cv.INTER_AREA).astype(np.float32).ravel()
    v -= v.mean()
    return v / max(np.linalg.norm(v), 1e-6)


@lru_cache(1)
def catalog():
    from settings import MAA

    data = json.loads(
        (MAA / "agent/custom/servant_list.json").read_text(encoding="utf-8-sig")
    )
    return {str(q["id"]): q for q in data["servants"] if q["rarity"] in CAP}


# Compare same-sized portraits, using only the unobstructed upper part in NP view.
_SIZES = {
    "inventory": (118, 29, 81, 11, 103),
    "np": (158, 36, 71, 12, 146),
    "sale": (112, 29, 81, 11, 103),
}


@lru_cache(3)
def _bank(mode):
    from settings import MAA

    w, top, bottom, left, right = _SIZES[mode]
    vectors, ids = [], []
    for sid, row in catalog().items():
        images = row["images"][:1] if mode == "sale" else row["images"]
        for name in images:
            for region in ("cn", "base"):
                root = MAA / "resource" / region / "image/servant_face"
                if not (root / name).is_file():
                    continue
                face = cv.resize(_read(root / name), (w, w))
                vectors.append(_feat(face[top:bottom, left:right]))
                ids.append(sid)
    need(len(set(ids)) >= 2, "缺少 Maa 从者模板")
    return np.stack(vectors), np.array(ids)


def identify(f, mode, points):
    if not points:
        return []
    bank, ids = _bank(mode)
    _, top, bottom, left, right = _SIZES[mode]
    shifts = (
        [(i, j) for i in range(1, 6) for j in range(2, 8)]
        if mode == "np"
        else [(i, j) for i in range(2, 5) for j in range(1, 5)]
    )
    mat = np.stack(
        [
            _feat(f[y + b + top : y + b + bottom, x + a + left : x + a + right])
            for x, y in points
            for a, b in shifts
        ]
    )
    scores = cv.gemm(mat, bank, 1, None, 0, flags=cv.GEMM_2_T)
    rows = scores.reshape(len(points), len(shifts), -1).max(axis=1)
    matches = []
    for row in rows:
        v = float(row.max())
        key = str(ids[row.argmax()])
        margin = v - float(row[ids != key].max())
        matches.append(
            key if v > (0.925 if mode == "sale" else 0.89) and margin > 0.14 else None
        )
    return matches


@lru_cache(3)
def _padlock(mode):
    # Synthetic silhouette: bright closed shackle, white/gold body, dark keyhole.
    t = np.full((38, 30), 22, np.uint8)
    cv.ellipse(t, (15, 14), (8, 10), 0, 180, 360, 230, 3)
    cv.rectangle(t, (7, 11), (23, 18), 232, 2)
    cv.rectangle(t, (3, 15), (26, 34), 212, -1)
    cv.rectangle(t, (3, 15), (26, 34), 245, 2)
    cv.circle(t, (15, 21), 4, 15, -1)
    cv.fillConvexPoly(t, np.int32([[13, 22], [17, 22], [18, 31], [12, 31]]), 20)
    return cv.resize(t, {"np": (30, 38), "inventory": (22, 28), "sale": (21, 26)}[mode])


def locked(f, mode):
    inv = mode == "inventory"
    xs, dx, dy = (INV_X, 11, 53) if inv else (NP_X, 16, 58)
    a = cv.matchTemplate(
        cv.cvtColor(f, cv.COLOR_BGR2GRAY), _padlock(mode), cv.TM_CCOEFF_NORMED
    )
    yy, xx = np.where((a > 0.60) & (a == cv.dilate(a, np.ones((15, 15), np.uint8))))
    return [
        (int(x) + dx, int(y) - dy)
        for x, y in zip(xx, yy)
        if 179 <= y - dy <= (603 if inv else 565)
        and min(abs(x + dx - c) for c in xs) <= 2
    ]


def protected(f, mode, x, y):
    from settings import MAA

    wide = mode == "np"
    a, b = (53, 105) if wide else (30, 98)
    patch = f[y + a : y + b, x - 24 : x + 24]
    if (
        cv.matchTemplate(cv.cvtColor(patch, cv.COLOR_BGR2GRAY), _padlock(mode), 5).max()
        > 0.52
    ):
        return True
    marker = _marker(MAA)
    return any(
        cv.matchTemplate(
            f[y : y + 131, x - 20 : x + 130], cv.resize(marker, (w, w)), 5
        ).max()
        > 0.76
        for w in (15, 19, 23)
    )


@lru_cache(1)
def _marker(root):
    return _read(root / "resource/base/image/搓丸子/卡片已标记.png")


def preflight():
    """Load optional servant resources before committing any draws."""
    from settings import MAA

    _marker(MAA)
    for mode in _SIZES:
        _bank(mode)


def np_levels(ui, f):
    """Collect only locked NP levels; conflicting readings must exclude the ID."""
    points = locked(f, "inventory")
    seen = defaultdict(set)
    for (x, y), sid in zip(points, identify(f, "inventory", points)):
        if sid:
            readings = [
                ui.text(f, x + 32, y + a, x + 120, y + b) for a, b in ((4, 30), (7, 28))
            ]
            values = [re.fullmatch(r"宝具等[级級]([1-5])/5", s) for s in readings]
            if all(values) and values[0][1] == values[1][1]:
                seen[sid].add(int(values[0][1]))
    return seen


def inventory_bottom(frame):
    """Check the eight-column scrollbar, independent of animated portraits."""
    hsv = cv.cvtColor(frame[165:715, 1210:1275], cv.COLOR_BGR2HSV)
    mask = ((hsv[:, :, 1] < 80) & (hsv[:, :, 2] > 180)).astype(np.uint8)
    thumbs = [
        y + 165 + h
        for x, y, w, h, n in cv.connectedComponentsWithStats(mask)[2][1:]
        if 14 <= x <= 21 and 16 <= w <= 31 and h >= 18 and n >= 240
    ]
    return len(thumbs) == 1 and 706 <= thumbs[0] <= 712


def _np_card(ui, f, x, y, sid):
    lv = ui.text(f, x + 53, y + 7, x + 160, y + 38)
    np_level = ui.text(f, x + 45, y + 108, x + 161, y + 144)
    a = re.fullmatch(r"等[级級](\d{1,3})/(\d{1,3})", lv)
    b = re.fullmatch(r"宝具等[级級]([1-5])/5", np_level)
    if sid and a and b:
        return dict(
            sid=sid, level=int(a[1]), cap=int(a[2]), np=int(b[1]), x=x + 82, y=y + 90
        )


def bases(ui, f, wants):
    points = locked(f, "np")
    for (x, y), sid in zip(points, identify(f, "np", points)):
        if sid in wants and ui.text(f, x + 12, y + 65, x + 151, y + 111) == "可以强化":
            card = _np_card(ui, f, x, y, sid)
            if card and 1 <= card["np"] < 5:
                yield card


def _lv1(card, sid):
    return (
        card
        and card["sid"] == sid
        and card["np"] == 1
        and card["level"] == 1
        and card["cap"] == CAP[catalog()[sid]["rarity"]]
    )


def material_points(ui, f, base, acquired):
    """Use the entire same-ID set; any extra pre-existing loose copy is ambiguous."""
    sid = base["sid"]
    count = re.fullmatch(r"(\d+)/(\d+)", ui.text(f, 150, 102, 249, 146))
    if not count or int(count[1]) != int(count[2]) or int(count[1]) != acquired + 1:
        return []
    points = [(x, y) for y in (195, 395) for x in NP_X]
    items = []
    found = 0
    for (x, y), key in zip(points, identify(f, "np", points)):
        if key != sid:
            continue
        card = _np_card(ui, f, x, y, sid)
        if not card:
            continue
        if ui.text(f, x + 12, y + 65, x + 151, y + 111) == "强化对象":
            if (card["np"], card["level"]) == (base["np"], base["level"]) and any(
                abs(x - i) < 4 and abs(y - j) < 4 for i, j in locked(f, "np")
            ):
                found += 1
        elif _lv1(card, sid) and not protected(f, "np", x, y):
            items.append((x + 82, y + 90))
    return items[: min(5 - base["np"], acquired)] if found == 1 else []


def preview_ok(ui, f, base, count):
    sid = base["sid"]
    expected = catalog()[sid]["name"].replace("·", "")
    name = ui.text(f, 65, 616, 332, 651).replace("·", "")
    level = ui.text(f, 540, 156, 706, 195)
    if (
        name != expected
        or ui.text(f, 1022, 221, 1155, 262) != f"等级{base['np']}"
        or level != f"等级{base['level']}/{base['cap']}"
        or not 1 <= count <= 5 - base["np"]
    ):
        return False
    points = [(x, 427) for x in (389, 566, 744, 921)]
    ids = identify(f, "np", points)
    return all(
        key == sid and _lv1(_np_card(ui, f, x, y, sid), sid)
        for (x, y), key in zip(points[:count], ids[:count])
    ) and not any(ids[count:])


def _selected(f, x, y):
    b, g, r = cv.split(f[y + 10 : y + 89, x - 4 : x + 120])
    border = (g > 190) & (b > 130) & (r < 155)
    return min(border[:, :10].sum(0).max(), border[:, -10:].sum(0).max()) >= 65


def _qty(text):
    need(re.fullmatch(r"\d+/\d+", text), "未读到从者栏数量")
    return int(text.split("/")[0])


def sale_header(ui, f, total, count, order="获得顺序"):
    need(
        ui.text(f, 1050, 7, 1267, 54) == "灵基变还"
        and ui.text(f, 40, 102, 167, 128) == "从者"
        and np.median(f[103:119, 29:58, 2]) > np.median(f[103:119, 29:58, 0])
        and ui.text(f, 1054, 108, 1195, 146) == order
        and _qty(ui.text(f, 35, 128, 156, 161)) == total
        and ui.text(f, 804, 108, 921, 150) == f"{count}/999",
        "从者变还画面、顺序或选择数不符",
    )
    if order == "获得顺序":
        need(
            ui.text(f, 1221, 86, 1271, 118) in ("从新到旧", "从新到日"),
            "必须按从新到旧排序",
        )


def at_top(f):
    return f[179:201, 1015:1027].min(2).mean() > 198


def _shift(prev, frame, bottom):
    # Match a complete row of card art. No inference based on swipe distance.
    patch = prev[bottom + 29 : bottom + 81, 85:988]
    v = cv.matchTemplate(frame[194:695, 85:988], patch, cv.TM_CCOEFF_NORMED)[:, 0]
    hit = int(v.argmax())
    distance = bottom + 29 - (194 + hit)
    need(
        v[hit] > 0.90
        and v[np.abs(np.arange(len(v)) - hit) > 6].max() < v[hit] - 0.04
        and 80 <= distance <= 325,
        "变还列表翻页重叠不足",
    )
    return distance


def sale_pages(ui, window):
    first, offset = 184, 0
    f = ui.frame()
    need(at_top(f), "从者变还列表未在顶部")
    while offset < window:
        ys = list(range(first, 621, 142))
        points = [(x, y) for y in ys for x in SALE_X][: window - offset]
        yield f, offset, points
        if offset + len(points) >= window:
            return
        last = ui.frame()
        ui.slide(964, 552, 340, 0.72, 0.61)
        for i in range(4):
            f = ui.frame()
            try:
                first -= _shift(last, f, ys[-1])
                break
            except ValueError:
                if i == 3:
                    raise
                ui.wait(0.3)
        prior = offset
        while first < 178:
            first += 142
            offset += 7
        need(prior < offset < prior + len(points), "变还列表位置不连续")


def acquired(ui, f, points, day):
    out = {}
    for i, ((x, y), sid) in enumerate(zip(points, identify(f, "sale", points))):
        if not sid or protected(f, "sale", x, y):
            continue
        if ui.text(f, x + 26, y + 4, x + 117, y + 28) == day:
            out[i] = sid
    return out


def verify_selected(f, points, offset, chosen):
    for i, (x, y) in enumerate(points, offset):
        need(bool(_selected(f, x, y)) == (i in chosen), "实际已选位置和计划不一致")


def verify_level(ui, f, points):
    # Selection marks survive sorting, but selected cards are NOT pinned.
    values = []
    for (x, y), sid in zip(points, identify(f, "sale", points)):
        need(
            sid and _selected(f, x, y) and not protected(f, "sale", x, y),
            "无法确认已选从者",
        )
        cap = CAP[catalog()[sid]["rarity"]]
        # The cyan selection frame can obscure the first glyph of 等级.
        # Match the complete number, never a suffix of e.g. 11/25.
        readings = [
            ui.text(f, x + a, y + b, x + c, y + d)
            for a, b, c, d in ((53, 4, 118, 28), (31, 3, 117, 29), (42, 5, 118, 28))
        ]
        pairs = [
            m.groups()
            for text in readings
            if (m := re.fullmatch(r"(?:[^0-9/]?[级級])?(\d+)/(\d+)", text))
        ]
        need(
            len(pairs) >= 2 and set(pairs) == {("1", str(cap))},
            "已选副本非可确认的初始等级",
        )
        values.append(sid)
    return values


def preview_sale(ui, f, ids):
    stars = Counter(catalog()[k]["rarity"] for k in ids)
    qp = stars[1] * 200 + stars[2] * 500 + stars[3] * 1000
    green = stars[3] * 3
    need(
        ids
        and "即将变还选中从者" in ui.text(f, 433, 428, 852, 467)
        and ui.text(f, 796, 586, 884, 648) == "变还",
        "没有从者变还确认",
    )
    for x, end, label, amount, unit in (
        (305, 560, "量子", qp, "量子"),
        (548, 725, "魔力棱镜", green, "个"),
        (730, 949, "稀有魔力棱镜", 0, "个"),
    ):
        actual = ui.text(f, x, 492, end, 527).replace("：", ":").replace("，", ",")
        need(actual == f"{label}:{amount:,}{unit}", "变还预览与选中卡不符")
    return qp, green
