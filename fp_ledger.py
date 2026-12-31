"""Durable state for one budget across multiple worker processes."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
import re
import time

from fp_plan import SLOTS, gap, integer, require, validate_slots

CN = timezone(timedelta(hours=8))


def today():
    return datetime.now(CN).date().isoformat()


def path(jobs, session):
    require(re.fullmatch("[a-f0-9]{16}", session), "无效的合成批次")
    return jobs / f"fp-session-{session}.json"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def checkpoint(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf8") as out:
        json.dump(data, out, ensure_ascii=False, allow_nan=False)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, path)


def brief(s):
    result = {
        k: s[k]
        for k in (
            "session",
            "run_id",
            "revision",
            "phase",
            "target",
            "remaining",
            "slots",
            "draws",
            "spent",
            "unverified_draws",
            "unverified_fp",
            "fp",
            "np",
            "sold",
            "consumed",
            "ball",
            "pending",
            "date",
            "reason",
        )
    }
    result.update(
        {k: s["plan"][k] for k in ("goal", "max_draws", "reserve", "dry_run")}
    )
    result["keep_servants"] = s.get("keep_servants", False)
    return result


def begin(plan, run_id):
    return dict(
        session=run_id,
        run_id=run_id,
        revision=0,
        phase="check",
        date=today(),
        plan=plan,
        target=plan["target"].copy(),
        remaining=None,
        slots={},
        limits={},
        baseline={},
        draws=0,
        spent=0,
        unverified_draws=0,
        unverified_fp=0,
        fp=None,
        np=0,
        sold=0,
        consumed=0,
        ball=None,
        pending=None,
        reason="",
        last=None,
    )


class Ledger:
    def __init__(self, jobs, job, emit):
        self.job = job
        self.emit = emit
        session = job.get("resume_session", job["run_id"])
        self.file = path(jobs, session)
        if "resume_session" in job:
            s = read(self.file)
            require(
                s["session"] == session
                and s["revision"] == job["resume_revision"]
                and s["phase"] not in ("complete", "limited"),
                "断点已被其他任务更新，请重新预览",
            )
            if job.get("rebase"):
                new = job["craft"]
                old = s["plan"]
                require(
                    all(
                        old[k] == new[k]
                        for k in (
                            "goal",
                            "reserve",
                            "max_draws",
                            "stars",
                            "batch",
                            "upgrade",
                            "sell",
                            "dry_run",
                        )
                    )
                    and old["target"]["id"] == new["target"]["id"]
                    and set(old["protected"]) <= set(new["protected"])
                    and datetime.fromisoformat(new["stamp"]).timestamp() > s["updated"],
                    "新基线与原始任务不符",
                )
                d = s["pending"] or {}
                s["draws"] += d.get("batch", 0)
                s["unverified_draws"] += d.get("batch", 0)
                s["unverified_fp"] += d.get("cost", 0)
                s.update(
                    reconciled=d,
                    phase="check",
                    plan=new,
                    target=new["target"].copy(),
                    remaining=None,
                    date=today(),
                    pending=None,
                    ball=None,
                    fp=None,
                    slots={"equips": new["occupied"]},
                    limits={},
                    baseline={},
                )
            else:
                require(s["plan"] == job["craft"], "原批次参数不符")
            s.update(
                run_id=job["run_id"],
                reason="",
                keep_servants=s.get("keep_servants", False)
                or job.get("keep_servants", False),
            )
        else:
            require(not self.file.exists(), "已有批次，请走断点恢复")
            s = begin(job["craft"], session)
        self.s = s
        self.save("检查礼装任务")

    def note(self, scene):
        self.emit(scene)

    def save(self, scene):
        self.s["revision"] += 1
        self.s["updated"] = time.time()
        checkpoint(self.file, self.s)
        self.job["progress"] = brief(self.s)
        self.emit(scene)

    def observe(self, reading):
        t = self.s["target"]
        require(
            reading["cap"] == t["cap"] and reading["level"] >= t["level"],
            "目标等级或上限变化异常",
        )
        missing = gap(
            reading["level"], reading["cap"], reading["to_next"], self.s["plan"]["goal"]
        )
        t.update({k: reading[k] for k in ("level", "cap", "to_next")})
        self.s["remaining"] = missing

    def intent(self, kind, **d):
        s = self.s
        cfg = s["plan"]
        require(
            not cfg["dry_run"] and not s["pending"] and s["date"] == today(),
            "预检、跨日或有未结算动作",
        )
        require(
            s["remaining"] is not None and s["remaining"] > 0, "目标已达成或经验未知"
        )
        if kind == "draw":
            batch, cost, fp = d["batch"], d["cost"], d["fp"]
            require(
                s["phase"] == "draw"
                and batch in (10, 100)
                and batch <= cfg["batch"]
                and (cost == batch * 200 or (cost == 0 and batch == 10))
                and (not cost or fp - cost >= cfg["reserve"])
                and s["draws"] + batch <= cfg["max_draws"]
                and d["before"] == s["slots"]
                and all(s["slots"][k] + batch <= s["limits"][k] for k in SLOTS),
                "抽数、余额或背包边界不符",
            )
        elif kind in ("np", "sell"):
            require(
                s["phase"] == "servants"
                and cfg["upgrade"]
                and not s.get("keep_servants")
                and (kind != "sell" or cfg["sell"])
                and d["before"] == s["slots"]["servants"],
                "未授权的从者操作或占格不符",
            )
            integer(
                d["count"], 1, d["before"] - s["baseline"]["servants"], "本轮可用从者数"
            )
        elif kind in ("ball", "feed"):
            from fp_equip_vision import COMMON, allowed

            require(s["phase"] == "equip", "非礼装强化阶段")
            stock = s["slots"]["equips"] - cfg["occupied"]
            integer(d["count"], 1, min(20, stock - int(kind == "ball")), "素材数量")
            allow = allowed(cfg["stars"], cfg["protected"])
            require(
                d["base_id"] == s["target"]["id"]
                if kind == "feed"
                else d["base_id"] in (allow & COMMON[1]),
                "强化对象异常",
            )
            if s["ball"]:
                require(
                    d["base_id"] == s["ball"]["id"]
                    if kind == "ball"
                    else d["material_ids"] == [s["ball"]["id"]],
                    "断点丸子不一致",
                )
            require(
                len(d["material_ids"]) == d["count"]
                and set(d["material_ids"]) <= allow,
                "材料存在受保护礼装",
            )
        else:
            raise ValueError("未知动作")
        s["pending"] = dict(kind=kind, **d)
        self.save("待核对：" + kind)

    def done(self, **observed):
        s = self.s
        d = s["pending"]
        kind = d["kind"]
        if kind == "draw":
            slots = validate_slots(observed["after"], s["limits"])
            delta = [slots[k] - s["slots"][k] for k in SLOTS]
            income = observed["fp"] - d["fp"] + d["cost"]
            require(
                min(delta) >= 0
                and sum(delta) <= d["batch"]
                and 0 <= income <= 600
                and income % 5 == 0,
                "友抽结果不符",
            )
            s.update(
                draws=s["draws"] + d["batch"],
                spent=s["spent"] + d["cost"],
                fp=observed["fp"],
                slots=slots,
            )
        elif kind in ("np", "sell"):
            require(observed["after"] == d["before"] - d["count"], "从者结算占格不符")
            s["slots"]["servants"] = observed["after"]
            s["np" if kind == "np" else "sold"] += d["count"]
        else:
            n = integer(observed["consumed"], 1, d["count"], "实际消耗")
            ball = observed["ball"]
            if kind == "ball":
                require(
                    ball
                    and ball["id"] == d["base_id"]
                    and ball["rarity"] == 1
                    and all(
                        observed[k] == s["target"][k]
                        for k in ("level", "cap", "to_next")
                    ),
                    "丸子或目标回执不符",
                )
            else:
                require(
                    ball is None
                    and gap(
                        observed["level"],
                        observed["cap"],
                        observed["to_next"],
                        s["plan"]["goal"],
                    )
                    < s["remaining"],
                    "目标经验没有增加",
                )
            self.observe(observed)
            s["slots"]["equips"] -= n
            s["consumed"] += n
            s["ball"] = observed["ball"]
        s.update(last=dict(intent=d, observed=deepcopy(observed)), pending=None)
        self.save("已核对：" + kind)
