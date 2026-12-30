import time
import subprocess
from functools import lru_cache
from tc_stream import Live
import cv2
from settings import ROOT, SERIAL


def log(*a):
    print(time.strftime("%T"), *a, flush=True)


def adb(*a):
    return subprocess.check_output(["adb", "-s", SERIAL, *a], timeout=12)


video = None
last_guard = 0


def guard(force=False):
    global video, last_guard
    if (ROOT / "tc.stop").exists():
        raise RuntimeError("stop requested")
    if video is None:
        video = Live()
    if force or time.monotonic() - last_guard > 1.7:
        video.check_idle()
        s = adb("shell", "dumpsys", "window", "displays").decode(errors="replace")
        section = s.split("mDisplayId=" + str(video.display) + " ", 1)[1].split(
            "Display: mDisplayId="
        )[0]
        if (
            "com.bilibili.fatego/"
            not in section.split("mCurrentFocus=")[1].splitlines()[0]
        ):
            raise RuntimeError("FGO focus lost")
        last_guard = time.monotonic()


def tap(x, y, delay=0.3):
    guard()
    video.click(round(x * 4 / 3), round(y * 4 / 3))
    time.sleep(delay)


@lru_cache(32)
def read(n):
    a = cv2.imread(str(ROOT / ("tc-" + n + ".png")))
    if a is None:
        raise ValueError(f"Missing local calibration: tc-{n}.png")
    if a.shape[:2] == (3200, 1440):
        a = a[168:917, 54:1386]
    if a.shape[:2] == (1440, 3200):
        a = a[:, 372:2932]
    return cv2.resize(a, (960, 540), interpolation=cv2.INTER_AREA)


def cap(n="now"):
    guard()
    a = cv2.resize(video.get(), (960, 540), interpolation=cv2.INTER_AREA)

    return a


def diff(a, b, x, y, w, h):
    return cv2.absdiff(a[y : y + h, x : x + w], b[y : y + h, x : x + w]).mean()


def ready(a):
    b = read("battle")
    return (
        diff(a, b, 34, 472, 596, 49) < 46
        and a[467:489, 812:872, 0].mean() > 115
        and a[419:454, 40:86].mean() > 63
    )
