"""Public CN quest metadata for desktop and Android. Card matching is offline by default."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import gzip
from http.client import HTTPException
import json
import os
from pathlib import Path
import ssl
import sys
import time
from typing import Any
import urllib.error
import urllib.request
import zlib

from . import quest_match as qm

if __package__.endswith(".modules.farm"):
    from ...core.storage import ProjectError, atomic_write, within
else:
    from core.storage import ProjectError, atomic_write, within

ATLAS_URL = "https://api.atlas.chaldea.center"
ATLAS_PRIMARY = "https://api.atlasacademy.io"
NETWORK_TIMEOUT = 12
EVENT_CACHE_SECONDS = 15 * 60
_ANDROID_CA_DIRS = (Path("/apex/com.android.conscrypt/cacerts"), Path("/system/etc/security/cacerts"))
_PHASES = "/basic/CN/quest/phase/search?type=free&type=event"
_WARS = "/export/CN/basic_war.json"
_HISTORY = 180 * 86400
_LIMIT = 8 * 1024 * 1024


def _positive_int(value: Any) -> int | None:
    return value if type(value) is int and 0 < value <= 2**53 - 1 else None


def _is_repeatable_battle(quest: Any) -> bool:
    if not isinstance(quest, dict) or not _positive_int(quest.get("id")):
        return False
    flags = quest.get("flags", [])
    # Setup records such as SE.RA.PH's bbe4e use an unplayable 999 AP cost.
    return (quest.get("type") in ("event", "free")
            and quest.get("afterClear") in ("repeatFirst", "repeatLast")
            and isinstance(flags, list)
            and not any(flag in flags for flag in ("raid", "notRetrievable", "dropFirstTimeOnly", "forceToNoDrop", "noBattle"))
            and not (quest.get("consumeType") == "ap" and quest.get("consume") == 999))


class _EventRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _https_handler():
    if (sys.platform == "android" or hasattr(sys, "getandroidapilevel")
            or (sys.platform == "linux" and os.environ.get("ANDROID_ROOT") == "/system")):
        # The embedded OpenSSL may not know the Android trust directory. Load the
        # system certificates by file since Android can use legacy subject hashes.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        for folder in _ANDROID_CA_DIRS:
            if not folder.is_dir():
                continue
            for cert in folder.glob("*.*"):
                try:
                    context.load_verify_locations(cafile=str(cert))
                except (OSError, ssl.SSLError):
                    continue
            if context.cert_store_stats()["x509_ca"]:
                break
        else:
            raise ssl.SSLError("无法读取 Android 系统根证书")
    else:
        context = ssl.create_default_context()
        # The embedded macOS Python can lack its build machine's CA directory.
        if sys.platform == "darwin" and not context.cert_store_stats()["x509_ca"]:
            context.load_verify_locations(cafile="/etc/ssl/cert.pem")
    return urllib.request.HTTPSHandler(context=context)


def _fetch(path):
    # The phase search is ~5.4 MB as JSON, ~330 KB gzipped. Do not loosen the
    # existing 3 MB cap on unrelated Chaldea API calls. No user input in URLs.
    client = urllib.request.build_opener(_EventRedirectHandler(), _https_handler())
    try:
        return _fetch_from(client, ATLAS_PRIMARY + path, NETWORK_TIMEOUT)
    except urllib.error.HTTPError as exc:
        if not 500 <= exc.code < 600:
            raise
    except (urllib.error.URLError, TimeoutError, ConnectionError, HTTPException) as exc:
        if isinstance(getattr(exc, "reason", exc), ssl.SSLError):
            raise
    # Only public lookups get a second origin. Redirects, malformed data and
    # oversized responses are rejected rather than passed to the mirror.
    return _fetch_from(client, ATLAS_URL + path, 5)


def _fetch_from(client, url, timeout):
    request = urllib.request.Request(url, headers={
        "User-Agent": "MaaFgoEnhanced/1", "Accept": "application/json", "Accept-Encoding": "gzip"})
    with client.open(request, timeout=timeout) as response:
        if response.headers.get("Content-Encoding") == "gzip":
            with gzip.GzipFile(fileobj=response) as stream:
                data = stream.read(_LIMIT + 1)
        else:
            data = response.read(_LIMIT + 1)
    if len(data) > _LIMIT:
        raise ValueError("关卡目录过大")
    return json.loads(data)


def _project(phases, wars, now, *, grand_ids=()):
    """Keep a single replayable phase per quest. A rerun has its own ID and dates."""
    maps = {war["id"]: war for war in wars}
    quests = {}
    for row in phases:
        if (not _is_repeatable_battle(row) or row["consumeType"] not in ("ap", "apAndItem")
                or row["closedAt"] < now - _HISTORY or row["openedAt"] >= row["closedAt"]):
            continue
        qid, wid = row["id"], row["warId"]
        war = maps[wid]
        if qid in grand_ids:
            kind = "grand"
        elif wid == 1002:
            kind = "daily"
        elif row["type"] == "free" and "mainScenario" in war["flags"]:
            kind = "free"
        else:
            kind = "event"
        record = dict(questId=qid, warId=wid, kind=kind, name=row["name"], ap=row["consume"],
                      chapter=war.get("eventName") or row.get("warLongName") or war.get("longName", ""),
                      spot=row.get("spotName", ""), openedAt=row["openedAt"], closedAt=row["closedAt"])
        if _positive_int(war.get("eventId")):
            record["eventId"] = war["eventId"]
        if qid in quests:
            previous = quests[qid]
            if any(previous.get(k) != v for k, v in record.items()):
                raise ValueError("同一关卡的小节信息冲突")
            choose = min if row["afterClear"] == "repeatFirst" else max
            record["phase"] = choose(previous["phase"], row["phase"])
        else:
            record["phase"] = row["phase"]
        quests[qid] = record
    return list(quests.values())


def _cache(project_root):
    root = Path(project_root).resolve()
    return within(root / "config/BattleEditor/current-quests-cn.json", root)


def _ordeal_records(war):
    """The CN phase search omits war 401. Project only verified repeatable one-pod battles."""
    if war.get("id") != 401:
        raise ValueError("白纸化地球地图编号不符")
    records = []
    for spot in war["spots"]:
        for quest in spot["quests"]:
            if (not _is_repeatable_battle(quest) or quest["type"] != "free" or quest["warId"] != 401
                    or quest.get("isNpcOnly") or quest["phases"] != [1] or quest.get("phasesNoBattle")
                    or "displayLoopmark" not in quest.get("flags", [])
                    or quest["consumeType"] != "apAndItem" or quest["consume"] != 40):
                continue
            items = quest["consumeItem"]
            if (len(items) != 1 or items[0]["item"]["id"] != 49 or items[0]["item"]["type"] != "stormpod"
                    or type(items[0]["amount"]) is not int or items[0]["amount"] != 1):
                continue
            records.append(dict(questId=quest["id"], warId=401, kind="free", name=quest["name"],
                                ap=40, stormPods=1, chapter="白纸化地球", spot=spot["name"],
                                openedAt=quest["openedAt"], closedAt=quest["closedAt"], phase=1))
    if not records:
        raise ValueError("白纸化地球目录为空")
    return records


def _with_ordeal(rows, bundled):
    # A cached event refresh predating the bundled map must not hide its entries.
    return [r for r in rows if r["warId"] != 401] + [r for r in bundled if r["warId"] == 401]


def _local(project_root):
    saved, bundled = qm.read_index(_cache(project_root)), qm.read_index(qm.BUNDLED)
    if not saved or (bundled and bundled["updated"] > saved["updated"]):
        return bundled
    return dict(saved, quests=_with_ordeal(saved["quests"], bundled["quests"])) if bundled else saved


def _update(target, *, grand_records=None):
    now = int(time.time())
    with ThreadPoolExecutor(max_workers=2) as pool:
        phases, wars = pool.map(_fetch, (_PHASES, _WARS))
    if not isinstance(phases, list) or not isinstance(wars, list):
        raise ValueError("关卡目录格式错误")
    if grand_records is not None:
        # Only the release-time CLI needs the separate Grand maps.
        grand = _project(grand_records, wars, now)
        for row in grand:
            row["kind"] = "grand"
        ordeal = _ordeal_records(_fetch("/nice/CN/war/401"))
    else:
        package = qm.read_index(qm.BUNDLED)
        grand = [r for r in package["quests"] if r["kind"] == "grand"] if package else []
        ordeal = package["quests"] if package else []
    quests = _project(phases, wars, now, grand_ids={row["questId"] for row in grand})
    if not quests:
        raise ValueError("普通关卡目录为空")
    fetched = {row["questId"] for row in quests}
    quests.extend(r for r in grand if r["questId"] not in fetched)
    quests = _with_ordeal(quests, ordeal)
    doc = qm.validate_index(dict(version=1, updated=now, quests=sorted(quests, key=lambda r: r["questId"])))
    raw = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
    if len(raw) > qm.CACHE_LIMIT:
        raise ValueError("关卡目录过大")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, raw, prefix="quests-")
    return doc


def refresh_quest_index(*, project_root, force=False):
    """Reuse recent downloads for background lookups. Explicit updates always fetch."""
    path = _cache(project_root)
    current = None if force else qm.read_index(path)
    if not current or not 0 <= time.time() - current["updated"] < EVENT_CACHE_SECONDS:
        try:
            current = _update(path)
        except (OSError, ValueError, TypeError, KeyError, EOFError, HTTPException, zlib.error, RecursionError) as exc:
            raise ProjectError("quest_index", "国服关卡目录更新失败，已保留本地资料。请检查网络后重试。", 502) from exc
    return {"updated": current["updated"], "count": len(current["quests"])}


def quest_by_id(quest_id, phase, *, project_root):
    """Resolve only an exact, currently open ID and its repeatable phase, without a network call."""
    if type(quest_id) is not int or type(phase) is not int:
        return None
    return next((qm.describe(r) for r in qm.available_quests(_local(project_root))
                 if r["questId"] == quest_id and r["phase"] == phase), None)


def resolve_current_quest(lines, *, project_root, offline=True):
    if not offline:
        try:
            refresh_quest_index(project_root=project_root)
        except ProjectError:
            pass  # Fall back to the installed snapshot. Never relax the opening window.
    doc = _local(project_root)
    result = qm.match_quest(lines, qm.available_quests(doc))
    # A new map can open immediately after a successful refresh. Offer a
    # manual refresh on a title miss even if the local download is recent.
    if result["status"] != "matched" or not doc or time.time() - doc["updated"] >= EVENT_CACHE_SECONDS:
        result["refresh"] = True
    return result
