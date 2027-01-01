"""Offline Chaldea Laplace protocol 4. Only public game IDs go to Atlas."""
from __future__ import annotations

from collections import OrderedDict
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from urllib.request import urlopen

from ..common_teams import EVENT_CACHE_SECONDS, grand_quest_class
from ..storage import EditorError, atomic_write, program_root, within
from . import bridge
if __package__ and __package__.endswith(".battle_editor.farm"):
    from ...core.paths import installation_data_root
    from ...modules.farm import replay
else:
    from core.paths import installation_data_root
    from modules.farm import replay

Rejected = replay.Rejected
check_quest = replay.check_quest
_waves = replay._waves
_complete = replay._complete
_inspect_effects = replay.inspect_effects
_player = replay.player_record
_turns = replay.turn_records

VERSION = "v1.0.0-preview.20261206"
REVISION = bridge.REVISION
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
EXPORTS = {"class_board", "grand_graph"}
AI_PATHS = {"field_ai": "ai/field", "svt_ai": "ai/svt"}
_quest_attempts = OrderedDict()
_quest_lock = threading.Lock()


def _claim_refresh(cache):
    # A preview and its follow-up searches use separate PublicData instances.
    # Atlas can legitimately have no CN enemies for weeks. Limit retries per profile.
    with _quest_lock:
        now = time.monotonic()
        last = _quest_attempts.get(cache)
        if last is not None and 0 <= now - last < EVENT_CACHE_SECONDS:
            return False
        _quest_attempts[cache] = now
        _quest_attempts.move_to_end(cache)
        if len(_quest_attempts) > 512:
            _quest_attempts.popitem(last=False)
        return True


def _expired(obj, region):
    # A closed JP event can still supply a valid sample for an active CN rerun.
    end = obj.get("closedAt")
    return region == "CN" and type(end) is int and 0 < end <= time.time()


def _download(endpoint, kind, identity, phase):
    tls = {}
    if sys.platform == "darwin" and not ssl.get_default_verify_paths().cafile:
        tls["context"] = ssl.create_default_context(cafile="/etc/ssl/cert.pem")
    with urlopen(f"https://api.atlasacademy.io/{endpoint}", timeout=10, **tls) as response:
        raw = response.read(MAX_PUBLIC + 1)
    if len(raw) > MAX_PUBLIC:
        raise ValueError("响应过大")
    obj = json.loads(raw)
    if not _matches(kind, obj, identity, phase):
        raise ValueError("数据编号或阶段不符")
    return obj, raw


def _refresh_quest(cache, endpoint, region, obj):
    expired = _expired(obj, region)
    if (not expired and _complete(obj)) or not _claim_refresh(cache):
        return obj
    try:
        fresh, raw = _download(endpoint, "quest", obj["id"], obj["phase"])
        now = time.time()
        if (not fresh.get("name") or type(fresh.get("bond")) is not int
                or fresh.get("openedAt", 0) > now
                or (expired and fresh.get("closedAt", 0) <= now) or _expired(fresh, region)):
            return obj
        if _complete(fresh):
            check_quest(fresh, grand_preview=grand_quest_class(obj["id"], obj["phase"]))
        elif (not expired or _complete(obj) or not _waves(fresh)
              or any(s.get("enemies") or s.get("call") for s in _waves(fresh))):
            # Reopened metadata can support the same-stage JP fallback,
            # but a partial response may never replace a complete enemy sample.
            return obj
        cache.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(cache, raw, prefix="quest-")
        return fresh
    except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError):
        # Keep a usable CN + JP pair if the public service is unavailable.
        return obj


def _matches(kind, obj, identity, phase):
    if kind in EXPORTS:
        return (isinstance(obj, list) and bool(obj)
                and all(isinstance(row, dict) and type(row.get("id")) is int
                        and isinstance(row.get("details" if kind == "grand_graph" else "squares"), list)
                        for row in obj)
                and len({row["id"] for row in obj}) == len(obj))
    if not isinstance(obj, dict):
        return False
    if kind in AI_PATHS:
        rows = obj.get("mainAis")
        return isinstance(rows, list) and bool(rows) and all(
            isinstance(row, dict) and row.get("id") == identity for row in rows)
    return (obj.get("funcId" if kind == "function" else "id") == identity
            and (not phase or obj.get("phase") == phase))


