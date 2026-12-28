"""Single-command launcher. Defaults to a simulation, never starts a device implicitly."""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from project_mcp import Backend, NativeRunner, EditorError


def run(api, request, *, save=False, execute=False, emit=print):
    search = api.call("farm_search", request)
    identity = {"searchId": search["searchId"]}
    previous = None
    while search["status"] == "running":
        if previous != search["trials"]:
            previous = search["trials"]
            emit({"progress": previous, "passed": search["passed"], "label": search.get("label")})
        time.sleep(.25)
        search = api.call("farm_status", identity)
    if search["status"] != "ready":
        emit(search)
        return 2
    result = search["result"]
    emit(result)
    if not (save or execute):
        return 0
    saved = api.call("farm_prepare", identity)
    emit(saved)
    preview = api.call("preview_job", saved["request"])
    emit(preview)
    if not execute:
        return 0
    if not preview["canStart"]:
        return 3
    started = api.call("start_job", {"planId": preview["planId"]})
    emit(started)
    while True:
        state = api.call("status", {})
        if state.get("runId") != started["runId"]:
            raise ValueError("任务编号已变化")
        if state["status"] not in ("starting", "running", "stopping"):
            emit(state)
            count = saved["request"]["options"]["count"]
            ok = state["status"] == "completed" and state.get("progress", {}).get("completed") == count
            return 0 if ok else 4
        time.sleep(1)


def main():
    cli = argparse.ArgumentParser(description="Maa 增强国服配队与周回，默认只模拟。")
    cli.add_argument("questId", type=int)
    cli.add_argument("phase", type=int)
    cli.add_argument("--layer", choices=["cn", "jp"], default="cn")
    cli.add_argument("--count", type=int, default=1)
    cli.add_argument("--cost-limit", type=int, default=117)
    cli.add_argument("--max-trials", type=int, default=24)
    cli.add_argument("--attacker", type=int)
    cli.add_argument("--exclude", action="append", type=int, default=[])
    cli.add_argument("--mystic-code-id", type=int)
    cli.add_argument("--jp-enemy-hash", help="明确选择同关日服敌方样本。仅国服无敌方数据时适用")
    cli.add_argument("--offline", action="store_true")
    cli.add_argument("--inspect", action="store_true", help="只显示关卡和敌人，不读取个人 BOX")
    cli.add_argument("--save", action="store_true", help="另存新作业并预检，不自动执行")
    cli.add_argument("--execute", action="store_true",
                     help="实际组队刷本消耗 AP。请先进入指定关卡助战页，确认账号和设备。")
    cli.add_argument("--adb")
    cli.add_argument("--device")
    args = cli.parse_args()
    if args.execute and not (args.adb and args.device):
        cli.error("--execute 必须明确提供 --adb 和 --device")
    options = dict(count=args.count, costLimit=args.cost_limit, maxTrials=args.max_trials,
                   attacker=args.attacker, exclude=args.exclude, mysticCodeId=args.mystic_code_id,
                   jpEnemyHash=args.jp_enemy_hash, offline=args.offline)
    request = dict(questId=args.questId, phase=args.phase,
                   options={k: v for k, v in options.items() if v is not None})
    runner = NativeRunner(ROOT, args.adb, args.device, args.layer)
    backend = Backend(ROOT, runner)

    def emit(value):
        print(json.dumps(value, ensure_ascii=False, allow_nan=False), flush=True)

    try:
        if args.inspect:
            emit(backend.call("farm_quest", {"questId": args.questId, "phase": args.phase, "offline": args.offline}))
            return 0
        return run(backend, request, save=args.save, execute=args.execute, emit=emit)
    except (EditorError, OSError, ValueError, RuntimeError) as exc:
        emit({"error": str(exc)})
        return 2
    except KeyboardInterrupt:
        return 130
    finally:
        if backend.farm:
            backend.farm.status(cancel=True)
            backend.farm.thread.join(timeout=30)
        runner.close()


if __name__ == "__main__":
    sys.exit(main())
