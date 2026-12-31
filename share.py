"""Prepare local files only. No phone imports, subprocess calls, credential stores or network."""

from __future__ import annotations

import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import stat
import struct
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
PROJECT = "fgo-android-mcp"
# Opt in per file. Never walk a checkout, include local recipes or rely on .gitignore.
SOURCE = set(
    """
account_atlas_build account_combat account_db account_growth account_tools
battle_bridge battle_runtime board catalog check_mcp community console_data console_plan
chaldea_search chaldea_estimate chaldea_native chaldea_plans team_match
test_chaldea_search test_chaldea_estimate test_chaldea_plans test_team_match
console_templates console_tools engine finisher grails grand_chain jobs_api native navigate
fp_craft fp_draw fp_equip fp_equip_vision fp_ledger fp_plan fp_servant_vision fp_servants fp_tools fp_ui
test_fp_craft test_fp_draw test_fp_equip test_fp_servants
operations compatibility exp_sale test_exp_sale progression replay server settings setup_local share shop tc_farm
tc_loop tc_ocr tc_run tc_stream test_account test_battle_bridge test_console
test_community test_input_reservation test_sharing worker
""".split()
)
PUBLIC = {name + ".py" for name in SOURCE} | {
    "README.md",
    "requirements.txt",
    "console.html",
    "docs/account.md",
    "docs/acceptance.md",
    "docs/battle.md",
    "docs/console.md",
    "docs/sharing.md",
    "docs/maintenance.md",
    "docs/fp_craft.md",
}
OPTIONAL = {
    "LICENSE",
    "LICENSE.md",
    "NOTICE",
    "docs/progression.md",
    "test_progression.py",
    "test_grails.py",
    "test_grand_chain.py",
    "docs/grand_chain.md",
    "docs/grails.md",
    "docs/exp_sale.md",
}
# Pinned reviewed presets (LF-normalised); prevents a saved personal formation
# or renamed export silently changing a public release.
PINNED = {
    "recipes/archer_bond.json": "d0014cd9fb05034358bc6afe6ab71a49dae2fdbfc657600c857d5f9ac6c22f7d",
    "recipes/lancer_bond.json": "32641b7abb41d1e919be7f3e398cd196c95f80889f48d80b71f804ddae649100",
    "recipes/unlock_archer_full.json": "2353503e37cd7383f812432790175a65c0607d4224c6d2773476cb02b5fde34b",
    "account_atlas.json.gz": "4ea90adf4c54ec156f03f390c20448c2bfeb9878b23aee007d757fe06db1df86",
    "1228_caster.json": "47f5901e85b2a44763d34664e097b2a81111cd7330dff9e9488bb1a3a6327e31",
    "recipes/grand_archer.json": "26f2e12d82c4c9f6f8f0a0826adfc850d4118dd09b6391b0ddb9b7062a25cca1",
    "recipes/grand_assassin.json": "0538aa8f73aac7fb6e2a4a5b20de587d274dfa5bf8f32d1daecc586551a28bde",
    "recipes/grand_assassin_shiki.json": "837d1727d3a9214360575f326a8974da3113af48d09982c045a1bc75b0dbb2c7",
    "recipes/grand_lancer.json": "9fb6e10c9eb652ae548b1e6e8a17a093d25508cae7e815d8f152b15f43fa0a44",
    "recipes/unlock_archer.json": "2aa6ae3477f16601cf4a2e08d3735471ebd9b4d1d1ffc75129d8f02c8f077506",
    "recipes/unlock_lancer.json": "6b772c14b929193b08185ee237801241decd3ccb086187185b7d572446b8d633",
}
PATTERNS = {
    "local absolute path": r"(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]|/(?:Users|home|mnt|Volumes)/)",
    "private IPv4": r"(?<![\d.])(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}(?![\d.])",
    "device identifier": r"(?<![\w])(?=[A-Z0-9]{10,24}\b)(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)[A-Z0-9]{10,24}\b",
    "literal credential": r"""(?i)(?:api[_-]?key|authorization|access[_-]?token|password|client[_-]?secret)['"]?\s*[:=]\s*['"][^'"]{8,}""",
    "embedded private content": r"(?i)(?:data:image/\w+;base64,|-----BEGIN [^-\n]*PRIVATE KEY-----)",
}


def regular(root, name):
    """Reject links and reparse points, including directory junctions."""
    path = root.resolve()
    for piece in Path(name).parts:
        if piece in {".", ".."} or not piece or Path(piece).is_absolute():
            raise ValueError("Unsafe archive path")
        path = path / piece
        info = path.lstat()
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError(f"Refusing linked file: {name}")
    if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Invalid file: {name}")
    return path


