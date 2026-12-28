"""Read-only diagnostics and a separate, local editor confirmation for run limits."""
from __future__ import annotations

from pathlib import Path
import re
import secrets
import threading
import time

from .storage import BattleStorage, EditorError, battle_name, decode_json, digest, encode_json
from .validation import validate_battle

if __package__ == "battle_editor":
    from battle.runtime.run_policy import parse_policy
else:
    from ..battle.runtime.run_policy import parse_policy


_LOCK = threading.RLock()
_TAG = re.compile(r"[\w\[\] .+-]*?W(\d+)H(\d+)DXL(\d+)DXR(\d+)DYT(\d+)DYB(\d+)CON(\d+)\.png")


def _local(path):
    if path.is_symlink() or path.resolve() != path.absolute():
        raise EditorError("unsafe_path", "作业和额度文件必须位于本机原目录，不能使用链接", 403)
    return path


def _size(group, name):
    if group == "support":
        if name == "friend.png":
            return 145, 86
        match = _TAG.fullmatch(name) if len(name) < 200 else None
        if not match:
            raise ValueError("助战标签文件名缺少分辨率、相对坐标或置信度")
        w, h, left, right, top, bottom, conf = map(int, match.groups())
        if not (0 <= left < right <= w <= 8192 and 0 <= top < bottom <= h <= 8192 and 1 <= conf <= 100):
            raise ValueError("助战标签范围无效")
        scale = max(1280 / w, 720 / h)
        return min(1280 / scale, right-left + 10/scale), min(720 / scale, bottom-top + 40/scale)
    if group == "drops":
        return 1170, 260 if name == "ce5.png" else 489
    return {"status": (287, 73), "codes": (108, 175)}.get(group, (1280, 720))


def inspect_template(root, group, name):
    item = {"path": f"{group}/{name}", "ok": False, "reason": ""}
    try:
        if not re.fullmatch(r"(?:support|grand|codes|status|drops|recovery|events/(?:mine|tower|ooku|chocolate))", group):
            raise ValueError("未知模板目录")
        max_w, max_h = _size(group, name)
        if not re.fullmatch(r"[\w\[\] .+-]{1,200}\.png", name):
            raise ValueError("模板文件名无效")
        path = _local(root / "config/Tactics" / group / name)
        if not path.is_file():
            raise ValueError("缺少模板")
        if not 0 < path.stat().st_size <= 4_000_000:
            raise ValueError("模板为空或超过 4 MB")
        # Check IHDR before decoding user-supplied PNGs.
        raw = path.read_bytes()
        if not raw.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") or len(raw) < 24:
            raise ValueError("需要 PNG 图像")
        w, h = int.from_bytes(raw[16:20]), int.from_bytes(raw[20:24])
        item.update(width=w, height=h)
        minimum = 8 if group == "drops" else 6 if group.startswith("events/") else 1
        if not (minimum <= w <= max_w and minimum <= h <= max_h):
            raise ValueError(f"图像尺寸不适用，最大 {int(max_w)} × {int(max_h)}，最小边长 {minimum}")
        import cv2
        import numpy as np
        try:
            image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        except cv2.error:
            image = None
        if image is None or image.std(axis=(0, 1)).max() <= 3:
            raise ValueError("图像不可读或为纯色")
        item["ok"] = True
    except (ValueError, OSError, EditorError, ImportError) as exc:
        item["reason"] = exc.message if isinstance(exc, EditorError) else str(exc)
    return item


def audit_templates(root: Path, data: dict, policy=None, layer="cn", *, validation=None):
    """Only inspect files derived from validated battle fields. No path input or device access."""
    if layer not in ("cn", "jp"):
        raise EditorError("invalid_layer", "区服应为 cn 或 jp")
    report = validation if validation is not None else validate_battle(data)
    blockers = [i["message"] for i in report["issues"] if i["severity"] == "error"]
    required = set()
    policy = policy or {}

    def walk(node):
        if isinstance(node, list):
            for child in node:
                walk(child)
        if isinstance(node, dict):
            if "code" in node:
                required.add(("codes", node["code"] + ".png"))
            for _, tag, _ in node.get("statuses", ()):
                required.add(("status", tag + ".png"))
            if "spell" in node and (layer != "cn" or not policy.get("seals")):
                blockers.append("令咒动作需要国服和本机正额度")
            for child in node.values():
                walk(child)

    if report["valid"]:
        walk((data.get("delegate") or {}).get("maaTactics"))
        team = data.get("team") or {}
        for m in filter(None, (team.get("onFieldSvts") or []) + (team.get("backupSvts") or [])):
            if m.get("maaFriendOnly"):
                required.add(("support", "friend.png"))
            required.update(("support", tag) for tag in m.get("maaTags", []))
            if m.get("maaVerifyGrand"):
                for key in ("equip1", "equip2", "equip3"):
                    eid = (m.get(key) or {}).get("id")
                    if eid:
                        required.add(("grand", f"{eid}.png"))
    required.update(("drops", f"{name}.png") for name in policy.get("drops", {}))
    recovery = policy.get("recovery")
    if recovery:
        if recovery["layer"] != layer:
            blockers.append("应用重启设置与所选区服不一致")
        for key, suffix in (("launcher", "launcher"), ("frozenSeconds", "frozen")):
            if recovery.get(key):
                required.add(("recovery", f"{recovery['layer']}-{suffix}.png"))
    if len(required) > 256:
        blockers.append("作业所需模板超过 256 项，未检查其余文件")
    items = [inspect_template(Path(root), *entry) for entry in sorted(required)[:256]]
    blockers.extend(f"{item['reason']} {item['path']}" for item in items if not item["ok"])
    return {"templates": items, "blockers": list(dict.fromkeys(blockers)), "ready": not blockers}


