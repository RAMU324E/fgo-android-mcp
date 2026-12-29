"""Bounded CN EXP selection. No gesture selection, gift flow or sale submission."""

import re
import time


class InputGate:
    """Fail closed at the controller, independently of Maa action success."""

    popup = False  # No Escape/key injection for this task.

    def __init__(self, modal_visible):
        self.modal_visible = modal_visible
        self.halted = False

    def can_input(self, image):
        if self.halted:
            return False
        # Never reopen the gate if the timeout or a concurrent stop fires.
        try:
            if (
                image is None
                or image.shape[:2] != (720, 1280)
                or self.modal_visible(image)
            ):
                self.halted = True
        except Exception:
            self.halted = True
            raise
        return not self.halted


def _modal_detector(project):
    import cv2
    import numpy as np

    path = project / "resource/cn/image/整理礼物盒/销毁按钮.png"
    button = cv2.imdecode(
        np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR
    )
    if button is None or button.shape[:2] != (44, 90):
        raise RuntimeError("missing or changed CN burn button calibration")

    def visible(image):
        # CN template says 变还. The filter and list controls say 决定.
        match = cv2.matchTemplate(image[584:672, 698:980], button, cv2.TM_CCOEFF_NORMED)
        return cv2.minMaxLoc(match)[1] >= 0.82

    return visible


def validate(job):
    stars = job.get("targets")
    limit = job.get("max_cards", 1)
    dry = job.get("dry_run", True)
    if (
        job.get("action") != "sell_exp"
        or not isinstance(stars, list)
        or len(stars) != 1
        or type(stars[0]) is not int
        or stars[0] not in (3, 4, 5)
    ):
        raise ValueError("sell_exp requires exactly one EXP rarity: [3], [4] or [5]")
    if type(limit) is not int or not 1 <= limit <= 5:
        raise ValueError("max_cards must be an integer from 1 to 5")
    if dry is not True:
        raise ValueError(
            "sale submission disabled: confirmation page calibration required"
        )
    return stars[0], limit, dry


def _counter(detail):
    if not detail or not detail.hit:
        raise ValueError("missing sale selection count")
    values = set()
    for line in detail.filtered_results:
        m = re.fullmatch(r"([0-9]+)\s*/\s*([1-9][0-9]*)", line.text.strip())
        if not m or int(m[1]) > int(m[2]):
            raise ValueError("invalid sale selection count")
        values.add((int(m[1]), int(m[2])))
    if len(values) != 1:
        raise ValueError("ambiguous sale selection count")
    return values.pop()


def _overrides(star):
    # Override a terminal node, not the native gift-box entry. A missing override
    # must not start ExecuteBoxTask.run (whose default is to collect everything).
    ov = {
        "整理礼物盒完成": {
            "action": {
                "type": "Custom",
                "param": {"custom_action": "android_exp_preview"},
            },
            "next": [],
            "on_error": [],
            "max_hit": 1,
        },
        "整理礼物盒-导航到灵基变还": {
            "next": ["整理礼物盒-已在灵基变还", "整理礼物盒-点菜单到灵基变还"],
            "on_error": [],
        },
        "整理礼物盒-点菜单到灵基变还": {
            "recognition": {
                "param": {"roi": [1070, 590, 210, 130], "order_by": "Score"}
            }
        },
        "整理礼物盒-筛卖找经验值": {
            "next": [
                "整理礼物盒-筛卖点经验值",
                "[JumpBack]搓丸子整理-经验筛选滚动定位",
                "[JumpBack]整理礼物盒-筛卖下滑找经验值",
            ]
        },
        "整理礼物盒-已在灵基变还-点击缩放按钮": {"max_hit": 3},
    }
    for n in (3, 4, 5):
        after = f"选{n + 1}星" if n < 5 else "找经验值"
        destination = f"点{n}星" if n == star else after
        ov[f"整理礼物盒-筛卖选{n}星"] = {"next": ["整理礼物盒-筛卖" + destination]}
    return ov


