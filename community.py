"""Offline community recipe review and ten-party roster checks. No device calls."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from pydantic import StrictInt

from battle_bridge import MAX_BYTES, PROJECT, ROOT, describe_recipe
from catalog import latest_roster_scan
from share import regular

FIXED_WARNING = "BBC 按波次执行；已按每波有效回合数展开为原生固定回合。实战提前或延后清场时，后续动作不会自动等待对应波次，请检查回合安排。"


def _convert(config):
    # Run only the synced importer, without loading the controller or the
    # chaldea package initializer (which imports online clients and Maa DLLs).
    if not (PROJECT / "agent/chaldea/bbc_importer.py").is_file():
        raise ValueError("本地 Android 镜像缺少 MaaFGO 的 BBC 导入器")
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", _IMPORTER, str(PROJECT)],
        input=json.dumps(config, ensure_ascii=False).encode(),
        capture_output=True,
        timeout=12,
    )
    if proc.returncode:
        raise ValueError(
            "MaaFGO BBC conversion failed: "
            + proc.stderr.decode("utf8", "replace")[-340:]
        )
    return json.loads(proc.stdout)


_IMPORTER = """
import json, sys, types
from pathlib import Path
root = Path(sys.argv[1])
pkg = types.ModuleType('offline_chaldea')
pkg.__path__ = [str(root / 'agent' / 'chaldea')]
sys.modules[pkg.__name__] = pkg
from offline_chaldea.bbc_importer import convert_bbc_document
print(json.dumps(convert_bbc_document(json.load(sys.stdin), root=root)))
"""


def _review(filename):
    if (
        not filename.endswith(".json")
        or any(c in filename for c in "/\\:")
        or Path(filename).name != filename
    ):
        raise ValueError("Use a JSON basename under FGO_DATA/bbc")
    directory = ROOT / "bbc"
    if not directory.is_dir() or filename not in {
        p.name for p in directory.glob("*.json")
    }:
        raise ValueError("BBC file not found under FGO_DATA/bbc")
    path = regular(ROOT, "bbc/" + filename)
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("BBC file exceeds 2 MB")
    cfg = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(cfg, dict) or str(cfg.get("server", "CH")).upper() not in (
        "CN",
        "CH",
    ):
        raise ValueError("Expected a CN/CH BBchannel settings object")
    doc, warnings = _convert(cfg)
    doc["_conversionWarnings"] = warnings
    info = describe_recipe(doc)
    blockers = []
    if not all(info["party"][:3]):
        blockers.append("缺少确定的前排从者")
    if cfg.get("onlyFriendAssist"):
        blockers.append("仅好友限制无法迁移，不能默认为不限好友")
    if not info["bbc"]["fixed_turns"]:
        blockers.append("没有固定攻击回合，不把空脚本转为通用自动战斗")
    if sum(info["bbc"]["wave_turns"]) != info["bbc"]["fixed_turns"]:
        blockers.append("波次与转换后的攻击回合数不一致")
    # Do not silently accept new warnings after an upstream update.
    if any(w != FIXED_WARNING for w in warnings):
        blockers.append("有固定回合以外的转换警告，先核对并调整原作业")
    payload = json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2).encode()
    if len(payload) > MAX_BYTES:
        blockers.append("转换结果超过本地作业大小上限")
    review = sha256(raw + b"\0" + payload).hexdigest()
    return {
        **info,
        "review_digest": review,
        "blockers": blockers,
        "empty_slots": [i for i, sid in enumerate(info["party"], 1) if not sid],
        "output": "local/bbc-" + review[:20] + ".json",
    }, payload


def preview_bbc(filename: str) -> dict:
    """Read one local FGO_DATA/bbc/*.json basename. Report fixed turns, losses and support; no save or phone."""
    return _review(filename)[0]


def save_bbc(filename: str, review_digest: str) -> dict:
    """Recheck a preview_bbc digest, create a new local Chaldea recipe only. No device or run."""
    report, payload = _review(filename)
    if report["review_digest"] != review_digest:
        raise ValueError("BBC source or conversion changed; preview again")
    if report["blockers"]:
        raise ValueError("; ".join(report["blockers"]))
    return write_recipe(report["output"], payload)


def write_recipe(output, payload):
    """Internal, generated local keys only; never overwrite another recipe."""
    key = output.removeprefix("local/")
    if not key.endswith(".json") or any(ch in key for ch in "/\\:"):
        raise ValueError("Invalid recipe key")
    directory = ROOT / "recipes"
    directory.mkdir(exist_ok=True)
    if directory.resolve() != ROOT.resolve() / "recipes":
        raise ValueError("Expected a local recipes folder")
    dest = directory / key
    try:
        with dest.open("xb") as f:
            f.write(payload)
    except FileExistsError:
        regular(ROOT, "recipes/" + dest.name)
        if dest.stat().st_size != len(payload) or dest.read_bytes() != payload:
            raise ValueError("Refusing to overwrite a different local recipe")
    return {
        "recipe": output,
        "digest": sha256(payload).hexdigest(),
        "next": "preview_battle with count=1, manual and equip=false; check support, CEs and reserves",
    }


def _stock(kind, requested):
    stamp, rows = latest_roster_scan(kind)
    if kind == "servants":
        known = {json.loads(raw).get("collection_no") for _, _, raw in rows}
    else:
        known = {int(code) for code, _, _ in rows}
    return {
        "as_of": stamp,
        "matched": len(requested & known),
        "unconfirmed": sorted(requested - known),
    }


def relay_check(
    party_collection_nos: list[list[StrictInt]],
    equip_ids: list[list[StrictInt]] | None = None,
    remaining_turns: StrictInt | None = None,
    wave_turns: list[StrictInt] | None = None,
    boss_reserve: StrictInt = 4,
    check_inventory: bool = False,
) -> dict:
    """Offline ten teams x three collection numbers. CE IDs: 0 means empty. Optional dated inventory match. Budget counts remaining pre-boss waves only."""
    errors = []
    checked = []
    stock = {}
    for key, rows in (("servant", party_collection_nos), ("equip", equip_ids)):
        if key == "equip" and rows is None:
            continue
        if (
            not isinstance(rows, list)
            or len(rows) != 10
            or any(not isinstance(row, list) or len(row) != 3 for row in rows)
        ):
            raise ValueError(f"{key}: expected ten teams of three")
        seen = {}
        for team, row in enumerate(rows, 1):
            for slot, value in enumerate(row, 1):
                pos = [team, slot]
                if (
                    type(value) is not int
                    or value < 0
                    or (key == "servant" and not value)
                ):
                    errors.append({"kind": key, "invalid_at": pos})
                elif value:
                    if value in seen:
                        errors.append(
                            {
                                "kind": key,
                                "id": value,
                                "first": seen[value],
                                "again": pos,
                            }
                        )
                    else:
                        seen[value] = pos
        checked.append(key)
        if check_inventory:
            stock[key] = _stock(key + "s", set(seen))
    budget = None
    if remaining_turns is not None or wave_turns is not None:
        if (
            type(remaining_turns) is not int
            or not 0 <= remaining_turns <= 25
            or not isinstance(wave_turns, list)
            or len(wave_turns) > 9
            or any(type(n) is not int or not 1 <= n <= 25 for n in wave_turns)
            or type(boss_reserve) is not int
            or not 1 <= boss_reserve <= 25
        ):
            raise ValueError(
                "Provide countdown 0..25 and 0..9 positive pre-boss wave estimates"
            )
        left = remaining_turns - sum(wave_turns)
        budget = {
            "boss_turns": left,
            "reserve": boss_reserve,
            "margin": left - boss_reserve,
            "reserve_met": left >= boss_reserve,
        }
    return {
        "checked": checked,
        "roster_ok": not errors,
        "errors": errors,
        "budget": budget,
        "inventory": stock,
        "scope": "roster_ok 仅指格式和查重。库存未命中不等于未持有；未核礼装效果或实机编队。回合预算不预支停表。",
    }
