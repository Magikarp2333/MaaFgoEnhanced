# 国服 BOX 自动配队与同关周回

## 自动配队后按满绊结果轮换

国服已绑定 BOX 的实例可从终端首页使用项目 MCP 的 `preview_job`。工坊的 **个人 Box → 自动配队 → 自动周常与满绊轮换** 可以生成参数。以下示例仅用于核对冬木「爆炸中心地」第三小节，使用日服敌人前须自行核对样本。

```json
{"kind":"farm_rotate","options":{"questId":93000002,"phase":3,"count":2,"maxAP":8,"costLimit":117,"rotation":"reserve","jpEnemyHashes":{"93000002":"1_0501_b174478"}}}
```

此入口支持有章节导航的国服可重复自由本。确认账号、AP、场次、敌方样本和预检结果后，可将返回的 `planId` 交给 `start_job`。每场独立核验助战、队伍和礼装。会按需另存新作业和修改当前游戏编队，只用自然 AP。

- 默认 `reserve` 保留战斗核心、换人技能所需成员、必要礼装和回合操作。后排满绊后排除同一从者的自有个体，重新补队。涉及战斗核心时停止。
- `replan` 允许重搜战斗核心。指定打手、御主礼装、排除名单、COST 和敌方样本约束继续生效。每次变更均重新校验核心打法和最终六人队伍。找不到通过两次回放的方案即停。
- 结算栏不含好友助战。只有 MAX 列和实战编队号位对应时才自动排除，支持多位同时满绊。同名好友仍可借用。明确的 MAX 记录按账号跨关、跨批次保留。使用梦火后请重新导入能证明上限已开放的较新快照。

