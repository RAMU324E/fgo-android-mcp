import onnxruntime as ort
import cv2
from functools import lru_cache
from settings import MAA

base = MAA / "resource/base/model/ocr"


@lru_cache(1)
def dictionary():
    return [""] + (base / "keys.txt").read_text(encoding="utf8").splitlines() + [" "]


@lru_cache(None)
def session(n):
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 3
    opt.inter_op_num_threads = 1
    return ort.InferenceSession(
        str(base / (n + ".onnx")), opt, providers=["CPUExecutionProvider"]
    )


def run(n, x):
    s = session(n)
    return s.run(
        None, {s.get_inputs()[0].name: x.astype("float32").transpose(2, 0, 1)[None]}
    )[0]


def word(c):
    keys = dictionary()
    h, w = c.shape[:2]
    im = cv2.resize(c, (max(16, int(w * 48 / h)), 48))
    m = run("rec", im / 127.5 - 1)[0]
    out = ""
    last = -1
    for k in m.argmax(1):
        if k and k != last and k < len(keys):
            out += keys[k]
        last = k
    return out.strip()


def lines(a):
    h, w = a.shape[:2]
    m = run(
        "det",
        (cv2.resize(a, (960, 544)) / 255 - [0.485, 0.456, 0.406])
        / [0.229, 0.224, 0.225],
    )[0, 0]
    out = []
    for c in cv2.findContours(
        (m > 0.32).astype("uint8"), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE
    )[0]:
        x, y, r, b = cv2.boundingRect(c)
        if r < 11 or b < 6 or b > 92:
            continue
        dx = int(b * 0.65)
        dy = int(b * 0.47)
        roi = a[
            max(0, y - dy) : min(y + b + dy, h), max(0, x - dx) : min(w, x + r + dx)
        ]
        if roi.size:
            s = word(roi)
            if s:
                out.append((x + r // 2, y + b // 2, s))
    return sorted(out, key=lambda z: z[1])
