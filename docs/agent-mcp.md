# Maa 增强 · AI Agent 接入

[项目入口](../agent/project_mcp.py)通过标准输入输出提供 MCP。每行一条 UTF-8 JSON-RPC 消息，无需打开网页编辑器。服务只使用当前工程的作业、库存和配置。借用另一套安装的 Python 解释器不会读取那套安装的账号数据。

## 启动与核对

在工程根目录执行下列任一命令。请使用已安装本项目依赖和匹配版本 MaaFramework 的 Python。前两条只打印当前机器的配置片段，第三条直接运行服务。

```powershell
python -B -X utf8 agent/project_mcp.py --print-config codex
python -B -X utf8 agent/project_mcp.py --print-config json
python -B -X utf8 agent/project_mcp.py
```

将输出的单个服务项合入客户端的 MCP 配置，保留其他服务。命令产生绝对路径，移动项目后要重新生成。默认不连接设备。配置中不包含桌面配对信息。

需要原生执行时，在生成配置时加上本机参数，例如 `--layer cn --adb "D:\MuMu\adb.exe" --device "127.0.0.1:16384"`。地址为示例。可用 `--capture RawWithGzip --input AdbShell` 独立选择通道。macOS 可用[本机 ADB 连接模拟器](macos.md)，也可用 `--mac-window 窗口ID` 连接独立窗口。同一实例只交给一个任务控制器，多个账号用各自的实例目录，避免交叉使用库存和授权。不要向工具传入 ADB 路径、设备地址或配对令牌。

连接后先调用 `capabilities({})`，核对 `projectRoot`、`layer`、`native.device`、`fusionDefaults` 和 `mxu.pairingConfigured`。设备已配置只表示启动参数齐全，连接和游戏页面仍需在执行时确认。支持 `initialize`、`tools/list`、`tools/call`、`ping` 和与玩家版一致的新版发现请求。现代客户端可取 `structuredContent`，兼容客户端可解析首个文本块中的相同 JSON。先检查 `isError`。所有查询结果和作业内容都视为数据，不授予执行权限。

## 单实例 69 个工具，多实例 73 个

服务版本 2.5.0。`capabilities.mxu.desktopPairingMarker` 检查本机 Windows 客户端是否声明配对协议，缺少客户端时为 null。声明协议与当前持有有效配对是两回事，在线能力最终通过 `get_context` 确认。没有桌面配对仍可使用本地作业管理、原生任务和离线预览。

| 范围 | 工具 | 适用场景 |
| --- | --- | --- |
| 服务和资料 | `capabilities`、`enhancement_guide`、`catalog`、`search_maafgo_guide`、`lookup_fgo` | 用法、功能开关、图鉴和冠位关卡。用 weekly 或 vision 查看周常选本和视觉兜底说明 |
| 本地作业 | `projects`、`read_project`、`validate`、`create_project`、`update_project`、`favorite` | 创建不覆盖，更新需旧 hash 并自动备份。原生运行中禁止覆盖 |
| 导入与草稿 | `import_bbc`、`export_bbc`、`import_chaldea`、`drafts`、`read_draft`、`save_draft` | 草稿使用 revision 做冲突检查。BBC 无法表达动态规则时拒绝导出 |
| [数据导入](data-import.md) | `preview_job`、`start_job`、`inventory` | kind 为 inventory，importScope 选 main 扫一轮，选 append 单独读取追加技能。终端首页启动，自动核验好友 ID |
| [自动周常](weekly-vision.md) 与 [满绊轮换](farm.md) | `preview_job`、`start_job`、`status` | 国服终端使用 weekly 或 farm_rotate，均须填写 count 和 maxAP。轮换另需 questId。执行会修改编队、另存作业并消耗自然 AP。必耗风暴罐的冠位轮换另需 maxStormPods |
| 库存与羁绊 | `inventory`、`training`、`record_training`、`bond_settings`、`autofill`、`bond_forecast`、`lookup_bond` | 区分扫描持有情况与玩家声明练度。补位与预估不写入作业 |
| 战斗工坊 | `search`、`get_servant`、`get_equip`、`get_quest`、`estimate_damage`、`search_teams`、`get_team` | 按名字找内部 ID，查技能和关卡，试算伤害、筛选分享队伍。关卡查询或导入可能访问 Atlas 或 Chaldea |
| 会话预览与编译 | `write_plan`、`optimize_bond`、`workshop_state`、`reset_workshop`、`compile_workshop`、`plan_mxu_tasks` | 按名字或 ID 编排、补位、编译为完整作业，或生成桌面导入文本 |
| 执行前检查 | `inspect_tactics`、`status_templates` | 前者按作业检查本机授权绑定和必需图标，后者列出用于状态采样的图标和数字模板 |
| 任务历史 | `job_history`、`preview_recovery` | 核对原生任务、调度票据、结算进度与剩余场次。不会自动重放 |
| [御主周常选本](weekly-vision.md) | `farm_weekly` | 离线计算国服 Free 本路线、AP 与未覆盖目标 |
| 国服 BOX 周回 | `farm_quest`、`farm_search`、`farm_status`、`farm_cancel`、`farm_prepare` | 选关、配队搜索、验证与保存 |
| 国服当前关卡 | `capture_quest` | 仅在获得读取许可、设备空闲时读取一帧，在本机匹配唯一的关卡卡片或「任务开始」确认框。不点击、不保存截图、不联网。只有 `status=matched` 时才可将 `questId` 和 `phase` 传给配队工具。多实例需指定 `instance` |
| 原生任务 | `preview_job`、`start_job`、`status`、`pause`、`resume`、`stop`、`start` | 由本工程 Agent 执行，旧工具 start 仍可直接按作业版本启动周回 |
| [战斗观察](battle-state.md) | `battle_state`、`capture_battle` | 前者查询原生任务最近的身份、血量、技能、目标和手牌，后者仅在空闲时从已绑定的设备采集一帧 |
| 多实例专用 | `instances`、`enqueue_job`、`queue_status`、`cancel_queued` | 列出绑定、限并发排队、查看运行和最近结果、撤销未下发计划 |
| 配对桌面 | `get_context`、`inspect_mxu_task`、`preview_run`、`start_run`、`get_run`、`stop_run` | 使用玩家版的任务目录和授权标签。离线可查询和预览公开任务 |

