"""Local FGO MCP. Only the separate, bounded worker may send input."""

import hashlib
import json
import os
from catalog import inspect_task, inventory, budget
from navigate import navigate
import re
import sys
import time
import subprocess
import msvcrt
import contextlib
from typing import Literal
from mcp.server.fastmcp import FastMCP, Image
from settings import ROOT, JOBS, HERE
from engine import commit
from tc_loop import state
from tc_run import cap
from tc_ocr import lines
import cv2
import tc_run

mcp = FastMCP("fgo-android")


def key(s):
    if not re.fullmatch("[0-9a-f]{16}", s):
        raise ValueError("invalid ID")
    return JOBS / (s + ".json")


@contextlib.contextmanager
def lock():
    with (JOBS / "lock").open("a+b") as f:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def read(p):
    return json.loads(p.read_text(encoding="utf8"))


def current():
    path = JOBS / "active"
    return get_run(path.read_text().strip()) if path.exists() else {"status": "idle"}


def busy(j):
    return j["status"] in ["starting", "running", "stopping"]


@mcp.tool()
def get_run(run_id: str) -> dict:
    """Query a batch by run_id. Native: explicit victory; caster loop: drops. Verify settlement separately."""
    j = read(key(run_id))
    if busy(j) and time.time() - j["updated"] > 20:
        import ctypes

        pid = j.get("pid")
        handle = (
            ctypes.windll.kernel32.OpenProcess(0x100000, False, pid) if pid else None
        )
        if handle:
            done = ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0
            ctypes.windll.kernel32.CloseHandle(handle)
        else:
            done = True
        if done:
            return dict(j, status="interrupted", reason="worker exited unexpectedly")
    if busy(j) and time.time() - j["updated"] > 150:
        j["warning"] = "stale; inspect worker log before resuming"
    return j


@mcp.tool()
def get_context() -> dict:
    """Latest Android job and running limits. No images."""
    return {
        "job": current(),
        "workflows": [
            "climb",
            "repeat7",
            "turn",
            "resources",
            "maintenance",
            "battle",
            "grails",
            "fp_craft",
        ],
        "limits": {"caster": 7, "native": 99, "formation": 1},
        "quartz": 0,
    }


def frame():
    with lock():
        if busy(current()):
            return cv2.imread(str(JOBS / "latest.jpg"))
        try:
            return cap().copy()
        finally:
            if tc_run.video:
                tc_run.video.close()
                tc_run.video = None


@mcp.tool()
def game_state(ocr: bool = False) -> dict:
    """Local classification. During a job gets the last transition, not a concurrent controller."""
    j = current()
    if busy(j) and not ocr:
        return j
    a = frame()
    if a is None:
        return j
    out = {"state": state(a), "source": "checkpoint" if busy(j) else "live"}
    if ocr:
        out["text"] = [s[:32] for x, y, s in lines(a) if len(s) > 1][:20]
    return out


@mcp.tool()
def game_peek(x: int, y: int, width: int, height: int) -> Image:
    """Exception only: crop a 960x540 viewport; JPEG <= 30 KiB, no full frames."""
    if (
        min(x, y) < 0
        or min(width, height) < 1
        or x + width > 960
        or y + height > 540
        or width * height > 200000
    ):
        raise ValueError("invalid crop")
    a = frame()[y : y + height, x : x + width]
    while True:
        data = cv2.imencode(".jpg", a, [1, 65])[1].tobytes()
        if len(data) <= 30720:
            return Image(data=data, format="jpeg")
        a = cv2.resize(a, None, fx=0.7, fy=0.7)


@mcp.tool()
def preview_run(
    mode: Literal["climb", "repeat7", "turn"], max_runs: int = 1, gold_limit: int = 0
) -> dict:
    """Preview only: caster climb, caster VII repeats, or resume current caster turn. No purchase."""
    if (
        not 1 <= max_runs <= 7
        or not 0 <= gold_limit <= 2
        or mode == "turn"
        and (max_runs != 1 or gold_limit)
    ):
        raise ValueError("budget")
    p = {
        "mode": mode,
        "count": max_runs,
        "gold_left": gold_limit,
        "expires": int(time.time()) + 600,
    }
    pid = os.urandom(8).hex()
    commit(JOBS / ("preview-" + pid + ".json"), p)
    return dict(
        p,
        plan_id=pid,
        max_ap=40 * max_runs if mode != "turn" else 0,
        max_pods=max_runs if mode != "turn" else 0,
        quartz=0,
    )


@mcp.tool()
def start_run(plan_id: str, request_id: str) -> dict:
    """Start a previewed batch. Reuse request_id for retries; only one job can own control."""
    if not request_id.strip():
        raise ValueError("request ID required")
    rid = hashlib.sha256(request_id.encode()).hexdigest()[:16]
    with lock():
        if key(rid).exists():
            return get_run(rid)
        if busy(current()):
            raise ValueError("busy")
        key(plan_id)
        p = read(JOBS / ("preview-" + plan_id + ".json"))
        if time.time() > p["expires"] or "used" in p:
            raise ValueError("expired/used preview")
        j = dict(
            p,
            run_id=rid,
            status="starting",
            scene="connecting",
            wins=0,
            starts=0,
            updated=time.time(),
        )
        if p["mode"] == "fp_craft":
            if (ROOT / "tc.stop").exists():
                raise ValueError("tc.stop 已设，禁止启动")
        else:
            (ROOT / "tc.stop").unlink(missing_ok=True)
        (JOBS / "latest.jpg").unlink(missing_ok=True)
        commit(key(rid), j)
        (JOBS / "active").write_text(rid)
        commit(JOBS / ("preview-" + plan_id + ".json"), dict(p, used=rid))
        try:
            with (JOBS / (rid + ".log")).open("wb") as output:
                subprocess.Popen(
                    [sys.executable, "-X", "utf8", "-u", str(HERE / "worker.py"), rid],
                    cwd=HERE,
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW
                    | subprocess.CREATE_NEW_PROCESS_GROUP,
                )
        except Exception as exc:
            commit(key(rid), dict(j, status="failed", reason=str(exc)))
            raise
        return j


