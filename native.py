"""Load the deployed project in an isolated worker. Never run the app's task queue."""

import os
import struct
import sys
import importlib
from settings import ROOT, MAA, SERIAL
import tc_run

PROJECT = ROOT / "maa68-runtime"


def _escape(keycode, offline, events):
    if offline or keycode != 111 or events is None or events.halted or not events.popup:
        return False
    events.popup = False  # one ESC per recognized grand equipment popup
    try:
        tc_run.guard(force=True)
        video = tc_run.video
        if not video.display or not events.can_input(video.get()) or events.halted:
            return False
        # scrcpy 3.3.4 INJECT_KEYCODE: type, action, keycode, repeat, metaState.
        video.ctrl.sendall(
            b"".join(struct.pack(">BBIII", 0, a, 111, 0, 0) for a in (0, 1))
        )
        return True
    except Exception as exc:
        events.stop(f"cannot close grand equipment popup: {exc}")
        return False


def setup(*, battle=False, offline=False, events=None, replay=None):
    """Load once per worker. Offline validation never instantiates a device controller."""
    os.environ["MAAFW_BINARY_PATH"] = str(MAA / "maafw")
    sys.path.append(str(MAA / "python/Lib/site-packages"))
    sys.path[:0] = [str(PROJECT / "agent/custom"), str(PROJECT / "agent")]
    if not offline:
        os.chdir(PROJECT)
    from maa.controller import CustomController
    from maa.resource import Resource
    from maa.tasker import Tasker
    from maa.toolkit import Toolkit
    from maa.library import Library

    from maa.agent.agent_server import AgentServer

    # Importing the agent changes the DLL binding. Switch back before creating resources.
    Library.open(MAA / "maafw", agent_server=False)

    Toolkit.init_option((ROOT if offline else PROJECT) / "debug/android-bridge")
    resource = Resource()
    for n in ("base", "cn"):
        if not resource.post_bundle(PROJECT / "resource" / n).wait().succeeded:
            raise RuntimeError(n)
    # The Android project registers its callbacks by decorating classes at import.
    # Collect these locally instead of running the Android AgentServer.
    t = Tasker()

    def bind(register):
        def decorate(name):
            def add(cls):
                if not register(name, cls()):
                    raise ValueError(name)
                return cls

            return add

        return staticmethod(decorate)

    AgentServer.custom_action = bind(resource.register_custom_action)
    AgentServer.custom_recognition = bind(resource.register_custom_recognition)
    for name in ("tasker_sink", "context_sink", "controller_sink", "resource_sink"):
        setattr(AgentServer, name, staticmethod(lambda *a, **kw: lambda cls: cls))
    modules = [
        "formation_action",
        "box_action",
        "servant_up_action",
        "inventory_scan_action",
    ]
    if battle:
        modules += [
            "teapot_action",
            "bond_completion_action",
            "bond_rotation_action",
            "current_bond_completion_action",
            "general_navigation_action",
            "support_action",
            "auto_battle_action",
            "auto_battle_repeat_action",
            "bond_stop_action",
            "apple_refill_action",
            "ordeal_call_action",
        ]
    for module in modules:
        importlib.import_module(module)
    if battle:
        from auto_battle_action import FormationTaskLifecycle

        if t.add_sink(FormationTaskLifecycle()) is None:
            raise RuntimeError("cannot monitor formation lifecycle")
        if events is not None:
            events.attach(t)
    if offline and replay is None:
        return t, resource, None

    class Android(CustomController):
        def connect(self):
            return True

        def request_uuid(self):
            return SERIAL

        def get_features(self):
            return 0

        def screencap(self):
            if offline:
                return replay()
            tc_run.guard()
            return tc_run.video.get().copy()

        def click(self, x, y):
            if offline or (events is not None and events.halted):
                return False
            tc_run.guard()
            if events is not None and not events.can_input(tc_run.video.get()):
                return False
            if not (0 <= x < 1280 and 0 <= y < 720):
                return False
            tc_run.video.click(x, y)
            return True

        def swipe(self, x1, y1, x2, y2, duration):
            if offline or (events is not None and events.halted):
                return False
            tc_run.guard()
            if events is not None and not events.can_input(tc_run.video.get()):
                return False
            tc_run.video.swipe(x1, y1, y2, max(0.08, duration / 1000), x2)
            return True

        def click_key(self, keycode):
            return _escape(keycode, offline, events)

        def deny(self, *a):
            return False

        start_app = stop_app = touch_up = touch_down = touch_move = input_text = (
            key_down
        ) = key_up = deny

    c = Android()
    if not c.post_connection().wait().succeeded:
        raise RuntimeError("controller")
    if not t.bind(resource, c):
        raise RuntimeError("bind")
    return t, resource, c


if __name__ == "__main__":
    t, r, c = setup()
    print("bound Android controller + CN resources")
    if "read" in sys.argv:
        assert c.post_screencap().wait().succeeded
        print(c.cached_image.shape)
