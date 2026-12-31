"""Budgeted FP workshop. All output is metadata, not phone frames."""

from copy import deepcopy

from fp_ledger import Ledger, today
from fp_plan import SLOTS, burst, require, validate_slots


def verify_inventory(ui, s):
    slots = ui.inventory()
    require(
        ui.limits == s["limits"] and slots == s["slots"],
        "背包变动与断点不符，请复核库存",
    )


def restore(ui, ledger, draw, equip):
    """Reconcile only unambiguous outcomes. Never replay the pending confirmation."""
    s = ledger.s
    require(s["date"] == today(), "跨日请重扫库存，不能沿用昨日友抽窗口")
    slots = ui.inventory()
    require(ui.limits == s["limits"], "背包容量改变")
    d = s["pending"]
    if d:
        if d["kind"] == "draw":
            require(d["cost"] > 0, "免费抽无扣款证据，请重新扫描后用 rebase 核账")
            fp = draw.read_balance(ui)
            require(
                any(slots[k] > s["slots"][k] for k in SLOTS) and fp < d["fp"],
                "未能确认友抽到账，禁止重抽",
            )
            ledger.done(fp=fp, after=slots)
        elif d["kind"] in ("np", "sell"):
            require(
                slots == {**s["slots"], "servants": d["before"] - d["count"]},
                "未能核实从者结算，禁止重新提交",
            )
            # Never sell another copy from a window interrupted at an NP/sale confirmation.
            s["phase"] = "equip"
            ledger.done(after=slots["servants"], evidence="inventory delta")
        else:
            raise ValueError("合成确认后中断，需核对卡片与最新全量扫描；不能自动重放")
    require(slots == s["slots"], "背包与上次记录不符，禁止继续用旧窗口")
    if s["remaining"] == 0:
        require(s["target"]["level"] >= s["plan"]["goal"], "目标等级未确认")
        return
    # Direct feeding opens and checks the locked target before any input
    # that could consume material. Do not navigate there twice after a stop.
    if s["phase"] == "equip" and 0 < slots["equips"] - s["plan"]["occupied"] < 25:
        ledger.save("库存已核实，进强化页复核目标")
        return
    reading = equip.inspect_target(ui, s["target"].copy())
    require(
        all(s["target"][k] == reading[k] for k in ("level", "cap", "to_next")),
        "目标或经验已变化，请重新对账",
    )
    # An interruption between confirmed draws must process the current window first.
    if s["phase"] == "draw" and s["draws"] > s["window_start"]:
        s["phase"] = "servants"
    ledger.save("已核实断点")


