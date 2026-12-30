# 原生动态战斗与作业控制

增强版默认开启[国服普通卡融合](card-fusion.md)、[国服宝具融合](np-fusion.md)和[礼装融合](equip-fusion.md)。以下功能由 MaaFgo 的 Python Agent 和 MaaFramework 执行。编辑器可视化配置随增强包提供。源码开发时先在根目录运行 `npm --prefix web/battle-editor ci` 和 `npm --prefix web/battle-editor run build`，再启动编辑器。

## 在编辑器里配置

1. 在「回合逻辑」或「检查与保存」打开「动态策略与模板」。按主回合数分配波次，配置首选手牌、条件技能、补刀和冠位规则。复制、移动或删除主回合时，相关策略跟随主回合。移动不会移动波次边界。
2. 检查模板清单、区服和校验结果，应用后保存作业。旧版额外回合与动态补刀不可混用。仅检查模板不代表实际页面能稳定识别。
3. 在已保存作业的「检查与保存」打开「本机额度与模板」，核对补体优先级、令咒、梦火、掉落与恢复设置。先预览，再在两分钟内确认一次。确认时同时检查作业和额度文件是否发生变化。另存为不继承原文件的资源额度。删除方案会保留原额度文件。如果该名称已有旧额度，请用其他名称新建并重新确认，防止同名同内容的作业重新启用历史额度。

## 迁移 BBC 作业

用本分支的编队编辑器导入预览，或通过下文的 `import_bbc` 传入 BBC JSON 对象。查看 `warnings` 和校验结果，特别核对礼装别名、好友标签和换人。使用新文件名保存后，以该文件运行原生自动战斗。旧版客户端和只理解 Chaldea 的编辑器可能丢掉下述扩展。

- `actions` 仍列出主回合。某些候选在固定预览中只展示首套或自动卡。条件技能、补刀、多套选卡和波次保存在 `delegate.maaTactics`。反向导出 BBC 时会拒绝丢失动态规则的转换。
- 导入器按 BBC 的十档星数换算暴击率，10 表示 100%。普通卡的纹章后缀对应本机模板名。技能 Start/End 块支持 NP、睡眠、手牌和反向判断，最多嵌套八层。内层块以 `{"when":条件,"steps":动作数组}` 放在外层 steps 中。外层未命中时跳过整个内层，命中时按执行顺序重新观察。未配对的 Start/End、无法识别的特殊菜单和不能唯一还原的退场会报错。
- 动态作业回写时，向 `export_bbc` 同时传 `data` 和原始 BBC 对象 `sourceConfig`。工具核对导入时保存的摘要，保留源文件中其余字段，可改写可表示的条件技能、补刀、候选卡、暴击门槛等。导出后重新导入，除来源与警告外对比整份作业。仅相同时才返回 `roundTripVerified=true`。若改变了固定动作、队伍、波次或加入 BBC 无法表达的规则，请保留 Chaldea 文件。再次回写需以新 BBC 重新导入。原始配置可能包含设备资料，应在本机处理。
- 冠位助战的普通和追加礼装每格最多 32 个候选。`maaSwapCE` 允许整组互换，羁绊格仍走效果筛选。`maaFriendOnly` 需要好友图标。`maaTags` 可保留最多 12 个本地标签，所有标签都要命中。自有 `grandSvt` 成员可设 `maaVerifyGrand: true`，用 `equip1/2/3.id` 分格检查已指定的礼装，不会修改游戏内冠位礼装预设。
- 六项别名来自本地模板比对，原名存在时优先用原名。映射结果是秩序善20羁绊→检查报告、灵衣20→至诚的一针、秩序女20→献给幸福的新娘、星20→异星之神、友情→迦勒底午餐时光、芙尔摩斯→名侦探芙尔摩斯。请按预览核实。

## 写一份原生策略

下例为两次攻击的 `delegate.maaTactics` 值。前两位是主、副冠位。首面最多等一回合，等牌时使用一次御主一技能。满足条件后，如果一号位 NP 不高于 79%，使用二号位一技能指向一号位。进入选卡后先考虑自定义行，再尝试弓阶规则。第一面残血时只使用补刀行，第二面确认后才进入第二个主回合。

