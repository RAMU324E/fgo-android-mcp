"""Worker-only adapter for the mirrored Android MaaFGO native runtime."""

from contextlib import contextmanager
from contextvars import ContextVar
from queue import SimpleQueue, Empty
import time

import cv2
import native
import tc_run
from settings import ROOT


_gate_expected = ContextVar("gate_expected", default=None)


def _gate_rows(frame, *, before=False):
    """Read the whole one-off prefix above Daily at the top of the CN Gate."""
    from tc_ocr import lines

    # Top scroll thumb, then the bright gaps between rows (obscured by modals).
    if (
        frame is None
        or frame.shape != (540, 960, 3)
        or frame[80:105, 937:948].mean() < 220
        or any(frame[y : y + 6, 600:775].mean() < 225 for y in (208, 349))
    ):
        return None
    labels = lines(frame)

    def at(text, x, y):
        return any(
            s == text and abs(i - x) < 20 and abs(j - y) < 10 for i, j, s in labels
        )

    if not (at("关闭", 81, 31) and at("迦勒底之门", 854, 23) and at("菜单", 890, 492)):
        return None
    if any(
        150 < x < 800
        and 70 < y < 480
        and any(
            t in s
            for t in ("报酬", "奖励", "获得物品", "关闭", "决定", "确定", "连续出击")
        )
        for x, y, s in labels
    ):
        return None
    quests = [
        (x, y, s)
        for x, y, s in labels
        if ("体验关卡" in s or s.startswith("魔术礼装关卡·"))
    ]
    rows = []
    for offset in (0, 141, 282):
        if at("每日任务", 753, 143 + offset):
            return tuple(rows) if len(rows) == len(quests) else None
        titles = [
            s for x, y, s in quests if 580 < x < 805 and abs(y - 108 - offset) < 10
        ]
        if len(titles) != 1 or titles[0] in rows:
            return None
        rows.append(titles[0])
    # With three visible one-offs Daily is below the fold until one is cleared.
    return tuple(rows) if before and len(quests) == 3 else None


@contextmanager
def one_time_gate(target):
    """Wrap selection of the named first Gate row and one direct run, in order."""
    if tc_run.video is None:
        raise ValueError("one-time Gate requires an existing guarded video session")
    tc_run.guard(force=True)
    rows = _gate_rows(tc_run.cap(), before=True)
    if not rows or rows[0] != target:
        raise ValueError("cannot verify first one-time Gate quest")
    token = _gate_expected.set(rows[1:])
    try:
        yield
    finally:
        _gate_expected.reset(token)


def _gate_return(expected):
    tc_run.guard(force=True)
    first = tc_run.cap()
    seq = tc_run.video.seq
    time.sleep(0.35)
    tc_run.guard(force=True)
    # Check before sampling: a frame arriving during resize cannot refresh an old sample.
    if tc_run.video.seq <= seq:
        return None
    second = tc_run.cap()
    if (
        _gate_rows(first) == _gate_rows(second) == expected
        and tc_run.diff(first, second, 480, 75, 440, 380) < 10
    ):
        return second
    return None


def _defeat_reference():
    path = ROOT / "tc-defeat.png"
    image = cv2.imread(str(path)) if path.is_file() else None
    if image is None or image.shape[:2] not in ((540, 960), (720, 1280)):
        raise ValueError(
            "restore FGO_DATA/tc-defeat.png (960x540 or 1280x720) before battle"
        )
    image = cv2.resize(image, (960, 540), interpolation=cv2.INTER_AREA)
    if any(image[223:259, x - 55 : x + 55].std() < 5 for x in (247, 483, 717)):
        raise ValueError("blank defeat reference: FGO_DATA/tc-defeat.png")
    return image


def validate_document(doc, formation_only=False):
    from auto_battle_action import _build_plan_and_roster_from_share
    from battle.core.advanced_strategy import validate_advanced_strategy
    from support_action import SupportAction, build_support_criteria, _support_ce_name

    if "maaAdvancedStrategy" in doc:
        errors = validate_advanced_strategy(doc["maaAdvancedStrategy"])
        if errors:
            raise ValueError(errors[0]["message"])
    criteria = build_support_criteria(
        doc, SupportAction._get_servant_map(), resolve_name=_support_ce_name
    )
    if not criteria["servant_id"]:
        raise ValueError("missing support identity")
    plan, roster = _build_plan_and_roster_from_share(doc)
    if not roster or not all(roster[:3]):
        raise ValueError("explicit front line required")
    if doc.get("actions") and not formation_only and not (plan and plan.turns):
        raise ValueError("actions produced no executable turns")
    return criteria, plan