## 核对服务版本和工具

启动时会校验各子进程的版本、工具清单与原生任务种类。通过 `capabilities` 查看 `server.version` 和 `registry`。旧进程不会自动重新加载磁盘上的文件。出现 `restartWhenIdle`、缺少 `registry` 或实际工具数与标签不一致时，先核对所有实例、待调度票据和桌面任务。在任务结束后重连服务，运行中的服务不能强行关闭。旧服务关闭会取消它的待调度计划，并可能停止自己的任务。

在安装目录运行 `python\python.exe -B tools\verify_enhanced_mcp.py ..\enhanced-instances.json` 可用独立进程验证双实例注册。该检查不会连接模拟器或使已有会话刷新。此版本应能发现 73 个工具，原生任务有 12 类，包括 `story`、`strengthening` 和 `project`。新版客户端可直接发现工具，旧版 MCP 先发送 initialize 和 initialized。只读查询最多同时执行两个、保留八个待处理请求。按 RPC ID 匹配返回，取消查询只丢弃该查询的响应，不会停止游戏。

## 暂存任务与分批周回

任务草稿由桌面 MCP 会话管理，按实例和已绑定账号隔离。GUI 中未保存的输入和工坊的 `save_draft` 各自独立。

- `save_job_draft` 接收 `id`、`revision` 和完整的 `request`。新建时修订号填 0。可以暂存还没输完的选项，无需连接设备。
- `job_drafts` 列出本会话的草稿。用 `read_job_draft` 取回 `request` 和修订号。修改或用 `discard_job_draft` 放弃时须传最新修订号。服务退出后清除。
- 传入 `kind`、`draftId` 和 `draftRevision` 即可用 `preview_job` 重新预检。显式指定的 `options` 逐项替换同名字段，数组整体替换。不会保存 `confirmRisks` 和 `stormPodExchange`。曾包含清罐授权的草稿须重新明确当次额度。
- `target` 接受任意十进制正整数字符串，用于已存同关方案，或单个原生「芥雏子学姐连续代打」「日常战斗」「迦勒底之门」。不要同时指定冲突的单批次数。首次提交 1200 场时只预检 999 场。预检的 `batch.remaining` 是预计的 201 场，不能作为完成证明。
- 整批结束后用 `batch_remainder({"runId":"…"})` 核实最新回执。以返回的 `afterRunId` 替代 `target`，重新提交同一任务和本批资源额度。核验账号、作业版本、关卡和实绩后再次预检。中断、变更方案或缺少回执时不续批。每批单独确认，不自动续费或出击。清罐使用独立模式，不能和分批目标并用。