```json
{
  "waves": [1, 1],
  "grand": {"class": "archer", "main": 1, "second": 2},
  "turns": [
    {
      "wait": {
        "when": {"cards": [{"slots": [[{"role": "main", "color": "B", "minCrit": 80}], [{}], [{}]]}]},
        "limit": 1,
        "controls": [[{"master": 1}]]
      },
      "blocks": [{"when": {"np": [[1, "<=", 79]]}, "steps": [{"skill": 4, "target": 1}]}],
      "cards": [{"slots": [[{"kind": "np", "role": "main"}], [{"role": "main"}], [{"role": "second"}, {}]]}],
      "mode": "grand"
    },
    {"mode": "grand"}
  ],
  "extra": [{"cards": [{"slots": [[{"color": "B"}, {}], [{}], [{}]]}]}, {}]
}
```

- `waves` 为每面的主回合数，总和须等于主攻击数。省略时按固定回合。只有攻击结算才增加面内计数。提前清面可跳过余下的主回合，若跳过换人、退场或影响后续菜单选项则停止。读数失败、总面数变化或倒退时停止。`borrowLast` 允许最后一面继续借用后续主回合。不能与 `maaExtraTurns` 混用。
- `wait` 在启动前判断，未满足时按等待次数取一组 `controls`，以普通卡过渡，超过上限即停。后排主冠位可设 `autoSwap: true`，使用换人服把非冠位中手牌最多的人换下，同票选最左侧。五张牌须有可靠归属。之后依次检查 `blocks`，最后执行该回合的固定动作。换人或退场后要注意固定动作绑定的初始身份。
- `when` 可含 `np`、`statuses`、`ready` 和 `cards`。各组共同满足，手牌行命中任一套即可。`invert` 反转已确定的判断，读数不足时停止。状态示例为 `[[2,"sleep",false]]`。宝具示例为 `[[1,"number",true]]`，可用 `number`（NP ≥ 100）、`gauge`（选卡页亮条）或 `card`（可用宝具卡）。只在规则要求时额外识别。
- 动作支持 `skill` 1～9、`master` 1～3、`enemy` 1～9、`swap` 如 `[1,4]`，以及国服 `spell` 的 `np` 和 `heal`。从者动作也可用 `{"member":4,"skill":1,"targetMember":1}`。位置从 1 开始。`member` 指初始成员，`slot` 和 `target` 指当前站位。绑定的成员已离场或在后排时跳过对应条件动作。
- 每行 `slots` 恰有三个位置，各位置列出候选。选项支持 `kind`（默认 face，另有 np 和 any）、`role`（main、second、grand）、`member`、`slot`、`color`（B/A/Q）、`minCrit`、`maxCrit` 和 `code`。可加 `chain`（same、BAQ、any）、`different`（两对相邻面卡是否要求不同归属）、`include`、`exclude` 与 `colorFirst`。找不到完整组合时，启用 `relaxCrit` 的回合会再放宽暴击条件，最终回退到可用宝具与原生补卡。条件判断本身不放宽。
- `mode: grand` 支持 saber、berserker、lancer、archer、rider、caster、assassin、extra。枪阶按副宝具群攻、主宝具单体排序。自定义行优先。其余回合可保留原生固定出卡。

## 作业级额度与掉落停止

只在原生同关周回使用。将本机设置保存为 `config/Tactics/projects/<作业文件名>.json`，例如作业为 `config/Battle/弓.json`，则配置文件名也为 `弓.json`。SHA-256 使用文件原始字节，可从 `read_project` 返回的 `hash` 获取。下面的示例关闭令咒、补体、梦火和重启，仅在一张五星礼装图标命中后停止。

```json
{
  "sha256": "换成作业的64位小写哈希",
  "refills": {"gold": 0, "silver": 0, "blue": 0, "copper": 0},
  "seals": 0,
  "flames": {},
  "flameLimits": {},
  "drops": {"ce5": 1}
}
```

