"""Packaging smoke tests. All generated files live in temporary folders."""

import json
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import share


class Sharing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.path = self.tmp / "demo code"
        self.path.mkdir()
        self.server = self.path / "server.py"
        self.server.write_text("print('hello')\n", encoding="utf8")
        self.python = self.tmp / "python.exe"
        self.python.touch()
        self.data = self.tmp / "独立数据"
        self.data.mkdir()
        self.maa = self.tmp / "Maa folder"

    def test_profile_no_implicit_settings(self):
        with patch.dict(
            "os.environ",
            {
                "FGO_SERIAL": "local",
                "FGO_DATA": str(self.data),
                "FGO_MAA": str(self.maa),
            },
        ):
            params = (self.server, self.python, None, None)
            for client in ("antigravity", "claude", "claude-code", "stdio", "codex"):
                raw = share.client_config(client, *params)
                if client == "codex":
                    entry = tomllib.loads(raw)["mcp_servers"]["fgo-android"]
                elif client == "stdio":
                    entry = json.loads(raw)
                else:
                    entry = json.loads(raw)["mcpServers"]["fgo-android"]
                self.assertNotIn("env", entry)
                self.assertEqual(entry["args"][-1], str(self.server.resolve()))
        with self.assertRaises(ValueError):
            share.client_config("codex", self.server, self.python, None, self.maa)

    def test_explicit_settings_with_unicode_spaces(self):
        args = self.server, self.python, self.data, self.maa, "abc_123"
        first = json.loads(share.client_config("antigravity", *args))["mcpServers"][
            "fgo-android"
        ]
        second = tomllib.loads(share.client_config("codex", *args))["mcp_servers"][
            "fgo-android"
        ]
        self.assertEqual(first["args"], second["args"])
        self.assertEqual(first["env"], second["env"])
        self.assertEqual(first["env"]["FGO_DATA"], str(self.data.resolve()))

    def test_no_unknown_files_or_host_metadata(self):
        for n in (
            "tc-drop.png",
            "fgo-local.json",
            "active",
            ".env",
            "server.log",
            "account.sqlite",
            "private-copy.zip",
            "harness.json",
            "personal.py",
        ):
            (self.path / n).write_text("not public", encoding="utf8")
        with patch.multiple(share, PUBLIC={"server.py"}, PINNED={}, OPTIONAL=set()):
            files = share.public_files(self.path)
            self.assertEqual(set(files), {"server.py"})
            a, b = self.tmp / "a.zip", self.tmp / "b.zip"
            self.assertEqual(
                share.archive(a, "public", files), share.archive(b, "public", files)
            )
            with self.assertRaises(FileExistsError):
                share.archive(a, "public", files)
            with ZipFile(a) as z:
                self.assertEqual(
                    set(z.namelist()),
                    {share.PROJECT + "/server.py", share.PROJECT + "/MANIFEST.json"},
                )
                self.assertNotIn(
                    b"not public", b"".join(z.read(n) for n in z.namelist())
                )
                self.assertTrue(
                    all(not i.extra and not i.comment for i in z.infolist())
                )
        with patch.multiple(
            share, PUBLIC=set(), OPTIONAL=set(), PINNED={"server.py": "bad"}
        ):
            with self.assertRaises(ValueError):
                share.public_files(self.path)

    def test_refuse_machine_specific_content(self):
        samples = [
            "Z" + ":/" + "workspace",
            "/ho" + "me/somebody",
            "192" + ".168.0.1",
            "A9" + "AB12" * 3,
            "FGO_" + "SERIAL",
        ]
        for sample in samples:
            with self.assertRaises(ValueError):
                content = "import os\nVALUE=os.getenv(" + repr(sample) + ",'sensitive')"
                share.validate_text("test.py", content.encode())

    def test_private_reference_only_and_missing(self):
        import cv2
        import numpy as np

        image = cv2.imencode(".png", np.zeros((540, 960, 3), np.uint8))[1].tobytes()
        (self.data / "tc-valid.png").write_bytes(image)
        (self.data / "tc-raw.png").write_bytes(image)
        with patch.object(share, "references", return_value=["tc-valid.png"]):
            files = share.calibration_files(self.path, self.data)
        self.assertEqual(list(files), ["tc-valid.png"])
        with self.assertRaises(ValueError):
            share.archive(self.tmp / "common.zip", "private-calibration", files)
        path = self.tmp / "private-local.zip"
        share.archive(path, "private-calibration", files)
        with ZipFile(path) as z:
            self.assertEqual(
                set(z.namelist()), {"tc-valid.png", "PRIVATE-CALIBRATION.json"}
            )
        with patch.object(share, "references", return_value=["tc-missing.png"]):
            with self.assertRaises(ValueError):
                share.calibration_files(self.path, self.data)


if __name__ == "__main__":
    unittest.main()