def _read(storage, name, expected_hash):
    name = battle_name(name)
    path = _local(storage.battle_dir / name)
    record = storage.read_battle(name)
    if expected_hash is not None and record["hash"] != expected_hash:
        raise EditorError("file_conflict", "作业已更改，请重新打开后核对", 409)
    sidecar = _local(storage.root / "config/Tactics/projects" / name)
    raw = storage._read(sidecar) if sidecar.exists() else None
    return record, path, sidecar, raw


def inspect_tactics(storage: BattleStorage, name: str, expected_hash: str | None = None, layer: str = "cn"):
    with _LOCK, storage.lock:
        record, path, _, raw = _read(storage, name, expected_hash)
        binding, policy, errors = "none", None, []
        if raw is not None:
            try:
                obj = decode_json(raw)
                if not isinstance(obj, dict) or not re.fullmatch("[0-9a-f]{64}", str(obj.get("sha256", ""))):
                    raise ValueError("缺少作业哈希")
                # Allow reviewing a stale policy, never pass it to the runner as an authorization.
                parse_policy({**obj, "sha256": record["hash"]}, path)
                binding = "current" if obj["sha256"] == record["hash"] else "stale"
                if binding == "stale":
                    errors.append("作业已更改，需重新确认本机额度")
                policy = obj
            except (ValueError, EditorError) as exc:
                binding = "invalid"
                errors.append(f"本机额度文件无效，请备份并修正后再试。{exc}")
        result = audit_templates(storage.root, record["data"], policy, layer)
        result["blockers"][:0] = errors
        return {**result, "name": record["name"], "hash": record["hash"], "policy": policy,
                "policyHash": digest(raw) if raw is not None else None,
                "binding": binding, "ready": not result["blockers"]}


def _check(storage, body):
    if not body.get("expectedHash") or "expectedPolicyHash" not in body:
        raise EditorError("hash_required", "保存额度前必须先读取作业及本机配置")
    record, path, sidecar, raw = _read(storage, body.get("name"), body["expectedHash"])
    if body["expectedPolicyHash"] != (digest(raw) if raw is not None else None):
        raise EditorError("policy_conflict", "其他窗口已更改额度，请重新打开后核对", 409)
    policy = body.get("policy")
    if not isinstance(policy, dict) or "sha256" in policy:
        raise EditorError("invalid_policy", "额度只接受配置对象，作业哈希由本地服务绑定")
    policy = {"sha256": record["hash"], **policy}
    try:
        checked = parse_policy(policy, path)
    except ValueError as exc:
        raise EditorError("invalid_policy", str(exc), 422) from exc
    if any(checked.flame_limits.values()) and not checked.flame_targets:
        raise EditorError("invalid_policy", "梦火正额度必须同时指定自有从者 ID 和目标羁绊等级", 422)
    for field in ("flames", "flameLimits"):
        if any(str(int(key)) != key for key in policy.get(field, {})):
            raise EditorError("invalid_policy", "从者 ID 和号位必须使用规范十进制数字", 422)
    return record, sidecar, policy


def preview_policy(server, body):
    with _LOCK, server.storage.lock:
        record, _, policy = _check(server.storage, body)
        validation = server.validate(record["data"])
        if not validation["valid"]:
            raise EditorError("validation_failed", "作业校验失败，请先修正并保存作业", 422, validation)
        result = audit_templates(server.root, record["data"], policy, body.get("layer", "cn"), validation=validation)
        ticket, now = secrets.token_urlsafe(32), time.monotonic()
        previews = server.tactics_previews
        for key, (expiry, _) in list(previews.items()):
            if expiry <= now:
                del previews[key]
        if len(previews) >= 16:
            del previews[next(iter(previews))]
        previews[ticket] = (now + 120, {k: body[k] for k in ("name", "expectedHash", "expectedPolicyHash", "policy")})
        return {**result, "ticket": ticket, "policy": policy, "name": record["name"]}


def confirm_policy(server, body):
    ticket = body.get("ticket")
    if body.get("confirm") is not True or not isinstance(ticket, str):
        raise EditorError("confirmation_required", "请先核对预览并确认额度", 403)
    storage = server.storage
    with _LOCK, storage.lock:
        expiry, preview = server.tactics_previews.pop(ticket, (0, None))
        if not preview or expiry <= time.monotonic():
            raise EditorError("preview_expired", "额度预览已失效，请重新核对", 409)
        record, path, policy = _check(storage, preview)
        path.parent.mkdir(parents=True, exist_ok=True)
        _local(path)
        raw = encode_json(policy)
        storage._atomic(path, raw, create=preview["expectedPolicyHash"] is None)
        return {"name": record["name"], "hash": record["hash"], "policy": policy,
                "policyHash": digest(raw), "binding": "current"}