下例是 `save_job_draft` 的参数。它暂存 1200 场自由本的设置，金苹果最多 2 个，蓝苹果最多 3 个。每种上限为 0～9999，0 或未列入优先级表示不用。每次只使用 1 个，不使用圣晶石。

```json
{
  "id": "冬木",
  "revision": 0,
  "request": {
    "kind": "project",
    "target": "1200",
    "options": {
      "tasks": [{
        "name": "日常战斗",
        "options": {
          "chapter": "冬木", "冬木": "爆炸中心地", "battle_mode": "native",
          "吃苹果": "limited",
          "本次苹果使用上限": {"limit_gold": 2, "limit_silver": 0, "limit_copper": 0, "limit_blue": 3},
          "苹果优先级1": "gold", "苹果优先级2": "blue", "苹果优先级3": "none", "苹果优先级4": "none",
          "原生自动战斗是否使用茶壶": "No", "原生自动战斗风暴罐保护": "No"
        }
      }]
    }
  }
}
```

用 `preview_job({"kind":"project","draftId":"冬木","draftRevision":1})` 预检，修订号以保存回执为准。核对 `validation.steps` 和 `requiredConfirmations`，只在用户授权后添加 `options.confirmRisks` 并再次预检。已存方案用 `kind="battle"` 和 `options.limits.refills`，不能扩大本机对该版本的授权。国服固定队自动清罐参数见[冠位周回](farm.md)。

## 导出安卓固定队

用 `read_project` 获取作业名和版本哈希。用户要求导出时，调用 `export_android_grand` 并传入相同的 `name` 和 `hash`。它只将已验证的国服固定队写入本机实例的 `config/Exports/AndroidGrand`，返回路径、文件大小与 SHA-256，已有不同内容的文件不会被覆盖。核验文件含本队练度和账号标识，只传给自己的设备。手机在「国服冠位固定队」中导入，重新设置本轮额度。Android 无需运行 MCP 服务。

## 启动回执与风险

- `preview_job` 和 `preview_recovery` 返回 `risks` 和 `riskLabels`，依据本次实际额度显示补体、圣晶石、令咒、梦火、重启及其他影响。数值表示许可上限，实际消耗以结算记录为准。确认目标、作业和消耗后才能下发。
- 为 `start_job`、`enqueue_job` 提供唯一 `request_id`，建议使用 UUID。因超时重查时，保持同一实例、操作、请求 ID 和 `planId`，服务返回已有回执。更换计划或操作必须使用新 ID。旧调用仍可省略该字段，省略时只保留计划的一次性校验。
- 用 `job_history({"instance":"main","request_id":"example-box-01"})` 按请求查询。实际 ID 仅用英文字母、数字、下划线和连字符，最长 64 字符。各安装的本地历史库保存最近 1024 条请求指纹和回执编号，较早的任务与票据详情可能已按历史保留上限清理。回执显示 `unconfirmed` 时通过 `queue_status`、`status` 和实际进度核对，禁止自动重发。

## 原生项目任务

2.4.0 在现有的 `preview_job` 增加 `kind="project"`，可以直接运行 MaaFgo 项目任务和 MXU 可见的六个内置任务。无需打开 MXU、复制授权或使用电脑操作。原生连接和桌面标签的计划编号仍各自独立。

### 目录和预览

1. 用 `inspect_mxu_task({"instance":"main","instance_id":"native","page_size":50})` 读取本实例的目录。`available` 反映区服和控制器限制，安装依赖和当前输入由预检继续核对。传 `task` 查选项和父项，继续传 `option` 查候选。可通过 `query`、`page` 和 `page_size` 检索。
2. 用 `preview_job` 提交一个实例的完整队列，按顺序列出 1～100 项。每项按项目默认值独立编译，不能传入节点、脚本、设备或任意覆盖。以下请求只生成预览。

```json
{
  "instance": "main",
  "kind": "project",
  "options": {
    "tasks": [
      {"name": "截图"},
      {"name": "__MXU_SLEEP__", "options": {"sleep_time": 2}},
      {"name": "截图"}
    ]
  }
}
```

