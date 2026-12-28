# 规则如何交给原生任务执行

[返回首页](README.md) · [14 个模块与开发入口](docs/module-foundations.md) · [离线验证](TESTING.md)

以地图导航为例。识别器给出的分数矩阵里，同一模板可能命中多个框。哪一对先占用、同分时如何排序，可以直接用一组数组测出来。目标能否点击还取决于当前画面，仍由原生动作负责。

```mermaid
flowchart LR
  A["MaaFramework 任务"] --> B["原生动作与战斗运行时"]
  C["编辑器 / MCP"] --> D["作业与账号服务"]
  D -->|"预检通过后调度"| B
  B -->|"传入观测"| E["modules · 业务规则"]
  D -->|"传入作业和库存快照"| E
  E -->|"候选、顺序或停止原因"| B
  B -->|"重新核对，再操作"| F["设备"]
  F -->|"截图"| G["识别器"]
  G --> B
  B -.-> H["core · 设备、会话、额度和锁"]
  D -.-> H
```

## 读一条最短的路径

| 阶段 | 看哪里 | 可以单独验证的条件 |
| --- | --- | --- |
| 从分数得到候选 | [map.py](agent/modules/navigation/map.py) 的 `exclusive_matches` | 同一个框和同一个模板各用一次。同分时按行列确定顺序 |
| 估算当前位置 | [NavigationState.translation](agent/modules/navigation/map.py) | 本帧没有有效锚点时返回空值，不能沿用上一次平移量 |
| 等待或滑动 | [NavigationState](agent/modules/navigation/map.py) 的 `retry_location` 与 `track_distance` | 预测到位但未识别目标，原地重试次数累计。滑动没有进展另行计数 |
| 复核与点击 | [GeneralNavigationAction](agent/custom/general_navigation_action.py) | 必须重新看到目标，且图标完整、位置可点击。预测位置本身不能触发点击 |

可从根目录运行下面的例子。第二帧缺少地图锚点，因此不返回坐标。

```python
from agent.modules.navigation.map import NavigationState

route = NavigationState(empty_limit=2, wait_limit=3, stall_limit=3)
coords = {"A": (10, 20)}
assert route.translation([("A", 80, 50, 0.9)], coords, 2) == ((60.0, 10.0), 1)
assert route.translation([], coords, 2) == (None, 0)
assert route.empty_count == 1
```

完整例子见 [5 项地图测试](tests/test_module_map.py)。测试只传递坐标和分数，不需要准备截图。

## 再看一条有副作用的路径

以满绊处理为例，区分**战后判断、下一次出击前的换人、消耗梦火**这三件事。

1. [战后动作](agent/custom/bond_stop_action.py)从结算画面读取 MAX 和升级提示。上游允许在首场跳过编队页、满足来源条件时，用作业中的唯一助战标记推断结算栏。不能唯一映射就停止。方案号位不能证明实际出战身份。
2. [羁绊规则](agent/modules/bond/policy.py)根据停止范围、可轮换号位和已知读数判断处理顺序。[任务状态](agent/modules/bond/state.py)将跨场记录绑定到当前任务。动作和回调通过[同一运行时入口](agent/battle/runtime/bond_stop_state.py)取得状态。
3. [主线关前处理](agent/custom/story_bond.py)按用户选项检查当前队伍。[换人规划](agent/modules/bond/planner.py)筛选候选，实际保存前后由执行层核对成员、礼装和 COST。这条流程不喂梦火。
4. [单次操作规则](agent/modules/bond/once.py)校验目标与授权。[单次梦火动作](agent/custom/bond_flame_once.py)仍需锁内重读、现场确认和结果复查。授权被占用不能证明游戏已成功提交。

## 修改一个模块时需要知道的依赖

- **规则层**　[agent/modules](agent/modules) 允许使用战斗数据模型及单向模块依赖。例如 [jobs](agent/modules/jobs/project.py) 需要 BOX 导入范围、周回搜索限制和活动定义。独立测试不代表任意复制一个目录就能运行。
- **共用服务**　[agent/core](agent/core) 提供账号路径、设备取帧、互斥、额度与调度。规则导入时不注册动作，不读个人账号，也不连接设备。
- **注册和打包**　[registry.py](agent/core/registry.py) 固定原生入口顺序和平台限制。[manifest.py](agent/core/manifest.py) 登记共用代码与规则文件。Android 包会移除桌面编辑器，新增原生依赖时应单独检查 Android 导入。
- **两种导入方式**　仓库脚本用 `agent.modules`，原生入口用 `modules`。同一进程沿用一种路径，防止同名类型加载两次。[边界测试](tests/test_module_decisions.py)检查依赖环、清单和两种导入方式。

[羁绊模块细节](docs/bond-module.md) · [任务和工坊接口](docs/agent-mcp.md) · [拆分与审阅建议](UPSTREAM.md)
