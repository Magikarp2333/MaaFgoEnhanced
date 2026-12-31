"""Official Chaldea stable releases. Discovery never grants compile permission."""
from __future__ import annotations

from io import BytesIO
import hashlib
import json
import re
import time
import zipfile

from agent.battle_editor.farm import bridge
from agent.core.storage import atomic_write


API = "https://api.github.com/repos/chaldea-center/chaldea"
ARCHIVES = "https://codeload.github.com/chaldea-center/chaldea/zip/"
LIMIT = 16 * 1024 * 1024
DAY = 86400


def _version(tag):
    if not isinstance(tag, str) or not re.fullmatch(r"v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", tag):
        raise ValueError("未找到有效的 Chaldea 正式版。")
    return tuple(int(n) for n in tag[1:].split("."))


def _read(connect, url, limit, progress):
    data = bytearray()
    with connect(url) as response:
        if response.status != 200:
            raise ValueError("读取 Chaldea 发布信息失败。")
        size = response.headers.get("Content-Length")
        if size is not None and not 0 < int(size) <= limit:
            raise ValueError("Chaldea 下载大小超出限制。")
        while chunk := response.read1(128 * 1024):
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError("Chaldea 下载内容过大。")
            progress(len(data))
        if size is not None and len(data) != int(size):
            raise ValueError("Chaldea 下载不完整。")
    return bytes(data)


def _release(connect, checkpoint):
    def metadata(path):
        checkpoint()
        data = json.loads(_read(connect, API + path, 5 * 1024**2, lambda n: checkpoint()))
        if not isinstance(data, dict):
            raise ValueError("Chaldea 版本信息无效。")
        return data

    latest = metadata("/releases/latest")
    tag = latest.get("tag_name")
    version = _version(tag)
    if (latest.get("draft") is not False or latest.get("prerelease") is not False
            or version < _version(bridge.STABLE_TAG)):
        raise ValueError("仅支持已发布的 Chaldea 正式版，未更改当前版本。")
    revision = metadata("/commits/" + tag).get("sha")
    if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Chaldea 提交编号无效。")
    if ((tag == bridge.STABLE_TAG) != (revision == bridge.STABLE_REVISION)
            or revision == bridge.REVISION):
        raise ValueError("Chaldea 版本与已核对的提交不一致。")
    return tag, revision


def _validate(raw, revision):
    digest = hashlib.sha256(raw).hexdigest()
    if revision in bridge.SOURCES and (len(raw), digest) != bridge.SOURCES[revision]:
        raise ValueError("Chaldea 源码大小或 SHA-256 校验失败，未安装。")
    # Unpinned releases are only stored, never extracted, compiled or loaded.
    with zipfile.ZipFile(BytesIO(raw)) as archive:
        prefix = "chaldea-" + revision + "/"
        names = set(archive.namelist())
        if (archive.comment != revision.encode("ascii") or len(names) != len(archive.infolist())
                or len(names) > 30000 or not all(prefix + name in names for name in
                                                ("LICENSE", "pubspec.yaml", "lib/main.dart", "lib/app/battle/models/battle.dart"))
                or sum(entry.file_size for entry in archive.infolist()) > 128 * 1024**2
                or any(not name.startswith(prefix) or ".." in name.split("/") or "\\" in name for name in names)):
            raise ValueError("Chaldea 源码包与官方提交不符。")
        if archive.testzip() is not None:
            raise ValueError("Chaldea 源码包损坏。")
    return digest


class SourceUpdates:
    """Persistent state shared by desktop instances using the same installation."""

    def __init__(self, base):
        self.base = base
        self.settings = base / "source-update.json"

    def _state(self):
        path = self.settings
        if path.resolve() != path or path.is_symlink():
            raise ValueError("源码更新设置不能重定向。")
        empty = dict(enabled=False, lastCheck=0, tag="", revision="", sha256="", size=0)
        if not path.exists():
            return empty
        if not path.is_file() or path.stat().st_size > 4096:
            raise ValueError("源码更新设置文件无效。")
        data = json.loads(path.read_bytes())
        if (not isinstance(data, dict) or data.keys() != empty.keys()
                or any(type(data[k]) is not type(empty[k]) for k in empty)
                or not 0 <= data["lastCheck"] < 2**53):
            raise ValueError("源码更新设置无效。")
        if data["revision"]:
            _version(data["tag"])
            if (not re.fullmatch("[0-9a-f]{40}", data["revision"])
                    or not re.fullmatch("[0-9a-f]{64}", data["sha256"]) or not 0 < data["size"] <= LIMIT):
                raise ValueError("已保存的源码信息无效。")
        elif data["tag"] or data["size"] or data["sha256"]:
            raise ValueError("源码更新记录不完整。")
        return data

    def _save(self, state):
        atomic_write(self.settings, json.dumps(state).encode(), prefix=".source-update-")

    def set_enabled(self, enabled):
        self._save(dict(self._state(), enabled=enabled))

    def _path(self, revision):
        path = self.base / "sources" / f"chaldea-{revision}.zip"
        if path.resolve() != path or path.is_symlink():
            raise ValueError("源码目录不能重定向。")
        return path

    def saved(self, state=None):
        state = self._state() if state is None else state
        if state["revision"]:
            path = self._path(state["revision"])
            if (path.is_file() and path.stat().st_size == state["size"]
                    and bridge.checksum(path) == state["sha256"]):
                return path
        return None

    def status(self):
        state = self._state()
        age = time.time() - state["lastCheck"]
        return dict(state, due=state["enabled"] and not 0 <= age < DAY,
                    compatible=state["revision"] == bridge.STABLE_REVISION, ready=self.saved(state) is not None)

    def fetch(self, connect, checkpoint, progress):
        state = self._state()
        state["lastCheck"] = int(time.time())
        self._save(state)
        progress("正在检查 Chaldea 官方正式版", 0)
        tag, revision = _release(connect, checkpoint)
        if state["tag"] and (_version(tag) < _version(state["tag"]) or
                             (tag == state["tag"] and revision != state["revision"])):
            raise ValueError("发现版本回退或标签变动，已保留本地源码。")
        checkpoint()
        path = self._path(revision)
        if path.exists():
            if not path.is_file() or not 0 < path.stat().st_size <= LIMIT:
                raise ValueError("现有源码包异常，已保留。")
            raw = path.read_bytes()
        else:
            raw = _read(connect, ARCHIVES + revision, LIMIT,
                        lambda n: progress(f"正在下载 Chaldea {tag} 源码", n))
        digest = _validate(raw, revision)
        if state["revision"] == revision and state["sha256"] != digest:
            raise ValueError("同一提交的源码校验值已变更，未覆盖原有文件。")
        checkpoint()
        if not path.exists():
            path.parent.mkdir(exist_ok=True)
            atomic_write(path, raw, prefix=".source-", create_only=True)
        self._save(dict(state, tag=tag, revision=revision, sha256=digest, size=len(raw)))
        return tag, revision, path