class Events:
    """Callbacks never block on ADB, disk or game state. The worker drains this queue."""

    def __init__(self, job):
        self.job = job
        self.messages = SimpleQueue()
        self.halted = False
        self.reason = ""
        self.formation = False
        self.popup = False
        self.seen = 0
        self.victories = 0
        self.settlement_task = None
        self.failed_actions = []
        self.defeat = _defeat_reference()

    def can_input(self, frame):
        if self.halted:
            return False
        # With no seals the prompt has only two buttons. The title and loot notice stay put.
        a = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
        if all(
            cv2.absdiff(
                a[223:259, x - 55 : x + 55], self.defeat[223:259, x - 55 : x + 55]
            ).mean()
            < 18
            for x in (247, 483, 717)
        ) or all(
            cv2.absdiff(
                a[y : y + h, x : x + w], self.defeat[y : y + h, x : x + w]
            ).mean()
            < 23
            for x, y, w, h in (
                (426, 72, 110, 43),
                (432, 287, 98, 37),
                (378, 340, 204, 41),
            )
        ):
            self.stop("defeat: revive/retreat dialog")
        return not self.halted

    def stop(self, reason):
        if not self.halted:
            self.halted = True
            self.reason = reason
            self.messages.put(("blocked", reason))

    def started(self):
        if self.halted:
            return False
        if (
            self.seen >= self.job["count"]
            or self.seen != self.victories
            or self.job["source"] == "formation"
        ):
            self.stop("unexpected battle or duplicate entry")
            return False
        self.seen += 1
        self.messages.put(("start", self.seen))
        return True

    def finished(self, result):
        if self.halted:
            return False
        if not result.ok or result.reason != "victory":
            self.stop(result.reason or "no victory evidence")
            return False
        if self.victories >= self.seen:
            self.stop("duplicate victory")
            return False
        self.victories += 1
        self.messages.put(("victory", result.turns))
        return True

    def attach(self, tasker):
        import auto_battle_action as module
        from maa.context import ContextEventSink
        from maa.event_sink import NotificationType
        from battle.runtime.runtime import BattleResult

        observer = self

        class GuardedRuntime(module.AutoBattleRuntime):
            def run(self):
                if not observer.started():
                    return BattleResult.fail(observer.reason)
                result = super().run()
                # MaaFGO returns (True, "defeat") so its regular UI can retreat.
                # Never hand that state to the continuation pipeline.
                if not observer.finished(result):
                    return BattleResult.fail(observer.reason, result.turns)
                return result

        class Sink(ContextEventSink):
            def on_node_action(self, context, noti_type, detail):
                name = detail.name
                if name in ("自动编队-关闭冠位礼装弹窗", "羁绊补齐-关闭冠位礼装弹窗"):
                    observer.popup = noti_type == NotificationType.Starting
                if noti_type == NotificationType.Starting:
                    if name in (
                        "战斗失败",
                        "战斗失败_不回主界面",
                        "失败2",
                        "失败2_不回主界面",
                        "撤退",
                        "全局-体力不足",
                        "戴冠战-体力不足",
                        "风暴罐不足",
                        "风暴罐不足2",
                        "戴冠战-错误",
                        "其他异常",
                        "全局-吃体力选择石头",
                    ):
                        observer.stop(name)
                    elif name in ("进本-实际点击队伍确认", "连续出击_继续") and (
                        observer.job["source"] == "formation"
                        or observer.seen >= observer.job["count"]
                    ):
                        observer.stop("attempted extra sortie")
                    elif name in (
                        "Chaldea助战action",
                        "执行自动编队",
                        "执行手动编队检查",
                        "执行章节导航",
                        "进本-实际点击队伍确认",
                        "连续出击_继续",
                    ):
                        observer.messages.put(("node", name))
                elif noti_type == NotificationType.Succeeded:
                    if name == "执行自动编队":
                        observer.formation = True
                        observer.messages.put(("node", "formation verified"))
                    if name in ("作战成功_结束战斗", "作战成功_结束战斗_继续"):
                        if (
                            name == "作战成功_结束战斗"
                            and observer.victories == 1
                            and not observer.failed_actions
                        ):
                            observer.settlement_task = detail.task_id
                        observer.messages.put(("node", "settlement next"))
                elif noti_type == NotificationType.Failed:
                    observer.failed_actions.append(detail)

        # One fresh Python process owns one run. Leave the mirrored Android files untouched.
        module.AutoBattleRuntime = GuardedRuntime
        if tasker.add_context_sink(Sink()) is None:
            raise RuntimeError("cannot monitor Android actions")

    def drain(self, emit):
        while True:
            try:
                kind, value = self.messages.get_nowait()
            except Empty:
                return
            if kind == "start":
                self.job["starts"] = value
            if kind == "victory":
                self.job["wins"] += 1
                self.job["last_turns"] = value
                self.job["turns_total"] = self.job.get("turns_total", 0) + value
            emit(value if kind == "node" else kind)

    def verify(self, success):
        if self.halted:
            raise RuntimeError(self.reason)
        if not success:
            raise RuntimeError("Maa task failed; inspect the last scene")
        if self.job["source"] == "formation":
            if not self.formation:
                raise RuntimeError("no formation confirmation")
        elif self.job["wins"] != self.job["count"]:
            raise RuntimeError(
                f"only {self.job['wins']}/{self.job['count']} verified victories"
            )

    def gate_exit_failed(self, tasker):
        if self.settlement_task is None or len(self.failed_actions) != 2:
            return False
        failed, outer = self.failed_actions
        if (
            failed.name != "结算-活动报酬返回地图"
            or failed.task_id != self.settlement_task
            or outer.name != "原生自动战斗_多次入口"
        ):
            return False
        action = tasker.get_action_detail(failed.action_id)
        return (
            action is not None
            and not action.success
            and action.name == failed.name
            and action.action == "ClickKey"
            and action.raw_detail.get("keycode") == [111]
        )


