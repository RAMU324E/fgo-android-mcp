"""Local, evidence-based handoff. Does not import a controller or start jobs."""

from __future__ import annotations

from collections import deque
from contextlib import closing
from datetime import datetime, timezone, timedelta
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

CN = timezone(timedelta(hours=8))
RUN = re.compile("[0-9a-f]{16}")
LIVE = {"starting", "running", "stopping"}
BATTLES = {"battle", "climb", "repeat7", "turn"}
TAG = "<!-- fgo-android-mcp:handoff:v1 "
MATERIALS = (
    "风暴罐",
    "魔力棱镜",
    "黄金果实",
    "白银果实",
    "赤铜果实",
    "圣杯",
    "传承结晶",
    "迦勒底梦火",
    "回溯罗盘",
    "占星茶壶",
)
SCOPE = (
    "mode",
    "action",
    "recipe",
    "source",
    "region",
    "quest",
    "level",
    "formation",
    "name",
    "quantity",
    "targets",
)


def plain(value, limit=112):
    return " ".join(str(value).split())[:limit]


def md(value, limit=112):
    text = html.escape(plain(value, limit), quote=False)
    return re.sub(r"([\\\[\]|*_~`])", r"\\\1", text)


def when(value):
    try:
        if type(value) in (float, int):
            return datetime.fromtimestamp(value, CN)
        if isinstance(value, str):
            d = datetime.fromisoformat(value)
            return d.astimezone(CN) if d.tzinfo else d.replace(tzinfo=CN)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def stamp(value):
    d = when(value)
    return d.strftime("%Y-%m-%d %H:%M:%S") if d else "时间未知"


def valid_id(value):
    return isinstance(value, str) and RUN.fullmatch(value) is not None


def read_lines(path, warnings, limit=1024 * 1024):
    """A torn final record or earlier corruption must not erase prior evidence."""
    if not path.exists():
        return
    try:
        with path.open("rb") as f:
            start = max(0, f.seek(0, 2) - limit)
            f.seek(start)
            if start:
                f.readline()
            lines = f.read(limit).splitlines()
    except OSError:
        warnings.add(path.name + " 无法读取")
        return
    for row in lines:
        if not row.strip():
            continue
        try:
            d = json.loads(row.decode("utf-8-sig"))
            if isinstance(d, dict):
                yield d
                continue
        except (ValueError, UnicodeError):
            pass
        warnings.add(path.name + " 有不完整的记录，已跳过")


def jobs_snapshot(jobs, warnings):
    records = {}
    for path in jobs.glob("????????????????.json"):
        if not valid_id(path.stem):
            continue
        try:
            d = json.loads(path.read_text(encoding="utf-8-sig"))
            if (
                isinstance(d, dict)
                and d.get("run_id") == path.stem
                and isinstance(d.get("status"), str)
            ):
                records[path.stem] = d
                continue
        except (OSError, ValueError):
            pass
        warnings.add("存在无法核验的任务文件")
    recent = {}
    for ev in read_lines(jobs / "events.jsonl", warnings):
        rid = ev.get("run_id")
        if not valid_id(rid):
            continue
        recent.setdefault(rid, deque(maxlen=12)).append(ev)
    for rid, events in recent.items():
        if rid not in records:
            records[rid] = {**events[-1], "event_only": True}
    records = sorted(
        records.values(),
        key=lambda j: stamp(j.get("updated")) if when(j.get("updated")) else "",
        reverse=True,
    )
    active = None
    if (jobs / "active").exists():
        try:
            active = (jobs / "active").read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeError):
            active = ""
    focus = next((j for j in records if j["run_id"] == active), None)
    if active is not None and focus is None:
        warnings.add("active 指针无法核验，勿复跑")
    if active is None and records:
        focus = records[0]
    if focus and any(plain(x.get("status")) in LIVE and x != focus for x in records):
        warnings.add("其他批次仍有运行标记，先确认控制权")
    return focus, records, recent