- 本机权限独立于分享文件。每个顶层周回任务单独计数。未配置的旧作业沿用原入口设置。已绑定额度时，补体空表禁用全部补体，梦火只允许有目标且有正额度的号位。恢复预览一律关闭额外消耗。修改文件后重新核对授权。
- `refills` 按键的书写顺序逐种尝试，数字限制补体确认次数，游戏单次扣除数量可能不同。圣晶石必须显式列出 `colorful` 且有正额度。令咒上限为 0～3，不提供复活。补体和令咒会在点击前占用额度，确认丢失不补发。
- 需要保留库存时，同时配置 `"refills":{"gold":3}` 和 `"refillReserves":{"gold":100,"silver":100}`。示例仅授权最多 3 次金苹果。启用保护后，按金、银、青铜、赤铜的次序检查已授权的种类，禁止使用圣晶石或批量补体。每种正额度都须指定保留数。连续两帧持有量相同且高于底线、位置匹配、确认框明确为一个时才提交，读数不可靠时停机。MCP 只能收紧次数，无法下调库存底线。
- `flames` 按自有从者内部 ID 限制梦火目标等级 11～15，`flameLimits` 按号位限制本轮 0～5 次。桌面任务仍需启用相应号位。项目 MCP 仅在两个映射都已配置时打开有正额度的号位。以 `{"123":12}` 和 `{"4":1}` 为例，四号位只有从者 ID 123 在当前满绊且未到 12 级时才能用一次。仍执行原生羁绊停止和换人检查。
- `drops` 按可见图标数累计，连续两次识别一致才记一次。任一达到目标即停留在结算页。`ce5` 只查前两行，其余名称查可见奖励区。不会展开叠放数量或翻页。
- 可加 `"recovery":{"layer":"cn","launcher":true,"frozenSeconds":90}`。任务失败后才检查桌面或指定加载画面。卡死需连续 45～600 秒画面基本静止且模板持续命中。只允许一次对应区服的应用启动，保留任务中断状态供核对，避免重复出击或重复消费。

## 本机项目 MCP

### 实战检查与计数

- 指定助战的同关周回可以传 `options.supportRefreshInterval`，范围 1～999。每累计指定场数后，在下一次筛选前刷新助战，降低旧列表中支援失效的概率。刷新后仍按原条件筛选。遇到“该支援角色不存在”时核对当前页面和实际击破数，不盲目重放。
- 已在国服地图确认 M·光谱 追忆战α 120★★★ 40 AP 为上次执行关卡时，可传 `options.spectrumAlpha=true`。需手动核对当前队伍，指定冠位助战并开启 `stopOnBondMax`。首次点击只认同一行的上次执行标记、追忆战标题和 40 AP，不跳转其他任务。后续连续出击沿用同一关卡。地图布局或全服击破状态变化时先停单复核。
- 国服冠位好友筛选需要本机 `config/Tactics/support/friend.png`，使用 1280×720 助战列表中该行右下方约 55×51 的绿色握手图标。自定义助战节点可设置 `cn_grand_friend_only=true`。缺失标记时继续查找，禁止随机兜底和 NPC 替代。普通助战的既有好友标签位置不同。
- `spectrumAlpha` 默认禁补体，每次只允许为已核对库存的一种金、银或铜苹果指定批次上限，至少保留 100。禁止自动重启、令咒、自动梦火和通用仓库清理。自定义原生多次入口通过 `raid_qp_guard=true` 启用相同的额度检查和结算双帧检查。持有 QP 达 98 亿、两帧冲突或没有可靠读数时保留结算页。核实 `stopReason`、`raidQP`、`raidQPGain` 和实例目录 `debug/raid-loot` 的实际画面再处理。识别故障时禁止重放本批。
- 同关满绊检测覆盖所有位置时，可通过 `review_obscured_bond_cap` 在升级遮挡 MAX 且不能确认低于 10 级时保留结算现场。MCP 的六槽满绊停止已启用该检查。

