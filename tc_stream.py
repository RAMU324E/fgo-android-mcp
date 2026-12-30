import time
import socket
import threading
import struct
import subprocess
import random
import atexit
import re
import av
import cv2
from settings import ROOT, SERIAL, config

ADB = ["adb", "-s", SERIAL]


def ad(*args):
    return (
        subprocess.check_output([*ADB, *args], timeout=6)
        .decode(errors="replace")
        .strip()
    )


def recv(s, n):
    b = bytearray()
    while len(b) < n:
        part = s.recv(n - len(b))
        if not part:
            raise EOFError("video disconnected")
        b.extend(part)
    return b


class Live:
    # Native controller callbacks and the status sampler share a single live device.
    _reservation_lock = threading.Lock()

    def check_idle(self):
        """A local Android job can reserve input until a fresh controller takes over."""
        marker = config.get("yield_lock")
        if marker is None:
            return
        with self._reservation_lock:
            self._probe_idle(marker)

    def _probe_idle(self, marker):
        if getattr(self, "_yielded", False):
            raise RuntimeError("device reserved; start a new session after checking focus")
        self._yielded = True
        if not isinstance(marker, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+\.lock", marker):
            raise ValueError("invalid yield_lock basename")
        probe = f"cd /data/local/tmp && if [ -e {marker} ]; then echo busy; else echo idle; fi"
        if ad("shell", probe) != "idle":
            raise RuntimeError("device reserved or lock check unavailable; FGO paused")
        self._yielded = False

    def __init__(self):
        if not SERIAL:
            raise ValueError("Missing FGO_SERIAL")
        self.check_idle()
        self.seq = 0
        self.at = 0
        self.err = ""
        self.closed = False
        self.display = int(
            re.search(
                r"Display: mDisplayId=(\d+) [^\n]*\n(?:(?!Display: mDisplayId=).)*?mCurrentFocus=Window\{[^\n]*com.bilibili.fatego/",
                ad("shell", "dumpsys", "window", "displays"),
                re.S,
            )[1]
        )
        if not self.display:
            raise ValueError("not virtual")
        if not ad("shell", "ls", "/data/local/tmp/fgo-scrcpy-334.jar").endswith(".jar"):
            raise RuntimeError("Run setup first")
        sid = "%08x" % random.randrange(1, 2**31)
        self.port = ad("forward", "tcp:0", "localabstract:scrcpy_" + sid)
        self.proc = subprocess.Popen(
            [
                *ADB,
                "shell",
                "CLASSPATH=/data/local/tmp/fgo-scrcpy-334.jar",
                "app_process",
                "/",
                "com.genymobile.scrcpy.Server",
                "3.3.4",
                "scid=" + sid,
                "display_id=" + str(self.display),
                "audio=false",
                "control=true",
                "cleanup=false",
                "power_on=false",
                "clipboard_autosync=false",
                "tunnel_forward=true",
                "send_device_meta=false",
                "max_fps=10",
                "video_bit_rate=4500000",
            ],
            stdout=open(ROOT / "tc-stream.log", "wb"),
            stderr=subprocess.STDOUT,
        )
        atexit.register(self.close)
        for i in range(40):
            time.sleep(0.12)
            self.video = socket.create_connection(
                ("127.0.0.1", int(self.port)), timeout=3
            )
            if self.video.recv(1) == b"\0":
                break
            self.video.close()
            if self.proc.poll() is not None:
                raise RuntimeError(
                    (ROOT / "tc-stream.log").read_text(errors="ignore")[-500:]
                )
        else:
            raise RuntimeError("no video")
        self.ctrl = socket.create_connection(("127.0.0.1", int(self.port)), timeout=3)
        self.video.settimeout(8)
        self.codec, self.w, self.h = struct.unpack(">4sII", recv(self.video, 12))
        if (self.codec, self.w, self.h) != (b"h264", 1280, 720):
            raise RuntimeError(str((self.codec, self.w, self.h)))
        threading.Thread(target=self.decode, daemon=True).start()

    def decode(self):
        ctx = av.CodecContext.create("h264", "r")
        ctx.thread_count = 1
        try:
            while not self.closed:
                flags, size = struct.unpack(">QI", recv(self.video, 12))
                if size > 8000000:
                    raise ValueError("bad packet")
                data = recv(self.video, size)
                if flags >> 63:
                    ctx.extradata = bytes(data)
                    continue
                for frame in ctx.decode(av.Packet(data)):
                    self.frame = frame.to_ndarray(format="bgr24")
                    self.at = time.monotonic()
                    self.seq += 1
        except Exception as e:
            self.err = repr(e)

    def get(self):
        end = time.monotonic() + 4
        while not self.seq or time.monotonic() - self.at > 1.3:
            if self.err or time.monotonic() > end:
                raise RuntimeError(self.err or "stale stream")
            time.sleep(0.02)
        return self.frame

    def click(self, x, y):
        self.check_idle()
        self.get()
        for action in [0, 1]:
            self.ctrl.sendall(
                struct.pack(
                    ">BBQiiHHHII",
                    2,
                    action,
                    2**64 - 2,
                    x,
                    y,
                    self.w,
                    self.h,
                    65535 if not action else 0,
                    0,
                    0,
                )
            )
            if not action:
                time.sleep(0.046)

    def swipe(self, x, y, end, duration=0.43, endx=None):
        self.check_idle()
        self.get()
        for j in range(19):
            action = 0 if j == 0 else 1 if j == 18 else 2
            yd = int(y + (end - y) * min(j / 16, 1))
            self.ctrl.sendall(
                struct.pack(
                    ">BBQiiHHHII",
                    2,
                    action,
                    2**64 - 2,
                    int(x + ((endx if endx is not None else x) - x) * min(j / 16, 1)),
                    yd,
                    self.w,
                    self.h,
                    0 if action == 1 else 65535,
                    0,
                    0,
                )
            )
            time.sleep(duration / 18)

    def close(self):
        if self.closed:
            return
        self.closed = True
        for s in ("ctrl", "video"):
            if hasattr(self, s):
                getattr(self, s).close()
        self.proc.terminate()
        ad("forward", "--remove", "tcp:" + self.port)


if __name__ == "__main__":
    from tc_loop import state

    v = Live()
    v.get()
    start = time.monotonic()
    time.sleep(2)
    a = cv2.resize(v.get(), (960, 540), interpolation=cv2.INTER_AREA)
    print(
        v.display,
        v.w,
        v.h,
        state(a),
        v.seq,
        round(time.monotonic() - start, 2),
        round(time.monotonic() - v.at, 3),
    )
