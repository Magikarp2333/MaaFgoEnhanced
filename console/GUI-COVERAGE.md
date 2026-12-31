# Flutter 控制台功能核对表

打开根目录的「打开增强控制台.cmd」。任务和工具按当前连接加载。本文以本次核对的两个国服实例为例。点击「系统设置 → 功能索引」可以搜索本机当前注册的工具，右侧标记对应页面。已有专用页面的操作仍由该页面完成。

## 任务入口

| 从哪里打开 | 可用功能 |
| --- | --- |
| 任务中心 → 战斗 | 普通周回（默认当前关卡，含活动本；另有自由本、日常本、已存方案）、国服识别当前副本并带入自动配队、自动打强化本、自动刷幕间、自动推主线、自由本首通、御主周常、满绊轮换、仅编队、扫描 BOX |
| 任务中心 → 日常养成 | 自动强化从者、强化技能、追加技能强化、礼装强化、整理礼物盒、种树、兑换和召唤 |
| 任务中心 → 活动与高级 | 上述任务的完整配置、爬塔、大奥、巧克力兑换、挖矿，以及跳转至任务编排的组合任务 |
| 任务中心 → 任务编排 | 搜索、分类、按顺序组合 1–100 步，参数随选择联动。每个实例保留单独的会话草稿 |
| 任务中心 → 调度队列 | 多实例并发状态、已预检计划排队、撤销等待任务 |
| 编队工坊 → 自动配队 | 从关卡选择和验证队伍进入轮换或周常配置，带回任务中心核对 |

共 12 类原生任务，后端声明 41 个任务选项。完成预检后，玩家决定是否开始或排队。补体、令咒、梦火与异常恢复默认关闭。设置本次额度前先核对「资源管理」里与方案版本绑定的授权。切换方案或更改版本不会继承之前的本次额度。提交时清除本次选择。预检不等于真实执行成功。

### 编排目录

本次两个实例均返回 39 个项目任务和 6 个内置任务。其中 44 项在国服可用，「地狱的试炼」按当前区服标记为不可用。目录中有些入口与原生任务用途相近，数量有交叉。

| 用途 | 目录中的任务 |
| --- | --- |
| 启动和导航 | 登录、返回主界面、地图导航、启动 BBC、关闭 BBC、关闭游戏、截图 |
| 战斗 | 日常战斗、冠位戴冠战、迦勒底之门、直接 BBC 战斗、自动推主线、自动主线物语、自动幕间副本、挑战强化本、自动清 Free 本、芥雏子学姐连续代打 |
| 活动 | 大活动、小活动、终章、地狱的试炼 |
| 日常和养成 | 种树、每日 1 石、免费友情 10 连、常驻每日 1 抽、自动抽护符、技能升级、被动升级、整理礼物盒、素材兑换、强化从者、搓丸子 |
| 编队和数据 | Chaldea 自动编队、羁绊补位、数据导入、构建个人从者礼装库、国服 BOX 练度扫描、BBC 转 Chaldea 本地队伍、打开编队与战斗编辑器 |
| 内置任务 | 倒计时、定时等待、系统通知、自定义程序、结束进程、电脑操作 |

「打开编队与战斗编辑器」在控制台中切换至原生工坊。旧服务的停止选项仍可用。主动和追加技能升级均需明确选择模式，自定义模式分别提供 3 项和 5 项等级。提交组合时先预检，对后端列出的风险逐项勾选，再次预检并核对步骤和文件，最后确认启动或排队。

## 本地服务与工坊

本次多实例服务注册 67 项工具。单实例没有多实例列表和调度队列相关的 4 项工具。下表按主要入口列出，同一项只计一次。

| 主要入口 | 服务工具 |
| --- | --- |
| 任务、预检、运行和调度 | preview_job、start_job、start、status、stop、pause、resume、instances、enqueue_job、cancel_queued、queue_status |
| 方案库和个人 BOX | projects、read_project、favorite、inventory |
| 个人 BOX → 导入 Chaldea BOX / 养成规划 | 本机工坊 growth，含账号预览、独立档、五套方案、材料与刷本建议 |
| 工坊文件和草稿 | update_project、create_project、validate、drafts、save_draft、read_draft、export_bbc、import_bbc、import_chaldea |
| 自动配队和羁绊 | capture_quest、autofill、bond_forecast、farm_weekly、farm_quest、farm_search、farm_cancel、farm_prepare、farm_status |
| 战斗监控和运行记录 | job_history、preview_recovery、battle_state、capture_battle、estimate_damage |
| 系统设置 → 资料查询 | search、get_servant、get_equip、get_quest、get_team、search_teams、lookup_bond、catalog、lookup_fgo、training、bond_settings、status_templates、inspect_tactics |
| 系统设置 → 工坊工具 | workshop_state、write_plan、optimize_bond、compile_workshop、reset_workshop、record_training |
| 系统设置 → MXU 联动 | get_context、inspect_mxu_task、plan_mxu_tasks、preview_run、start_run、get_run、stop_run |
| 系统设置 → 通用设置 | enhancement_guide、search_maafgo_guide、capabilities |

MXU 运行需要已配对的桌面标签和相应授权。原生任务可单独编排。联网资料、模型调用、设备采集和实际执行依赖本机环境。操作系统任务可能启动程序、结束进程或改变电源状态，请在确认页核对目标。

[编队工坊迁移核对表](WORKSHOP.md)另列图像、分享、AI、回合和策略功能。工坊、个人 BOX 和校正界面复用图鉴分类。从者支持职阶、星级、持有、名称和别名筛选。礼装支持星级、类型、初始 NP、羁绊加成、QP 获取和活动掉落等条件。图鉴可查范围、当前账号实际持有范围和本地识别模板的可选范围各自独立。

## 新增任务和参数

1. **项目任务** 在后端登记任务并提供当前版本的任务定义。控制台通过 inspect_mxu_task 分页加载可用项，按选项引用展开下级参数。选择、开关、多选、输入和本地文件扫描均有控件。隐藏分支不提交。区服、密码字段及后台执行许可仍由后端约束。
2. **原生任务** 在后端 KINDS、执行器和 preview_job 的选项定义中声明功能。在 [tools.py](../agent/modules/jobs/tools.py) 的 job_forms 指定中文名称、字段、必填项、区服和方案要求。Flutter 从 x-job-forms 和 inputSchema 构建页面。新增加且未分组的选项默认以可选项出现。任务列表、风险确认和资源授权走专用控件。
3. **服务工具** 在 tools/list 中声明名称、说明、参数和读写属性。功能索引自动列出新工具，并为常规类型、枚举、嵌套对象、数组和联合类型生成表单。新增专用流程时，在 [utilities.dart](lib/utilities.dart) 中登记中文名和入口。需要新交互类型、跨步骤授权或特殊设备流程时还需补相应控件。
4. 使用界面右上角的刷新按钮重读目录。更换了 Python 服务代码时重启控制台，以加载新代码。

## 复核

在 console 目录执行以下命令。前两项集成检查只读取服务定义和任务目录，工具表单在测试窗口中打开，不提交任务。

~~~powershell
dart test/project_catalog_probe.dart
flutter test --no-pub test/backend_forms_probe.dart
flutter analyze --no-pub
flutter test --no-pub
python -B -X utf8 -m unittest discover -s test -p 'test_*.py'
~~~

本次两个实例默认分支各解析 254 个当前可见的控件。该数字随默认值、目录文件和版本变化。上述检查覆盖界面、参数、模拟确认和预检路径。真实账号执行、远程模型、MXU 标签授权及 Windows 以外平台仍需对应环境验收。