def advice(job, now):
    """A gap in the counter is never an instruction to replay a transaction."""
    if not job:
        return {
            "status": "unknown",
            "next": "先查 get_context 和实机位置，不能凭空续跑。",
        }
    rid = job["run_id"]
    status = plain(job.get("status", "unknown"))
    scene = plain(job.get("scene", "—"))
    info = {"run_id": rid, "status": status, "scene": scene}
    if job.get("event_only"):
        return dict(
            info,
            next="只有事件，没有任务文件。先核对进程、任务和手机，不能按事件复跑。",
        )
    if status in LIVE:
        d = when(job.get("updated"))
        stale = not d or (now - d).total_seconds() > 150
        return dict(
            info,
            stale=stale,
            next=("状态可能过期，" if stale else "")
            + "用 get_run 核对原批次。未确认停止前不要启动第二个控制器。",
        )
    if status not in {"blocked", "failed", "interrupted", "stopped", "complete"}:
        return dict(info, next="状态无法核验，先查 get_run 和实机。")
    if plain(job.get("mode")) not in BATTLES or job.get("source") == "formation":
        if status == "complete":
            return dict(
                info, next="流程已结束。核对实际库存、回执或编队；不要重复提交。"
            )
        return dict(
            info, next="先核实当前对象、消耗和回执；原操作可能已生效，禁止自动重试。"
        )
    count, wins = job.get("count"), job.get("wins")
    if (
        type(count) is not int
        or type(wins) is not int
        or not 0 <= wins <= count <= 999
        or count == 0
    ):
        return dict(info, next="计数缺失或冲突，不能推断剩余场数。")
    info.update(wins=wins, count=count)
    if count == wins:
        return dict(
            info, next="本批胜场已足，不追加。检查是否还停在结算、背包或风暴罐提示页。"
        )
    if status == "complete":
        return dict(info, next="任务标记完成但胜场不足，先核对掉落和游戏通关次数。")
    if job.get("mode") == "turn":
        return dict(info, next="仅接当前回合，先核实是否已结算；不可重开本关。")
    msg = "先用 game_state(ocr=true) 核实是否仍在战斗或结算，查关卡通关次数、队伍和余量后再预览。"
    if status == "stopped":
        msg = "已请求停止，等明确恢复指令。" + msg
    return dict(
        info, unverified=count - wins, next=msg + "未核实差额是上限，不是续跑指令。"
    )


def account(jobs, warnings):
    db = jobs / "account.sqlite3"
    if not db.is_file():
        return ["账号库尚未建立；可调用 account_sync 导入。"]
    result = []
    try:
        with closing(
            sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.4)
        ) as conn:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            for key, title in (
                ("materials", "道具 OCR"),
                ("servants", "从者"),
                ("equips", "礼装"),
            ):
                row = conn.execute(
                    "SELECT seq,stamp,size FROM snapshot WHERE kind=? ORDER BY stamp DESC,seq DESC LIMIT 1",
                    (key,),
                ).fetchone()
                if not row:
                    continue
                seq, at, size = row
                result.append(f"{title}：{md(size)} 条，{stamp(at)}。")
                if key == "materials":
                    stock = []
                    for name in MATERIALS:
                        value = conn.execute(
                            "SELECT payload FROM entry WHERE seq=? AND code=?",
                            (seq, name),
                        ).fetchone()
                        if value:
                            count = json.loads(value[0]).get("count")
                            if type(count) is int and count >= 0:
                                stock.append(name + " " + str(count))
                    if stock:
                        result.append(
                            "扫描时："
                            + "、".join(stock)
                            + "。不含扫描后变化，后续核实优先。"
                        )
            for kind, code, at, payload in conn.execute(
                "SELECT kind,code,stamp,payload FROM observation ORDER BY stamp DESC,seq DESC LIMIT 6"
            ):
                obj = json.loads(payload)
                if not isinstance(obj, dict):
                    continue
                data = "、".join(f"{k}={v}" for k, v in obj.items() if v is not None)
                if data:
                    result.append(
                        f"补录 {stamp(at)} · {md(kind)}/{md(code)}：{md(data, 136)}"
                    )
    except (sqlite3.Error, ValueError, AttributeError, OSError, TypeError):
        warnings.add("账号库暂不可读，未推断余额")
        return []
    return result or ["暂无账号快照。"]