def validate_text(name, data):
    text = data.decode("utf-8-sig")
    if "\0" in text:
        raise ValueError(f"{name}: non-text bytes")
    for label, pattern in PATTERNS.items():
        match = re.search(pattern, text)
        if match:
            n = text.count("\n", 0, match.start()) + 1
            raise ValueError(
                f"{name}:{n}: {label}; inspect and remove before packaging"
            )
    if name.endswith(".py"):
        tree = ast.parse(text, filename=name)
        # Catch accidental literal defaults for these environment variables even for short USB serials.
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or len(node.args) < 2:
                continue
            key, default = node.args[:2]
            if (
                isinstance(key, ast.Constant)
                and key.value in ("FGO_SERIAL", "FGO_DATA", "FGO_MAA")
                and isinstance(default, ast.Constant)
                and default.value
            ):
                raise ValueError(f"{name}:{node.lineno}: configured local default")
    return text


def public_files(root):
    names = PUBLIC | PINNED.keys() | {k for k in OPTIONAL if (root / k).exists()}
    files = {}
    for name in sorted(names):
        path = regular(root, name)
        if path.stat().st_size > 8_000_000:
            raise ValueError(f"Oversized public file: {name}")
        buf = path.read_bytes()
        if not name.endswith(".gz"):
            buf = buf.replace(b"\r\n", b"\n")
            if name not in PINNED:
                validate_text(name, buf)
        if name in PINNED and sha256(buf).hexdigest() != PINNED[name]:
            raise ValueError(
                f"{name}: not the approved public payload; review before updating the pinned digest"
            )
        files[name] = buf
    # Unreviewed scripts are never included. Report any direct source dependency
    # accidentally omitted from the allowlist before handing the zip to a user.
    for name, data in files.items():
        if not name.endswith(".py"):
            continue
        for node in ast.walk(ast.parse(data.decode("utf-8-sig"))):
            if isinstance(node, ast.Import):
                modules = [entry.name for entry in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            else:
                continue
            for module in modules:
                dep = module.split(".")[0] + ".py"
                if (root / dep).is_file() and dep not in files:
                    raise ValueError(f"{name}: review missing module {dep}")
    return files


def references(root):
    """Statically discover literal project crops. Include variable-driven cases explicitly."""
    names = {
        "boardcg",
        "card2",
        "list3",
        "friends",
        "top4",
        "sup4",
        "missions2",
        "defeat",
    }
    for src in sorted(SOURCE):
        if src.startswith("test_") or src in ("share", "server", "check_mcp"):
            continue
        tree = ast.parse(regular(root, src + ".py").read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                match = re.fullmatch(r"tc-([a-zA-Z0-9_-]+)\.png", node.value)
                if match:
                    names.add(match[1])
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            pos = {"same": 1, "locate": 1, "read": 0, "ref": 0}.get(name)
            if pos is not None and len(node.args) > pos:
                v = node.args[pos]
                if (
                    isinstance(v, ast.Constant)
                    and isinstance(v.value, str)
                    and re.fullmatch("[a-zA-Z0-9_-]+", v.value)
                ):
                    names.add(v.value)
    return sorted("tc-" + s + ".png" for s in names)


def read_png(root, name):
    p = regular(root, name)
    if p.stat().st_size > 12 * 1024 * 1024:
        raise ValueError(f"{name}: oversized PNG")
    buf = p.read_bytes()
    if (
        buf[:8] != b"\x89PNG\r\n\x1a\n"
        or buf[12:16] != b"IHDR"
        or len(buf) < 33
        or buf[-8:-4] != b"IEND"
    ):
        raise ValueError(f"{name}: invalid PNG header/footer")
    w, h = struct.unpack(">II", buf[16:24])
    if (w, h) not in ((960, 540), (1280, 720), (1440, 3200), (3200, 1440)):
        raise ValueError(f"{name}: unrecognised resolution {w}x{h}")
    if name == "tc-defeat.png" and w not in (960, 1280):
        raise ValueError("tc-defeat.png: full game viewport required")
    return buf


def calibration_files(root, data):
    names = references(root)
    missing = [n for n in names if not (data / n).is_file()]
    if missing:
        raise ValueError("Missing local references: " + ", ".join(missing))
    return {name: read_png(data, name) for name in names}


def archive(output, kind, files):
    if output.suffix.lower() != ".zip":
        raise ValueError("output must be a new .zip file")
    if kind == "private-calibration" and not output.name.lower().startswith("private-"):
        raise ValueError("Private archives require a private- filename")
    if kind == "public" and output.name.lower().startswith("private-"):
        raise ValueError("Reserved filename prefix: private-")
    prefix = PROJECT + "/" if kind == "public" else ""
    manifest = {
        "kind": kind,
        "schema": 1,
        "files": {k: sha256(v).hexdigest() for k, v in sorted(files.items())},
    }
    marker = "MANIFEST.json" if kind == "public" else "PRIVATE-CALIBRATION.json"
    entries = {**files, marker: json.dumps(manifest, indent=2, sort_keys=True).encode()}
    with output.open("xb") as target:
        with ZipFile(target, "w") as z:
            for name, buf in sorted(entries.items()):
                member = ZipInfo(prefix + name)
                member.create_system = 3
                member.external_attr = 0o100644 << 16
                z.writestr(member, buf, compress_type=ZIP_DEFLATED, compresslevel=6)
    return {
        "kind": kind,
        "files": len(files),
        "bytes": output.stat().st_size,
        "sha256": sha256(output.read_bytes()).hexdigest(),
        "local_only": True,
    }


def client_config(client, server, python, data, maa, serial=""):
    if not python.is_file() or not server.is_file():
        raise ValueError("Python executable and server.py must exist")
    if client not in ("antigravity", "claude", "claude-code", "codex", "stdio"):
        raise ValueError("invalid client")
    env = {}
    if data is not None:
        env["FGO_DATA"] = str(data.resolve())
        if maa is not None:
            env["FGO_MAA"] = str(maa.resolve())
    elif maa is not None or serial:
        raise ValueError("specify --data before adding private settings")
    if serial:
        if not re.fullmatch(r"[\w.:-]{1,120}", serial, re.ASCII):
            raise ValueError("invalid serial")
        env["FGO_SERIAL"] = serial
    options = {
        "command": str(python.absolute()),
        "args": ["-X", "utf8", "-B", str(server.resolve())],
    }
    if env:
        options["env"] = env

    def quote(s):
        if any(ord(c) < 32 or ord(c) == 127 for c in s):
            raise ValueError("invalid configuration value")
        return json.dumps(s, ensure_ascii=False)

    if client == "codex":
        return "\n".join(
            [
                "[mcp_servers.fgo-android]",
                "command = " + quote(options["command"]),
                "args = [" + ", ".join(map(quote, options["args"])) + "]",
                "startup_timeout_sec = 30",
                *(["[mcp_servers.fgo-android.env]"] if env else []),
                *(k + " = " + quote(v) for k, v in env.items()),
                "",
            ]
        )
    if client == "claude-code":
        options["type"] = "stdio"
    obj = options if client == "stdio" else {"mcpServers": {"fgo-android": options}}
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def check(root, data, maa):
    missing = []
    invalid = []
    for n in references(root):
        try:
            read_png(data, n)
        except FileNotFoundError:
            missing.append(n)
        except (OSError, ValueError):
            invalid.append(n)
    runtime = [
        "maa68-interface.json",
        "maa68-runtime/interface.json",
        "maa68-runtime/agent",
        "maa68-runtime/resource/base",
        "maa68-runtime/resource/cn",
        "scrcpy-server-v3.3.4",
    ]
    desktop = [
        "maafw",
        "python/Lib/site-packages/maa",
        "agent/battle",
        "resource/base/model/ocr/keys.txt",
        "resource/base/model/ocr/rec.onnx",
        "resource/base/model/ocr/det.onnx",
    ]
    return {
        "missing_calibration": missing,
        "invalid_calibration": invalid,
        "missing_data": [n for n in runtime if not (data / n).exists()],
        "missing_maa": [n for n in desktop if not (maa / n).exists()],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    for action in ("public", "calibration", "client", "check"):
        p = commands.add_parser(action)
        if action != "check":
            p.add_argument(
                "--output", type=Path, required=True, help="new file only; no overwrite"
            )
        if action != "public":
            p.add_argument(
                "--data", type=Path, required=action in ("calibration", "check")
            )
        if action in ("client", "check"):
            p.add_argument("--maa", type=Path, required=action == "check")
        if action == "client":
            p.add_argument(
                "--for",
                dest="client",
                choices=("antigravity", "claude", "claude-code", "codex", "stdio"),
                required=True,
            )
            p.add_argument("--python", type=Path, default=Path(sys.executable))
            p.add_argument(
                "--serial", default="", help="optional USB serial; private machine only"
            )
    args = parser.parse_args()
    try:
        if args.cmd == "public":
            result = archive(args.output, "public", public_files(HERE))
        elif args.cmd == "calibration":
            result = archive(
                args.output, "private-calibration", calibration_files(HERE, args.data)
            )
        elif args.cmd == "check":
            result = check(HERE, args.data, args.maa)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return int(any(result.values()))
        else:
            config = client_config(
                args.client,
                HERE / "server.py",
                args.python,
                args.data,
                args.maa,
                args.serial,
            )
            with args.output.open("x", encoding="utf8") as f:
                f.write(config)
            result = {
                "client": args.client,
                "private_local_config": True,
                "installed": False,
            }
    except (OSError, ValueError, SyntaxError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