def _read(path):
    with path.open("rb") as f:
        raw = f.read(MAX_PUBLIC + 1)
    if len(raw) > MAX_PUBLIC:
        raise ValueError("公开数据超过大小上限")
    return json.loads(raw)


def _with_jp_enemies(cn, jp, preview, requested):
    """Borrow only the enemies, retaining CN rules, costs, field scripts and rewards."""
    fields = ("id", "phase", "warId", "spotId", "type", "afterClear", "className", "bond", "recommendLv")
    sample = jp.get("enemyHash")
    if (not _complete(jp) or not isinstance(sample, str) or not sample.strip()
            or len(_waves(cn)) != len(_waves(jp)) or any(cn.get(k) != jp.get(k) for k in fields)
            or any(s.get("enemies") or s.get("call") for s in _waves(cn))):
        raise Rejected("国服没有完整敌人，日服样本也不匹配。请提供本关国服 NiceQuestPhase")
    if requested is not None and requested != sample:
        raise Rejected("指定的 jpEnemyHash 与同关日服样本不符，请清除旧样本后重试")

    # A JP default among several variants is not evidence of the CN lineup.
    # Only narrow that list when the CN metadata identifies this exact sample.
    local = cn.get("availableEnemyHashes") or []
    foreign = jp.get("availableEnemyHashes") or []
    if (not isinstance(local, list) or not isinstance(foreign, list)
            or (cn.get("enemyHash") and cn["enemyHash"] != sample)
            or (local and sample not in local) or (foreign and sample not in foreign)):
        raise Rejected("两服敌方样本编号不匹配，请更新关卡资料")
    if len(local) > 1 or (len(foreign) > 1 and not local and not cn.get("enemyHash")):
        raise Rejected("同关存在多个敌方样本，国服资料无法确定本次阵容")
    if len(foreign) > 1:
        jp = dict(jp, availableEnemyHashes=[sample])
    check_quest(jp, grand_preview=preview)
    if preview and replay.grand_restrictions(cn, preview) != replay.grand_restrictions(jp, preview):
        raise Rejected("两服冠位出战限制不匹配，请提供本关国服 NiceQuestPhase")
    stages = [dict(a, enemies=b["enemies"]) for a, b in zip(_waves(cn), _waves(jp))]
    return dict(cn, stages=stages, enemyHash=sample, availableEnemyHashes=jp.get("availableEnemyHashes", []))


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
        primary = installation_data_root(program_root(root))
        installation = within(primary / "config/Farm", primary)
        self.release = within(installation / VERSION, installation)
        self.installation = installation
        self.offline = offline
        self.loaded = {}

    def get(self, kind, identity=None, phase=None, *, region="CN"):
        valid_id = identity is None if kind in EXPORTS else type(identity) is int and identity > 0
        valid_phase = type(phase) is int and phase > 0 if kind == "quest" else phase is None
        if (kind not in ("servant", "equip", "MC", "quest", "skill", "function", *EXPORTS, *AI_PATHS)
                or region not in ("CN", "JP") or not valid_id or not valid_phase):
            raise Rejected("公开资料编号错误")
        if kind in EXPORTS:
            key = f"{region}/nice_{kind}.json"
            endpoint = f"export/{key}"
        else:
            path = f"{identity}" + (f"_{phase}" if phase else "")
            key = f"{region}/{kind}/{path}.json"
            endpoint = f"nice/{region}/{AI_PATHS.get(kind, kind)}/{identity}" + (f"/{phase}" if phase else "")
        if key in self.loaded:
            value = self.loaded[key]
            if isinstance(value, str):
                raise Rejected(value)
            return value
        cache = within(self.home / "public" / key, self.home)
        shipped = within(self.release / "public" / key, self.release)
        try:
            local = cache if cache.is_file() else shipped
            if local.is_file():
                obj = _read(local)
                if not _matches(kind, obj, identity, phase):
                    raise ValueError("数据编号或阶段不符")
                if kind == "quest" and not self.offline:
                    obj = _refresh_quest(cache, endpoint, region, obj)
            else:
                if self.offline:
                    raise Rejected(f"本地缺少 {key}，可取消「仅用本地资料」以按需获取公开数据。")
                obj, raw = _download(endpoint, kind, identity, phase)
                cache.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(cache, raw, prefix="public-")
                if kind == "quest" and not _complete(obj):
                    _claim_refresh(cache)
            if kind == "quest" and not self.offline and _expired(obj, region):
                raise Rejected("缓存的国服关卡已关闭，未取得重新开放后的有效样本。")
        except (OSError, HTTPException, ValueError) as exc:
            self.loaded[key] = f"无法读取 {key}，{exc}"
            raise Rejected(self.loaded[key]) from exc
        self.loaded[key] = obj
        return obj

    def quest(self, identity, phase, enemy_hash=None, *, inspect=False, allow_preview=False):
        cn = self.get("quest", identity, phase)
        preview = grand_quest_class(identity, phase) if inspect or allow_preview else None
        source = "CN"
        if not _complete(cn):
            jp = self.get("quest", identity, phase, region="JP")
            cn = _with_jp_enemies(cn, jp, preview, enemy_hash)
            source = "JP"
        elif enemy_hash:
            raise Rejected("已有关卡国服敌人，请移除 jpEnemyHash")
        check_quest(cn, grand_preview=preview)
        return cn, source

    def describe(self, identity, phase):
        q, source = self.quest(identity, phase, inspect=True)
        group = grand_quest_class(identity, phase)
        extra = {}
        if group:
            from .grand import stage_info
            stage, extra = stage_info(q)
            extra.update(grandClass=group, previewOnly=stage is None)
        elif (q.get("consumeType") == "ap" and not q.get("consumeItem")
              and type(q.get("consume")) is int and 1 <= q["consume"] <= 999):
            extra["ap"] = q["consume"]
        return dict(questId=identity, phase=phase, name=q["name"], region="CN",
                    enemySource=source, enemyHash=q.get("enemyHash"), bondBase=q["bond"],
                    waves=[[{"name": e.get("name"), "hp": e["hp"], "class": e["svt"]["className"]}
                            for e in wave["enemies"]] for wave in q["stages"]],
                    needsJpEnemyHash=False, **extra)


