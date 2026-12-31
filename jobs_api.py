"""Shared bounded previews. Worker and MCP run in separate processes."""

import os
import time
import json
from settings import JOBS


def preview(payload):
    if payload.get("mode") not in (
        "grails",
        "fp_craft",
        "battle",
        "resources",
        "maintenance",
        "climb",
        "turn",
        "repeat7",
    ):
        raise ValueError("invalid mode")
    if not 1 <= payload.get("count", 1) <= 999:
        raise ValueError("invalid count")
    pid = os.urandom(8).hex()
    p = {"count": 1, "gold_left": 0, **payload, "expires": int(time.time()) + 600}
    path = JOBS / ("preview-" + pid + ".json")
    path.write_text(json.dumps(p, ensure_ascii=False), encoding="utf8")
    return dict(p, plan_id=pid)
