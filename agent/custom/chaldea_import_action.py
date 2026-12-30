"""
Chaldea 队伍导入 Action

从 Chaldea 分享链接、ID 或本地 JSON 获取队伍数据并转换为 BBC 配置文件
"""

import os
import sys
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction
from maa.context import Context

# 确保 custom 目录在 sys.path 中
_custom_dir = os.path.dirname(os.path.abspath(__file__))
if _custom_dir not in sys.path:
    sys.path.insert(0, _custom_dir)

_agent_dir = os.path.dirname(_custom_dir)
if _agent_dir not in sys.path:
    sys.path.insert(0, _agent_dir)

import mfaalog
from core.paths import instance_root
from modules.bbc.conversion import battle_override, chaldea_source


@AgentServer.custom_action("import_chaldea_team")
class ImportChaldeaTeam(CustomAction):
    """
    Chaldea 队伍导入 Action
    
    功能：
    1. 读取 chaldea_import_source 参数（链接/ID/压缩数据/本地 JSON）
    2. 调用 chaldea.fetch_and_convert 进行转换
    3. 生成 BBC 配置文件到 settings 目录
    4. 通过 pipeline_override 更新 bbc_team_config 参数
    """

    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        try:
            # 从 Context 获取节点数据
            node_data = context.get_node_data("使用chaldea队伍")
            if not node_data:
                mfaalog.error("[ImportChaldeaTeam] 无法获取节点数据")
                return CustomAction.RunResult(success=False)
            
            attach_data = node_data.get('attach', {})
            chaldea_import_source = chaldea_source(attach_data)

            # 验证必需参数
            if not chaldea_import_source:
                mfaalog.error("[ImportChaldeaTeam] 未提供 Chaldea 来源参数")
                return CustomAction.RunResult(success=False)
            
            mfaalog.info(f"[ImportChaldeaTeam] 开始处理 Chaldea 来源: {chaldea_import_source[:50]}...")
            
            from chaldea import fetch_and_convert

            settings = instance_root() / "BBchannel" / "settings"
            converted_filename = fetch_and_convert(chaldea_import_source, os.fspath(settings))
            if not converted_filename:
                mfaalog.error("[ImportChaldeaTeam] Chaldea 转换失败")
                return CustomAction.RunResult(success=False)
            
            mfaalog.info(f"[ImportChaldeaTeam] 转换成功，生成配置文件: {converted_filename}")
            
            # 通过 pipeline_override 更新后续节点的 bbc_team_config
            context.override_pipeline(battle_override(converted_filename))

            mfaalog.info(f"[ImportChaldeaTeam] 已更新 pipeline，使用配置: {converted_filename}")
            
            return CustomAction.RunResult(success=True)
            
        except Exception as e:
            mfaalog.error(f"[ImportChaldeaTeam] 异常: {e}")
            return CustomAction.RunResult(success=False)