class Laplace:
    grand = None

    def __init__(self, public):
        self.public = public
        self.engine = public.release / "engine"
        self.mac = sys.platform == "darwin"
        try:
            self.bridge = bridge.available(public.installation)
            if self.bridge:
                self.constants = bridge.verify(self.bridge)
            else:
                self.constants = verify_runtime(public.release, mac=self.mac)
        except (OSError, ValueError) as exc:
            raise EditorError("farm_runtime", "请在「系统设置 → Chaldea 与 Laplace」编译或检查模拟引擎。") from exc

    def _execute(self, request, data):
        if self.bridge and self.grand is None:
            try:
                return bridge.replay(self.bridge, self.public.home, request, data)
            except (OSError, ValueError) as exc:
                raise EditorError("farm_laplace", f"Enhanced 本地回放失败，{exc}") from exc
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
            if self.grand:
                self.grand.add_player(player, row, svts[sid])
            slots = ("ce", "ce2", "ce3") if self.grand and player["grand_svt"] else ("ce",)
            for index, key in enumerate(slots, 1):
                ce = row.get(f"equip{index}")
                if not ce:
                    continue
                eid = ce["id"]
                ces[eid] = self.public.get("equip", eid)
                player[key] = dict(ce_id=eid, lv=ce["lv"], is_mlb=ce["limitBreak"])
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
        if self.grand:
            data.update(self.field, class_boards=self.grand.boards,
                        grand_graph_details=list(self.grand.details.values()))
            for kind, records in self.resolved.items():
                data[f"base_{kind}s"].extend(records.values())
            if any(p["class_board_data"].get("grandBondEquipSkillChange") for p in players):
                skill = self.constants["constants"]["GRAND_FRIENDSHIP_EQUIP_SKILL_ID"]
                data["base_skills"].append(self.public.get("skill", skill))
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
                record = self.public.get(kind, int(code))
                data[f"base_{kind}s"].append(record)
                if self.grand:
                    self.resolved[kind][code] = record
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
        replayed = [{"wave": s["wave"], "npBefore": s["np_before"], "damage": s["damage"],
                     "after": s["after"]} for s in steps]
        if self.grand:
            replayed[0]["grand"] = self._evidence(result.get("grand"), players, data)
        return replayed