- `preview_job` 的 battle 选项可传 `"stopOnBondMax":true`，启用六槽羁绊结算检测。明确的满绊结算计入 completed，当场停留在结算页。核对 stopReason 和实际击破数，不能凭框架的 completed 状态推算全队列完成。
- 原生多次入口的 `attach.verify_party_each_battle` 为 true 时，在同一原生任务与累计资源上限内逐场返回同关入口，重新经过助战与确认页。适用于游戏连续出击会跳过队伍确认的情况。未开启时继续使用游戏原有的连续出击。
- 国服三号位助战梅林需要强化技能复核时，在原生助战节点指定梅林、开启 `attach.require_merlin_plus` 并关闭随机兜底。在「编队身份-采集」和「进本-实际点击队伍确认」之间插入自定义动作 `verify_merlin_support_plus`，失败后继为空。助战列表双帧核对二技能强化标志和 10 级，编队确认页再核对三号位的助战标记、同一头像和主动技能等级。每场重新核对，证据不足时停止出击。无需参考图或打开详情页。
- `replace_bond_reserve_once` 与 `use_bond_flame_once` 是独立队伍页操作，要求短期、本机、绑定作业版本的单次授权，不从分享作业或 MCP 接收消费权限。只供独立控制器使用，已持有工程锁的调用方不能重复加锁。仅在固定作业无换人或退场时支持更换第 4 位，已有动作绑定的成员不可换。允许已开放羁绊上限的候选时必须指定正数 minNext 并核对实际余量。使用普通 MCP 编队任务改后排时，可另存保留原礼装的副本，关闭 autoEquip 与 substituteSupport，并在出击前核对实际成员和羁绊。库存中多个同名个体无法区分时，自动选人会停止。
- `external_busy` 表示另一原生服务占用工程或设备，`lock_unavailable` 表示无法检查锁。旧任务终态仍保留自己的状态，另查 busyReason。外部 MXU 不使用这些原生锁，若该设备还有桌面控制器，需要另外检查它的运行状态。

[AI Agent 接入指南](agent-mcp.md)列出完整接口和配置生成命令。下表保留原有作业工具的用法。新调用建议使用 `preview_job` 预览，再以一次性 `planId` 调用 `start_job`。

从工程根目录运行。需要能导入本版本 MaaFramework 和项目依赖的 Python。默认不连接设备。以下两条命令分别用于离线管理和指定设备的原生执行，启动其一即可。

```powershell
python -B -X utf8 agent/project_mcp.py
python -B -X utf8 agent/project_mcp.py --adb "本机的adb.exe路径" --device "本机设备序列号" --layer cn
```

这是独立的 stdio 服务，MCP 客户端以子进程方式启动它。仅支持 `cn` 和 `jp`。原有配对版 MCP 的令牌、命名管道和工具不变。项目服务不暴露任意命令、坐标点击或任意任务入口。

| 工具 | 参数和用途 |
| --- | --- |
| `projects`、`read_project` | 列表或按 `name` 读已保存文件、哈希和当前生效的本地配置 |
| `catalog`、`import_bbc` | 按 `query` 搜索资料，或传入 `config` 对象获得导入预览 |
| `validate`、`autofill` | 传入 `data` 校验。补全可附 `options`，依赖本机库存，返回预览 |
| `bond_forecast` | 传入编队 `data` 或已保存作业 `name`，另传 `options.bondBase`。按当前阵容预估个人与全队羁绊，详见[羁绊预估](bond-forecast.md) |
| `create_project` | 传入 `name` 和 `data`，校验后新建，不覆盖同名文件 |
| `start` | 必填 `name`、`hash`，可选 `count` 1～999、`automatic`，默认一次、手动编队。运行前核对本机额度与当前关卡 |
| `status` | 返回任务、场次、已结算回合、策略索引、当前可见状态及按需采样的条件证据。保留最近一次读值，不保证为当前帧。平均时间单位为秒 |
| `pause`、`resume`、`stop` | 暂停在战斗主循环下一次观察时生效。恢复时重新截图。停止向 MaaFramework 发送停止请求 |

