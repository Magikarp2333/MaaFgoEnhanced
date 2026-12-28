# Maa 增强 · 战斗状态与身份

[统一 MCP](agent-mcp.md) 提供两种观察方式。战斗动作始终由原生 MaaFgo 负责。两种工具都只返回结构化数据，不通过 MCP 发送截图。

| 场景 | 调用 | 结果 |
| --- | --- | --- |
| 原生作业正在运行或刚结束 | `battle_state({"runId":"…"})` | 最近一次原生战斗循环的观察，不连接设备。未进入战斗时 `available=false` |
| 查看本场最后一个主界面或选卡画面 | `battle_state({"runId":"…","scene":"main_battle","maxAgeSeconds":5})` | 可指定 `latest`、`main_battle`、`command_selection`。旧场景明确标为 `stale` |
| 空闲设备上的游戏已进入战斗 | `capture_battle({})` | 经玩家允许，连接已绑定的设备，采集一帧。不会点击、展开技能菜单、接管战斗或改写任务记录。首次载入头像索引可能耗时十几秒 |
| 服务断线或外部操作后核验原场成员 | `capture_battle({"runId":"…"})` | 只读采集新帧，核对本工程最后一次原生运行的检查点，查看 `recovery.restored` 和 `recovery.reason` |

多实例模式在上述参数里加入 `"instance":"main"`。任务运行时即使已暂停也只读 `battle_state`。独立采样与原生作业共用工程锁和设备锁，重复独立采样不沿用上一次的身份。桌面 MXU 的运行编号不能用于 `battle_state`。

## 恢复前排身份

从 `job_history` 查找最近的原生战斗。工程、设备、区服或最新运行编号不一致时拒绝读取设备。只接受 15 分钟内的非终局战斗检查点。新采样必须是 30 秒内的战斗主界面。三名实时头像、同名助战角标、波次、回合及敌我数值等证据必须一致。战场发生改变、遮挡或证据不足会保留新帧身份并说明原因。画面一致依然不能证明物理账号相同，请勿把设备地址复用于其他账号。

