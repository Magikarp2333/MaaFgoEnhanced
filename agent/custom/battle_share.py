"""Resolve native battle plans without loading or registering an action inside a callback."""
import mfaalog
from battle.core.plan_parser import _load_action_param
from battle.data.chaldea_roster import rotation_enabled
from battle.runtime.bond_stop_state import bond_stops


class TeamFetchError(RuntimeError):
    """Chaldea 队伍下载/解码失败, 任务应终止并提示用户。"""
    pass


def resolve_share(param: dict, *, read_cached, fetch=None) -> dict | None:
    """Obtain one document for its actions, identities, and global strategy."""
    share = param.get("chaldea_share")
    if isinstance(share, dict):
        mfaalog.info("[auto_battle] 使用离线注入的 chaldea_share")
        return share

    source = param.get("chaldea_import_source") or param.get("chaldea_import_source_file")
    if isinstance(source, str) and source.strip():
        if fetch is None:
            return read_cached(source.strip())
        mfaalog.info(f"[auto_battle] chaldea_import_source 开始下载/解码: {source[:100]}...")
        share_data, quest_id, team_id = fetch(source.strip())
        mfaalog.info(f"[auto_battle] fetch_share_data 结果: ok={share_data is not None} quest_id={quest_id} team_id={team_id}")
        if not share_data:
            mfaalog.error(f"[auto_battle] 队伍下载/解码失败, 终止任务: source={source[:100]}")
            raise TeamFetchError(
                f"[Chaldea] 队伍接口无匹配数据: team_id={team_id}, "
                f"请检查链接/ID是否正确, 或稍后重试"
            )
        return share_data

    return None


def warn_ignored_rotation(root, share, *, skipped=False):
    if (isinstance(share, dict) and rotation_enabled(share.get("maaBondRotation"))
            and bond_stops.claim_rotation_notice(root)):
        message = "当前任务不使用同一关卡的连续出击流程，已忽略方案中的「满羁绊自动换人」。"
        mfaalog.warning(message if skipped else message + "战斗和羁绊停止设置照常执行。")


def warn_skipped_rotation(root, raw_param, *, read_cached):
    """仅检查被跳过方案的本地数据，不联网、不转换战斗方案，不影响兜底开战。"""
    if not bond_stops.needs_rotation_notice(root):
        return
    share = resolve_share(_load_action_param(raw_param), read_cached=read_cached)
    warn_ignored_rotation(root, share, skipped=True)
