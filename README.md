# MaaFgo Enhanced

**先用自己的 BOX 试算周回队，再决定要不要出击。**

MaaFgo Enhanced 是 [MaaFgo](https://github.com/xlxyvergil/MaaFgo) 的模块化增强分支。Windows 和 Apple Silicon Mac 上的战斗工坊可以按国服账号的实际练度搜索队伍，用 Laplace 逐波回放，再按预计有效羁绊给候选队伍排序。你也可以通过 MCP 让 AI 助手检查作业、预览任务和管理多个模拟器。

[识别率与耗时](#识别率与耗时) · [快速开始](#快速开始) · [个人 BOX 与配队](#个人-box-与配队) · [满绊换人](#满绊换人) · [动态战术](#动态战术与战斗识别) · [接入 MCP](#接入-mcp) · [模块与验证](#模块与验证)

> **[下载 Enhanced 正式版](https://github.com/Magikarp2333/MaaFgoEnhanced/releases/latest)**　Mac 从发布页下载 DMG。Windows 和 Android 另可从 [GitHub Actions](https://github.com/Magikarp2333/MaaFgoEnhanced/actions/workflows/packages.yml) 下载主分支预览包，安装说明见[快速开始](#快速开始)。

下面是工坊用[模拟 BOX](tests/test_farm_flow.py)试算冬木「爆炸中心地」第 3 小节的结果。Archetype：Earth 担任打手，两名光之高扬斯卡娅中有一名是助战。每波列出「模拟伤害 / 敌人 HP」。这次离线回放用的是同关日服敌方样本，未在游戏中出击。

![战斗工坊的三波回放结果，展示六人编队、逐个敌人的伤害和用于计算的假设](docs/images/enhanced/farm-result.png)

## 识别率与耗时

在 27 手已展开、还没选牌的国服截图中，Enhanced **找回了原版漏掉的 10 个可用宝具**。另有 26 个不可用槽位，两版都没有误报。

| 国服实拍回放 · 已知前排和助战位置 | MaaFgo v2.0.68 | Enhanced 开启宝具融合 |
| --- | ---: | ---: |
| 可用宝具检出率 | 45/55（81.8%） | **55/55（100%）** |
| 三个宝具槽全部判对的手牌比例 | 18/27（66.7%） | **27/27（100%）** |
| 同名从者普通卡归属正确率（35 手中的同名卡） | 36/40（90.0%） | **40/40（100%）** |

**Enhanced 内部优化**的三个指标见下表。每行都使用相同输入比较该项改动前后的结果。

| 对照项目 | 改进前 | 改进后 |
| --- | ---: | ---: |
| 普通卡归属正确率 · 35 手，开启随包融合 | 174/175（99.4%） | **175/175（100%）** |
| 完整选卡识别耗时中位数 · 27 手，开启随包融合 | 400.5 ms | **252.2 ms（降低 37.0%）** |
| 编队礼装单帧定位命中率 · 62 张截图，增加贴底与遮挡复核 | 530/542（97.8%） | **541/542（99.8%）** |

**实机换位**　国服 MuMu 上，执行相同换位操作，从识别阵容到保存的耗时由 134.5 秒缩短至 **20.3 秒**。前后各测一次，随后自动连战两场均胜利。

历史截图曾用于调试，结果只代表这批样本。选卡计时不含取帧、网络和动画，不能直接换算成周回提速。[测试方法与局限](docs/enhancement-status.md#历史样本回放) · [原版对照 CSV](docs/benchmarks/v2.0.68-hands.csv) · [普通卡融合 CSV](docs/benchmarks/face-card-fusion.csv) · [礼装复核](docs/equip-fusion.md)

**自由本周回**　[双模拟器实测](docs/live-easy-free-20261229.md)共 5 场，全部通关。18 手普攻的任务完成和剧情跳过识别实际调用 356 次，按相同画面估算旧逻辑会调用 720 次，减少 **50.56%**。冬木 XF 仍多打了两回合。后续加入的[伤害估计与按需补技能](docs/easy-free-damage.md)已经过离线回放，实战耗时待复测。

## 快速开始

### 下载安装包

**macOS** 从 [Releases](https://github.com/Magikarp2333/MaaFgoEnhanced/releases/latest) 获取本机编译并签名的 DMG。**Windows 和 Android** 在推送 `main` 时由 [Enhanced installers](https://github.com/Magikarp2333/MaaFgoEnhanced/actions/workflows/packages.yml) 自动构建。登录 GitHub 后选择成功的运行，在 Artifacts 下载以下压缩包并解压。

| 系统 | 下载项 | 安装方式 |
| --- | --- | --- |
| Windows x64 | `MaaFgoEnhanced-Windows-x64` | 运行其中的 `Setup.exe` 安装程序 |
| Windows 11 ARM64 | `MaaFgoEnhanced-Windows-arm64` | 运行 ARM64 版安装程序，应用和 Python 均为原生 ARM64 |
| Android ARM64 | `MaaFGO-android-arm64-v8a-release` | 仅从 `main` 下载，解压后安装同名 `.apk`。首次换签请先备份，详见 [Android 指南](Android/README.md#下载与设备要求) |
| Apple Silicon Mac，macOS 15 及以上 | Releases 的 `*-macOS-arm64.dmg` | 打开 DMG，将 `MaaFgo Enhanced.app` 拖到「应用程序」。更新时退出并替换 App，配置和存档独立保存。旧版迁移详见 [Mac 使用指南](docs/macos.md) |

桌面包内含 Flutter 控制台、Python 和 MaaFramework。连接模拟器需另备 ADB，[Laplace 回放引擎](docs/farm.md)按需安装。升级前请备份配置和存档。

本仓库 `main` 使用固定的自签名证书签署 macOS App、Flutter 框架和 DMG，以及 Windows 主程序和安装程序（Authenticode）。Mac 版未经 Apple 公证，两端首次打开时都可能出现系统提示。桌面更新器使用内置的 Ed25519 公钥验证随包的 `.sig`，再核对安装包的 SHA-256。旧版客户端不会验证 `.sig`，首次升级请参照[桌面版更新与离线验签](docs/desktop-updates.md)。其他分支的开发包不提供更新签名。自动构建不会创建 GitHub Release。

Android 主分支使用 Enhanced 固定签名。后续更新也请从本仓库 `main` 的 **Enhanced installers** 下载同一附件，勿安装中间产物。PR 和其他分支的调试包、上游标签版与 Enhanced 主分支版使用不同证书，不能互相覆盖安装。

### 从源码构建

Windows 和 Apple Silicon Mac 共用 [Flutter 增强控制台](console/README.md)、编队工坊、任务和 Python Agent。编辑方案和离线试算无需连接模拟器。

**macOS + ADB**　按[Mac 使用指南](docs/macos.md)准备依赖，双击 `安装Mac环境.command`，然后打开项目根目录的 `MaaFgo Console.app` 或 `打开增强控制台.command`。双击 `打开编队编辑器.command` 可直达编队工坊。安装程序可[接入本机 Laplace](docs/farm.md#在-mac-上接入本机-laplace)。旧版 MXU 和网页工坊可用 `./安装Mac环境.command --mxu` 选装。

**Windows**　安装 Git、Python 3.12 和 [Flutter Windows 构建工具](console/README.md#windows)。在 PowerShell 执行以下命令。

```powershell
git clone https://github.com/Magikarp2333/MaaFgoEnhanced.git
Set-Location MaaFgoEnhanced
py -3.12 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Push-Location console
flutter pub get
flutter build windows --release
Pop-Location
if (!(Test-Path tools\laplace-kit)) { .\venv\Scripts\python.exe -B tools\build_laplace_bridge.py --kit tools\laplace-kit }
.\打开增强控制台.cmd
```

如果系统没有 `py` 启动器，用本机 Python 3.12 的可执行文件替换 `py -3.12`。双击 `打开编队编辑器.cmd` 可直达 Flutter 编队工坊。要使用网页工坊，请准备 Node.js 22，在根目录执行 `npm --prefix web/battle-editor ci` 和 `npm --prefix web/battle-editor run build`，再运行 `.\打开编队编辑器.cmd --region CN`。

| 你想做的事 | 从哪里开始 | 会发生什么 |
| --- | --- | --- |
| 看自己的练度还缺哪些 | [组队助手 → BOX 管理](docs/data-import.md) | 查看覆盖率，选择分项扫描或文件补缺 |
| 选好一关后自动组队并连刷 | [任务中心 → 战斗 → 全自动周回](docs/farm.md#全自动周回) | 优先用已确认的本账号登录抓包，按自然 AP 和场数上限逐场核验 |
| 试算指定关卡的周回队 | [组队助手 → 自动配队](docs/farm.md#在工坊试算) | 用本机 Laplace 回放候选，可另存作业，不操作模拟器 |
| 自动周常与满绊轮换 | [周常进度复核](docs/weekly-vision.md#从游戏进度执行周常) · [同关轮换](docs/farm.md#自动配队后按满绊结果轮换) | 工坊生成 MCP 预检参数。国服终端逐场核对，按场数与自然 AP 上限执行。完整实机验收待补 |
| 比较两套队伍刷十场会浪费多少羁绊 | [MCP 的 bond_forecast](docs/bond-forecast.md) | 按成员、礼装、茶壶和剩余点数估算收益与溢出 |
| 主线遇到满绊成员时保留前排 | [自动推主线 → 关前满绊处理](docs/guarded-story.md) | 选「只换后排，前排满绊则停止」，换人会保存游戏队伍 |
| 二面偶尔剩血，想留住三面的技能 | [回合逻辑 → 动态策略与模板](docs/native-tactics.md) | 单独配置第二面的补刀动作与出卡方案 |

## 全自动周回

先核验国服好友 ID 并导入完整登录 JSON。桌面端在「任务中心 → 战斗 → 全自动周回」选关，核对 BOX 来源、场数和自然 AP 上限，回到国服终端首页再启动。程序会自动配队、选关、找助战和战斗，可能改写游戏内当前队伍。已有完整快照时会优先用它配队，保留手动修正，仅对缺失字段补读。

默认「通用挂机」支持可导航的常驻自由本、当日种火和修炼场、极级 QP 本，无需安装 Laplace。桌面版另有「效率优先」和「羁绊优先」，需要本机模拟。安卓在「国服全自动周回」中可直接选择登录 JSON，使用通用挂机，检测到满绊后停止。全自动周回不吃苹果。详见[选关与策略说明](docs/farm.md#全自动周回)。

## 普通周回与养成

先在游戏里进入想刷的副本，停在助战、编队或战斗画面。桌面端打开「任务中心 → 战斗 → 普通周回 → 当前关卡」，安卓端打开「战斗 → 普通周回 · 当前关卡（含活动本）」。活动本也不用再选章节或填写编号。想刷 10 场且只用金苹果，设置周回次数为 10，选择「金苹果」，保持「消耗完后吃其他苹果」关闭。默认不吃苹果。普通周回不需要安装 Laplace。

国服需要查关卡或搜队伍时，先保持游戏中的「任务开始」确认框，或只显示目标关卡的一张卡片。桌面会自动识别，安卓可运行「识别当前关卡」。如果结算后没有同关连续出击，周回会停止。

强化本、幕间和主线都在「战斗」里。升级从者、技能或追加技能请进「日常养成」。详见[桌面任务入口](console/README.md#普通周回)和[安卓任务入口](Android/README.md#普通周回与日常养成)。

## 个人 BOX 与配队

**已经用 Chaldea 记录练度？** Windows 和 macOS 在「个人 BOX → 导入 Chaldea BOX」选择国服用户备份，安卓在「设置 → BOX 与养成规划」导入。打开[养成规划](docs/data-import.md#chaldea-备份与养成规划)，可以从当前练度算出再临、技能和其他目标所缺的素材、QP 与预计刷本场次。规划可离线使用，不需要先安装 Laplace。

**需要本地模拟？** 在 Windows 或 Mac 打开「系统设置 → 通用设置 → Chaldea 与 Laplace」，点[下载源码并编译](docs/farm.md#下载源码或安装普通引擎)。也可开启「自动更新 Chaldea 源码」或点「立即更新源码」。已适配的正式版会在本机编译，自检通过后启用。Android 支持更新和导出源码，回放引擎随 APK 更新。普通活动本的关卡资料可单独更新。

**不知道刷哪一关？** 在网页工坊的「个人 Box → 自动配队」展开[御主周常选本](docs/weekly-vision.md#用周常目标选本)，按剩余目标和已解锁的关卡计算低 AP 路线。选中的副本、小节和次数可以直接填入配队。掉落等无法保证的目标会单独标出。

### 先把练度归到正确的账号

国服个人 BOX 使用游戏内的好友 ID 区分账号。切换账号后先重新核验，再更新库存。首次迁移旧库时，只有确认旧清单属于当前账号才选择接续。

- **从游戏读取**　让游戏停在终端首页，从控制台「任务中心 → 战斗 → 扫描 BOX」或 MXU「数据导入 → 国服 Box 数据导入」选择完整导入或单项扫描。默认只扫一轮，中断后可续传。工坊里的「复制 Maa 任务配置」只复制配置，扫描需在 Maa 中启动。
- **已有登录抓包**　核验好友 ID 后，在工坊「BOX 管理 → 导入数据」粘贴或拖入 FGO Stat Exporter 导出的国服 JSON 或完整登录响应。确认导入完整快照后，周回配队优先使用本账号的抓包，保留手动修正。想沿用当前清单可选「补充 BOX 练度」。详见[导入说明](docs/data-import.md)。
- **核对缺项**　按「仅看缺项」筛选从者和礼装，手动修正读数。按国服开放进度推定的强化只用于计算，不会写成已通关记录。

[查看数据导入界面](docs/images/enhanced/box-import.png) · [扫描、绑定与换号](docs/box-ocr.md) · [文件导入与备份](docs/data-import.md)

**登录原文件可能含有凭据。请勿把原文件、好友 ID 或配对令牌发到公开议题中。**

### 再看这支队伍能否打完三面

在 Flutter 控制台的「编队工坊 → 组队助手 → 自动配队」或网页工坊的「个人 Box → 自动配队」填入关卡 ID、小节、实际 COST 上限和计划场数。可以指定打手，也可以让搜索器从已有从者中选。搜索需要[安装 Laplace](docs/farm.md#初次使用)、至少 5 名可用的自有从者和 1 件已登记等级的御主礼装，无需大模型密钥。

1. **核对关卡**　先看各波敌人与 HP。Flutter 工坊默认勾选「仅用本地资料」。关闭此项后可按需查询 Atlas 公开资料。
2. **搜索队伍**　先回放候选的逐波打法。通过后锁定主力、助战和必要礼装，优化其余位置的羁绊，再用最终六人队重新回放。
3. **查看结果**　比较每波伤害和敌人 HP，检查练度推定与警告。通过两次回放的候选按预计有效羁绊排序，可另存为作业。

[查看完整试算界面](docs/images/enhanced/box-farm.png) · [了解搜索条件](docs/farm-search.md) · [查看羁绊计算方法](docs/bond-forecast.md)

普通关卡支持国服 1～3 波、每波一回合以宝具清场，也可以手动限定职阶。没有搜到结果时，可以提高试算上限或放宽打手限制。网页工坊可以试算和保存，桌面工坊还可将方案带入任务中心预检。实际周回会消耗 AP，开始前请核对助战和关卡，详见[自动配队与同关周回](docs/farm.md)。

**[冠位钻研战配队](docs/farm.md#冠位职阶)**　输入已收录的关卡 ID 和小节后，自动按职阶筛选全队六人，含助战、换人位和羁绊后排。登记本人冠位后，可用独立的 Laplace 引擎回放三槽礼装、刻痕和关卡特殊伤害，查看技能顺序和逐目标伤害。符合条件的国服关卡支持[自动出击和满绊轮换](docs/farm.md#冠位自动出击与轮换)，开始前请核对 AP 和必耗风暴罐预算。

## 满绊换人

同关周回按作业里的候选名单换人。主线与强化本可以直接从当前账号的 BOX 选人。

- **固定作业连续周回**　用[满羁绊自动换人](docs/满羁绊自动换人.md)指定候选名单、换人号位和触发条件。若只想满绊就停，可以只启用结算停止。升级动画遮住结算栏时，会在本场重新核对。
- **国服主线与强化本**　在 Windows 增强版的原生战斗中选「关前满绊处理（国服当前队伍）」。它检查游戏当前队伍，排除助战，再按本账号 BOX 和 COST 选择候选。固定作业和预设编队不适用。

| MXU 选项 | 如果前排和后排各有一名自有从者满绊 |
| --- | --- |
| 沿用原有结算设置（默认） | 不在出击前换人，沿用战后设置 |
| 出击前检查，已满则停止 | 停在队伍页，不修改编队 |
| 只换后排，前排满绊则停止 | 因前排已满绊，整队停止，后排也不换 |
| 全队按 Box 自动换人 | 两个位置都可替换，主力也可能被换下 |

关前换人会保留原礼装、保存当前游戏队伍，不使用梦火。若保存后复核失败，任务会停止，已保存的改动仍在。详见[关前检查与受限编队](docs/guarded-story.md)。

## 动态战术与战斗识别

例如，三面各安排一个主回合，但第二面的宝具偶尔打不干净。打开「回合逻辑 → 动态策略与模板」，勾选「按波次执行」，为「第 2 面补刀」添加条件动作或出卡方案。提前清面时会跳过该面剩余回合。

![三个主回合按波次分配，正在编辑第二面的补刀策略](docs/images/enhanced/tactics.png)

战术随作业保存。补体、令咒、梦火等额度在「检查与保存 → 本机额度与模板」单独确认。另存为新名称时不会继承额度。[动态战术与 BBC 转换](docs/native-tactics.md)

- [普通卡](docs/card-fusion.md)结合助战标记、站位和发牌记录区分同名成员。指定成员的卡归属不明时，停止该组出卡。
- [宝具卡](docs/np-fusion.md)结合标题、暗槽和封印标记判断是否可用。宝具可用性和 NP 百分比独立记录。
- [礼装](docs/equip-fusion.md)分别处理库存八列与编队六列，复核贴底、遮挡和闪光画面。

国服的普通卡和宝具融合在满足识别条件时默认开启，库存和编队的礼装融合也默认开启。三项均可[单独关闭](FEATURES.md#原有任务中的变化)。

[多模态视觉兜底](docs/weekly-vision.md#战斗工坊配置)默认关闭。在战斗工坊「AI 视觉」中选择 OpenCode 已有连接或填写兼容接口，用合成色卡测试识别和延迟。开启实战前请查看截图发送范围和复核规则。

## 接入 MCP

项目 MCP 让助手直接查询本地库存、检查作业、试算羁绊和读取任务进度。单实例提供 69 个工具，多实例增加实例列表、排队、队列查询和撤销，共 73 个。多开可[共用主工程的 Agent 和资源](docs/agent-mcp.md#多实例调度)，每个实例单独保存配置与 BOX。可设置总并发上限，工程锁和设备锁用于避免重复操作。

在仓库根目录按客户端选一条命令。把输出合并到客户端的 MCP 配置，再连接 `maafgo_enhanced`。默认不绑定设备。

```powershell
.\venv\Scripts\python.exe -B -X utf8 agent/project_mcp.py --print-config codex
.\venv\Scripts\python.exe -B -X utf8 agent/project_mcp.py --print-config json
```

接入后可以让助手做一次只读预览。

> 先调用 `capabilities` 确认区服。用 `preview_job` 预览国服主线 1 关，满绊时只检查，列出可能的消耗和阻止启动的原因。不要启动任务。

对应的 `preview_job` 参数如下。

```json
{"kind":"story","options":{"count":1,"bondHandling":"check"}}
```

未绑定设备时，预览会返回 `canStart: false`，并提示出击可能消耗 AP、跳过剧情。**MCP 的 `story` 和 `strengthening` 默认采用全队换人，和 MXU 的默认设置不同。** `check` 只限制换人行为。要确保不出击，请停在预览步骤。

[接入和多实例配置](docs/agent-mcp.md) · [查看战斗状态](docs/battle-state.md) · [断线后核对进度](docs/agent-mcp.md#断线后的核对与恢复)

## 模块与验证

原生任务、工坊和 MCP 共享 [14 个业务模块](docs/module-foundations.md)。以地图导航为例，[导航规则](agent/modules/navigation/map.py)根据当前帧的锚点估算位置。空屏时旧坐标立即失效，[原生动作](agent/custom/general_navigation_action.py)必须重新识别目标才能点击。

从仓库根目录运行 [5 项导航测试](tests/test_module_map.py)，只需要 Python 3.12 标准库。

```powershell
python -B -S -m unittest discover -s tests -p "test_module_map.py" -v
```

[回归记录](TESTING.md)中，本次编队与识别代码调整后选取的 1,295 项离线测试全部通过。此前预览版全量回归中，Python 用例含独立复测共 5,113 项通过、12 项跳过，前端 598 项通过。两轮用例有重叠。

国服自动配队已做离线回放，实际消耗 AP 的完整周回仍待验证。日服暂不支持 BOX 配队，Android 包不包含桌面工坊或上述关前满绊选项。

[架构与调用示例](ARCHITECTURE.md) · [功能与默认开关](FEATURES.md) · [相对上游的改动](CHANGELOG.md) · [历史样本与实机范围](docs/enhancement-status.md) · [给原作者的审阅说明](UPSTREAM.md)

## 免责声明

本项目基于 [xlxyvergil/MaaFgo](https://github.com/xlxyvergil/MaaFgo) 开发，沿用 [AGPL-3.0](LICENSE)。感谢[上游贡献者与依赖项目](docs/base-guide.md#鸣谢)。增强版开发使用了 AI 辅助编程。

本项目供学习交流，与游戏官方无关。FGO 版权归 TYPE-MOON / FGO PROJECT 所有。实际运行可能改变游戏编队、使用道具或消耗 AP，请在启动前核对账号和任务设置。
