"""Prepare local resources. Does not change MaaFGO configuration on the phone."""

import hashlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from settings import ROOT, MAA, SERVER, SERIAL


def setup():
    if not SERIAL:
        raise ValueError("Set FGO_SERIAL or fgo-local.json serial first")
    adb = ["adb", "-s", SERIAL]
    if not SERVER.exists():
        urllib.request.urlretrieve(
            "https://github.com/Genymobile/scrcpy/releases/download/v3.3.4/scrcpy-server-v3.3.4",
            SERVER,
        )
    if (
        hashlib.sha256(SERVER.read_bytes()).hexdigest()
        != "8588238c9a5a00aa542906b6ec7e6d5541d9ffb9b5d0f6e1bc0e365e2303079e"
    ):
        raise ValueError("scrcpy digest")
    subprocess.run(
        [*adb, "push", str(SERVER), "/data/local/tmp/fgo-scrcpy-334.jar"], check=True
    )
    project = ROOT / "maa68-runtime"
    project.mkdir(exist_ok=True)
    if "--sync" in sys.argv or not (project / "interface.json").exists():
        temp = ROOT / "maa68.tar"
        with temp.open("wb") as stream:
            subprocess.run(
                [
                    *adb,
                    "exec-out",
                    "tar",
                    "-cf",
                    "-",
                    "-C",
                    "/sdcard/Android/data/com.aliothmoon.maafw.maafgo/files/pi",
                    "agent",
                    "resource",
                    "interface.json",
                ],
                stdout=stream,
                check=True,
            )
        with tarfile.open(temp) as tar:
            for item in tar:
                if (
                    item.isfile()
                    and item.name.startswith(("agent/", "resource/", "interface.json"))
                    and ".." not in item.name
                    and "__pycache__" not in item.name
                ):
                    tar.extract(item, project, filter="data")
    shutil.copy2(project / "interface.json", ROOT / "maa68-interface.json")
    loc = "resource/base/model/ocr"
    if (MAA / loc / "keys.txt").read_bytes() != (
        project / loc / "keys.txt"
    ).read_bytes():
        raise ValueError("OCR dictionary mismatch")
    for n in ("det.onnx", "rec.onnx"):
        shutil.copy2(MAA / loc / n, project / loc / n)
    print("Ready:", project)


if __name__ == "__main__":
    setup()
