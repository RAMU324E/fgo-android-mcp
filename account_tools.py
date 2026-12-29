"""Device-free account and Atlas MCP tools. Registration never creates data or connects to a phone."""

from __future__ import annotations
from contextlib import contextmanager
from typing import Literal
from account_db import connect, sync, history, entries, record
from account_growth import growth
from account_combat import lookup, team, np_damage, damage_calibration

Kind = Literal["servants", "equips", "materials"]


@contextmanager
def session():
    from settings import JOBS, ROOT, MAA

    with connect(JOBS) as db:
        summary = sync(db, ROOT, MAA)
        yield db, summary


def account_sync() -> dict:
    """Import complete dated scans into this data root's SQLite history; duplicates are ignored."""
    with session() as (_, summary):
        return summary


def account_query(
    kind: Kind,
    query: str = "",
    offset: int = 0,
    detail: bool = False,
    copy: str = "main",
) -> dict:
    """Search latest scan; detail=true returns exact ID (materials: exact name) plus observations and history. Absence is not zero."""
    with session() as (db, summary):
        if detail and not query:
            raise ValueError("exact item ID/name required")
        data = (
            history(db, kind, query, copy)
            if detail
            else entries(db, kind, query, offset, copy)
        )
        if summary["skipped"]:
            data["invalid_sources"] = summary["skipped"]
        return data


def account_record(
    kind: Kind,
    code: str,
    fields: dict,
    source: str,
    copy: str = "main",
    observed_at: str | None = None,
) -> dict:
    """Append confirmed facts only (no phone changes). Materials: count. Servants: level,ascension,skills[3],append[5],np,bond,bond_limit,coins,grails,grand,grand_nodes,atk. Null clears a fact. ISO dates default to China time."""
    with session() as (db, _):
        return record(db, kind, code, fields, source, copy, observed_at)


def growth_plan(plans: list[dict], reserve: dict[str, int] | None = None) -> dict:
    """Plan only. Each: {id,start:{level,ascension,grails,skills,append},goal:{level,ascension,skills,append}}. Null array slots skip. Missing starts use confirmed observations. Extra reserve can only raise protected floors."""
    with session() as (db, _):
        return growth(db, plans, reserve)


def atlas_lookup(servant_id: int) -> dict:
    """CN Atlas skill/NP IDs and direct NP charge by level, including different forms and upgrades."""
    return lookup(servant_id)


def team_check(
    slots: list[dict], casts: list[dict], np_order: list[int], cost_limit: int = 0
) -> dict:
    """One-turn model: slots {id,initial_np,support?,ce_id?,ce_cost?,ascension_form?}; casts {slot,skill_id,level,target?}; all positions start at 1. Only direct gains."""
    with session() as (db, _):
        return team(db, slots, casts, np_order, cost_limit)


def register(mcp):
    for tool in (
        account_sync,
        account_query,
        account_record,
        growth_plan,
        atlas_lookup,
        team_check,
        np_damage,
        damage_calibration,
    ):
        mcp.add_tool(tool)
