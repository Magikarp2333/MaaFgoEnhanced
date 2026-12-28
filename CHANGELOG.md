# 相对上游的变化

[返回首页](README.md) · [功能适用范围](FEATURES.md) · [审阅顺序](UPSTREAM.md)

本次比较基于 [MaaFgo 596fc900](https://github.com/xlxyvergil/MaaFgo/commit/596fc900ffd46eb8e7305d6cd9cb54a828655adb)。下文记录这份源码预览中影响维护和使用的改动。上游已有能力单独列出。

## 先核对与近期上游改动的兼容

| 上游已有行为 | 预览版中的位置 | 相关回归 |
| --- | --- | --- |
| [#453](https://github.com/xlxyvergil/MaaFgo/pull/453) 支持 TXT 登录响应及 Gzip 自动解压 | [capture_inventory.py](agent/battle_editor/capture_inventory.py) 共用有大小上限的解码，保留转义 Base64 导入，补充账号归属检查 | [格式与上限](tests/test_battle_editor_capture_inventory.py) · [失败后保持原库存](tests/test_battle_editor_inventory_import.py) |
| [#458](https://github.com/xlxyvergil/MaaFgo/pull/458) 的三色链顺序和变色宝具补牌 | [scoring.py](agent/modules/battle/scoring.py) 保留默认权重下的位置评分，启用同色或三色策略时优先取实测宝具颜色 | [高级策略](tests/test_battle_native_card_strategy.py) |
| 连续出击首次跳过编队页时的备用号位 | [chaldea_roster.py](agent/battle/data/chaldea_roster.py) 保持前排和后备各三格。[结算入口](agent/custom/bond_stop_action.py)区分实测编队和方案推断 | [连续编队](tests/component/test_continuous_formation.py) · [号位核对](tests/test_bond_stop.py) |
| 助战礼装边缘匹配、方案库删除与草稿切换 | [助战动作](agent/custom/support_action.py) 保留边缘裁剪检查。编辑器保留删除前备份、内容版本检查和草稿标识 | [礼装匹配](tests/test_support_ce_matching.py) · [方案库](tests/test_battle_editor_library.py) |

## 提取与复用

- 把 14 个业务模块与账号、库存、截图、锁、额度、任务注册和调度服务分开。[模块清单](docs/module-foundations.md)给出规则位置和对应执行入口。
- 保留传统导入路径和原生动作名。例如 [RuleDecider](agent/battle/core/decider.py) 负责适配日志，选牌和回合判断转到 [battle](agent/modules/battle)。
- 编辑器和 MCP 复用工坊的技能选项、作业校验与草稿合并。BBC 转换在可表达的范围内做往返校验。

## 会改变运行结果的地方

- **战斗和识别**　国服补充普通卡与宝具融合，处理同名助战、遮挡、封印和有限重拍。补充敌我状态快照、识别来源及未知字段原因。
- **羁绊和编队**　满绊停止启用时，升级后在同场复核。补充同名个体核验、出击前满绊处理、礼装清空标记和固定阵容收益预估。
- **个人 BOX**　增加好友 ID 绑定、分项扫描、续传、既有文件预览与补缺。Windows 工坊可接收外置工具本次另存的 JSON。未引入内置账号密码登录界面。
- **任务中断**　区分实际结算场数与后续中断。补充体力不足、仓库已满、掉落和 QP 上限的处理。跨进程占用或关键证据不明时保留现场。
- **工坊和队列**　增加动态战术配置、作业限额、原生任务预览与回执、多实例调度。新增有限场景的国服 BOX 配队和两次回放核对。

## 预览整理时修正的兼容问题

上游删除方案后，保留在本机的独立额度文件可能与同名同内容的新作业再次匹配。现在[存储层](agent/battle_editor/storage.py)在新建时检查同名额度文件，遇到旧额度会中止并提示换名。旧额度文件和删除前备份都保留。另存为新名称需要重新确认额度。[回归用例](tests/test_tactics_settings.py)覆盖相同内容、不同内容和换名新建。

## 构建与迁移

编辑器优先使用 `web/battle-editor/dist`，未构建时回退到仓库自带页面。预览不提交重建的静态包。需查看新界面时请先[构建前端](TESTING.md)。首次接续旧个人库存前请确认归属。已绑定的国服库存路径随账号变化，任务文件和本地额度仍按安装目录管理。