def run(ledger, ui, draw, equip, servants):
    s = ledger.s
    cfg = s["plan"]
    if s["phase"] == "check" and s["target"]["level"] >= cfg["goal"]:
        s.update(phase="complete", remaining=0, reason="目标已达成")
        ledger.save("无需操作")
        return
    ui.at_home()
    if s["phase"] == "check":
        ledger.note("核对三栏占格")
        slots = ui.inventory()
        s["slots"] = validate_slots(slots, ui.limits)
        s["limits"] = ui.limits.copy()
        require(
            s["slots"]["equips"] == cfg["occupied"], "当前主包占格与快照不一致，先重扫"
        )
        ledger.note("定位并核对锁定目标")
        reading = equip.inspect_target(
            ui, s["target"].copy(), stars=cfg["stars"], protected=cfg["protected"]
        )
        require(reading["level"] == s["target"]["level"], "快照等级与目标不符")
        ledger.observe(reading)
        if cfg["dry_run"]:
            s["fp"] = draw.read_balance(ui)
            s.update(phase="complete", reason="预检结束，未提交任何消耗")
            ledger.save("预检通过")
            return
        s["phase"] = "plan"
        ledger.save("目标已核实")
    else:
        restore(ui, ledger, draw, equip)

    # Valid only for this uninterrupted controller lifetime. Never persist or
    # trust an earlier worker's proof of a locked NP5 main after reconnection.
    mains = {}
    while s["remaining"]:
        require(s["date"] == today(), "跨日暂停")
        if s["phase"] == "plan":
            size, batches = burst(
                s["remaining"],
                cfg["max_draws"] - s["draws"],
                s["slots"],
                s["limits"],
                cfg["batch"],
            )
            if not batches:
                s["reason"] = (
                    "已到抽数上限" if s["draws"] >= cfg["max_draws"] else "背包空间不足"
                )
                break
            # Allow a free ten even below the reserve. Adapter checks actual cost each time.
            if size == 100 and s["fp"] is not None and s["fp"] - 20000 < cfg["reserve"]:
                size, batches = 10, 1
            s.update(
                phase="draw",
                baseline=s["slots"].copy(),
                window_start=s["draws"],
                size=size,
                batches=batches,
                consumed_start=s["consumed"],
            )
            ledger.save("已冻结本轮背包基线")
        if s["phase"] == "draw":
            n = draw.draw(
                ui,
                batch=s["size"],
                count=s["batches"],
                reserve=cfg["reserve"],
                before={**s["slots"], "limits": s["limits"].copy()},
            )
            require(
                s["draws"] == s["window_start"] + n and not s["pending"],
                "友抽交易未结清",
            )
            if not n:
                s["reason"] = "已到友情点保护线或空间不足"
                break
            s["phase"] = "servants"
            ledger.save("友抽结算")
        if s["phase"] == "servants":
            base = s["baseline"]["servants"]
            added = s["slots"]["servants"] - base
            if added and cfg["upgrade"] and not s.get("keep_servants"):
                servants.process(
                    ui,
                    before=base,
                    added=added,
                    upgrade=True,
                    sell=cfg["sell"],
                    acquired_on=s["date"],
                    mains=mains,
                )
            require(not s["pending"], "从者交易未结清")
            s["phase"] = "equip"
            ledger.save("从者阶段结束")
        require(s["phase"] == "equip", "断点阶段不合法")
        delta = s["slots"]["equips"] - cfg["occupied"]
        require(delta >= 0, "旧礼装减少")
        if delta:
            ledger.note("核实礼装素材和经验")
            reading = equip.process(
                ui,
                target=s["target"].copy(),
                goal=cfg["goal"],
                before=cfg["occupied"],
                added=delta,
                stars=cfg["stars"],
                protected=cfg["protected"],
                ball=deepcopy(s["ball"]),
            )
            require(not s["pending"], "礼装交易未结清")
            require(
                all(reading[k] == s["target"][k] for k in ("level", "cap", "to_next")),
                "合成读数与最后交易不符",
            )
            if (
                reading.get("reason")
                and s["remaining"]
                and s["consumed_start"] == s["consumed"]
            ):
                s["reason"] = reading["reason"]
        verify_inventory(ui, s)
        if s["remaining"] and s["consumed_start"] == s["consumed"]:
            s["reason"] = s["reason"] or "本轮无可用礼装，停止追加友抽"
        if s["reason"]:
            break
        s["phase"] = "plan"
        ledger.save("本轮已对账")

    if s["remaining"]:
        s["phase"] = "limited"
        ledger.save(s["reason"])
        raise ValueError(s["reason"])
    s.update(phase="complete", reason="目标已达成")
    ledger.save("强化目标达成")


def execute(job, emit):
    from settings import JOBS, ROOT
    from fp_ui import Phone
    from fp_plan import fingerprint, latest
    import fp_draw
    import fp_equip
    import fp_servants
    import grand_chain

    with grand_chain.ownership():
        grand_chain.check_stop()
        name, doc = latest(ROOT)
        require(
            (name, fingerprint(doc))
            == (job["craft"]["snapshot"], job["craft"]["digest"]),
            "快照已更新，重新预览或使用 rebase",
        )
        ledger = Ledger(JOBS, job, emit)
        if (
            ledger.s["plan"]["upgrade"]
            and not ledger.s.get("keep_servants")
            and ledger.s["target"]["level"] < ledger.s["plan"]["goal"]
        ):
            fp_servants.vision.preflight()
        run(ledger, Phone(ledger), fp_draw, fp_equip, fp_servants)
