"""Offline Chaldea Laplace protocol 4. Only public game IDs go to Atlas."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid
from urllib.request import urlopen

from ..storage import EditorError, program_root, within
if __package__ and __package__.endswith(".battle_editor.farm"):
    from ...modules.farm import replay
else:
    from modules.farm import replay

Rejected = replay.Rejected
check_quest = replay.check_quest
_waves = replay._waves
_complete = replay._complete
_inspect_effects = replay.inspect_effects
_player = replay.player_record
_turns = replay.turn_records
_version = replay._version

VERSION = "v1.0.0-preview.20261206"
REVISION = "9970a57a7d150d5d551f583f6b2c4862a9f7e798"
KERNEL_SHA = "1bc450050bb7c3a1931c9583b10c2661f85dc60b54d110146ce0e7a55ee7fd5b"
WINDOWS_PIN = {
    "flutter_tester.exe": "aa74a5364640bd1d34cc7a2063160da00b8153500c7193878d9a56ee44af6bba",
    "assets/kernel_blob.bin": KERNEL_SHA,
    "cnativeapi.dll": "876c31a4acb2d49b525899af7f3623cacf396d54f9b63f6243b37668156ccb02",
    "assets/native_assets/windows/cnativeapi.dll": "876c31a4acb2d49b525899af7f3623cacf396d54f9b63f6243b37668156ccb02",
}
MAC_PIN = {
    "flutter_tester": "118ef3bd0c67da11ed6a369c4932ea487d45f4e36aa590e59523e7544f8fa354",
    "assets/kernel_blob.bin": KERNEL_SHA,
    "icudtl.dat": "325a86063d26334c2eabe1743cea073b612540fbf3d8fc2ef0b5708e3763a8c7",
}
PIN = MAC_PIN if sys.platform == "darwin" else WINDOWS_PIN
MAX_PUBLIC = 16 * 1024 * 1024


def _read(path):
    with path.open("rb") as f:
        raw = f.read(MAX_PUBLIC + 1)
    if len(raw) > MAX_PUBLIC:
        raise ValueError("公开数据超过大小上限")
    return json.loads(raw)


def verify_runtime(release, *, mac):
    """The Windows archive and the local Apple Silicon worker share the Dart kernel."""
    engine = release / "engine"
    for name, expected in (MAC_PIN if mac else WINDOWS_PIN).items():
        with within(engine / name, release).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError(f"Laplace 文件校验失败：{name}")
    if mac:
        info = _read(within(engine / "manifest.json", release))
        if (not isinstance(info, dict) or info.get("protocol") != 4 or info.get("revision") != REVISION
                or info.get("kernel_sha256") != KERNEL_SHA or not isinstance(info.get("features"), list)
                or "manual_plan_v1" not in info["features"]):
            raise ValueError("请提供与当前版本匹配的 Laplace 协议 4 引擎")
        if not os.access(engine / "flutter_tester", os.X_OK):
            raise ValueError("Laplace 缺少执行权限")
    return _read(within(release / "public/constData.json", release))


class PublicData:
    def __init__(self, root, *, offline=False):
        # Only the pinned release is shared. Overrides, downloads and jobs belong to the instance.
        root = Path(root)
        self.home = within(root / "config/Farm", root)
        program = program_root(root)
        installation = within(program / "config/Farm", program)
        self.release = within(installation / VERSION, installation)
        self.offline = offline
        self.loaded = {}

    def get(self, kind, identity, phase=None, *, region="CN"):
        if (kind not in ("servant", "equip", "MC", "quest", "skill", "function")
                or region not in ("CN", "JP") or type(identity) is not int or identity <= 0
                or (kind == "quest" and (type(phase) is not int or phase <= 0))):
            raise Rejected("公开资料编号错误")
        key = f"{region}/{kind}/{identity}" + (f"_{phase}" if phase else "") + ".json"
        if key in self.loaded:
            value = self.loaded[key]
            if isinstance(value, str):
                raise Rejected(value)
            return value
        cache = within(self.home / "public" / key, self.home)
        shipped = within(self.release / "public" / key, self.release)
        try:
            cached = cache.is_file() or shipped.is_file()
            if cached:
                obj = _read(cache if cache.is_file() else shipped)
            else:
                if self.offline:
                    raise Rejected(f"本地缺少 {key}")
                url = f"https://api.atlasacademy.io/nice/{region}/{kind}/{identity}"
                with urlopen(url + (f"/{phase}" if phase else ""), timeout=10) as response:
                    raw = response.read(MAX_PUBLIC + 1)
                if len(raw) > MAX_PUBLIC:
                    raise ValueError("响应过大")
                obj = json.loads(raw)
            if (not isinstance(obj, dict) or obj.get("funcId" if kind == "function" else "id") != identity
                    or (phase and obj.get("phase") != phase)):
                raise ValueError("数据编号或阶段不符")
            if not cached:
                cache.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as f:
                    f.write(raw)
                Path(f.name).replace(cache)
        except (OSError, ValueError) as exc:
            self.loaded[key] = f"无法读取 {key}，{exc}"
            raise Rejected(self.loaded[key]) from exc
        self.loaded[key] = obj
        return obj

    def quest(self, identity, phase, enemy_hash=None, *, inspect=False):
        cn = self.get("quest", identity, phase)
        source = "CN"
        if not _complete(cn):
            # Atlas CN often has only quest metadata. Require an explicit, pinned
            # sample, never silently use JP servants, skills or quest rules.
            jp = self.get("quest", identity, phase, region="JP")
            fields = ("id", "phase", "warId", "spotId", "type", "afterClear", "className", "bond", "recommendLv")
            if (not _complete(jp) or not jp.get("enemyHash") or len(_waves(cn)) != len(_waves(jp))
                    or any(cn.get(k) != jp.get(k) for k in fields)
                    or any(s.get("enemies") or s.get("fieldAis") or s.get("call") or s.get("originalScript")
                           for s in _waves(cn))
                    or jp.get("restrictions")):
                raise Rejected("国服没有完整敌人，日服样本也不匹配。请提供本关国服 NiceQuestPhase")
            if not inspect and enemy_hash != jp["enemyHash"]:
                raise Rejected(f"国服仅有关卡元数据。核对同关日服敌人后可明确指定 jpEnemyHash={jp['enemyHash']}")
            stages = [dict(local, enemies=foreign["enemies"]) for local, foreign in zip(_waves(cn), _waves(jp))]
            cn = dict(cn, stages=stages, enemyHash=jp["enemyHash"],
                      availableEnemyHashes=jp.get("availableEnemyHashes", []))
            source = "JP"
        elif enemy_hash:
            raise Rejected("已有关卡国服敌人，请移除 jpEnemyHash")
        check_quest(cn)
        return cn, source

    def describe(self, identity, phase):
        q, source = self.quest(identity, phase, inspect=True)
        return dict(questId=identity, phase=phase, name=q["name"], region="CN",
                    enemySource=source, enemyHash=q.get("enemyHash"), bondBase=q["bond"],
                    waves=[[{"name": e.get("name"), "hp": e["hp"], "class": e["svt"]["className"]}
                            for e in wave["enemies"]] for wave in q["stages"]],
                    needsJpEnemyHash=source == "JP")


class Laplace:
    def __init__(self, public):
        self.public = public
        self.engine = public.release / "engine"
        self.mac = sys.platform == "darwin"
        try:
            self.constants = verify_runtime(public.release, mac=self.mac)
        except (OSError, ValueError) as exc:
            args = " --mac-source <fgomaa 目录>" if self.mac else ""
            raise EditorError("farm_runtime", f"请运行 tools/install_farm_laplace.py{args} 安装已校验的 Laplace 组件") from exc

    def _execute(self, request, data):
        job_id = uuid.uuid4().hex
        raw = json.dumps(dict(request=request, data=data), separators=(",", ":"), ensure_ascii=False)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        base = self.engine
        worker = "flutter_tester" if self.mac else "flutter_tester.exe"
        cmd = [str(base / worker), "--disable-vm-service", "--non-interactive",
               "--enable-software-rendering", f"--icu-data-file-path={base / 'icudtl.dat'}",
               f"--flutter-assets-dir={base / 'assets'}", str(base / "assets/kernel_blob.bin")]
        self.public.home.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="laplace-", dir=self.public.home) as directory:
            job = Path(directory) / "job.json"
            job.write_text('{"job_id":"' + job_id + '","input_digest":"' + digest + '",' + raw[1:], encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if k.upper() in (
                "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "PATH")}
            if self.mac:
                env = {"HOME": directory, "TMPDIR": directory + "/", "PATH": "/usr/bin:/bin"}
            env["FGOMAA_LAPLACE_JOB"] = str(job)
            try:
                process = subprocess.run(cmd, env=env, cwd=base, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                output = _read(job.with_name("result.json"))
            except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
                raise EditorError("farm_laplace", "Laplace 进程超时或未返回结果") from exc
            if output.get("job_id") != job_id or output.get("input_digest") != digest:
                raise EditorError("farm_laplace", "Laplace 响应与请求不一致")
            if process.returncode and not output.get("missing_data"):
                raise Rejected(str(output.get("message") or "Laplace 计算异常")[:220])
            return output

    def verify(self, quest, team, turns, mc_id, mc_lv):
        if len(team) != 6 or len(turns) != len(_waves(quest)):
            raise Rejected("Laplace 验证需要六名成员，且每波一回合")
        svts, ces, players = {}, {}, []
        for row in team:
            sid = row["svtId"]
            svts[sid] = self.public.get("servant", sid)
            player = _player(row, svts[sid])
            ce = row.get("equip1")
            if ce:
                eid = ce["id"]
                ces[eid] = self.public.get("equip", eid)
                player["ce"] = dict(ce_id=eid, lv=ce["lv"], is_mlb=ce["limitBreak"])
            players.append(player)
        for turn in turns:
            for action in turn["actions"]:
                if action["kind"] in ("skill", "np"):
                    actor = players[action["actor"] - 1]
                    svt = svts[actor["svt_id"]]
                    if action["kind"] == "skill":
                        selected = actor["skill_ids"][action["skill"] - 1]
                        choices = svt["skills"]
                    else:
                        selected = actor["np_id"]
                        choices = svt["noblePhantasms"]
                    _inspect_effects(a for a in choices if a["id"] == selected)
        request = dict(protocol=4, mode="manual", quest_data="quest", quest_id=quest["id"],
                       phase=quest["phase"], team=players, mystic_code_id=mc_id,
                       mystic_code_lv=mc_lv, manual_turns=_turns(turns))
        data = dict(quest=quest, servants=list(svts.values()), craft_essences=list(ces.values()),
                    mystic_codes=[self.public.get("MC", mc_id)], const_data=self.constants,
                    base_skills=[], base_functions=[])
        seen = set()
        for _ in range(4):
            out = self._execute(request, data)
            missing = out.get("missing_data") or []
            if not missing:
                break
            for url in missing:
                match = re.search(r"/nice/(?:CN|JP)/(skill|function)/(\d+)(?:\?|$)", url)
                if not match or url in seen or len(seen) >= 24:
                    raise Rejected(f"引擎所需国服数据不全，{str(url)[:140]}")
                seen.add(url)
                kind, code = match.groups()
                data[f"base_{kind}s"].append(self.public.get(kind, int(code)))
        result = out.get("manual") or {}
        steps = result.get("steps", [])
        if (out.get("success") is not True or out.get("mode") != "manual" or missing
                or result.get("passed") is not True or result.get("failure") or result.get("battle_errors")
                or result.get("remaining_enemies") or len(steps) != len(turns)
                or any(step.get("wave") != i or step.get("turn") != i or step.get("cleared") is not True
                       or not step.get("damage") or any(a["np"] < 100 for a in step.get("np_before", []))
                       or [a["slot"] for a in step.get("np_before", [])] !=
                       [a["actor"] for a in turns[i-1]["actions"] if a["kind"] == "np"]
                       for i, step in enumerate(steps, 1))):
            raise Rejected(str(result.get("message") or out.get("message") or "未能逐面清场")[:260])
        return [{"wave": s["wave"], "npBefore": s["np_before"], "damage": s["damage"],
                 "after": s["after"]} for s in steps]
