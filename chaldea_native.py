"""Local offline MaaFGO validation in a disposable process, never a controller."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def validate(doc):
    # Maa DLLs and log handles live until process exit. The parent owns cleanup.
    with TemporaryDirectory() as tmp:
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-X",
                    "utf8",
                    str(Path(__file__).resolve()),
                ],
                input=json.dumps(doc).encode(),
                cwd=tmp,
                capture_output=True,
                timeout=30,
            )
        except subprocess.TimeoutExpired:
            raise ValueError("MaaFGO 离线转换超时") from None
        if proc.returncode:
            raise ValueError("本机 MaaFGO 离线校验失败，请检查镜像及 PC 运行库")
        result = json.loads((Path(tmp) / "check.json").read_bytes())
    if "error" in result:
        raise ValueError(result["error"])
    return result


def _check(doc):
    # Prime platform.uname: Python uses a Windows subprocess to read its version.
    import platform

    platform.uname()

    def offline(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "subprocess.Popen"):
            raise RuntimeError("offline validation only")

    sys.addaudithook(offline)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import native
    import battle_runtime

    native.ROOT = Path.cwd()
    sys.path.insert(0, str(native.PROJECT / "agent/custom"))
    import mfaalog

    mfaalog._diagnostic_handler = False
    _resources = native.setup(offline=True, battle=True)
    from support_action import _ce_template_paths

    criteria, plan = battle_runtime.validate_document(doc)
    directory = native.PROJECT / "resource/base/image/lizhuang"
    for spec in criteria["ce_specs"]:
        paths = _ce_template_paths(
            str(directory), spec["name"], spec["status"], spec["id"]
        )
        if not any(Path(p).is_file() for p in paths):
            raise ValueError(f"缺少助战礼装识别模板 {spec['id']}")
    attacks = [a["attacks"] for a in doc["actions"] if a["type"] == "attack"]
    swaps = len((doc.get("delegate") or {}).get("replaceMemberIndexes") or [])
    if not plan or len(plan.turns) != len(attacks):
        raise ValueError("原生回合数不一致")
    if (
        sum(len(t.skill_sequence) for t in plan.turns)
        != len(doc["actions"]) - len(attacks) + swaps
    ):
        raise ValueError("原生转换丢失技能或换人")
    for t, cards in zip(plan.turns, attacks):
        if len(t.card_sequence) != len(cards) or list(t.np_order) != [
            a["svt"] + 1 for a in cards if a["isTD"]
        ]:
            raise ValueError("原生转换丢失指令卡或宝具顺序")
    return {
        "turns": len(attacks),
        "support": criteria["support_type"],
        "bond_ce": criteria["ce_bond"],
    }


if __name__ == "__main__":
    try:
        output = _check(json.load(sys.stdin))
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        output = {"error": str(exc)[:160]}
    Path("check.json").write_text(json.dumps(output), encoding="utf8")
