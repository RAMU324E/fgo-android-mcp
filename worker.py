from engine import execute, commit
from settings import ROOT, JOBS
import os
import subprocess
import sys
import json
import time
import traceback
import cv2
import tc_run


def main():
    f = JOBS / (sys.argv[1] + ".json")
    job = json.loads(f.read_text(encoding="utf8"))

    def emit(s, a=None):
        job.update(scene=s, updated=time.time())
        if a is not None:
            tmp = JOBS / "latest.tmp.jpg"
            cv2.imwrite(str(tmp), a, [1, 85])
            os.replace(tmp, JOBS / "latest.jpg")
        commit(f, job)
        keys = (
            "run_id",
            "mode",
            "scene",
            "updated",
            "wins",
            "status",
            "reason",
            "count",
            "drops",
            "gold_left",
            "starts",
            "action",
        )
        with (JOBS / "events.jsonl").open("a", encoding="utf8") as events:
            events.write(
                json.dumps({k: job[k] for k in keys if k in job}, ensure_ascii=False)
                + "\n"
            )
        print(time.strftime("%T"), s, job["wins"], flush=True)

    job.update(status="running", pid=os.getpid())
    emit("connecting")
    try:
        if job["mode"] == "fp_craft":
            from fp_craft import execute as craft

            craft(job, emit)
        elif job["mode"] == "grails":
            from grails import execute as grow

            grow(job, emit)
            if job.get("verified_level") == job["target_level"]:
                from account_tools import account_record

                lv = job["verified_level"]
                account_record(
                    "servants",
                    job["servant"],
                    {"level": lv, "grails": (lv - 90) // 2, "ascension": 4},
                    "Maa verified level " + job["run_id"],
                )
        elif job["mode"] == "battle":
            from battle_bridge import execute as run_battle

            run_battle(job, emit)
        elif job["mode"] == "resources":
            if job["action"] == "pods":
                from shop import purchase

                purchase(job["quantity"], emit)
            else:
                from board import run

                portraits = {
                    "caster_board": "boardcg",
                    "assassin_board": "board-ass",
                    "archer_board": "board-arch",
                    "lancer_board": "board-lance",
                }
                size = 4 if job["action"] == "lancer_board" else 7
                run(
                    size - job["quantity"],
                    lambda data: emit(str(data), tc_run.cap()),
                    portraits[job["action"]],
                    size,
                )
        elif job["mode"] == "maintenance":
            from operations import execute_native

            execute_native(job, emit)
            if job["action"] in ("inventory", "materials","equips_all"):
                import account_tools

                account_tools.account_sync()
                if job["action"] == "materials":
                    from console_plan import remember_scan

                    remember_scan(
                        json.loads(
                            (JOBS / "material-scan.json").read_text(encoding="utf8")
                        )
                    )
        else:
            execute(job, emit)
        job.update(status="complete")
    except Exception as e:
        job.update(
            status="stopped" if (ROOT / "tc.stop").exists() else "blocked",
            reason=str(e)[:160],
        )
        traceback.print_exc()
    finally:
        try:
            if tc_run.video:
                tc_run.video.close()
        except (OSError, subprocess.SubprocessError) as exc:
            # An already removed ADB forward must not hide the job outcome.
            print("stream cleanup:", type(exc).__name__, flush=True)
        emit(job["scene"])
        try:
            import progression

            progression.refresh(JOBS)
        except (OSError, ValueError) as exc:
            print("handoff:", exc)


if __name__ == "__main__":
    main()
