"""Optional Chaldea downloads for the private desktop console, never the web API."""
from contextlib import contextmanager
import hashlib
import http.client
import os
from pathlib import Path
import platform
import ssl
import subprocess
import sys
import tempfile
import threading
from urllib import error, parse, request
import zipfile

from agent.battle_editor.farm import bridge, bridge_data, laplace
from agent.battle_editor.farm.bridge import SOURCE_SHA, SOURCE_SIZE, SOURCE_URL
from agent.core import paths
from agent.core.storage import ProjectError, atomic_write
from console.source_updates import ARCHIVES, SourceUpdates
from tools import build_laplace_bridge, install_farm_laplace as installer


RELEASE_SIZE = 259_862_725
MAC_SIZE = 37_200_036


class _ReleaseRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Only GitHub release assets require a redirect to signed storage.
        dest = parse.urlsplit(newurl)
        if (req.full_url != installer.URL or dest.scheme != "https"
                or dest.netloc not in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}):
            raise ValueError("下载地址发生异常跳转，请检查网络后重试。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _connect(url):
    ctx = ssl.create_default_context()
    # Standalone Python may not have Homebrew's OpenSSL certificate directory.
    if sys.platform == "darwin" and not ctx.cert_store_stats()["x509_ca"]:
        ctx.load_verify_locations(cafile="/etc/ssl/cert.pem")
    client = request.build_opener(request.HTTPSHandler(context=ctx), _ReleaseRedirect())
    req = request.Request(url, headers={"User-Agent": "MaaFgoEnhanced/1", "Accept-Encoding": "identity"})
    return client.open(req, timeout=20)


def _download(url, file, size, digest, progress):
    received = 0
    sha = hashlib.sha256()
    progress(0)
    with _connect(url) as response, file.open("xb") as target:
        if response.status != 200 or response.headers.get("Content-Length", str(size)) != str(size):
            raise ValueError("下载大小与固定版本不符，请检查网络或更新 Enhanced。")
        while chunk := response.read1(256 * 1024):
            received += len(chunk)
            if received > size:
                raise ValueError("下载文件超出预期大小，已停止。")
            progress(received)
            sha.update(chunk)
            target.write(chunk)
    if received != size:
        raise ValueError("下载中断，文件不完整，请重试。")
    if sha.hexdigest() != digest:
        raise ValueError("SHA-256 校验失败，未安装。请检查网络或更新 Enhanced。")


class _Cancelled(Exception):
    pass


@contextmanager
def _download_lock(directory):
    """Shared profiles may run separate workers. Release on close, including process exit."""
    path = directory / ".components.lock"
    if path.resolve() != path:
        raise ValueError("下载目录不能重定向。")
    directory.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("无法独占组件目录，请检查权限或等待其他实例下载完成。") from exc
        yield


class Components:
    """One cancellable transfer per workshop. Instances can share a destination."""

    def __init__(self, root):
        self.project = paths.installation_data_root(paths.program_root(root))
        self.base = self.project / "config/Farm"
        self.updates = SourceUpdates(self.base)
        self.revision = bridge.REVISION
        self.files = {
            "source": self.base / "sources" / f"chaldea-{laplace.REVISION}.zip",
            "runtime": self.base / laplace.VERSION,
        }
        self.mac = sys.platform == "darwin"
        self.sizes = {"source": SOURCE_SIZE, "runtime": RELEASE_SIZE + (MAC_SIZE if self.mac else 0)}
        self.job = dict(kind="", running=False, state="idle", message="", received=0, total=0)
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.thread = None

    def _info(self, kind):
        path = self.files[kind]
        info = dict(ready=False, path=str(path), issue="", size=self.sizes[kind])
        try:
            if path.resolve() != path or path.is_symlink():
                info["issue"] = "目录存在重定向，无法使用。"
            elif kind == "runtime" and not (
                sys.platform == "win32" or (self.mac and platform.machine() == "arm64")
            ):
                info["issue"] = "模拟引擎支持 Windows x64 和 Apple Silicon Mac。"
            elif path.exists():
                if kind == "source":
                    if not path.is_file() or path.stat().st_size != self.sizes["source"]:
                        raise ValueError()
                    with path.open("rb") as stream:
                        expected = SOURCE_SHA if self.revision == bridge.REVISION else bridge.STABLE_SHA
                        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                            raise ValueError()
                else:
                    laplace.verify_runtime(path, mac=self.mac)
                info["ready"] = True
        except (ProjectError, OSError, ValueError, RuntimeError):
            info["issue"] = "现有文件未通过校验，已保留。请先移走原文件再重试。"
        return info

    def _check(self):
        if self.cancel.is_set():
            raise _Cancelled()

    def _bridge_info(self, source):
        size = bridge_data.SIZE + (0 if source["ready"] else self.sizes["source"])
        info = dict(path=str(self.base / "EnhancedBridge"), ready=False, size=size, issue="")
        try:
            if not (bridge.KIT / "manifest.json").exists():
                info["issue"] = "未找到编译工具。请更新安装包，源码版请先生成编译工具。"
                return info
            directory = bridge.available(self.base) or bridge.destination(self.base, self.revision)
            info["path"] = str(directory)
            if directory.exists():
                bridge.verify(directory)
                info["ready"] = True
            elif source["issue"]:
                info["issue"] = "请先检查下方的 Chaldea 源码文件。"
        except (ValueError, OSError, RuntimeError):
            info["issue"] = "编译组件或本地内核校验失败，已保留原文件。请检查组件目录。"
        return info

    def _compile(self):
        source = self._info("source")
        if source["issue"]:
            raise ValueError(source["issue"])
        offset = 0
        if not source["ready"]:
            self._install("source")
            offset = self.sizes["source"]
        build_laplace_bridge.build(self.files["source"], self.base, checkpoint=self._check,
                                   report=lambda text, received: self._progress(text, offset + received),
                                   **({"revision": self.revision} if self.revision != bridge.REVISION else {}))

    def _update(self, automatic):
        if automatic and not self.updates.status()["due"]:
            return "已跳过重复检查。"
        tag, revision, path = self.updates.fetch(_connect, self._check, self._progress)
        if revision != bridge.STABLE_REVISION:
            return f"已保存 {tag} 官方源码。此版本尚未适配，当前引擎保持不变。"
        if not (bridge.KIT / "manifest.json").is_file():
            return f"已更新 {tag} 源码。未安装编译工具，当前引擎保持不变。"
        offset = bridge.STABLE_SIZE
        with self.lock:
            self.job.update(total=offset + bridge_data.SIZE)
        target = bridge.destination(self.base, revision)
        installed = target.exists()
        build_laplace_bridge.build(path, self.base, revision=revision, checkpoint=self._check,
                                   report=lambda text, n: self._progress(text, offset + n))
        return f"已是最新正式版 {tag}。" if installed else f"已更新至 {tag}，本机编译和引擎自检通过。"

    def _progress(self, message, received):
        with self.lock:
            self._check()
            self.job.update(message=message, received=received)

    def _install(self, kind):
        path = self.files[kind]
        if self.base.resolve() != self.base or path.resolve() != path:
            raise ValueError("安装目录不能重定向。")
        if path.exists():
            raise ValueError("目标已存在，未覆盖。")
        with tempfile.TemporaryDirectory(prefix=".download-", dir=self.base) as temp:
            archive = Path(temp) / "package.zip"
            if kind == "source":
                url, digest = ((SOURCE_URL, SOURCE_SHA) if self.revision == bridge.REVISION
                               else (ARCHIVES + self.revision, bridge.STABLE_SHA))
                _download(url, archive, self.sizes["source"], digest,
                          lambda n: self._progress("正在下载 Chaldea 官方源码", n))
                self._progress("正在保存源码压缩包", self.sizes["source"])
                # Preserve the unmodified upstream ZIP for inspection and offline recompilation.
                path.parent.mkdir(exist_ok=True)
                if path.parent.resolve() != path.parent:
                    raise ValueError("源码目录不能重定向。")
                self._check()
                atomic_write(path, archive.read_bytes(), prefix=".source-", create_only=True)
                return
            _download(installer.URL, archive, RELEASE_SIZE, installer.SHA,
                      lambda n: self._progress("正在下载 FGO-MAA 发布包", n))
            engine = None
            if self.mac:
                engine = Path(temp) / "flutter.zip"
                _download(installer.MAC_URL, engine, MAC_SIZE, installer.MAC_SHA,
                          lambda n: self._progress("正在下载 Flutter 运行组件", RELEASE_SIZE + n))
            self._progress("正在校验并安装 Laplace", self.sizes[kind])
            installer.install_downloaded(archive, self.project, mac_archive=engine, checkpoint=self._check)

    def _run(self, kind, automatic=False):
        state = "failed"
        try:
            with _download_lock(self.base):
                self._check()
                if kind == "update":
                    message = self._update(automatic)
                elif kind == "bridge":
                    self._compile()
                else:
                    self._install(kind)
            state = "done"
            if kind != "update":
                message = {"source": "Chaldea 源码已保存。", "runtime": "预编译引擎已安装。",
                           "bridge": "已从源码编译并加载 Enhanced 桥接器。"}[kind]
        except _Cancelled:
            state, message = "cancelled", "已取消下载。"
        except error.HTTPError as exc:
            message = f"下载服务器返回 HTTP {exc.code}，请稍后重试。"
        except (error.URLError, http.client.HTTPException, TimeoutError, ConnectionError, ssl.SSLError):
            message = "连接下载服务器失败，请检查网络后重试。"
        except (ValueError, ProjectError) as exc:
            message = str(exc)[:240] or "组件校验失败。"
        except (subprocess.SubprocessError, zipfile.BadZipFile, KeyError):
            message = "组件内容或签名校验失败，请核对版本。"
        except OSError:
            message = "无法读写组件，请检查目录权限和可用空间。"
        except Exception:
            message = "组件安装未完成，请重试。"
        with self.lock:
            if self.cancel.is_set() and state == "failed":
                state, message = "cancelled", "已取消下载。"
            if kind == "update" and state == "failed":
                message += " 当前引擎未更改。"
            self.job.update(state=state, message=message, running=False)

    def close(self):
        with self.lock:
            if self.job["running"]:
                self.cancel.set()
                self.job.update(state="canceling", message="正在取消下载…")

    def _open(self, kind):
        if kind == "update":
            path = self.updates.saved()
            if path is None:
                raise ValueError("更新的源码 ZIP 不可用。")
        else:
            path = bridge.available(self.base) if kind == "bridge" else self.files[kind]
        folder = path.parent if kind in ("source", "update") else path
        if self.mac:
            subprocess.run(["/usr/bin/open", str(folder)], check=True, timeout=10)
        elif sys.platform == "win32":
            os.startfile(folder)
        else:
            raise ValueError("请手动打开上方目录。")

    def handle(self, args):
        action, kind = args.get("action"), args.get("kind")
        if action in ("start", "open"):
            if set(args) != {"action", "kind"} or kind not in ("source", "runtime", "bridge", "update"):
                raise ValueError("请选择源码或模拟引擎。")
        elif action == "setAutoUpdate":
            if set(args) != {"action", "enabled"} or type(args["enabled"]) is not bool:
                raise ValueError("请指定是否自动更新源码。")
        elif action not in ("status", "cancel", "autoUpdate") or set(args) != {"action"}:
            raise ValueError("无效的组件操作。")

        with self.lock:
            automatic = action == "autoUpdate"
            if action == "setAutoUpdate":
                if self.job["running"]:
                    raise ValueError("请先等待组件任务结束或取消任务。")
                with _download_lock(self.base):
                    self.updates.set_enabled(args["enabled"])
                if args["enabled"]:
                    action, kind = "start", "update"
            if action == "cancel":
                self.close()
            if not self.job["running"]:
                self.revision = bridge.REVISION
                if (bridge.KIT / "manifest.json").is_file():
                    try:
                        if bridge.destination(self.base, bridge.STABLE_REVISION).exists():
                            self.revision = bridge.STABLE_REVISION
                    except (ValueError, OSError):
                        pass  # _bridge_info reports the relevant problem below.
                self.files["source"] = self.base / "sources" / f"chaldea-{self.revision}.zip"
                self.sizes["source"] = SOURCE_SIZE if self.revision == bridge.REVISION else bridge.STABLE_SIZE
                self.info = {key: self._info(key) for key in self.files}
                self.info["bridge"] = self._bridge_info(self.info["source"])
                try:
                    self.info["update"] = self.updates.status()
                except (ValueError, OSError):
                    self.info["update"] = dict(enabled=False, due=False, ready=False, compatible=False,
                                               lastCheck=0, tag="", revision="")
                if automatic and self.info["update"]["due"]:
                    action, kind = "start", "update"
            if action == "open":
                if not self.info[kind]["ready"]:
                    raise ValueError("请先完成下载和校验。")
                self._open(kind)
            if action == "start":
                if self.job["running"]:
                    raise ValueError("已有下载任务正在进行。")
                info = self.info[kind]
                if kind != "update" and (info["issue"] or info["ready"]):
                    raise ValueError(info["issue"] or "组件已通过校验，无需重复下载。")
                self.cancel.clear()
                self.job = dict(kind=kind, running=True, state="working",
                                message="正在准备…", received=0, total=0 if kind == "update" else info["size"])
                self.thread = threading.Thread(target=self._run, args=(kind, automatic), name="component-download", daemon=False)
                self.thread.start()
            return dict(revision=self.revision, job=self.job.copy(), **self.info)
