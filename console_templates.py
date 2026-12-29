"""Offline region matching: never attach a device or map labels to actions."""

import json
import re
import cv2
import numpy as np

from settings import ROOT, JOBS
from console_plan import IDENT, db, key, local_now

TC_NAME = re.compile(r"tc-[A-Za-z0-9_-]{1,60}")


def source_path(name):
    if name == "latest":
        folder, file = JOBS, "latest.jpg"
    elif TC_NAME.fullmatch(name):
        folder, file = ROOT, name + ".png"
    else:
        key(name)
        folder, file = JOBS / "references", name + ".png"
    path = (folder / file).resolve()
    if path.parent != folder.resolve() or not path.is_file():
        raise ValueError(
            "reference missing; use latest, tc-name or a local references ID"
        )
    return path


def frame(name):
    path = source_path(name)
    if not 0 < path.stat().st_size <= 12 * 1024 * 1024:
        raise ValueError("empty or oversized reference")
    try:
        a = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as exc:
        raise ValueError("invalid reference") from exc
    if a is None:
        raise ValueError("invalid reference")
    if a.shape[:2] == (1440, 3200):
        a = a[:, 372:2932]
    elif a.shape[:2] == (3200, 1440):
        a = a[168:917, 54:1386]
    elif abs(a.shape[1] / a.shape[0] - 16 / 9) > 0.01:
        raise ValueError("use a 16:9 frame")
    return cv2.resize(a, (960, 540), interpolation=cv2.INTER_AREA)


def region(box):
    if len(box) != 4 or any(type(n) is not int for n in box):
        raise ValueError("ROI: [x,y,width,height]")
    x, y, w, h = box
    if min(w, h) < 12 or min(x, y) < 0 or x + w > 960 or y + h > 540 or w * h > 120000:
        raise ValueError("crop outside viewport or too large")
    return x, y, w, h


def score(a, t, roi, radius):
    x, y, w, h = region(roi)
    top, left = max(0, y - radius), max(0, x - radius)
    crop = a[top : y + h + radius, left : x + w + radius]
    heat = cv2.matchTemplate(crop, t, cv2.TM_CCOEFF_NORMED)
    _, best, _, (u, v) = cv2.minMaxLoc(heat)
    mae = float(cv2.absdiff(crop[v : v + h, u : u + w], t).mean())
    return {
        "score": best,
        "mae": mae,
        "dx": u + left - x,
        "dy": v + top - y,
    }


def template_learn(
    template_id: str,
    source: str,
    roi: list[int],
    negative: str = "",
    replace: bool = False,
) -> dict:
    """Learn a local crop: latest checkpoint, tc-* basename or reference ID. Optional negative frame rejects ambiguous anchors. No gameplay or actions."""
    key(template_id)
    x, y, w, h = region(roi)
    a = frame(source)
    t = a[y : y + h, x : x + w].copy()
    if max(cv2.meanStdDev(t)[1].flatten()) < 12:
        raise ValueError("anchor has too little contrast")
    if negative:
        neg = score(frame(negative), t, roi, 12)
        if neg["score"] >= 0.84 and neg["mae"] <= 30:
            raise ValueError("anchor also matches the negative frame")
    data = cv2.imencode(".png", t)[1].tobytes()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        exists = conn.execute(
            "SELECT 1 FROM templates WHERE id=?", (template_id,)
        ).fetchone()
        if exists and not replace:
            raise ValueError("template exists; choose another ID or explicitly replace")
        if (
            not exists
            and conn.execute("SELECT count(*) FROM templates").fetchone()[0] >= 128
        ):
            raise ValueError("128 templates max")
        conn.execute(
            "INSERT OR REPLACE INTO templates VALUES(?,?,?,?,?)",
            (
                template_id,
                source,
                json.dumps(roi),
                local_now().isoformat(timespec="seconds"),
                data,
            ),
        )
    return dict(
        id=template_id,
        source=source,
        roi=roi,
        negative_checked=bool(negative),
        local_only=True,
    )


def template_match(
    source: str = "latest",
    template_id: str = "",
    radius: int = 12,
    minimum: float = 0.90,
) -> dict:
    """Rank local templates against one local frame. 960×540 coordinates. Results are observations, never taps."""
    if not (0 <= radius <= 96 and 0.7 <= minimum <= 1):
        raise ValueError("radius 0–96; minimum 0.7–1")
    a = frame(source)
    ranked = []
    with db() as conn:
        rows = (
            conn.execute("SELECT * FROM templates WHERE id=?", (key(template_id),))
            if template_id
            else conn.execute("SELECT * FROM templates")
        )
        for row in rows:
            t = cv2.imdecode(
                np.frombuffer(row["reference"], np.uint8), cv2.IMREAD_COLOR
            )
            hit = score(a, t, json.loads(row["roi"]), radius)
            ranked.append(
                dict(
                    id=row["id"],
                    matched=hit["score"] >= minimum and hit["mae"] <= 25,
                    score=round(hit["score"], 4),
                    mae=round(hit["mae"], 2),
                    dx=hit["dx"],
                    dy=hit["dy"],
                )
            )
    if template_id and not ranked:
        raise ValueError("unknown template")
    ranked.sort(key=lambda h: (h["matched"], h["score"]), reverse=True)
    return dict(
        source=source,
        checked=len(ranked),
        matched=sum(h["matched"] for h in ranked),
        results=ranked[:8],
    )


def template_list(offset: int = 0) -> dict:
    """Local template metadata and available reference basenames. Never returns pixels."""
    if offset < 0:
        raise ValueError("negative offset")
    with db() as conn:
        templates = [
            dict(r, roi=json.loads(r["roi"]))
            for r in conn.execute(
                "SELECT id,source,roi,created FROM templates ORDER BY created DESC,id"
            )
        ]
    refs = (
        (["latest"] if (JOBS / "latest.jpg").is_file() else [])
        + sorted(
            p.stem
            for p in ROOT.glob("tc-*.png")
            if p.is_file() and TC_NAME.fullmatch(p.stem)
        )
        + sorted(
            p.stem
            for p in (JOBS / "references").glob("*.png")
            if p.is_file()
            and IDENT.fullmatch(p.stem)
            and p.stem != "latest"
            and not TC_NAME.fullmatch(p.stem)
        )
    )
    return {
        "templates": templates[offset : offset + 12],
        "count": len(templates),
        "sources": refs[offset : offset + 20],
        "source_count": len(refs),
    }