@mcp.tool()
def stop_run(run_id: str) -> dict:
    """Request a stop before the next input. Query get_run to verify."""
    with lock():
        j = current()
        if j.get("run_id") == run_id and busy(j):
            (ROOT / "tc.stop").touch()
            return {"run_id": run_id, "status": "stopping"}
        return get_run(run_id)


@mcp.tool()
def preview_maintenance(
    action: Literal[
        "inventory", "equips_all", "materials", "level", "skills", "append", "sell_exp"
    ],
    targets: list[int],
    name: str = "",
    max_cards: int = 1,
    dry_run: bool = True,
    single_step: bool = False,
) -> dict:
    """From terminal: inventory (native default), equips_all (all rarities, limited templates), sell_exp one of [3], [4], [5], 1..5 cards, dry_run stops before sale. Materials: open item list at top. Level: selected servant [level]; skills: 3 targets, zero skips. Append: only already unlocked Mana Loading [0,level,0,0,0]. single_step caps one selected skill to one confirmation. Use full displayed name. Never collect gifts."""
    from operations import compile_job

    if action in ("level", "skills", "append") and len(name.strip()) < 2:
        raise ValueError("exact target required")
    if action in ("materials", "inventory", "equips_all") and targets:
        raise ValueError("use []")
    sale = {}
    if single_step:
        if action not in ("skills", "append") or sum(bool(t) for t in targets) != 1:
            raise ValueError("single_step requires exactly one skill")
        sale["single_step"] = True
    if action == "sell_exp":
        from exp_sale import validate

        sale = {"max_cards": max_cards, "dry_run": dry_run}
        validate(dict(action=action, targets=targets, **sale))
    elif max_cards != 1 or not dry_run:
        raise ValueError("sale-only arguments")
    entry, ov = compile_job(action, targets)
    pid = os.urandom(8).hex()
    p = dict(
        mode="maintenance",
        action=action,
        name=name.strip(),
        **sale,
        targets=targets,
        count=1,
        gold_left=0,
        expires=int(time.time()) + 300,
    )
    commit(JOBS / ("preview-" + pid + ".json"), p)
    return dict(
        p,
        entry=entry,
        plan_id=pid,
        gifts=False,
        quartz=0,
        read_only=action in ("inventory", "materials", "equips_all"),
        overrides=len(ov),
    )


@mcp.tool()
def scan_results(query: str = "", offset: int = 0) -> dict:
    """Read last material OCR scan; unresolved conflicts are excluded."""
    d = read(JOBS / "material-scan.json")
    return dict(
        as_of=d["as_of"],
        review=d["review"][:12],
        items=[(k, v) for k, v in d["items"].items() if query in k][
            offset : offset + 16
        ],
    )


@mcp.tool()
def open_menu(destination: Literal["终端", "编队", "强化", "商店", "个人空间"]) -> dict:
    """Open a named FGO main menu destination. No transactions."""
    with lock():
        if busy(current()):
            raise ValueError("busy")
        try:
            return navigate(destination)
        finally:
            if tc_run.video:
                tc_run.video.close()
                tc_run.video = None


@mcp.tool()
def preview_resources(
    action: Literal[
        "pods", "caster_board", "assassin_board", "archer_board", "lancer_board"
    ],
    quantity: int,
) -> dict:
    """Pods: 1..9 for ten green prisms each. Board: remaining nodes on the verified 7-node route (4 for lancer); matching local calibration required."""
    size = 4 if action == "lancer_board" else 7
    if not 1 <= quantity <= (9 if action == "pods" else size):
        raise ValueError("quantity")
    pid = os.urandom(8).hex()
    p = dict(
        mode="resources",
        action=action,
        quantity=quantity,
        count=1,
        gold_left=0,
        expires=int(time.time()) + 300,
    )
    commit(JOBS / ("preview-" + pid + ".json"), p)
    return dict(
        p,
        plan_id=pid,
        green_prisms=10 * quantity if action == "pods" else 0,
        crystals=sum(([40] * 4 + [80] * 3)[:size][-quantity:])
        if action.endswith("_board")
        else 0,
        quartz=0,
    )


@mcp.tool()
def preview_grails(
    servant: Literal["604200", "200200", "304800"],
    start_level: int,
    target_level: int = 100,
) -> dict:
    """Selected 5-star servant at 90..98. Raise cap and feed EXP in +2 steps. Never open gifts."""
    from grails import NAMES
    from jobs_api import preview

    if start_level not in range(90, 100, 2) or target_level not in range(
        start_level + 2, 101, 2
    ):
        raise ValueError("even levels only, 90..100")
    return dict(
        preview(
            dict(
                mode="grails",
                servant=servant,
                start_level=start_level,
                target_level=target_level,
            )
        ),
        name=NAMES[servant],
        max_grails=(target_level - start_level) // 2,
        gifts=False,
        quartz=0,
    )


for tool in (inspect_task, inventory, budget):
    mcp.add_tool(tool)


def install_extensions():
    import fp_tools
    import console_tools
    import account_tools
    import battle_bridge
    import chaldea_plans
    import progression

    for extension in (console_tools, account_tools, battle_bridge, progression, chaldea_plans, fp_tools):
        extension.register(mcp)


install_extensions()

if __name__ == "__main__":
    mcp.run(transport="stdio")
