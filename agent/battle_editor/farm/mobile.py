"""Portable, account-bound evidence for a fixed Grand formation.

The payload is local data, never executable code or a spending grant. It is read
in memory so that applying a project cannot replace the phone's BOX or cache.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
from pathlib import Path
import zlib

from ..box_accounts import current, PERSONAL_FILES
from ..storage import BattleStorage, MAX_JSON_BYTES, within
from . import planner
from .laplace import MAX_PUBLIC, PublicData, _matches
from .routes import grand_target


FIELD = "_maaAndroidGrand"
_MAX_RAW = 2 * MAX_PUBLIC + MAX_JSON_BYTES


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _pack(value):
    raw = _encode(value)
    if len(raw) > _MAX_RAW:
        raise ValueError("冠位离线资料超出上限")
    return {"version": 1, "digest": hashlib.sha256(raw).hexdigest(),
            "payload": base64.b64encode(zlib.compress(raw)).decode("ascii")}


def _unpack(value):
    try:
        if (not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] != 1
                or not isinstance(value.get("payload"), str) or len(value["payload"]) > MAX_JSON_BYTES):
            raise ValueError
        stream = zlib.decompressobj()
        raw = stream.decompress(base64.b64decode(value["payload"], validate=True), _MAX_RAW + 1)
        if (not stream.eof or stream.unused_data or len(raw) > _MAX_RAW
                or hashlib.sha256(raw).hexdigest() != value.get("digest")):
            raise ValueError
        doc = json.loads(raw)
        if not isinstance(doc, dict) or set(doc) != {"owner", "box", "quest", "growth", "limits"}:
            raise ValueError
        return doc
    except (ValueError, RecursionError, zlib.error) as exc:
        raise ValueError("手机冠位核验包损坏或版本不符，请从桌面重新导出") from exc


def fixed_meta(data):
    meta = data.get("_maaFarm") if isinstance(data, dict) else None
    if (not isinstance(meta, dict) or "_maaWeekly" in data or not meta.get("partyDigest")
            or not isinstance(meta.get("bondAliases"), list)
            or not isinstance(meta.get("grandStage"), dict)
            or grand_target(meta["grandStage"]) != meta["grandStage"]):
        raise ValueError("仅支持已绑定国服账号、通过固定队验证的冠位方案，请重新配队")
    return meta


def _limits(sid, rows):
    """Keep only the five strictly increasing level caps used by formation OCR."""
    if isinstance(rows, list) and len(rows) == 5 and all(
        isinstance(row, dict) and type(row.get("limitCount")) is int
        and type(row.get("lvMax")) is int and 0 < row["lvMax"] <= 120 for row in rows
    ):
        caps = {row["limitCount"]: row["lvMax"] for row in rows}
        if caps.keys() == set(range(5)) and all(caps[i] < caps[i + 1] for i in range(4)):
            return [dict(limitCount=i, lvMax=caps[i]) for i in range(5)]
    raise ValueError(f"从者 {sid} 的再临等级表不完整，请更新国服公开资料后重新导出")


class PortableEvidence(PublicData):
    """PublicData.quest still checks restrictions and pins any JP enemy sample."""

    def __init__(self, root, value):
        super().__init__(root, offline=True)
        self.bundle = _unpack(value)

    def formation_limits(self, team):
        owned = planner._owned_ids(team)
        tables = self.bundle["limits"]
        if not isinstance(tables, dict) or set(tables) != {str(sid) for sid in owned}:
            raise ValueError("再临等级表与本队自有从者不符，请重新导出")
        result = {}
        for sid in owned:
            result[sid] = _limits(sid, tables[str(sid)])
            relative = f"public/CN/servant/{sid}.json"
            if any(within(base / relative, base).exists() for base in (self.home, self.release)):
                local = _limits(sid, super().get("servant", sid).get("limits"))
                if local != result[sid]:
                    raise ValueError(f"从者 {sid} 的再临等级表与本机公开资料冲突")
        return result

    def account(self, root, meta):
        home, info = current(root)
        if not info or home.name != self.bundle["owner"]:
            raise ValueError("当前游戏账号与手机冠位核验包不符")
        box = dict(self.bundle["box"])
        for key in ("servants", "equips", "mysticCodes"):
            box[key] = {int(k): row for k, row in box[key].items()}
        if box.get("accountTag") != info["tag"] or planner.fingerprint(box) != meta["partyDigest"]:
            raise ValueError("本队 BOX 与核验包不符，请重新导出")
        # Never hide local corrections or contradictory imports behind portable data.
        if any(within(home / "config" / name, home).exists() for name in PERSONAL_FILES):
            return planner._account(root, meta.get("grandClass"))
        # The desktop projection includes nulls for
        # unowned aliases, but the runtime must see those cards as absent.
        for key in ("servants", "equips", "mysticCodes"):
            box[key] = {k: row for k, row in box[key].items() if row is not None}
        return box

    def get(self, kind, identity=None, phase=None, *, region="CN"):
        if kind == "servant" and region == "CN":
            growth = self.bundle["growth"].get(str(identity))
            if (not isinstance(growth, list)
                    or any(type(v) is not int or v < 0 for v in growth)):
                raise ValueError("缺少本队羁绊成长资料，请重新导出")
            return {"bondGrowth": growth}
        if kind != "quest" or region not in ("CN", "JP"):
            raise ValueError("手机核验包没有此类资料")
        obj = self.bundle["quest"].get(region)
        if not _matches(kind, obj, identity, phase):
            raise ValueError("核验包的关卡或小节与方案不符")
        # Match the desktop precedence of the phone's existing public data.
        relative = f"public/{region}/quest/{identity}_{phase}.json"
        if any(within(base / relative, base).exists() for base in (self.home, self.release)):
            return super().get(kind, identity, phase, region=region)
        return obj


def export_grand(root, name, digest):
    """Export just this verified team, not unrelated roster rows or permissions."""
    root = Path(root).resolve()
    project = BattleStorage(root).read_battle(name)
    if project["hash"] != digest:
        raise ValueError("方案版本已改变，请刷新后再导出")
    data = project["data"]
    meta = fixed_meta(data)
    if FIELD in data:
        raise ValueError("请选择桌面原始冠位方案")
    home, info = current(root)
    if not info:
        raise ValueError("请先核验本机的国服账号")
    planner.check_saved(root, "cn", data, 1)
    box = planner._party_box(planner._account(root, meta["grandClass"]), data["team"], meta["bondAliases"])
    public = PublicData(root, offline=True)
    quests = {region: public.get("quest", meta["questId"], meta["phase"], region=region)
              for region in (("CN", "JP") if meta["enemySource"] == "JP" else ("CN",))}
    growth, limits = {}, {}
    for sid in planner._owned_ids(data["team"]):
        servant = public.get("servant", sid)
        limits[sid] = _limits(sid, servant.get("limits"))
        card = box["servants"][sid]
        if all(card.get(k) is not None for k in ("bond_level", "bond_limit", "bondValue")):
            growth[sid] = servant.get("bondGrowth", [])
    if (current(root)[0] != home or box.get("accountTag") != info["tag"]
            or planner.fingerprint(box) != meta["partyDigest"]):
        raise ValueError("导出时账号或 BOX 已改变，请重新核对")
    bundle = dict(owner=home.name, box=box, quest=quests, growth=growth, limits=limits)
    result = _encode({**data, FIELD: _pack(bundle)})
    if len(result) > MAX_JSON_BYTES:
        raise ValueError("手机冠位核验包超过 4 MiB，无法由安卓版导入")
    # Match BattlePlanTransfer's default gzip level and unpadded URL-safe Base64.
    compressed = gzip.compress(result, compresslevel=6, mtime=0)
    if len(b"data=G") + len(base64.urlsafe_b64encode(compressed).rstrip(b"=")) > 256 * 1024:
        raise ValueError("手机冠位方案压缩编码后超过 256 KiB，无法传输到安卓运行端")
    return result