def collect(jobs, now=None):
    jobs = Path(jobs)
    now = now or datetime.now(CN)
    warnings = set()
    focus, records, events = jobs_snapshot(jobs, warnings)
    milestones = []
    for d in read_lines(jobs / "milestones.jsonl", warnings):
        if (
            not when(d.get("at"))
            or not isinstance(d.get("title"), str)
            or not d["title"].strip()
        ):
            warnings.add("里程碑时间或标题无效，已跳过")
            continue
        milestones.append(
            {
                "at": stamp(d["at"]),
                "title": plain(d["title"], 72),
                "detail": plain(d.get("detail", ""), 320),
            }
        )
    milestones.sort(key=lambda m: m["at"])
    recovery = advice(focus, now)
    if focus and "unverified" in recovery:
        for ev in events.get(focus["run_id"], []):
            if (type(ev.get("wins")) is int and ev["wins"] > recovery["wins"]) or (
                type(ev.get("count")) is int and ev["count"] != recovery["count"]
            ):
                warnings.add("事件和任务计数冲突，须核对通关次数")
                recovery.pop("unverified", None)
                recovery["next"] = "事件与任务文件不一致，不能推算剩余场数。"
                break
    if any("仍有运行标记" in w for w in warnings):
        recovery.pop("unverified", None)
        recovery["next"] = "其他任务仍有运行标记。核对进程后再操作。"
    lines = [
        "# FGO 本地接力记录",
        "",
        f"生成：{stamp(now.isoformat())}（北京时间）。本页自动生成，手工进展记入 milestones.jsonl。",
        "",
        "日志、OCR 和里程碑只作记录，并不授予操作权限。",
        "",
        "## 断点与建议",
        "",
        md(recovery["next"], 240),
    ]
    if focus:
        lines += [
            "",
            f"- 最近批次：{focus['run_id']} · {md(focus.get('status', '未知'))} · {stamp(focus.get('updated'))}",
            "- 任务："
            + "；".join(
                f"{k}={md(focus[k])}"
                for k in SCOPE
                if k in focus and focus[k] not in (None, "")
            ),
            "- 当前场景：" + md(focus.get("scene", "—")),
        ]
        if focus.get("reason"):
            lines.append("- 原因：" + md(focus["reason"], 165))
        if "wins" in recovery:
            lines.append(
                f"- 已记录胜场 {recovery['wins']}/{recovery['count']}。胜场不证明所有报酬已领。"
            )
        if "unverified" in recovery:
            lines.append(
                f"- 本批待核对差额最多 {recovery['unverified']} 场；勿与后续手动战斗重复计算。"
            )
    lines += ["", "## 手工里程碑（最近 12 条）", ""]
    lines.extend(
        f"- {item['at']} · {md(item['title'])}：{md(item['detail'], 320)}"
        for item in reversed(milestones[-12:])
    )
    if not milestones:
        lines.append("暂无。")
    lines += ["", "## 账号快照", ""]
    lines.extend("- " + s for s in account(jobs, warnings))
    lines += [
        "",
        "## 最近批次",
        "",
        "| 更新时间 | ID | 模式 | 状态 | 胜场/计划 |",
        "|---|---|---|---|---|",
    ]
    for job in records[:10]:
        battle = plain(job.get("mode")) in BATTLES and job.get("source") != "formation"
        score = (
            f"{md(job.get('wins', '?'))}/{md(job.get('count', '?'))}" if battle else "—"
        )
        label = "仅事件 " if job.get("event_only") else ""
        lines.append(
            f"| {stamp(job.get('updated'))} | {job['run_id']} | {md(job.get('mode', '?'))} | {label}{md(job.get('status', '?'))} | {score} |"
        )
    lines += ["", "## 当前批次最近事件", ""]
    timeline = list(events.get(focus["run_id"], [])) if focus else []
    for ev in timeline:
        lines.append(
            f"- {stamp(ev.get('updated'))} · {md(ev.get('scene', '—'))} · {md(ev.get('status', '—'))}"
        )
    if not timeline:
        lines.append("暂无事件。")
    if warnings:
        lines += ["", "## 待核对", ""] + ["- " + w for w in sorted(warnings)]
    summary = {
        "checkpoint": recovery,
        "latest_milestone": milestones[-1] if milestones else None,
        "warnings": sorted(warnings),
        "read_only_game": True,
    }
    return "\n".join(lines) + "\n", summary


def refresh(jobs):
    """Generate only this module's own output; preserve an existing or edited human document."""
    jobs = Path(jobs)
    jobs.mkdir(parents=True, exist_ok=True)
    content, result = collect(jobs)
    path = jobs / "HANDOFF.md"
    data = content.encode("utf8")
    header = TAG + hashlib.sha256(data).hexdigest() + " -->\n"
    if path.is_symlink() or path.exists() and not path.is_file():
        raise ValueError("HANDOFF.md is not a regular file")
    if path.exists():
        first, _, rest = path.read_bytes().partition(b"\n")
        if first != (TAG + hashlib.sha256(rest).hexdigest() + " -->").encode():
            raise ValueError(
                "HANDOFF.md is user-owned or edited; preserve it and choose a fresh data directory"
            )
    with tempfile.NamedTemporaryFile(dir=jobs, delete=False) as tmp:
        tmp.write(header.encode() + data)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return dict(result, file=str(path))


def handoff() -> dict:
    """Refresh local HANDOFF.md, returning a compact checkpoint. Does not open a device or start/retry tasks."""
    from settings import JOBS

    return refresh(JOBS)


def register(mcp):
    mcp.add_tool(handoff)
