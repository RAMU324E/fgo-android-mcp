"""Local MCP surface for FP crafting. Preview and checkpoint reads never connect."""

from datetime import datetime

from fp_ledger import brief, path, read
from fp_plan import make_plan, require
from jobs_api import preview
from settings import JOBS, ROOT


def preview_fp_craft(
    equip_id: int,
    goal: int,
    reserve: int,
    max_draws: int,
    batch: int = 100,
    stars: list[int] | None = None,
    protected: list[int] | None = None,
    upgrade: bool = False,
    sell: bool = False,
    to_next: int | None = None,
    dry_run: bool = True,
) -> dict:
    """CN FP craft, preview only. Use raw equip ID, unique highest locked MLB 4/5-star.
    max_draws includes free rolls. dry_run worker navigates only. No refill or quartz.
    """
    plan = make_plan(
        ROOT,
        equip_id,
        goal,
        reserve,
        max_draws,
        batch,
        stars,
        protected,
        upgrade,
        sell,
        to_next,
        dry_run,
    )
    return build(plan)


def build(plan, **extra):
    result = dict(
        craft=plan,
        quartz=0,
        max_fp=0
        if plan["dry_run"] or plan["target"]["level"] >= plan["goal"]
        else plan["max_draws"] * 200,
        protected_count=len(plan["protected"]),
    )
    if plan["target"]["level"] >= plan["goal"] and not extra.get("rebase"):
        return dict(result, ready=False, reason="快照中已达标，不创建执行计划")
    require(plan["dry_run"] or plan["max_draws"] > 0, "执行时需要明确的抽数上限")
    return dict(
        preview(dict(mode="fp_craft", craft=plan, **extra)),
        ready=True,
        quartz=0,
        max_fp=result["max_fp"],
        protected_count=result["protected_count"],
    )


def fp_checkpoint(session_id: str) -> dict:
    """Read a local crafting session (ID is its FIRST run_id). No image or device."""
    s = read(path(JOBS, session_id))
    return dict(brief(s), updated=s["updated"], last=s["last"])


def preview_fp_resume(
    session_id: str, rebase: bool = False, keep_servants: bool = False
) -> dict:
    """Resume at the terminal. Rebase only on a NEW verified scan after reconciliation;
    excludes old stock and charges the full pending draw against the original limit.
    keep_servants permanently disables NP upgrades and sales for the rest of this session.
    """
    s = read(path(JOBS, session_id))
    require(s["phase"] not in ("complete", "limited"), "批次已结束，不能重复派发")
    plan = s["plan"]
    if rebase:
        new = make_plan(
            ROOT,
            plan["target"]["id"],
            plan["goal"],
            plan["reserve"],
            plan["max_draws"],
            plan["batch"],
            plan["stars"],
            plan["protected"],
            plan["upgrade"],
            plan["sell"],
            dry_run=plan["dry_run"],
        )
        require(
            datetime.fromisoformat(new["stamp"]).timestamp() > s["updated"]
            and new["target"]["level"] >= s["target"]["level"]
            and new["target"]["name"] == s["target"]["name"],
            "请先复核并导出新的完整快照",
        )
        plan = new
    data = build(
        plan,
        resume_session=session_id,
        resume_revision=s["revision"],
        rebase=rebase,
        keep_servants=keep_servants or s.get("keep_servants", False),
    )
    pending = s["pending"] or {}
    remaining = plan["max_draws"] - s["draws"] - pending.get("batch", 0)
    if (
        plan["dry_run"]
        or plan["target"]["level"] >= plan["goal"]
        or s["remaining"] == 0
    ):
        remaining = 0
    return dict(data, checkpoint=brief(s), draws_left=remaining, max_fp=remaining * 200)


def register(mcp):
    for tool in (preview_fp_craft, fp_checkpoint, preview_fp_resume):
        mcp.add_tool(tool)
