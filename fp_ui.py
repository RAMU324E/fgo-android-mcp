"""One guarded Android stream shared by the FP adapters. No raw inputs exposed to MCP."""

import os
import re
import time

import cv2

from fp_plan import SLOTS, require


def clean(s):
    return s.replace(" ", "").replace("決", "决").replace("強", "强")


def parse_capacity(data):
    require(
        any("灵基一览" in s and x > 750 and y < 53 for x, y, s in data),
        "未确认灵基一览",
    )
    slots, limits = {}, {}
    for key, col in zip(SLOTS, (74, 215, 355)):
        found = [
            re.fullmatch(r"(\d{1,4})/(\d{1,4})", s)
            for x, y, s in data
            if abs(x - col) < 30 and 99 <= y <= 120
        ]
        require(len(found) == 1 and found[0], f"未明确读取 {key} 容量")
        n, cap = map(int, found[0].groups())
        require(0 <= n <= cap and cap > 0, "占格超限")
        slots[key], limits[key] = n, cap
    return slots, limits


class Phone:
    def __init__(self, ledger):
        self.note = ledger.note
        self.intent = ledger.intent
        self.done = ledger.done
        self.limits = {}
        self._native = None

    @staticmethod
    def wait(seconds):
        from engine import wait

        wait(seconds)

    @staticmethod
    def frame():
        import tc_run as dev

        dev.guard()
        frame = dev.video.get()
        require(frame.shape == (720, 1280, 3), "只支持 1280×720 虚拟屏")
        return frame.copy()

    def read(self, f=None):
        from tc_ocr import lines

        frame = self.frame() if f is None else f
        small = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
        return [(x, y, clean(s)) for x, y, s in lines(small)]

    @staticmethod
    def text(f, x, y, X, Y):
        from tc_ocr import word

        return clean(word(f[y:Y, x:X]))

    def click(self, x, y, delay=0.3):
        import tc_run as dev

        require(0 <= x < 1280 and 0 <= y < 720, "点击越界")
        dev.guard()
        dev.video.click(int(x), int(y))
        self.wait(delay)

    def tap(self, x, y, delay=0.3):
        self.click(round(x * 4 / 3), round(y * 4 / 3), delay)

    def hit(self, label, delay=1.2, lo=0, hi=960):
        points = [(x, y) for x, y, s in self.read() if s == label and lo < x < hi]
        require(len(points) == 1, f"未唯一定位 {label}")
        self.tap(*points[0], delay)

    def slide(self, x, y, y2, duration=0.55, delay=0.5, x2=None):
        import tc_run as dev

        end = x if x2 is None else x2
        require(
            0 <= x < 1280 and 0 <= end < 1280 and 0 <= y < 720 and 0 <= y2 < 720,
            "滑动越界",
        )
        dev.guard()
        dev.video.swipe(int(x), int(y), int(y2), duration, int(end))
        self.wait(delay)

    def native(self, entry, overrides):
        import native

        require(entry == "友情召唤-导航到友情池", "仅允许友情池导航")
        here = os.getcwd()
        try:
            if not self._native:
                self._native = native.setup()
            tasker = self._native[0]
            op = tasker.post_task(entry, overrides)
            deadline = time.monotonic() + 75
            try:
                while not op.done:
                    if time.monotonic() > deadline:
                        raise TimeoutError(entry)
                    self.wait(0.25)
            finally:
                if not op.done:
                    tasker.post_stop().wait()
            require(op.succeeded, "Maa 友情池导航失败")
        finally:
            os.chdir(here)

    @staticmethod
    def terminal(data):
        return (
            any(s == "终端" and x > 790 and y < 50 for x, y, s in data)
            and any(s == "菜单" and x > 790 and y > 440 for x, y, s in data)
            and not any(
                s in {"关闭", "决定", "取消", "重试"} and 120 < x < 800
                for x, y, s in data
            )
        )

    def at_home(self):
        require(self.terminal(self.read()), "请回到无遮挡的游戏终端后再开始或续接")

    def navigate(self, destination):
        require(destination in ("编队", "强化", "商店", "终端"), "不支持的导航")
        data = self.read()
        if destination == "终端" and self.terminal(data):
            return
        if any(s == "菜单" and x > 800 and y > 450 for x, y, s in data):
            self.hit("菜单", 0.97, 800)
            data = self.read()
        menu = [
            (x, y, re.sub(r"[0-9]{1,3}$", "", s)) for x, y, s in data if 450 < y < 525
        ]
        choices = [(x, y) for x, y, s in menu if s == destination]
        require(
            len(choices) == 1
            and len({s for _, _, s in menu} & {"终端", "编队", "强化", "召唤", "商店"})
            >= 2,
            "未确认底部菜单：" + destination,
        )
        self.tap(*choices[0], 1.65)
        for _ in range(6):
            if len(self.read()) >= 4:
                return
            self.wait(0.45)
        raise ValueError("菜单切换超时")

    def home(self):
        self.navigate("终端")
        self.at_home()

    def inventory(self):
        self.at_home()
        self.navigate("编队")
        self.hit("灵基一览", 1.6)
        prior = None
        for _ in range(5):
            f = self.frame()
            data = self.read(f)
            try:
                counts, limits = parse_capacity(data)
            except ValueError:
                prior = None
                self.wait(0.32)
                continue
            if prior == (counts, limits):
                require(
                    not self.limits or limits == self.limits, "背包容量变化，检查账号"
                )
                self.limits = limits
                self.hit("关闭", 1.4, 0, 135)
                self.home()
                return counts
            prior = counts, limits
            self.wait(0.35)
        raise ValueError("背包三栏读数不稳定")
