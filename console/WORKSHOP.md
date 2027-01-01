# Flutter 编队工坊迁移核对表

双击根目录的「打开编队编辑器.cmd」，或从增强控制台左侧进入「编队工坊」。普通启动和这些操作都在 Flutter 中完成。需要公网资料时，由本机服务按操作查询，窗口保持在原处。

下表按旧版 web/battle-editor/src 下的界面文件列出对应入口，供后续逐项验收。旧文件名省略 .tsx。入口对应关系与实际测试范围分开记录。

| Flutter 入口 | 能做什么 | 对应旧组件 |
| --- | --- | --- |
| 工坊标题栏、更多操作、工坊偏好 | 新建、重命名、撤销、重做、检查、编辑 JSON、切换外观和资源语言、自动草稿 | main、App、EditorModal、editorDialogs、EditorError |
| 方案库、打开方案、恢复草稿 | 检索、排序、收藏、按版本另存或覆盖、恢复、带备份删除 | BattleLibrary、LocalBattleImport、BattleSaveDialog |
| 编队配置 | 前后排、从者与主礼装分别拖动、交换站位、御主礼装、COST、成员要求 | PartyCard、PartyCostPanel、Avatar、BattleMemberName、MemberSettings |
| 从者图鉴、高级筛选 | 持有、职阶、星级、阵营、属性、宝具、条件形态、羁绊范围、技能与宝具版本 | ServantBrowser、ServantClassButtons、ServantPickerButton、ServantFormPicker、AdvancedServantFilters |
| 礼装图鉴、练度与礼装、助战礼装扩展 | 类型、来源、属性、初始 NP、费用、满破效果、条件效果、识别模板、候选顺序和冠位羁绊要求、本地 ZIP | AdvancedEquipFilters、EquipCatalogDetails、EquipCandidateEditor、GrandBondEffectControl、SupportCEInstall、SupportCEInstallDialog |
| 回合逻辑 | 主回合和补刀的增删、复制、移动，技能、换人、退场、目标、特殊选项、出卡重排、改色、卡面预览 | TurnSidebar、BattleStage、ActionQueue、AttackCardGroup、EnemyTargetField、SpecialSkillOptions、NPCardPreview |
| 补牌策略、动态策略、工坊工具 | 优先从者、开局等牌、波次、冠位、条件动作组、手牌、状态与就绪判断、纹章、暴击、令咒、模板检查和本机额度 | GlobalAdvancedStrategy、PreferredAttackerControl、TacticsDialog、TacticsRules |
| 导入与分享、作战总览 | JSON、BBC、Chaldea、截图核对、一图流导入和 PNG 导出、复制图片、离线方案文本、原文副本 | ImportDialog、ShareImageExport、BattleSummary、SummaryPortrait |
| 羁绊规划 | 补位与排除、收益明细、上限与溢出、礼装及形态查询、满绊或绊 9 轮换、替补换序和名单导入导出 | BondOptimizer、BondSlotExclusions、BondBreakdown、BondLookup、BondRotation、RotationQueue |
| 组队助手、个人 BOX | 数据导入预览、模拟器导入任务配置、练度修正、快照明细、周常剩余量、关卡、主攻手、试算、预检参数 | BoxPanel、BoxImport、SnapshotDetails、WeeklyPlan、FarmAutomation |
| 组队助手、AI 视觉兜底 | 冠位、终章、活动分享，按关卡和 BOX 匹配，登记练度，流式对话、选择题、替换建议、检查和应用方案、复制任务建议、测试并保存视觉设置 | CommonTeamsDialog、AiTeamPanel、AiTeamBB、VisionDialog |

## 手动编排一场战斗

1. 在「编队工坊 → 编队」选好成员、助战和御主礼装，进入「回合逻辑」添加第 1 回合。未编排回合时使用通用自动战斗。
2. 在前排或御主头像下按顺序点技能。自用和全体技能可直接加入，单体技能点目标头像。换人时选好换出和换入两位，再点「确认换人」。取消不会写入。打勾表示本回合已编排过该技能，不代表实战冷却完毕。
3. 点宝具会填入第一个自动补牌位。点指定卡位，可按从者选宝具或红、蓝、绿卡，也可以选「任意从者」。划线表示这张卡已用过或牌组中没有该颜色。技能改变卡色时可展开「技能改色」指定原牌组位置。
4. 点动作可改目标，选「添加动作」还可标记退场。改动换人顺序后，请重新核对提示站位变化的技能和出卡。确认打法后保存方案，选用方案不会直接出击。

## 本地数据和确认

- 每个实例对应自己的工坊服务，通过标准输入输出通信。公开资料查询使用单独的子进程。工坊不使用 WebView，不启动 HTTP 服务。旧编辑器带参数的服务命令仍供已有集成使用。
- 本机偏好写入当前实例的 config/BattleEditor/flutter-preferences.json。工坊草稿与方案沿用原目录。方案变更后需重新核对本机资源额度，删除时保留备份及原授权文件，禁止直接重建仍绑定旧额度的同名方案。
- 账号导入只读取主动选择、拖入或粘贴的资料。扫描配置、周常参数和 AI 任务配置的复制操作不会启动游戏。启用视觉兜底或发送对话前，请核对连接、费用与数据范围。
- 旧页面使用的网页地址栏、站点会话、浏览器关闭提示和网页样式不再作为功能入口。AI 回复用 Flutter 消息列表显示。卡面、导出图片和明细布局使用原生控件重新排版。

## 回归与手动验收

在 console 目录执行 `flutter analyze`、`flutter test`、`python -B -X utf8 -m unittest discover -s test -p "test_*.py"`。完整的图片协议测试需要桌面版 Python 的 OpenCV 和 Pillow。

- 自动测试覆盖方案、草稿、特殊技能顺序、羁绊条件、出卡、AI 增量编辑、图片校正、额度确认、删除冲突、实例切换和不同窗口宽度。额外的本机构建验证用示例和空白方案分别导出 PNG，再用原识别器恢复并比较 JSON。
- 对真实账号的写入、消耗资源的执行、外部 AI 计费调用、远程视觉服务、活动分享站点可用性及操作系统剪贴板和文件拖放仍需按实际环境验收。其他平台仍需对应宿主和服务适配。