截图和输入方式可分别设置。例如附加 `--capture EmulatorExtras --input AdbShell` 可在检测到模拟器增强通道时使用增强截图及 ADB 点击。程序要求明确地址唯一匹配且两项能力均受支持。完整选项见 `--help`。macOS 上可单独使用 `--mac-window 窗口ID` 选择 MaaFramework 窗口控制器，不能与 ADB 或应用重启合用。

每个进程只运行一个任务。请先在游戏内定位到适用的原生周回起点。服务不会自行选择账号或导航到任意关卡。设备由本机启动参数指定。不得同时用桌面任务和项目服务操作同一个模拟器。

## 本机模板与活动

模板放在 `config/Tactics/`。除带尺寸信息的 BBC 助战标签外，使用本机 1280×720 画面裁出的非纯色 PNG，保留稳定特征，排除动态文字和背景。更改模板后重启 Agent。此提交不含游戏图像。需要某个模板时，文件缺失会中止对应操作。

| 子目录 | 需要的模板 |
| --- | --- |
| `support` | 好友标记 `friend.png` 和带 `W…H…DXL…DXR…DYT…DYB…CON…` 坐标与置信度的 BBC 标签原文件 |
| `grand` | 自有冠位礼装按 ID 命名的缩略图，例如 `123.png` |
| `codes`、`status` | 指令纹章和从者状态，文件名为标签加 `.png`，例如 `sleep.png` |
| `drops`、`recovery` | 掉落目标名加 `.png`，以及 `cn-launcher.png`、`cn-frozen.png`，日服改用 jp 前缀 |

活动节点定义在 [原生活动工具.json](../assets/resource/base/pipeline/原生活动工具.json)。在 MaaFramework 调用对应节点，用该节点的 `attach` 指定选项。进入对应活动页再启动。所有模式均需设置 `limit`（1～999），并在 `events/<模式>/` 下提供 `end.png` 和以下相应图标。每个名称对应一个同名 PNG 文件。目标需连续两帧一致，45 秒未确认下一步则停止。

| 节点与目录 | 行为与所需模板 |
| --- | --- |
| 原生活动-爬塔 / tower | floor、autoParty、accept、go、battle。游戏内自动编队后进入原生战斗，结算后等待下一层 |
| 原生活动-大奥 / ooku | next、path、go、battle、repeat。识别到可重复关卡时停止。`skip` 可开启剧情跳过，需 skip 和 skipConfirm |
| 原生活动-巧克力 / chocolate | 设置 `side` 为 female 或 male，提供对应的按钮和带 Selected 后缀的选中图标，以及 random、exchange、result、full、insufficient。开启 `ten` 需 ten 和 tenSelected。开启 `skip` 需 skip 和 skipConfirm。次数按批次计算 |
| 原生活动-挖矿 / mine | board、result、insufficient。一键方式设 `oneClick` 为 true，需 collect 和 confirm。筛选方式设为 false，并填写按优先级排列的 `items` 素材名或 `bonuses` 交点奖励名，提供对应图标。交点识别另需 shovel、hammer、pickaxe。`probe` 默认关闭，开启后允许额外消耗工具探测遮挡格。`resets` 默认 0，启用后需 reset 和 resetConfirm |

爬塔和大奥均可附 `project` 指定本机作业文件名，否则走原生通用战斗。地图识别只处理上表所列画面。未覆盖的分支、限制编队、特殊剧情或未识别弹窗需人工处理。

## 验证边界

本地执行过 BBC 导入与原生计划生成、模拟波次和技能回放、合成图标识别、国日服资源加载，以及真实 MaaFramework 配合空白画面控制器的启动、状态和停止测试。没有连接游戏实战。NP 区域、亮条、睡眠、好友、冠位三格、令咒确认、五星礼装和活动模板都需要对应版本的实机检验。状态查询不推测敌人精确 HP 或完整 Buff。增强通道和 macOS 窗口仅做了模拟分派测试，没有在对应设备上检验连接和输入。
