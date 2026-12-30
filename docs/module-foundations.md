# MaaFgo Enhanced 共用基础

业务规则集中在 `agent/modules/`，共用服务在 `agent/core/`。新功能先确定规则需要哪些输入，再由原生动作、编辑器或 MCP 提供这些输入。

## 业务模块

| 模块目录 | 可单独验证的规则 | 执行入口与边界 |
| --- | --- | --- |
| [bond](bond-module.md) | 羁绊目标、换人、补齐、记忆、收益预测与单次授权核验 | 羁绊动作共用根任务会话，执行层负责锁内重读、占用授权和画面复查 |
| `box` | `observations` 合并记录，`inventory` 负责逐格排序、双帧复核和翻页，`tour` 规划恢复步骤，`readings` 判断多帧读数 | 仓库扫描用 `rank_cells` 按 ID 去重。羁绊补齐用 `iter_cell_hits` 保留同名从者的不同位置 |
| `formation` | 多帧身份、站位移动、同名个体筛选与御主礼装匹配 | `formation_action`、`servant_copy` 和 `mystic_code` 保留图像计算、操作与复核 |
| `support` | `SupportCriteria` 解析目标和礼装，`SearchPolicy` 处理筛选、翻页与回退 | `support_action` 提供当前候选和识别结果 |
| `enhancement` | `servant` 校验对象和等级进度，`expball` 校验礼装素材、保护名单和额度 | `servant_up_action`、`expball_action` 核对实际界面和执行结果 |
| `battle` | `settings` 合并策略，`RuleDecider` 决定出卡，`repeat` 规划连续出击，`trial` 跟踪试炼阶段 | `battle/runtime` 负责确认实际血条和出卡结果，连续出击动作负责命中计数与会话 |
| `farm` | `SearchData` 注入图鉴，`candidates` 生成候选，`team` 和 `replay` 检查队伍及回放输入 | `battle_editor/farm` 负责账号、公开数据和 Laplace 验证。候选仍须通过原有两次回放 |
| `story` | 关卡、地图、对话、重进、道具保护、主线物语与深海电脑乐土兑换条件 | 主线、Free 本、幕间、主线物语和强化本保留原入口，独立配置任务选项 |
| `events` | 活动步骤、无限池、终章定位、仓满处理、掉落与助战复核 | `event_tools`、`lottery_action`、`finale_inventory` 等核实画面后执行，保留停止条件 |
| `navigation` | `map` 分配地图匹配结果并限制滑动次数，`ordeal` 判断白纸化地球关卡重试 | 导航和关卡入口负责截图、手势及等待 |
| `rewards` | 礼物盒筛选与清理、素材兑换、护符抽取、补体顺序与库存保留量 | `box_action` 处理礼物盒，个人 BOX 由 `box_scan_action` 管理。消耗前仍由执行层核验 |
| `bbc` | 战斗参数、重试、弹窗、连接选项与配置往返转换 | 桌面动作和编辑器管理 BBC 进程、连接与文件，Android 沿用原平台注册限制 |
| `jobs` | `catalog` 解析项目目录，`project` 提供选项说明、编译任务并核对风险，`native` 生成预览并列出所需模板，`tools` 定义 MCP 参数 | 宿主提供本机文件、设备状态和作业版本，保管预览凭据并执行调度 |
| `workshop` | 技能菜单、作业校验、草稿增量合并、工坊工具参数 | 编辑器与 MCP 读取图鉴、处理请求、保存草稿。BBC 独立导入器只读取技能菜单资料 |

仓库脚本使用 `from agent.modules import battle`，原生入口使用 `from modules import battle`。同一进程沿用一种路径，避免把同名枚举、异常和任务状态加载两次。规则可以复用战斗数据模型，不能在导入时注册动作、读账号或连接设备。Maa 回调中需要的跨模块逻辑应放入无注册装饰器的文件，例如 `story/items.py` 和 `custom/battle_share.py`。

自定义战斗策略的基本接口为 `decide(state, turn_index=0)`。支持计划和额外回合时提供 `plan`、`decide_turn` 并在类上声明 `decision_features = DecisionFeatures(turn_plan=True)`。只有 `skill_policy` 完整覆盖所需的冷却信息时，才能启用 `automatic_observation=True`。派生类要单独声明这一优化，否则默认恢复完整观察。

## 代码放在哪里

