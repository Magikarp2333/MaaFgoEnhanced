"""Read-only MCP registration check using a fresh stdio session. No device access."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def verify(python, entry, manifest):
    profiles = json.loads(manifest.read_text("utf-8-sig"))["instances"]
    aliases = [p["alias"] for p in profiles]
    calls = [("initialize", {"clientInfo": {"name": "verify", "version": "1"},
                             "capabilities": {}, "protocolVersion": "2025-06-18"}),
             ("notifications/initialized", {}), ("tools/list", {}),
             ("tools/call", {"name": "capabilities"})]
    for alias in aliases:
        calls.extend([("tools/call", {"name": "capabilities", "arguments": {"instance": alias}}),
                      ("tools/call", {"name": "farm_status", "arguments": {"instance": alias,
                                                                          "searchId": "offline-check"}}),
                      ("tools/call", {"name": "inspect_mxu_task", "arguments": {
                          "instance": alias, "instance_id": "native", "page_size": 50}}),
                      ("tools/call", {"name": "preview_job", "arguments": {
                          "instance": alias, "kind": "project", "options": {"tasks": [
                              {"name": "__MXU_SLEEP__", "options": {"sleep_time": 1}},
                              {"name": "截图"}, {"name": "素材兑换"}]}}})])
    messages = [{"jsonrpc": "2.0", "method": name, "params": params,
                 **({"id": i} if i != 1 else {})} for i, (name, params) in enumerate(calls)]
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("MAAFGO_")}
    proc = subprocess.run([str(python), "-B", "-X", "utf8", str(entry), "--instances", str(manifest)],
                          env=env, input="".join(json.dumps(r)+"\n" for r in messages),
                          capture_output=True, encoding="utf-8", timeout=90)
    if proc.returncode:
        raise ValueError(f"MCP 进程退出，代码 {proc.returncode}，请核对所有子实例的版本、依赖及工具数据")
    results = {r["id"]: r["result"] for r in map(json.loads, proc.stdout.splitlines())}
    if set(results) != set(range(len(messages))) - {1}:
        raise ValueError("应答不完整")
    catalog = results[2]["tools"]
    tools = {t["name"]: t["inputSchema"] for t in catalog}
    global_cap = results[3]["structuredContent"]
    declared = {key for group in global_cap["tools"].values() for key in group}
    expected = {"farm_weekly", "farm_quest", "farm_search", "farm_status", "farm_cancel", "farm_prepare", "capture_quest",
                "job_drafts", "save_job_draft", "read_job_draft", "discard_job_draft", "export_android_grand",
                "batch_remainder", "preview_job"}
    if (len(tools) != len(catalog) or tools.keys() != declared or not expected <= declared
            or "request_id" not in tools["enqueue_job"]["properties"]
            or len(tools) != global_cap["registry"]["toolCount"] or global_cap["registry"]["sourceChanged"]):
        raise ValueError("工具发现与服务声明不一致")
    preview_fields = tools["preview_job"]["properties"]
    if (not {"target", "afterRunId", "draftId", "draftRevision"} <= preview_fields.keys()
            or "stormPodExchange" not in preview_fields["options"]["properties"]):
        raise ValueError("缺少分批周回、任务草稿或自动清罐参数")
    kinds = set(preview_fields["kind"]["enum"])
    if not {"story", "strengthening", "project"} <= kinds:
        raise ValueError("缺少主线、强化本或原生项目任务")
    children = {}
    for i, alias in enumerate(aliases):
        cap, farm, native, preview = (results[4+4*i+j]["structuredContent"] for j in range(4))
        tasks = native.get("items", [])
        if (native.get("mode") != "native" or len({t["name"] for t in tasks}) != 45
                or sum(bool(t.get("builtin")) for t in tasks) != 6
                or preview.get("validation", {}).get("requiredConfirmations") != ["exchange"]
                or "planId" in preview or preview.get("canStart") is not False):
            raise ValueError(f"{alias} 的项目任务目录或兑换风险校验不完整")
        if (cap.get("instance") != alias or cap["server"] != global_cap["server"]
                or set(cap["native"]["jobs"]) != kinds or cap["registry"]["sourceChanged"]
                or farm.get("code") != "farm_missing"):
            raise ValueError(f"{alias} 的任务、配队模块或版本不匹配")
        children[alias] = {"desktop": cap["mxu"]["desktopPairingMarker"],
                           "projectTasks": len(tasks), "riskCheck": True,
                           "status": cap["native"].get("status"), "farm": True}
    return {"server": global_cap["server"], "tools": len(tools), "jobs": sorted(kinds), "instances": children}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--entry", type=Path, default=Path(__file__).resolve().parents[1] / "agent/project_mcp.py")
    args = parser.parse_args()
    print(json.dumps(verify(args.python, args.entry, args.manifest.resolve()), ensure_ascii=False))