成功时沿用原 battleId 和三名已复核前排的 memberId，标记 `identitySource=checkpoint_verified`。不会恢复隐藏后排、旧技能状态或执行游标。返回的 `actionsResumed` 始终为 false。继续剩余场次见[中断周回恢复](agent-mcp.md#断线后的核对与恢复)。

## 读数约定

1. 先核对 `runId`、`status`、`battleResult`。战斗循环在主观察点采样。技能动画中、等待结算时或暂停后不会连续刷新。每场开始时清空上场观察。战术规则预读的临时手牌不会当作最新主循环画面。
2. 查看 `available`、`latest`、`ageSeconds` 和 `stale`。当读数超过默认 10 秒、已不是最新场景、战斗已结束、任务未运行或尚无采样时，`stale=true`。可把 `maxAgeSeconds` 设为 0～86400。过期读数仍可用于复盘。独立采样返回 `source=single_frame` 和采样年龄。
3. 查看 `sample.state.scene` 和 `sample.samplingErrors`，按需读取下表字段。一次只返回同一观察点的数据。未读到或证据冲突时相应字段为 `null`，列表可能缺少被遮挡的位置。读取槽位要用 `slot`，不能依赖数组下标。数字 0 是有效读数。
4. `sample.observedAt` 为观察时刻的 Unix 秒数，`samplingMs` 为补充识别耗时。作业中的 `settledTurns` 是已结算回合数，`planIndex` 从 0 开始，`wave` 是战术游标。画面显示的回合和波次取 `hud.turn` 和 `hud.wave`。独立采样没有作业游标。

| sample 下的字段 | 用法 |
| --- | --- |
| `identity` | [同名身份追踪](card-fusion.md)。先按 `battleId` 分场，再以 `memberId` 跟踪独立成员。用 `members[].currentSlot` 关联当前面板，`faceCards` 和 `npCards` 关联本帧卡牌。冲突时查看 `conflict` |
| `hud` | 数字面板，含当前和总波次、回合、剩余敌数、暴击星数、目标槽位。查看 `sources` 和 `unknownFields` 了解识别依据与未知项 |
| `hud.servants` | 每个可见前排的 `hp`、`npPercent`、三个技能的 `index`、`available` 与 `cooldown`。御主技能见 `hud.masterSkills`。收起时未知。技能使用限制仍由实际游戏与执行器判断 |
| `hud.enemies` | 画面上的敌人槽位、HP、选中标记和布局。常规单排或双排下排为 1～3，双排上排为 4～6。奥尔加玛丽角 L、角 R、本体为 7、8、9。宽血条有明确“剩余”标签时才报告 `secondaryRemaining` |
| `icons.enemies` | 充能 `charge.current`、`maximum` 和证据分。标准单排的 `breakBars.visible` 只计可见的紫蓝标记，最多两个 |
| `icons.servants`、`icons.enemies` | `statuses` 记录主界面可见的图标、行列、来源和匹配分。选卡时跳过状态图标 |
| `state` | 原生回合观察，含场景置信度、面卡 `cards`、宝具 `np_cards`、封印、归属、可见暴击率和 `unknown_fields`。原生决策可跳过部分敌人和技能检测，面板读数优先取 `hud`。计划假定可用、未读冷却和未命中冷却模板均不作为技能可用证据 |

面板只在本场、同一区服、同一界面且数值区域逐字节相同时复用成功读数。技能、身份、敌人的选中状态和动作校验不会使用该缓存。国服普通单排优先核对血条和剩余人数，歧义保留原文字识别。[查看回放结果和断线处理条件](local-recognition-replay.md#战斗面板与技能等待)。

## 可见状态的边界

内建图形区分攻击提升剑形 `attack_up`、剑形减号 `sword_minus`、一般上箭头 `up_arrow` 与下箭头 `down_arrow`。几何标记不保证具体效果。可把本机 1280×720 画面的图标居中裁成宽高各 9～32 像素的 PNG，放到 `config/Tactics/status/名称.png`。遵循[战术模板命名](native-tactics.md)，按文件名排序检查前 32 个 PNG，修改后重启服务。模板命中采用文件名，匹配分代表视觉相似度。同一图标存在多个相近候选时不强行确定效果。

`visibleIcons` 是该角色当前同名图标的可见数量，不能直接作为层数。只有图标格内确实显示数字且有本地数字模板时才读取 `stacks` 和 `remainingTurns`。每个数字的匹配分和来源在 `valueEvidence`，证据不足返回 null。不会从经过的回合数自动倒推持续时间。

在 `config/Tactics/status-values.json` 中为具体图标配置读数。示例只演示格式，按实测位置替换坐标和模板。size 为我方 25、敌方常规 22 或双排 18。box 是相对格子左上角的 x、y、宽、高，整框须落在本格内。示例需要 `config/Tactics/status-values/层数2.png` 和 `剩余3.png`，尺寸分别为 9×10。为不同读数分别提供小图。用 `status_templates({})` 查看加载、忽略和配置错误。

```json
{
  "示例效果": {
    "size": 25,
    "stacks": {"box": [0, 0, 9, 10], "templates": {"2": "层数2"}},
    "remainingTurns": {"box": [16, 0, 9, 10], "templates": {"3": "剩余3"}}
  }
}
```

菜单内详情、隐藏效果、完整层数、剩余持续回合以及遮挡的数字都可能无法确认。空状态列表或缺少某个标签不证明效果不存在。NP 百分比与宝具是否可点分别读取。数值和图标快照供查询，不能替代原生动作前的复核或资源额度检查。

## 离线验收

运行 `python -B -X utf8 tools/evaluate_battle_state.py --manifest labels.json --output report.json --strict`。清单中的图片相对清单文件定位。仅标注确知的真值，校准图用 calibration，独立验收用 independent。相同像素不能重复入组。报告分别列出正确、错判、未知、耗时和采样错误。示例只在源码根目录存放清单时可直接引用测试图。

```json
{"version":1,"samples":[{"id":"cn-main","image":"tests/fixtures/battle_preset_fallback_cn/main_after_cancel.png","layer":"cn","split":"calibration","expected":{"state.scene":"main_battle","hud.turn":1,"hud.servants[slot=1].hp":14806,"hud.enemies[slot=3].hp":576919}}]}
```

- 真实 MaaFramework 配合内存控制器验证国服和日服主界面、双排、冠位、奥尔加玛丽部位。国服样本读出三名前排 HP 和 NP、目标 3、敌方 HP 576919 和 0/4 充能。日服样本验证 9 个技能冷却。单次采样和原生进度读取均未触发游戏输入。
- 35 张历史国服选卡图中，NP 105/105、我方 HP 84/105、波次 35/35、回合 25/35、剩余敌数 31/35、暴击星 34/35、唯一目标 27/35 有读数。60 个实际敌槽中定位 58 个，48 个充能读数与画面相符，10 个未知，2 个未定位。8 张有可见紫蓝标记的单排画面读数与画面相符。
- 这些截图参与过调试。非空率只统计能否读出数值，OCR 仍可能误读。更多区服、遮挡、宽屏、多种活动 UI 和长时间运行需要独立实机验证。