def verify_grand_runtime(release, *, mac):
    """Use only the installation's own offline build. Instances supply data, never binaries."""
    engine = within(release.parent / "grand-engine", release.parent)
    manifest = _read(within(engine / "manifest.json", engine))
    worker = "flutter_tester" if mac else "flutter_tester.exe"
    if (not isinstance(manifest, dict) or manifest.get("protocol") != 4
            or "grand_v1" not in (manifest.get("features") or [])
            or manifest.get("source_sha256") != "bff8cb5d1d7e13394a6d4e0d5780e973a598e18450c6f1f6fc586657eab9c573"
            or not isinstance(manifest.get("files"), dict)):
        raise ValueError("冠位引擎来源或版本不匹配")
    build_tools = program_root(release.parents[2]) / "tools"
    for key, name in (("builder_sha256", "build_grand_laplace.py"), ("adapter_sha256", "grand_laplace.dart")):
        if hashlib.sha256((build_tools / name).read_bytes()).hexdigest() != manifest.get(key):
            raise ValueError("冠位回放适配器已更新，请重新构建")
    for name in (worker, "assets/kernel_blob.bin", "icudtl.dat"):
        with within(engine / name, engine).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != manifest["files"].get(name):
                raise ValueError(f"冠位 Laplace 文件校验失败：{name}")
    if mac and not os.access(engine / worker, os.X_OK):
        raise ValueError("冠位 Laplace 缺少执行权限")
    return engine


class GrandLaplace(Laplace):
    def __init__(self, public, grand, quest):
        from .grand_field import prepare_field
        super().__init__(public)
        try:
            self.engine = verify_grand_runtime(public.release, mac=self.mac)
        except (OSError, ValueError) as exc:
            raise EditorError("farm_runtime", "请先运行 tools/build_grand_laplace.py 构建独立冠位回放引擎。") from exc
        self.grand = grand
        self.resolved = {"skill": {}, "function": {}}
        self.field = prepare_field(public, quest)

    def _evidence(self, evidence, players, data):
        from .grand_field import verify_field
        if (not isinstance(evidence, dict) or evidence.get("is_use_grand_board") is not True
                or len(evidence.get("players", [])) != len(players)):
            raise Rejected("缺少冠位开场回放记录")
        verify_field(data, evidence)
        enemies = data["quest"]["stages"][0]["enemies"]
        if len(evidence.get("enemies", [])) != len(enemies):
            raise Rejected("冠位关卡实际入场敌人数不匹配")
        for enemy, actual in zip(enemies, evidence["enemies"]):
            is_grand = (enemy.get("originalEnemyScript") or {}).get("isGrandSvt") == 1
            if (actual.get("grand_svt") is not is_grand or actual.get("base_class_id") != enemy["svt"].get("classId")):
                raise Rejected("敌方冠位状态或职阶与关卡不符")
        for slot, (actor, expected) in enumerate(zip(evidence["players"], players), 1):
            if (actor.get("slot") != slot or actor.get("svt_id") != expected["svt_id"]
                    or actor.get("is_friend") is not expected["is_friend"]
                    or actor.get("grand_svt") is not expected["grand_svt"]
                    or any(actor.get(k + "_id") != expected.get(k, {}).get("ce_id") for k in ("ce", "ce2", "ce3"))
                    or actor.get("grand_bond_equip_skill_change") is not
                    expected["class_board_data"].get("grandBondEquipSkillChange", False)):
                raise Rejected("冠位或礼装实际生效状态与请求不符")
            if expected["grand_svt"]:
                detail = self.grand.details.get(actor.get("base_class_id"))
                if not detail or actor.get("battle_class_id") != detail["grandClassId"]:
                    raise Rejected("冠位战斗职阶未生效")
            board = actor.get("class_board_data") or {}
            for key in ("classBoardSquares", "grandClassBoardSquares", "classStatistics"):
                if board.get(key, []) != expected["class_board_data"].get(key, []):
                    raise Rejected("实际应用的刻痕与登记数据不符")
        return evidence
