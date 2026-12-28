# 羁绊模块开发说明

账号、库存、设备锁、截图和作业额度的共用入口见[模块共用基础](module-foundations.md)。

羁绊判断、换人规划、补齐评分和结算状态位于 `agent/modules/bond/`。新业务从这里调用规则。同一场战斗的动作和结算回调仍从 `battle.runtime.bond_stop_state` 获取同一份 `bond_stops`，不要在动作里另建状态表。

## 改动位置

| 需求 | 入口 | 边界 |
| --- | --- | --- |
| 满绊、升 9、梦火和换人优先级 | `policy.py` 的 `settlement_targets`、`inspection_slots`、`decide_batch` | 根据传入的实测信息决定整队动作，更新当前任务的停止范围与上限记录 |
| 换人、职阶、COST、库存过滤 | `planner.py` 的 `plan_rotation`、`rotation_order`、`check_cost_change`、`filter_inventory` | 共用 Chaldea 队伍格式和公共图鉴。库存读取由调用方注入 |
| 礼装匹配、羁绊得分和补齐 | `matcher.py` 的 `team_bond_score`、`optimize_equips`、`optimize_formation` | 接收从者与礼装快照，供原生编队、工坊和离线知识查询共用 |
| 根任务与跨场证据 | `state.py` 的 `BondStopStates`、`BondRotation` | 由根任务和令牌区分新旧回调，运行时负责创建和结束会话 |
| 补齐与换人选项 | `completion.py`、`options.py`、`memory.py` | 校验候选、动作绑定、缓存签名和有效期。界面识别、读写记忆和实际换人仍由执行层负责 |
| 编队明细和收益预估 | `roster.py`、`forecast.py` | 按已有编队和进度计算茶壶、上限、15 绊加成与溢出。未知上限保留提示 |
| 单次梦火与后排换人 | `once.py` | 检查授权字段、文件绑定、时效和目标。核验通过后仍须锁内重读并按原流程占用、执行和复查 |
| 读账号库存、识别与操作 | `agent/custom/bond_rotation_planner.py`、`bond_stop_action.py`、`bond_rotation_action.py` | 适配账号、锁、MaaFramework 和设备。实际梦火授权、额度验证、确认与复查保留在执行层 |

## 离线调用

在仓库根目录运行 Python 时使用 `from agent.modules import bond`。原生 Agent 已把 `agent/` 加入模块路径，使用 `from modules import bond`。同一进程按入口统一使用一种导入方式。

```python
from agent.modules import bond

plan = {
    "team": {"onFieldSvts": [{"svtId": 100100}]},
    "maaBondRotation": {
        "enabled": True, "replaceMax": True, "replaceNine": False,
        "servantIds": [100600, 103800],
    },
}
proposal = bond.plan_rotation(
    plan, {1: (10, True)}, set(), current_cost=(85, 118), region="CN",
    inventory=lambda settings, region: ({103800}, set()),
)
assert bond.rotation_slots(proposal) == {1: 103800}
assert bond.rotation_slots(plan) == {1: 100100}
```

换人号位从 1 开始，读数为 `(等级, 是否已达当前上限)`。库存回调返回持有集合和已达换人条件的集合。持有集合为 `None` 时无法判断缺失，空集合则表示确认没有可用持有记录。仅在需要候选时读取库存，不能跨账号缓存。桌面绑定损坏时中止读取，Android 资源包不加载桌面编辑器。

规划结果是方案副本。执行层每次只换一位并复核实际身份、礼装、羁绊和 COST。若 `BondBatch.stop_reason` 非空，整批停止，即使 `feed` 或 `replace` 已列出号位也不执行。规则返回的候选不授予资源消耗权限。

## 回归验证

前两条命令只需要 Python 和仓库文件。后两条使用安装了 `tests/requirements.txt` 的测试环境。

```powershell
python -B -m unittest discover -s tests -p test_bond_module.py
python -B -m unittest discover -s tests -p test_bond_rotation_planner.py
python -B -m unittest discover -s tests -p 'test_bond*.py'
python -B -m unittest discover -s tests/component -p 'test_bond*.py'
```

改动公共入口时，同时检查 `test_battle_runtime_bundle.py` 的 Android 无编辑器副本、`test_mxu_packaging.py` 的桌面完整性和 `test_mcp_fgo_knowledge.py` 的隔离导入。新增羁绊规则文件需同步维护 `agent/core/manifest.py` 中的 `bond` 分组。