导入[国服登录 JSON](data-import.md#快照能直接提供哪些数据)后，配队优先使用快照中的持有、练度和羁绊，手工修正仍然优先。自动周常和同关轮换在启动前列出需要 OCR 的缺项。完整可用时跳过库存扫描。缺项补读只更新唯一匹配的目标，不会用扫描结果替换整份登录清单。账号、实际助战与队伍、胜负、战后 MAX 仍需现场核验。离线试算不操作设备。

原有的 `farm_search → farm_prepare → battle` 和下方命令行入口继续执行固定队伍。需要按任务进度换本时使用 [自动周常](weekly-vision.md)。

增强版提供[战斗工坊试算](#在工坊试算)、[命令行](#一条命令搜索配队和刷本)和[项目 MCP](#mcp) 三个入口。计算在本机完成，不需要大模型密钥。工坊只试算和保存方案。若要实际周回，请通过命令行或项目 MCP 执行，从**指定关卡的助战选择页**开始。当前不能从该画面独立核实关卡 ID 或账号，所以先核对设备、账号和关卡。日服只预留区服入口，任务会在读取 BOX 前拒绝。

## 初次使用

在项目根目录执行。Windows x64 按[首页](../README.md#快速开始)创建虚拟环境后，请用 `.\venv\Scripts\python.exe` 替换下文的 `python`。Apple Silicon Mac 使用 `.venv/bin/python`。

### 在 Mac 上接入本机 Laplace

已有兼容的 FGO-MAA 目录时，可将下列 `../fgomaa` 换成实际路径。工坊已显示「已安装本地引擎」时可直接试算。下列命令只安装或校验引擎，再用本地公开资料检查示例关卡，无需账号或模拟器。

```sh
.venv/bin/python -B tools/install_farm_laplace.py --mac-source ../fgomaa
.venv/bin/python -B tools/farm.py 93000002 3 --inspect --offline
```

安装器从 `runtime/laplace` 读取 Apple Silicon 版 Flutter 引擎、内核、源码和许可证，从 `data/laplace/public` 读取公开游戏资料。安装前核对 macOS 签名、文件 SHA-256、协议 4 与 Chaldea 提交 `9970a57a`，安装后独立运行，重复安装会复核现有版本。若版本不符，请保留原文件并核对来源。Windows 和 Mac 共用相同的模拟内核、搜索规则和结果验证。

Mac 实测使用模拟 BOX 和随包的迦勒底战斗服（ID 20）完成冬木三波回放。使用其他礼装或关卡时，若本地资料不全，可取消「仅用本地资料」按需读取 Atlas 公开数据。接下来按下文第 2 步准备自己的 BOX。

### 安装 Windows 组件与准备 BOX

1. 安装一次计算组件。已有同版本组件可跳过。安装器从 FGO-MAA 发布包提取 Laplace、许可证、对应源码和公开游戏资料，不安装另一个客户端。下载包约 260 MB，安装前按固定 SHA-256 校验。
2. [导入本机 BOX](farm-box.md)。已绑定的国服工程请先用[工坊导入](data-import.md)核验同一好友 ID，跳过下面两条 Chaldea 命令。未绑定的独立工程可先只读查看账号索引，再把例子中的 1 改为目标账号的序号。已有完整 BOX 可跳过此步。
3. 检查关卡。示例为冬木「爆炸中心地」第三阶段。编号和小节必须与目标一致。可以从工坊关卡资料或 Chaldea 关卡详情取得。

```powershell
python -B -X utf8 tools/install_farm_laplace.py
python -B -X utf8 tools/import_farm_box.py 'D:\Example\Chaldea\userdata\user\userdata.json' --list
python -B -X utf8 tools/import_farm_box.py 'D:\Example\Chaldea\userdata\user\userdata.json' --user-index 1
python -B -X utf8 tools/farm.py 93000002 3 --inspect
```

安装器也可接受 `--archive` 指定原始发布包。国服有完整敌方资料时直接使用。若只有关卡元数据，`--inspect` 会列出同关日服敌人的位置、职阶和血量。确认与实际关卡一致后，才在命令中填写返回的 `--jp-enemy-hash`。这只替换敌人，关卡条件、羁绊、从者、礼装及技能仍取国服数据。两服关键字段冲突、多敌方样本、出战限制、换血条、场地 AI 或不支持的敌方脚本会阻断。已有完整国服 Atlas NiceQuestPhase 时，可放在 `config/Farm/public/CN/quest/关卡ID_小节.json` 覆盖发布包缓存。

## 在工坊试算

1. 在「编队配置 → 个人 Box → 自动配队」检查本地引擎是否已安装。至少需要 5 名可用的自有从者和 1 件已登记等级的御主礼装。缺练度时先在个人 Box 中核对或修正。
2. 输入关卡 ID、小节、队伍 COST 和计划场数，按需指定打手。点「核对关卡」查看各波敌人和 HP。默认按需查询 Atlas 公开数据。勾选「仅用本地资料」后，缺少必要资料时无法继续。
3. 确认敌方数据。若提示使用同关日服样本，先对照实际关卡核对敌人，再决定是否允许本次使用。点「搜索队伍」，查看试算数、通过数、成员和逐波伤害。
4. 点「另存已验证作业」只会在本机创建文件。需要严格周回时，请使用下文的命令行或 MCP 预检及启动流程。直接从普通 MXU 入口打开该文件不会自动启用严格模式。

### 一次离线回放示例

本例使用[测试中的模拟 BOX](../tests/test_farm_flow.py)，内有 8 名自有从者、1 张礼装和 1 件御主礼装。目标为冬木「爆炸中心地」第 3 小节，关卡 ID 为 93000002。勾选「仅用本地资料」，指定 Archetype：Earth 为打手，试算上限为 1。敌方采用同关日服样本，其他数据按国服计算。

结果中的「已试算 1 组 · 通过 1 组」表示这套候选通过了模拟校验。计划场数 2 用于估算羁绊收益，游戏内没有实际出击。下方列出的强化进度和羁绊上限假设会影响计算结果。

![自动配队界面，展示输入条件、日服敌人样本、三波回放结果与假设](images/enhanced/box-farm.png)

## 一条命令搜索、配队和刷本

默认只试算。下例显式选择了上述冬木小节的日服敌人样本。其他关卡请重新检查，有国服敌人时省略该参数。

```powershell
python -B -X utf8 tools/farm.py 93000002 3 --jp-enemy-hash 1_0501_b174478 --count 2 --max-trials 6
```

- 加 `--save` 会新建 `config/Battle/Farm-CN-*.json`，完成原生预检后停止。未配置设备时仍能保存。
- 加 `--execute --adb "实际的 adb 路径" --device "实际设备地址"` 才会按同一条命令自动选助战、修改游戏编队、换装、执行战斗并连续刷到目标次数。会消耗 AP。设备须已授权且停在目标关卡的助战页。请先用 1 场验收，关闭游戏内二次技能确认。成功依据是实际结算计数等于请求次数。
- `--count` 默认为 1。严格执行时关闭补体、令咒、茶壶、梦火、运行时二次补位及任意助战兜底。助战找不到、必要礼装缺失、动作被跳过、宝具不可用、未按计划换面或结算不符时停止。若已开战，失败停止不会退还消耗。Ctrl+C 请求中断。
- 可用 `--attacker` 指定打手，重复 `--exclude` 排除自有从者，`--mystic-code-id` 指定衣服。填游戏内部 ID。`--cost-limit` 默认 117，按账号实际值调整。`--max-trials` 控制候选数，默认 24，最多 100。缺失公开资料按需从 Atlas 获取，`--offline` 仅用缓存。不会上传原始 BOX。关卡、技能和卡片 ID 可能用于公开请求。
- 每条输出是一个 JSON 对象。最后的搜索结果有 `stats`、`alternatives`、`turns`、`replay`、`forecast` 和工坊 `data`。`replay` 列出开炮前 NP、逐目标伤害、回收及战后读数。返回码 2 表示参数、依赖或搜索失败，3 表示预检未放行，4 表示实际完成数或任务状态未达目标。

## MCP

沿用[项目 MCP 配置](agent-mcp.md)。多实例的每次调用都指定同一 `instance`。不需要打开浏览器。

1. `farm_quest({"questId":93000002,"phase":3})` 查看敌方来源和样本。
2. `farm_search({"questId":93000002,"phase":3,"options":{"jpEnemyHash":"1_0501_b174478","count":2,"costLimit":117,"maxTrials":6}})` 异步启动。选项另支持 `attacker`、`mysticCodeId`、`exclude` 和 `offline`。
3. 用返回的 `searchId` 调 `farm_status`。每实例只保留最近一次搜索。`farm_cancel` 会在当前计算结束后停止后续处理。未达 `ready` 不能保存。
4. 用相同 `searchId` 调 `farm_prepare` 新建作业，把返回的 `request` 原样传给 `preview_job`。同一次搜索重复准备返回同一个作业。生成后变更 BOX、关卡样本或作业，要重新搜索。
5. 在玩家已要求实际出击且 `canStart` 为真时，用返回的单次 `planId` 调 `start_job`，再用 `status` 查 `progress.completed`。不要将自动生成文件作为普通 MXU 作业手动启动，严格模式由上述原生入口注入。

## 计算口径和边界

[候选搜索](farm-search.md)使用 BOX 及工坊图鉴做有界搜索，支持 1～3 波普通周回。筛选时使用项目已有的中日合并目录，最终技能和宝具逐个回查国服版本。第一轮用可用自有后排补齐六人。逐波核验通过后，锁定主力、换人位、助战与必要礼装，交给项目的羁绊优化器补齐剩余位置，再按实际练度重放最终六人队。只对通过两次的候选按计划场次的有效羁绊降序排列，同分比较溢出、回合数、点击数、伤害余量和 COST。

结果是预算内已验证候选中的估计最优值。常驻礼装收益受灵基和灵衣影响，活动特加不在当前评分内。缺少累计点数时，`unknownCapSlots` 列出无法精确扣除溢出的号位。本次选择一套固定队伍，期间不自动换满绊成员。未指定的技能和宝具版本按国服开放进度推定强化，已知未通关的强化不计入，特殊选项、冠位机制和依赖随机发牌的打法暂不支持。同名自有个体、衣服与礼装实际等级无法仅凭头像确认。

计算核心来自 [Chaldea Laplace](https://github.com/chaldea-center/chaldea/blob/9970a57a7d150d5d551f583f6b2c4862a9f7e798/lib/app/battle/models/battle.dart)，通过 [FGO-MAA 发布包](https://github.com/FORSTNOVA/fgomaa/releases/tag/v1.0.0-preview.20261206) 的[无界面适配器](https://github.com/FORSTNOVA/fgomaa/blob/02ce90d199205aa883097d71e492d864d0fd0add/integrations/laplace/manual_simulator.dart)调用，协议 4，手动固定序列。每次回放使用独立进程与临时目录。运行时禁止直接联网，无法处理的缺失资料会拒绝该方案。引擎来源、许可证、适配器与对应源码在 `config/Farm/v1.0.0-preview.20261206/engine/`。这些依赖不进入 Git。

稳定判定使用伤害乱数 0.900、实际 NP 与冷却、指定技能目标和逐波清场。显式随机分支、即死依赖与识别出的未实现效果会被拒绝。单条最低伤害轨迹不能证明所有随机分支，特别是敌方 AI、额外机制、实际助战版本和击杀时机改变回收的情形。始终以实际结算为准。