class Preview:
    """Mixin for the worker's ExecuteBoxTask. All card decisions use one 720p frame."""

    def _read(self, image, label, roi=None):
        node = "搓丸子整理-" + label
        ov = {node: {"recognition": {"param": {"roi": roi}}}} if roi else {}
        result = self._context.run_recognition(node, image, pipeline_override=ov)
        if result is None:
            raise RuntimeError("missing recognition: " + label)
        return result

    def _frame(self, stage):
        if self._context.tasker.stopping:
            raise InterruptedError("stop")
        image = self._shot()
        if image is None or image.shape[:2] != (720, 1280):
            raise RuntimeError("expected 1280x720 sale frame")
        self.job["sale_stage"] = stage
        import os

        if os.environ.get("FGO_EXP_CALIBRATE") == "1":
            import cv2
            from settings import JOBS

            cv2.imwrite(str(JOBS / ("exp-" + stage + ".png")), image)
        self.emit("EXP " + stage, self.small(image))
        return image

    def _list(self, expected, stage):
        image = self._frame(stage)
        if not self._read(image, "贩卖从者页签").hit:
            raise ValueError("need Spirit Origin Burn servant tab")
        count, capacity = _counter(self._read(image, "贩卖已选数量"))
        if count != expected or capacity != getattr(self, "capacity", capacity):
            raise ValueError(
                f"selection mismatch: wanted {expected}, saw {count}/{capacity}"
            )
        self.capacity = capacity
        return image

    def _candidate(self, image, x, y):
        box = [x - 60, y - 65, 120, 130]
        matched = {
            n
            for n, name in ((4, "四"), (5, "五"))
            if self._read(image, name + "星经验值候选", box).hit
        }
        if self._match("三星狗粮图标.png", roi=box, threshold=0.88, img=image):
            matched.add(3)
        return matched == {self.star}

    def _selected(self, image, x, y):
        return self._read(image, "候选已选择", [x - 60, y - 65, 120, 5]).hit

    def _click(self, x, y, *, last=False):
        self.guard(force=True)
        if self.gate.halted or self._context.tasker.stopping:
            raise InterruptedError("stop")
        try:
            if not self._controller.post_click(x, y).wait().succeeded:
                raise RuntimeError("sale preview click failed")
        finally:
            if last:
                self.gate.halted = True
        self.wait(0.7)

    def _wait_in_ljbh(self):
        if not super()._wait_in_ljbh():
            return False
        self._list(0, "before_filter")
        return True

    def _sell_loop(self, aqf, target_stars, single_batch=False):
        if (
            aqf
            or not single_batch
            or target_stars != [self.star == i for i in (3, 4, 5)]
        ):
            raise ValueError("invalid EXP preview configuration")
        required = ["重置筛选", f"点{self.star}星", "点经验值", "点决定"]
        if any(
            self._context.get_hit_count("整理礼物盒-筛卖" + n) != 1 for n in required
        ):
            raise ValueError("EXP rarity and card filter not verified")
        chosen = []
        image = self._list(0, "filtered")
        for x in (135, 268, 401, 534, 667, 800, 933):
            if len(chosen) >= self.limit:
                break
            y = 245
            if not self._candidate(image, x, y):
                continue
            # Refresh immediately before each input, including after skipped cells.
            image = self._list(len(chosen), "check_card")
            if self._selected(image, x, y) or not self._candidate(image, x, y):
                raise ValueError("candidate changed or already selected")
            self._click(x, y)
            image = self._list(len(chosen) + 1, "check_selection")
            if not self._selected(image, x, y):
                raise ValueError("missing selection border")
            chosen.append((x, y))
            self.job["selected_cards"] = len(chosen)
        if not chosen:
            raise ValueError(
                "no unambiguous EXP match in first row; inspect filtered frame"
            )
        image = self._list(len(chosen), "selected")
        if not all(self._selected(image, x, y) for x, y in chosen):
            raise ValueError("selection changed")
        self._click(1153, 671, last=True)  # list 决定; no further controller input
        image = self._frame("check_confirmation")
        if not self._read(image, "贩卖确认框").hit:
            raise ValueError(
                "sale confirmation not verified; stopped without submitting"
            )
        self.job["sale_stage"] = "confirmation"
        self.emit("EXP confirmation; not sold", self.small(image))
        return self.preview_result

    def _swipe_select_all(self):
        raise RuntimeError("bulk selection disabled")


def execute(job, emit):
    star, limit, _ = validate(job)
    import cv2
    import native
    import tc_run
    from engine import wait

    gate = InputGate(_modal_detector(native.PROJECT))
    tasker, resource, controller = native.setup(events=gate)
    from box_action import ExecuteBoxTask, SellResult

    class Limited(Preview, ExecuteBoxTask):
        def run(self, context, argv):
            try:
                if gate.halted or job["sale_stage"] != "navigation":
                    raise RuntimeError("EXP preview already attempted")
                self._context, self._controller = context, controller
                self._init_dirs()
                self._init_scale()
                self._reset_cycle_hit_counts()
                result = self._sell_dogfood(
                    star == 3, star == 4, star == 5, False, single_batch=True
                )
                ok = (
                    result is self.preview_result
                    and job["sale_stage"] == "confirmation"
                )
            except Exception as exc:
                self.error = exc
                ok = False
            finally:
                gate.halted = True
            return self.RunResult(success=ok)

    job.update(selected_cards=0, sold_cards=0, sale_stage="navigation")
    action = Limited()
    action.gate = gate
    action.job, action.emit, action.star, action.limit = job, emit, star, limit
    action.preview_result, action.error = SellResult.NO_TARGET, None
    action.wait, action.guard = wait, tc_run.guard
    action.small = lambda a: cv2.resize(a, (960, 540), interpolation=cv2.INTER_AREA)
    if not resource.register_custom_action("android_exp_preview", action):
        raise RuntimeError("cannot install bounded EXP preview")
    emit("EXP navigation", tc_run.cap())
    op = tasker.post_task("整理礼物盒完成", _overrides(star))
    deadline = time.monotonic() + 120
    try:
        while not op.done:
            if time.monotonic() > deadline:
                raise TimeoutError("EXP preview timeout")
            wait(0.4)
    finally:
        gate.halted = True
        if not op.done:
            tasker.post_stop().wait()
    if action.error:
        raise action.error
    if not op.succeeded or job["sale_stage"] != "confirmation":
        emit("EXP preview blocked", tc_run.cap())
        raise RuntimeError("EXP navigation or filter not verified")