| 需求 | 入口 | 使用方式 |
| --- | --- | --- |
| 账号与个人数据 | `core.accounts` | `current(root)` 一次返回当前数据目录和账号摘要。只需目录时用 `data_root(root)`。绑定损坏时停止，不读旧库 |
| 库存数据 | `core.inventory` | `inventory_rows` 校验数值 ID、条数、扫描完成标记及可选区服。`scan_ids` 保留旧编队白名单的字符串格式 |
| 文件和异常 | `core.storage` | `within` 检查解析后的路径。`atomic_write` 原子替换单个文件，新建作业用 `create_only=True` 防止覆盖。`write_snapshot` 保存库存和羁绊记忆，`commit_lock` 只锁定最后的文件替换。多文件提交和回滚由导入业务协调 |
| 设备与画面 | `core.device` | `capture` 只接收当前截图作业的结果。超时后停止使用该控制器。`platform_timeout` 区分桌面与安卓等待预算 |
| 互斥 | `core.leases` | `occupancy` 只查询，`acquire` 由任务宿主持有至断开。库存读写继续共用 `inventory_lock.inventory_lock` |
| 作业资源 | `core.run_policy` | 校验作业文件、预览限制和额度。保留战斗适配器的进度上报及专项限制。消耗前先核验并预留，确认丢失不恢复额度 |
| 实例队列 | `core.scheduler` | 宿主持会话锁调用 `TaskQueue`。身份、授权、预览、持久化回执由宿主处理。结果未知时保留名额，不重发 |
| 入口与任务 | `core.registry`、`core.tasks` | 前者列出原生注册顺序和平台限制，后者按项目任务名声明基础风险。选项相关消耗由任务编译器继续检查 |
| 发布清单 | `core.manifest` | `RUNTIME_FILES` 供 MXU 打包核对。增强 MCP 记录其中 Python 文件的修改时间及大小，提醒在空闲时重启 |

原生 Agent 路径使用 `from core import inventory`。从仓库根目录运行离线脚本时使用 `from agent.core import inventory`。`core.runtime_state` 让两种导入方式共享同一安装下的任务记录和额度。跨安装的设备互斥按进程和操作系统锁处理。

## 修改多个入口共用的规则

- [任务选项](../agent/modules/jobs/project.py)由 `option_field` 和 `option_items` 生成默认值和公开字段。Flutter 控制台单独屏蔽密码和设备选项，MCP 按实例绑定设备、扫描本地文件并分页。
- [模板需求](../agent/modules/jobs/native.py)由 `project_templates` 根据任务、区服和有效额度计算。编辑器审计和运行前预检共用这份清单。执行层仍须检查本机模板和当前画面。
- [战斗策略](../agent/battle/core/advanced_strategy.py)由 `merge_strategy` 递归合并，列表整体替换。礼物盒和从者强化的模板缩放、截图裁剪与命中中心计算放在[视觉层](../agent/battle/perception/frame.py)，图像依赖留在规则层之外。

## 开发和验证一个模块

1. 将规则放入 `agent/modules/<功能>/`。共用服务不导入业务模块、Maa 或桌面编辑器。可参考[羁绊模块](bond-module.md)和 `modules/box/observations.py`。
2. 原生动作放在 `agent/custom/`。有注册装饰器的新入口加入 `core/registry.py` 的对应组。组内顺序决定首次导入顺序，纯计算文件不用注册。
3. 若对外增加项目任务，同步项目 JSON 及 `core/tasks.py`。补体、梦火、贩卖等动态选项在 `modules/jobs/project.py` 核对。版本绑定和启动前复查由 `battle_editor/project_tasks.py` 执行。
4. 在 `core/manifest.py` 的对应分组登记新增规则和数据文件。Android 打包会移除 `battle_editor/`，应在打包副本里验证注册和实际所需资源。新的宿主入口另查 `tools/install-MXU.py` 的宿主文件清单。

### 并行开发时如何检查依赖

每个功能分支可单独修改规则、原入口及相应测试。共用服务保持独立，业务模块间允许单向复用。例如 `jobs` 读取 `box` 的导入范围、`farm` 的搜索上限和 `events` 的活动定义。需要当前账号、识别结果或已授权操作时，通过参数或回调由宿主提供。

`tests/test_module_decisions.py` 会比对发布清单和源码、检查模块间的循环依赖，并在两种 Python 路径下禁用第三方包后导入全部规则。涉及独立客户端时，还要运行 `test_mcp_fgo_knowledge.py`、`test_verify_mxu_mcp.py` 和 `test_bbc_import_special_choices.py`，覆盖不设置常规 Agent 搜索路径的入口。

在项目根目录执行以下离线检查。前两条只用标准库，会跳过需要 Maa 的打包探针。其余命令使用装有测试依赖的项目 Python。

```powershell
python -B -S -m unittest discover -s tests -p 'test_module_*.py'
python -B -S -m unittest discover -s tests -p 'test_core_*.py'
python -B -m unittest discover -s tests -p 'test_core_*.py'
python -B -m unittest discover -s tests -p 'test_mxu_packaging.py'
python -B -m unittest discover -s tests -p 'test_bond*.py'
python -B -m unittest discover -s tests/component -p 'test_main_story*.py'
python -B -m unittest discover -s tests/component -p 'test_project*.py'
python -B -m unittest discover -s tests/component -p 'test_bond*.py'
```

这些检查不会连接模拟器。Android 复制包的注册探针只确认入口能导入并注册，设备识别、真实资源消耗及跨场恢复仍需实机验收。
