import sys
import os

# ================= 1. 环境初始化 =================
AGENT_ROOT = os.path.dirname(os.path.abspath(__file__))
# 通过 runpy 启动时，脚本目录不一定在搜索路径中。
if AGENT_ROOT not in sys.path:
    sys.path.insert(0, AGENT_ROOT)

# 添加自定义业务逻辑路径 (custom 目录)
CUSTOM_PATH = os.path.join(AGENT_ROOT, 'custom')
if os.path.exists(CUSTOM_PATH) and CUSTOM_PATH not in sys.path:
    sys.path.insert(0, CUSTOM_PATH)

# ================= 2. 导入核心模块 =================
from maa.agent.agent_server import AgentServer
from maa.tasker import Tasker
from core.device import is_android
from core.paths import instance_root
from core.registry import register_agent_modules

# 导入自定义 Action (从 custom 目录)
import mfaalog
mfaalog.debug(f"[Agent Init] Root: {AGENT_ROOT}")
mfaalog.debug(f"[Agent Init] Custom loaded: {os.path.exists(CUSTOM_PATH)}")
# 注册探针只加载此文件，不调用 main()。保持模块加载时执行注册。
IS_ANDROID = is_android()
register_agent_modules(android=IS_ANDROID)


def main():
    # 相对路径的日志、缓存和本地队伍始终归当前实例。
    project_root_dir = os.fspath(instance_root())
    if os.getcwd() != project_root_dir:
        os.chdir(project_root_dir)
        mfaalog.debug(f"[Agent] Working directory changed to: {project_root_dir}")

    # AgentServer 只需设置日志目录。
    Tasker.set_log_dir("debug")

    if len(sys.argv) < 2:
        mfaalog.error("Agent 启动缺少连接参数，无法连接客户端。请从 MaaFGO 客户端启动任务，不要直接运行 agent/main.py。")
        sys.exit(1)

    socket_id = sys.argv[-1]
    mfaalog.debug(f"[Agent] Starting Agent Server with socket_id: {socket_id}")

    if os.name == "nt" and not IS_ANDROID:
        from battle_editor.inventory_storage import repair_legacy_inventory
        repair_legacy_inventory(project_root_dir)

    AgentServer.start_up(socket_id)
    AgentServer.join()
    AgentServer.shut_down()


if __name__ == "__main__":
    main()
