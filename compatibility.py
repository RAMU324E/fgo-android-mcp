"""Read-only comparison against the tested CN B-server combination. No sync or game input."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from settings import MAA, ROOT, SERIAL

GAME = "com.bilibili.fatego"
ANDROID = "com.aliothmoon.maafw.maafgo"
MIRROR = ROOT / "maa68-runtime"
PROJECT = f"/sdcard/Android/data/{ANDROID}/files/pi/"
FILES = {
    "interface.json": "90b71b8f474c4d529c8d3f4b36dfe44fbef461ebed81c5204b5e8b6dc88d55ad",
    "resource/cn/image/CommandCards/_composition/np/106500/card_servant_np.png": "30b9426063f096dedcc2930b3447da41589ca62cd7fd01c1f37b94f152199103",
    "resource/base/pipeline/自动战斗_特殊技能.json": "521ece7980a171426ccf83e7816eb49d81fe2b55b284a1ee686a201c1bbbca77",
}


def digest(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def version(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))["version"]


def shell(*args):
    if not SERIAL:
        raise ValueError("device not configured")
    return subprocess.check_output(
        ["adb", "-s", SERIAL, "shell", *args], timeout=10, stderr=subprocess.DEVNULL
    ).decode("utf-8", errors="replace")


def package_version(name):
    found = re.findall(r"(?m)^\s*versionName=(\S+)", shell("dumpsys", "package", name))
    if len(set(found)) != 1:
        raise ValueError("package version unavailable")
    return found[0]


def report(device=False):
    rows = {}

    def check(label, expected, fn, *args):
        try:
            value = fn(*args)
            state = "ok" if value == expected else "changed"
        except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError):
            value, state = None, "unavailable"
        rows[label] = dict(status=state, expected=expected, actual=value)

    check("desktop", "v2.0.61", version, MAA / "interface.json")
    check("android project", "v1.2.28", version, MIRROR / "interface.json")
    check("catalog", FILES["interface.json"], digest, ROOT / "maa68-interface.json")
    for path, expected in FILES.items():
        check("mirror " + path, expected, digest, MIRROR / path)
    if device:
        for name, expected in [(GAME, "2.129.1"), (ANDROID, "2.0.70")]:
            check(name, expected, package_version, name)
        for path, expected in FILES.items():
            check("phone " + path, expected, lambda p: shell("sha256sum", p).split()[0], PROJECT + path)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", action="store_true", help="also read the configured phone")
    rows = report(parser.parse_args().device)
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    raise SystemExit(int(any(row["status"] != "ok" for row in rows.values())))
