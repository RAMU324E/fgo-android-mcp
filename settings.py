import os
import sys
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.getenv("FGO_DATA", HERE.parent)).resolve()
config_file = ROOT / "fgo-local.json"
config = (
    json.loads(config_file.read_text(encoding="utf-8-sig"))
    if config_file.exists()
    else {}
)
MAA = Path(os.getenv("FGO_MAA", config.get("maa", ROOT / "MaaFgo"))).resolve()
SERVER = ROOT / "scrcpy-server-v3.3.4"
SERIAL = os.getenv("FGO_SERIAL", config.get("serial", ""))
JOBS = ROOT / "fgo-runs"
JOBS.mkdir(parents=True,exist_ok=True)


def plan():
    sys.path[:0] = [str(MAA / "agent"), str(MAA / "agent/custom")]
    from battle.data.chaldea_converter import convert_chaldea_actions_to_battle_plan

    data = json.loads((HERE / "1228_caster.json").read_text(encoding="utf-8-sig"))
    t = convert_chaldea_actions_to_battle_plan(
        data["actions"], data["delegate"], data["team"]["mysticCode"]["mysticCodeId"]
    ).turns[0]
    seq = [
        (getattr(i, "servant_slot", 0), i.skill_index, i.target_ally)
        for i in t.skill_sequence
    ]
    if seq != [
        (3, 1, None),
        (1, 1, 1),
        (1, 2, 1),
        (2, 1, 2),
        (2, 2, 2),
        (0, 2, 2),
    ] or t.np_order != (1, 2):
        raise ValueError("unexpected rotation")
    return seq, t.np_order