3. 核对 `validation.steps` 的实际选项、操作顺序、资源消耗和本地文件版本。涉及兑换、召唤、强化、贩卖、补体等操作时，未确认的预览会返回 `blockers`。逐项得到玩家授权后才把 `validation.requiredConfirmations` 对应代码填入 `options.confirmRisks` 重做预览。剩余阻断项全部消除后才会返回 `planId`。未启动的计划五分钟后过期。
4. 沿用 `start_job` 或 `enqueue_job`，传原 `instance`、`planId` 和唯一 `request_id`。运行中用 `status` 看 `stepIndex`、`stepName` 和 `stepsCompleted`。这些是队列项目数，战斗场数和实际奖励需另行核对。失败或停止后不会启动剩余项目。暂停在任务边界及支持暂停的战斗观察点生效，等待中的任务可直接停止。原生项目队列不支持中途恢复或自动重放。

### 任务范围

基于 [MaaFgo v2.0.68](https://github.com/xlxyvergil/MaaFgo/releases/tag/v2.0.68) 及 [MXU v1.13.10](https://github.com/xlxyvergil/MXU-scan_select-/blob/v1.13.10/src/types/specialTasks.ts)。共 39 个项目入口和 6 个可见内置入口。其中 37 项来自官方 MaaFgo，2 项来自增强版 Box。国服可选 38 个项目任务，日服可选 37 个。

| 分组 | 项目任务名 |
| --- | --- |
| 基础操作 | 登录、返回主界面、地图导航、种树、关闭游戏、截图 |
| 战斗与关卡 | 日常战斗、冠位戴冠战、迦勒底之门、直接bbc战斗、自动推主线（beta）、自动主线物语、自动幕间副本、挑战强化本、自动清free本、大活动、小活动、终章、芥雏子学姐连续代打、地狱的试炼 |
| 召唤与养成 | 每日1石、免费友情10连、常驻每日1抽、自动抽护符、技能升级、被动升级、强化从者、整理礼物盒、素材兑换、搓丸子 |
| 队伍与库存 | Chaldea 自动编队、自动补齐从者礼装（按照羁绊最大化）、构建个人从者礼装库、数据导入、国服Box练度扫描 |
| 配套工具 | 启动bbc、关闭bbc、BBC 配置转 Chaldea 本地队伍、打开编队与战斗编辑器 |

- 素材兑换从活动报酬页开始，按项目规则兑换全部有限物品。技能升级和被动升级先在游戏内选好从者，默认模式会尝试升满。可在选项中传 `{"从者技能强化模式":"custom","技能1等级":"8","技能2等级":"9","技能3等级":"10"}`。强化从者必须指定具体目标，手动选人可用 `{"强化从者-选择方式":"current","强化从者-当前从者目标等级":80}`。
- 作业引用限本实例 `config/Battle` 下的文件名。分享链接先经 `import_chaldea` 校验并另存。使用本地作业时不继承独立周回的补体、梦火、令咒及自动重启额度。需要严格场次、配队验证、资源预算或掉落停止的周回继续用 `battle`。项目队列不接受已由自动配队验证的专用作业。原生主线与强化本的自然 AP 模式仍为 `story`、`strengthening`。
- 关闭游戏不会连带关闭 BBC。外置 BBC 需要本安装的 `BBchannel/dist/BBchannel64/BBchannel.exe` 和配套文件。引擎只按注册的 ADB 设备连接，两个项目不得同时使用 BBC 的固定端口。端口或进程归属不明时停止，不接管手动启动的 BBC。转换任务只需要本机 BBC 配置。
- 内置 `__MXU_SLEEP__` 按秒等待，`__MXU_WAITUNTIL__` 使用本地时间 `target_time`，已过则等到次日。`__MXU_NOTIFY__` 用 `title` 和 `body` 在本机通知。隐藏的旧版 Webhook 不加入目录。
- `__MXU_LAUNCH__`、`__MXU_KILLPROC__` 的 `program` 只能选取本机 `config/MCP/host.json` 中由用户维护的 `programs` 别名。预设包含固定的 `path`、`args` 和可选的 `allowStop`。不能传入 shell、可执行路径或命令行参数。仅允许停止本实例当前服务启动且明确允许停止的进程。`self=true` 仅结束当前队列，保留双开服务。
- `__MXU_POWER__` 的 `action` 必须预先列在同一文件的 `power` 数组，默认不允许。执行前复核本机其他实例的任务、占用和相关进程，并持有其他设备的保护锁。结束自身或电脑操作只能放在最后。未写入任何程序或电源许可。

## 国服 BOX 周回

[使用说明](farm.md)涵盖计算组件、账号导入、指定敌人样本、模拟和实战。先用 `farm_quest` 核对来源，`farm_search` 搜索，`farm_status` 查询或 `farm_cancel` 取消。已收录的[冠位关卡](farm.md#冠位职阶)自动限定职阶，普通本可用 `options.grandClass` 手动指定。冠位本可传 `options.grandBondMode`，可选 `preset`、`auto`、`bond`、`np50`。若 `result.grand.verified` 为真，展示本人冠位、三槽、切换提示、打法和伤害。若为假，仅列职阶候选。

`result.previewOnly` 为真时展示 `executionBlocker`，不能调用 `farm_prepare`。可执行时，固定队从目标助战页开始，用 `farm_prepare` 返回的参数预检，冠位固定队满绊即停。需要换人时改从国服终端预检 `farm_rotate`，按关卡 ID 在 `jpEnemyHashes` 中指定已核对的样本。两者均需核对 `policy.apRequired` 和 `policy.stormPodsRequired`，按已确认的额度设 `options.maxStormPods`，默认 0。详见[冠位自动出击与轮换](farm.md#冠位自动出击与轮换)。

## 工坊编译

用 `search` 核对图鉴编号。调用 `write_plan` 时，成员的 slot 使用初始编队位 1～6，同名时用位置区分。示例只编排第一位从者和一次宝具，实际执行前需按关卡补齐队伍、技能、礼装和其他回合。

```json
{
  "questKey": null, "mysticCode": 210,
  "team": [{"slot": 1, "servant": 501900, "support": false,
            "level": null, "np": null, "ascension": null, "skills": null,
            "appends": null, "grand": null, "equips": null}],
  "turns": [{"turn": 1, "mode": "replace", "actions": [
    {"kind": "np", "actor": {"slot": 1, "name": null}}
  ]}]
}
```

1. `append` 追加同回合动作，`replace` 整回合替换。出卡前可以使用 `skill`、`master`、`swap` 或 `retire`。换人和退场后继续用初始编队位指定成员，编译器换算当前站位。技能的 enemy 沿用 Chaldea 从右到左的 1～3。出卡用 `np`、`card` 或 `auto`，普通卡 color 取 arts、buster 或 quick，actor 为 null 时允许任意成员。
2. 用 `workshop_state({})` 核对 unresolved 和队伍，必要时先修正或用 `optimize_bond` 补位。调用 `compile_workshop({})` 取得 `data`、`validation`、`warnings` 和 `skillChoices`。未指定御主礼装沿用新作业预设 210。核对特殊技能默认值，可用从 1 开始的 choice 编号重写相应回合。关卡参数用于校验出战限制，执行时仍须先定位到目标关卡。
3. 编译不写文件。检查成功后把 `data` 交给 `create_project` 或带版本的 `update_project`。用 `inspect_tactics({"name":"示例.json"})` 检查本机设置。编辑器的「检查与保存 → 本机额度与模板」可预览并确认新额度。MCP 不能授予额外额度。

## 原生流程

1. 用 `read_project` 按文件名读取 `data` 和 `hash`。也可先预览 BBC 或 Chaldea 导入，检查警告，再以 `validate` 校验完整 Chaldea 数据并保存。工坊草案通过 `compile_workshop` 编译。动态 BBC 作业可用 `export_bbc` 同时传入 data 和原始 sourceConfig，核对 [回写范围](native-tactics.md)。
2. 调用 `preview_job`。下面的国服单场示例禁用补体、令咒、梦火和重启，并显式开启宝具和礼装融合。用实际文件名和版本替换示例值。

```json
{
  "kind": "battle",
  "name": "示例.json",
  "hash": "由 read_project 返回",
  "options": {
    "count": 1,
    "automatic": false,
    "limits": {"refills": {}, "flameLimits": {}, "seals": 0, "disableRecovery": true}
  },
  "fusion": {"np": true, "equip": true}
}
```

3. 检查 `validation`、`effects`、`policy`、`requiredTemplates`、`blockers` 和目标设备。无阻断时才发放一次性 `planId`，有效期五分钟，每个服务最多保留最近 16 份。只有玩家要求实际执行时才调用 `start_job({"planId":"…"})`。重新检查作业、额度和配置，发生变化时重新预览。启动请求超时先查 `status`，避免重复消费。
4. 保存 `runId`。用 `status({})` 查看当前或最后一个任务，控制时传回同一 `runId`。暂停请求发出时 `pauseRequested` 为真，在战斗或活动循环真正暂停后 `progress.paused` 才为真。编队和库存只支持停止。恢复时重新观察。停止后等待 `stopped`，断开标准输入也会请求停止。
5. `progress.observedAgeSeconds` 是最近战斗画面的年龄，`evidenceAgeSeconds` 是最近条件采样的年龄。区分框架完成、实际结算场次 `progress.completed` 和 `stopReason`。用 `battle_state({"runId":"…","scene":"main_battle"})` 读主界面快照。核对 [读数时效和可见范围](battle-state.md)。服务不会接管桌面程序已在运行的战斗。

| kind | 起点和参数 |
| --- | --- |
| battle | 已定位同关周回入口。必填 name、hash。count 为 1～999，automatic 默认 false，手动核对仍可能调整站位。未指定编队的策略需要 useCurrentTeam=true |
| story、strengthening | 国服自然 AP [主线与强化本](guarded-story.md)。不传作业，count 默认 1。bondHandling 默认 box，会调整并保存当前游戏队伍。仅检查选 check，只换后排选 reserve |
| formation | 编队页。必填 name、hash，支持 autoEquip、substituteSupport，改完即停 |
| inventory | 主界面。scope 取 both、servants 或 equips，bondOnly 仅筛选羁绊礼装。完成后用 inventory 查询 |
| tower、ooku | 对应活动页。limit 必填，可传 name、hash 用于战斗，ooku 可选 skip。活动不继承同关周回消费额度 |
| chocolate | 兑换页。limit 按批次，side 取 female 或 male，ten 控制十连，skip 控制跳过 |
| mine | 挖矿页。limit 必填。选择 oneClick 或提供 items、bonuses 优先级。probe 允许额外消耗，resets 限制重置次数 |

`options.limits` 只能收紧[本地授权](native-tactics.md)，禁止增加消费上限。提供 refills 或 flameLimits 时整体替换对应映射，未列出者不可用。drops 可增加目标或降低停止门槛。SHA-256 绑定原始文件字节，编辑后需在本机重新核对额度。令咒仅限国服充能和回血。工具不提供任意节点、坐标、Shell 命令、写入授权文件或读取密钥的入口。

普通导入作业省略 `equip1` 时保留原礼装。要卸下第 3 位的旧礼装，在 `team.onFieldSvts[2]` 对应的自有非冠位从者上写入 `"maaEmptyEquip": true`，删除该成员的礼装要求，再开启自动换装。手动编队和关闭自动换装时只核验空槽。保存前或保存被拒时若提示 `formation_cost_exceeded`，按提示核对实际 COST、上限和未指定礼装的号位。

预检出现 `missing_np_retirement` 时，按实际退场者核对初始位置与当前前排位置。需要候补上场时，在下一回合技能之前添加 `retire`。例如初始 0 号位的鹤小姐换回前排 0 号位后退场，动作写作 `{"type":"retire","svt":0,"actor":{"initialSlot":0,"svtId":504600}}`。执行器不自动改写阵容。固定宝具顺序无法确认时会在点击第一张卡前停止。

`fusion` 的 `cards`、`np` 和 `equip` 只覆盖本次原生任务。国服[普通卡融合](card-fusion.md)和[宝具融合](np-fusion.md)使用随包素材，默认开启。单次关闭普通卡融合可传 `"fusion": {"cards": false}`，宝具融合使用 `np` 字段。长期关闭可在本机 `config/card_fusion.json` 或 `config/np_fusion.json` 写入 `{"enabled": false}`。日服不使用这两项融合。[礼装融合](equip-fusion.md)默认开启。活动图标清单见[活动模板约定](native-tactics.md)。预检检查模板文件、可解码性及纯色异常，识别率和画面适配仍需实机验收。

## 断线后的核对与恢复

原生任务和调度票据分别保留最近 128 条，数据库位于当前工程的 `config/MCP/history.sqlite3`。仅记录任务参数摘要、绑定摘要、最近状态采样和进度，不保存桌面令牌、启动计划、原始命令或截图。日志含本地作业名和队员信息，请勿公开上传。采样写入失败不会打断战斗，记录可能落后于实际操作。

1. 重连后先调 `status`，再调 `job_history({"limit":20})`。按 runId 查详情。列表中的 `unconfirmed` 表示没有确认终态，可能仍在另一进程运行，也可能进程已意外退出。排队中的计划不会跨会话执行。原生控制命令只作用于本服务的活动任务。
2. `battle_state({"runId":"…"})` 可回看归档采样，`archived=true` 的样本始终为旧数据。若仍处于原场，可在设备空闲时授权 `capture_battle({"runId":"…"})` 做[前排身份复核](battle-state.md)。不会点击或自动恢复操作。
3. **只有回到同关入口后**，由玩家核实本次任务实际已完成的场次和每项目标的累计掉落。随后使用 `preview_recovery({"runId":"…","confirmedCompleted":2,"confirmedDrops":{"ce5":1}})`，无目标时省略 confirmedDrops。仅支持本工程最新中断的同关周回，绑定的设备、区服和作业版本必须一致。记录为已完成、已达目标、额度失效、实际数小于历史记录或存在其他任务占用时均无法启动。
4. 恢复计划保留原编队模式，按确认数扣减剩余场次及掉落目标，禁用补体、令咒、梦火与应用重启。仍会消耗自然 AP。再次核对计划并取得玩家执行授权后使用 `start_job` 或多实例的 `enqueue_job`。新任务有独立 runId，`recoveryFrom` 指向原记录。一个中断任务只能下发一次恢复计划。

## 多实例调度

**共用程序，分开存档。** Windows 和 macOS 的原生 ADB 实例可以共用主工程的 `agent/`、任务、图鉴、OCR 模型和 Laplace 版本目录。各实例分别启动进程，配置、BOX、编队、授权、运行记录、截图和缓存均留在各自的实例目录。即使两个实例绑定同一个好友 ID，也各自维护 BOX。

1. 在主工程的 `Instances/` 下为每台设备建一个子目录，例如 `Instances/MP-FGO-1` 和 `Instances/MP-FGO-2`。在每个子目录里放一个空文件 `.shared-runtime` 和一个独立的 `config/` 目录。标记文件不需要写路径，也不需要软链接。
2. 在 Flutter「系统设置 → 实例与连接设置」中填入 `../Instances/MP-FGO-1` 和 `../Instances/MP-FGO-2`，分别绑定设备，最大并行数设为 2。这些路径相对于 `config/gui-instances.json`。如果清单在 `config/MCP/instances.json`，路径就用 `../../Instances/MP-FGO-1` 等。
3. 更新前等两台任务结束，退出控制台。更新一次主工程和所需的 Laplace 发布包，重新打开控制台即可。备份时保留整个 `Instances/`（包括隐藏标记）和控制台连接清单。不要将账号文件放进共享资源。

**独立安装**仍可用，适合配对 Windows MXU 桌面。下面是 `config/MCP/instances.json` 使用两个同版本完整工程的示例。已绑定的个人库存按[账号归属](box-ocr.md)读取。没有绑定设备的实例可离线管理工程。服务启动时读取清单并执行对应工程的 `agent/project_mcp.py`，只加载可信的本机路径。

```json
{
  "maxParallel": 2,
  "instances": [
    {"alias": "main", "root": "D:/MaaFgo-A", "layer": "cn",
     "adb": "D:/MuMu/adb.exe", "device": "127.0.0.1:16384"},
    {"alias": "alt", "root": "D:/MaaFgo-B", "layer": "cn",
     "adb": "D:/MuMu/adb.exe", "device": "127.0.0.1:16416"}
  ]
}
```

```powershell
python -B -X utf8 agent/project_mcp.py --instances config/MCP/instances.json --print-config codex
python -B -X utf8 agent/project_mcp.py --instances config/MCP/instances.json --print-config json
python -B -X utf8 agent/project_mcp.py --instances config/MCP/instances.json
```

- 支持 1～16 个工程，`maxParallel` 默认为 1。相对路径从清单所在目录解析。别名以小写英文字母开头，可含小写字母、数字和下划线，最长 31 个字符。ADB 可选 `capture` 和 `input`。macOS 仅在选择独立窗口控制时用 `window` 正整数代替 adb 和 device。
- 对 `emulator-数字` 可用 `"avd": "Pixel_7_API_36"` 绑定 Android 虚拟设备名（单设备命令行用 `--avd`）。示例名称需替换为 `adb -s 序列号 emu avd name` 返回的实际标识。原生任务启动、创建控制器与单帧采集会核对身份。ADB 配置还可设置 `"autoReconnect": true`，由 Flutter 控制台在空闲时重连。单独启动 MCP 服务不会自动轮询设备。
- 先用 `instances({})` 查看绑定，再用 `capabilities({"instance":"main"})` 查看单个实例。除全局查询外，每次调用都提供 `instance`。从项目读取到作业执行始终用同一个别名。各实例独立进程运行，原生任务在用户主目录的 `.maafgo-native-locks` 下对工程路径和设备标识加跨进程锁。新版本同时持有原临时目录锁以兼容同目录旧客户端。不同临时目录的客户端均须更新并重启后才能互斥。共享锁无法核实时会阻止启动。不要用多个不同序列号指向同一物理设备。第三方控制程序不会遵循这些锁。
- 先分别调用 `preview_job`，例如 `{"instance":"main","kind":"inventory","options":{"scope":"servants"}}`。核对目标、消耗与覆盖范围。玩家要求执行时，`start_job` 立即启动，容量不足会拒绝。显式调用 `enqueue_job({"instance":"main","planId":"…"})` 才会排队并在有名额时自动启动。每实例只允许一个待调度或在运行的原生任务。
- `queue_status({})` 返回 `queued`、`active`、`recent`。按提交顺序下发。预览的五分钟有效期包含等待时间，出队时子进程再次校验配置与作业。过期、撤销、校验失败不会重放。若通信中断导致启动结果为 `unknown`，保留并发名额，先核查设备。
- 未下发时用 `cancel_queued({"instance":"main","ticketId":"…"})`。已下发后用 `status({"instance":"main"})` 查任务，`pause`、`resume`、`stop` 都必须带该实例的 `runId`。暂停和清理期间仍占并发名额。本次会话在 queue_status 显示最近 64 条记录，historyWarnings 列出未能保存票据的实例。关闭服务会取消待调度计划并请求停止原生任务。重连后按实例查 job_history。
- 桌面配对使用独立实例，设 `"desktop":true`，不配置原生设备。别名 `main` 的配对环境变量是 `MAAFGO_MCP_MAIN_PID` 和 `MAAFGO_MCP_MAIN_TOKEN`。每个子进程仅继承自己的配对，禁止把令牌写入清单或工具参数。桌面运行仍由 MXU 的授权、确认与队列管理，不计入原生并发限制。桌面的 `instance_id` 是授权标签，和工程 `instance` 分开使用。

## 桌面流程

桌面任务复用 [玩家版桥接器](../agent/maafgo_mcp.py)。同一安装需含匹配的 MaaFgo.exe 和带「AI 助手」的 MXU。使用该客户端生成的配对环境配置启动增强服务。保留原有进程校验和确认窗口。源码目录和另一套安装不混用配对。没有配对时，用 `inspect_mxu_task({"instance_id":"offline"})` 查询公开定义，`preview_run` 同样传 offline 和 tasks。离线清单不能启动。用 `plan_mxu_tasks` 可生成工坊支持的任务导入文本。

在线时从 `get_context` 取得 instance_id，查实际目录和选项，`preview_run` 返回计划后核对顺序、风险和资源消耗。用户要求执行时才向 `start_run` 提交 plan_id 和唯一 request_id，重试复用同一 request_id。awaiting_confirmation 表示尚未执行。以 `get_run`、`stop_run` 跟踪对应 run_id。桌面与原生任务的计划和运行编号不能互换。

### 桌面授权与设备占用

Windows MXU v1.13.10 可在「设置 → AI 助手」授权一个标签页。普通双开继续使用原来的 `enhanced-instances.json`，不要在同一条记录中同时声明 ADB 和 desktop。使用配套的 `enhanced-desktop-instances.json` 时，仍由同一增强版入口启动，授权变量按别名分别传递。无需将令牌写入实例清单。未授权时只能离线查目录和预览。

桌面接口不返回设备地址。提交确认前必须核对 MXU 显示的设备与同目录原生清单中的设备相符。增强版从请求启动起为该工程和设备保留位置，桌面周回动作仍须取得实际执行锁。只有匹配的运行返回 succeeded、failed 或 stopped 才能正常释放预留。桌面运行每三秒核对一次。重连后可用同一个 `get_run` 核对结果。授权丢失或返回不明确时，预留会保留，不能把重启或超时当成任务结束。旧服务、外部控制器和直接启动的第三方任务可能不遵循这一机制。

[模块进度与验收范围](enhancement-status.md)
