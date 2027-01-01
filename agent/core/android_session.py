"""One MaaFwApp fixed-party job per Agent process. No persisted spending permissions."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
from threading import Lock
from uuid import UUID, uuid4

from .device import is_android
from .runtime_state import installation_value


_LOCK = installation_value("android.grand.lock", Lock())
_JOB = installation_value("android.grand.job", {})


def _uuid(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("启动凭据无效，请回到任务页重新确认")
    return value


def _directory(root, name):
    folder = Path(root) / name
    if folder.resolve() != folder:
        raise ValueError("手机任务目录不能重定向")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def acknowledge_batch(root, count):
    key = os.environ.pop("PI_MAAFGO_BATCH_ID", None)
    if key and is_android():
        if type(count) is not int or not 1 <= count <= 999:
            raise ValueError("无效的本批完成场数")
        target = _directory(root, "log") / f"maafgo-batch-{_uuid(key)}.ok"
        with target.open("x", encoding="ascii") as output:
            output.write(str(count))


def _consume(root, name, digest, limit, apples):
    raw = os.environ.pop("PI_MAAFGO_STORM_GRANT", None)
    if limit is None:
        if raw:
            raise ValueError("本次启动方式与清罐授权不一致")
        return
    try:
        grant = json.loads(raw or "")
        if (not isinstance(grant, dict) or type(grant.get("version")) is not int or grant["version"] != 1
                or grant.get("plan") != name or grant.get("sha256") != digest
                or type(grant.get("limit")) is not int or grant["limit"] != limit
                or type(limit) is not int or not 1 <= limit <= 40 or grant.get("apples") != apples
                or any(type(n) is not int for n in grant["apples"].values())):
            raise ValueError
        nonce = _uuid(grant.get("nonce"))
    except (TypeError, ValueError) as exc:
        raise ValueError("缺少本次清罐确认或方案、额度已变化，请单独启动并重新确认") from exc
    # A restarted Agent may have inherited the same launch environment. Burn
    # the nonce before the first game interaction, including failed attempts.
    try:
        (_directory(root, "config/GrandRuns") / f"{nonce}.used").touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError("本次清罐授权已使用，请核对库存后重新确认") from exc


@contextmanager
def job(root, task_id, name, digest, count, limit, apples):
    if not is_android() or not _LOCK.acquire(blocking=False):
        raise ValueError("无法独占本次手机冠位任务")
    try:
        if os.environ.get("MAAFGO_PROGRESS_DIR"):
            raise ValueError("已有其他任务在使用运行目录")
        _consume(root, name, digest, limit, apples)
        with tempfile.TemporaryDirectory(dir=_directory(root, "log"), prefix="grand-") as folder:
            path = Path(folder)
            (path / "run.id").write_text(uuid4().hex, encoding="ascii")
            _JOB.update(root=root, folder=path, task_id=task_id, name=name, digest=digest,
                        count=count, limit=limit, apples=apples.copy())
            os.environ["MAAFGO_PROGRESS_DIR"] = folder
            try:
                yield path
            finally:
                os.environ.pop("MAAFGO_PROGRESS_DIR", None)
                _JOB.clear()
    finally:
        _LOCK.release()


def account_pointer(root):
    if _JOB.get("root") == root:
        return _JOB["folder"] / "active-cn.json"


def install(plan, stage):
    if (not _JOB or plan.name != _JOB["name"] or plan.hash != _JOB["digest"] or plan.count != _JOB["count"]
            or not isinstance(plan.snapshot, dict) or plan.blockers):
        raise ValueError("预检结果与本次方案不匹配")
    encoded = json.dumps(plan.snapshot).encode()
    (_JOB["folder"] / "policy.json").write_bytes(encoded)
    _JOB.update(snapshot=encoded, stage=stage)


def install_native(plan, stage):
    """Bind one newly generated, natural-AP-only team after checking the game account."""
    if (not _JOB or _JOB["digest"] is not None or _JOB["limit"] is not None or _JOB["apples"]
            or plan.snapshot.get("policy") is not None or plan.count != 1 or not plan.hash
            or "grandClass" in stage or "stormExchange" in plan.snapshot
            or plan.snapshot.get("limits") != {"refills": {}, "flameLimits": {}, "seals": 0, "disableRecovery": True}):
        raise ValueError("全自动周回仅允许逐场核验和自然 AP")
    _JOB["digest"] = plan.hash
    install(plan, stage)


def verify_snapshot(file, snapshot):
    if (not _JOB or _JOB.get("snapshot") != json.dumps(snapshot).encode()
            or file != _JOB["root"] / "config/Battle" / _JOB["name"]
            or snapshot["hash"] != _JOB["digest"] or snapshot["limits"].get("refills") != _JOB["apples"]
            or snapshot.get("androidApples", _JOB["apples"]) != _JOB["apples"]
            or (snapshot.get("stormExchange") or {}).get("limit") != _JOB["limit"]):
        raise ValueError("已核对的手机方案或授权发生变化")


def verify_repeat(task_id, policy, count, limit):
    if (not _JOB or not policy or _JOB["task_id"] != task_id or _JOB["count"] != count
            or _JOB["limit"] != limit or _JOB["digest"] != policy.digest
            or policy.project != _JOB["root"] / "config/Battle" / _JOB["name"]
            or policy.apples != _JOB["apples"] or policy.recovery or policy.seals
            or any(policy.flame_limits.values()) or _JOB.get("stage") is None):
        raise ValueError("安卓固定冠位任务缺少与本次运行匹配的核验或授权")
    return _JOB["stage"]
