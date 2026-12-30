"""Single-command launcher. Defaults to a simulation, never starts a device implicitly."""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from project_mcp import Backend, NativeRunner, EditorError
from modules.farm.team import GRAND_CLASSES


def run(api, request, *, save=False, execute=False, emit=print, max_storm_pods=0, rotation=None, max_ap=None):
    if rotation:
        opts = dict(request["options"])
        if opts.pop("grandBondMode", "preset") != "preset" or "grandClass" in opts:
            raise ValueError("轮换按关卡自动限定职阶并沿用本人预设，请移除手动职阶和羁绊效果选项")
        if max_ap is None:
            raise ValueError("--rotation 需要明确指定 --max-ap")
        if "jpEnemyHash" in opts:
            opts["jpEnemyHashes"] = {str(request["questId"]): opts.pop("jpEnemyHash")}
        opts.update(questId=request["questId"], phase=request["phase"], rotation=rotation,
                    maxAP=max_ap, maxStormPods=max_storm_pods)
        return preview_and_run(api, {"kind": "farm_rotate", "options": opts}, execute, emit)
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
    if max_storm_pods:
        saved["request"]["options"]["maxStormPods"] = max_storm_pods
    emit(saved)
    return preview_and_run(api, saved["request"], execute, emit)


def preview_and_run(api, request, execute, emit):
    preview = api.call("preview_job", request)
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
            count = request["options"]["count"]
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
    cli.add_argument("--grand-class", choices=sorted(GRAND_CLASSES),
                     help="限定全队职阶，含助战与后排。已收录的冠位关卡自动识别")
    cli.add_argument("--grand-bond-mode", choices=["preset", "auto", "bond", "np50"],
                     help="冠位本本人羁绊礼装效果，默认按预设，可自动比较、用原效果或初始 50%% NP")
    cli.add_argument("--exclude", action="append", type=int, default=[])
    cli.add_argument("--mystic-code-id", type=int)
    cli.add_argument("--jp-enemy-hash", help="明确选择同关日服敌方样本。仅国服无敌方数据时适用")
    cli.add_argument("--offline", action="store_true")
    cli.add_argument("--inspect", action="store_true", help="只显示关卡和敌人，不读取个人 BOX")
    cli.add_argument("--save", action="store_true", help="另存新作业并预检，不自动执行")
    cli.add_argument("--rotation", choices=["reserve", "replan"], help="从国服终端启动满绊轮换，默认仅预检")
    cli.add_argument("--max-ap", type=int, help="满绊轮换的自然 AP 上限")
    cli.add_argument("--max-storm-pods", type=int, default=0, help="本批冠位关卡必耗风暴罐上限，默认 0")
    cli.add_argument("--execute", action="store_true",
                     help="实际出击消耗 AP 和关卡必需的风暴罐。固定队从助战页开始，轮换从国服终端开始。")
    cli.add_argument("--adb")
    cli.add_argument("--device")
    args = cli.parse_args()
    if args.execute and not (args.adb and args.device):
        cli.error("--execute 必须明确提供 --adb 和 --device")
    if args.rotation and (args.save or args.max_ap is None):
        cli.error("--rotation 需要 --max-ap，轮换启动后逐场另存，不能同时使用 --save")
    if args.max_ap is not None and not args.rotation:
        cli.error("--max-ap 仅用于 --rotation")
    if not 0 <= args.max_storm_pods <= 999:
        cli.error("--max-storm-pods 应在 0～999 之间")
    options = dict(count=args.count, costLimit=args.cost_limit, maxTrials=args.max_trials,
                   attacker=args.attacker, exclude=args.exclude, mysticCodeId=args.mystic_code_id,
                   jpEnemyHash=args.jp_enemy_hash, offline=args.offline, grandClass=args.grand_class,
                   grandBondMode=args.grand_bond_mode)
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
        return run(backend, request, save=args.save, execute=args.execute, emit=emit,
                   max_storm_pods=args.max_storm_pods, rotation=args.rotation, max_ap=args.max_ap)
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