def guard_start(tasker, route):
    """Run only recognition nodes: do not enter an arbitrary activity from a popup."""
    allowed = {
        "direct": ["助战选择-界面标题锚点", "进本-队伍确认页可开始", "战斗_主界面"],
        "formation": ["进本-队伍确认页可开始", "自动编队-检测编辑决定"],
    }.get(route, ["主界面判断-main-ui"])
    nodes = {
        "BridgeCheck": {"next": ["BridgeRecognized"], "timeout": 2800, "on_error": []},
        "BridgeRecognized": {
            "recognition": {"type": "Or", "param": {"any_of": allowed}},
            "next": [],
            "on_error": [],
        },
    }
    if not tasker.post_task("BridgeCheck", nodes).wait().succeeded:
        raise ValueError("unexpected starting screen: " + route)


def run(job, emit, entry, ov, document):
    expected = _gate_expected.get()
    if expected is not None:
        _gate_expected.set(None)
        if job["source"] != "direct" or job["count"] != 1:
            raise ValueError("one-time Gate requires one direct battle")
    events = Events(job)
    tasker, res, controller = native.setup(battle=True, events=events)
    validate_document(document, job["source"] == "formation")
    if not res.get_node_data(entry) or not all(res.get_node_data(n) for n in ov):
        raise ValueError("Maa version mismatch; update local runtime")
    emit("validating screen", tc_run.cap())
    guard_start(tasker, job["source"])
    tc_run.guard(force=True)
    op = tasker.post_task(entry, ov)
    end = time.monotonic() + 600 + job["count"] * 750
    try:
        while not op.done:
            events.drain(emit)
            if events.halted:
                raise RuntimeError(events.reason)
            if (ROOT / "tc.stop").exists():
                raise InterruptedError("stop")
            if time.monotonic() > end:
                raise TimeoutError("Maa battle time limit")
            if time.time() - job["updated"] > 20:
                emit(job["scene"], tc_run.cap())
            time.sleep(0.25)
    finally:
        if not op.done:
            events.halted = True
            tasker.post_stop().wait()
        events.drain(emit)
    if (
        expected is not None
        and not op.succeeded
        and not events.halted
        and events.seen == events.victories == job["wins"] == 1
    ):
        job.update(settlement="pending", rewards_verified=False)
        frame = _gate_return(expected) if events.gate_exit_failed(tasker) else None
        if frame is None:
            emit("victory; settlement unverified")
            raise RuntimeError("Maa task failed; victory; settlement unverified")
        job["settlement"] = "gate_return"
        emit("gate return; rewards unverified", frame)
    else:
        events.verify(op.succeeded)
        frame = tc_run.cap()
    emit(
        "party ready" if job["source"] == "formation" else "battle complete",
        frame,
    )
