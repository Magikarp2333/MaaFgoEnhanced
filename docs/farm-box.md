# 国服自动周回的 BOX

国服已绑定时，下文的路径均相对于[当前账号的数据目录](box-ocr.md)。未绑定时以工程为根目录，请为各账号分别准备独立工程。搜索读取 `config/Farm/CN/box.json` 和同目录的可选 `overrides.json`。没有 `box.json` 时，读取 `config/Inventory` 里已完成扫描的持有记录和工坊登记的宝具、技能等级。扫描结果通常没有实际等级、追加技能、御主礼装或助战，需要补充。区服冲突会报错。JP 目录只预留数据格式，不能启动日服自动规划。

## 从本机资料导入

Windows 和 macOS 可直接在「个人 BOX → 导入 Chaldea BOX」预览用户备份，并在[养成规划](data-import.md#chaldea-备份与养成规划)中查看从者、礼装、库存和目标。只有未绑定的独立实例才会提供「同时更新自动配队 BOX」，默认关闭。勾选并再次确认后，程序先将已有的 `box.json` 备份到同目录的 `box.before-chaldea-*.json`，再写入当前持有值。同名重复个体仅在规划中保留。之前的扫描和 `overrides.json` 仍会参与配队，请核对是否属于同一账号。

### 命令行导入战斗 BOX

已绑定好友 ID 的工程请优先从[工坊数据导入](data-import.md)更新。命令行写入时也要核对同一好友 ID，普通 Chaldea 备份和手写 BOX 缺少该证据，不能直接导入绑定库。列出账号和试算不会写入，也不代表通过了写入时的归属核验。

以下 Chaldea 示例适用于**未绑定的独立工程**。在项目根目录执行。多账号 Chaldea 备份先用 `--list` 查看从 0 开始的账号序号、区服和记录条数。将示例路径和序号替换为自己的值。

```powershell
python tools/import_farm_box.py 'D:\Chaldea\userdata\user\userdata.json' --list
python tools/import_farm_box.py 'D:\Chaldea\userdata\user\userdata.json' --user-index 1 --dry-run
python tools/import_farm_box.py 'D:\Chaldea\userdata\user\userdata.json' --user-index 1
```

单个 Chaldea 账号、已有的单次完整登录响应 `toplogin.json` 或下方格式的 JSON 可省略 `--user-index`。默认只创建新文件，更新同一账号时加 `--replace`。用 `--project 'D:\MaaFgo'` 可指定输出工程。更新不会删除本机覆盖文件，请检查旧的覆盖值是否仍然适用。

- 导入仅保留战斗和羁绊字段，不保存账号标识、登录凭证或原始响应。不要上传原文件或提交个人配置。
- Chaldea 读取 `cur.favorite` 标记的当前持有和 `status=2` 的礼装。按图鉴编号换算成游戏内部 ID。规划档可能含保管室成员，核实能在编队页选中。
- 手动规划档的双芙芙 1000 和三星以下（含三星）五宝可能来自 Chaldea 的默认设置。无账号导入历史时分别按 0 和一宝试算，程序给出提示。存在导入历史时保留当前栏的明确值。账号导入历史无法证明当前数据准确，请一并核对活动赠送从者的宝具等级。用覆盖文件填写已确认的实际值。
- 无实际等级时，常规从者按上一阶段等级上限估算，已喂圣杯者至多取自然满级。无法推断时暂按 1 级计算。所有推算列入 `uncertain`。未确认技能按 0 处理，缺少突破状态的礼装按未满破计。手动补齐后重新规划。
- 登录快照只读取手持卡片。已识别的重复自有从者不参与配队。相同礼装优先取满破，满破条件相同按最低等级计算，同 ID 只占一个装备位。

## 补充助战、御主礼装和练度

在同一账号目录新建 `overrides.json`。下例假设已持有摩根，允许借光之高扬斯卡娅，并持有 10 级决战服。请按实际条件调整。补充表中的自有从者和礼装必须已经持有，按 ID 局部修改。助战整表替换，表示允许借用的候选和筛选条件，未查询实时好友列表。

```json
{
  "region": "CN",
  "servants": {"704000": {"lv": 100, "tdLv": 2}},
  "mysticCodes": {"210": 10},
  "supports": [
    {
      "svtId": 604200, "lv": 90, "tdLv": 1, "limitCount": 4,
      "skillLvs": [10,10,10], "appendLvs": [0,0,0,0,0],
      "atkFou": 0, "hpFou": 0
    }
  ]
}
```

## 本人冠位和刻痕

完整国服登录快照有相应字段时会自动导入。旧版快照可以在本机重新完整导入。也可以在 `overrides.json` 给已持有的从者补录。下例是枪阶迦尔纳的示例配置，编号、练度、开关和已强化节点请按实际情况填写。

```json
{
  "region": "CN",
  "servants": {
    "300400": {
      "grand": {
        "grandGraphId": 10003,
        "equip1": {"id": 9400480, "lv": 100, "limitBreak": true},
        "equip2": {"id": 9300630, "lv": 80, "limitBreak": true},
        "equip3": {"id": 9401970, "lv": 100, "limitBreak": true},
        "grandBondEquipSkillChange": true
      }
    }
  },
  "classBoards": {
    "3": {"enhancedSquares": [1, 2, 3]},
    "10003": {"enhancedSquares": [1, 2, 3]}
  },
  "classStatistics": [{"classId": 3, "type": 2, "typeVal": 150}]
}
```

- `grandGraphId` 是本人冠位槽编号。每个槽只能登记一人。EX 的槽编号与战斗职阶编号分开处理。覆盖 `grand` 会整体替换该预设，填 `null` 可取消该条本地登记。
- `equip1` 是计 COST 的普通槽。有预设时锁定，未填时可由求解器给打手选普通礼装。`equip2` 必须是本人的羁绊礼装，`equip3` 必须是符合规则的奖励礼装。后两槽免费，空槽可省略。开关为 `true` 代表初始 50% NP，为 `false` 代表原效果。
- `classBoards` 按盘编号填写。只使用 `enhancedSquares`，仅解锁的 `unlockedSquares` 不计。可选的 `classStatistics` 按职阶提供计数，类型 1～5 依次为强化格数、总羁绊等级、从者数、等级总和、主动技能等级总和。缺省时从刻痕盘计算强化格数，其他未知计数按零处理。两个字段在覆盖文件中均为整体替换。
- 助战可在 `supports` 内单独填写相同格式的 `grand`。助战羁绊礼装沿用对方登记的效果，不参加本人效果切换。未登记的助战不计冠位加成。助战不使用本人的刻痕或统计数据。列表无法验证助战礼装等级，回放时按 1 级计算，保留满破条件。

[自动出击和轮换](farm.md#冠位自动出击与轮换)要求本人三槽均已登记，礼装等级、满破和效果开关明确。出击时按国服 1280×720 画面识别本人专用格，连续两帧核对礼装弹窗内三列卡面及羁绊已选效果。礼装等级和满破以本人的 BOX 登记为准，变更后请先更新登记。程序不会在弹窗内改装或切换效果。

默认效果图标无法识别时，可把弹窗第二列中能唯一反映已选状态的裁片放在实例目录 `config/Tactics/grand/np50.png` 或 `config/Tactics/grand/bond.png`。取图范围为 1280×720 下横坐标 525～784、纵坐标 218～551。无法唯一匹配时会停止。

## 手写数据

`box.json` 使用相同的字段，必须声明 `region`。至少需要五名可用自有从者和一件御主礼装。若未填写助战或列表为空，搜索时允许借光狐、术呆、奥伯龙、术阶或裁阶斯卡蒂。默认要求 90 级、宝具 1、主动技能 10/10/10，不依赖助战追加、芙芙或礼装。设置非空 `supports` 可替换这份名单。下方是主文件中单个自有从者和一件礼装的字段示例，还需补齐其他成员。

限制全队职阶时，默认池中没有对应职阶的五组选用以下预设助战。剑阶用阿尔托莉雅或千子村正，弓阶用吉尔伽美什或伊什塔尔，枪阶用迦尔纳或梅柳齐娜，骑阶用莱妮丝或太公望，狂阶用摩根或泳装伊吹。已填写非空 `supports` 时只筛选该名单，不会额外添加预设助战。

导入 Chaldea 的累计羁绊 `bondValue` 后，按国服 `bondGrowth` 对照实际等级和上限计算剩余点数。数据不完整或等级不符时保留未知，也可以明确提供 `remaining` 和 `to15`。

```json
{
  "region": "CN",
  "servants": {
    "704000": {
      "lv": 100, "tdLv": 2, "limitCount": 4, "skillLvs": [10,10,10],
      "appendLvs": [0,10,0,0,0], "atkFou": 1000, "hpFou": 1000,
      "bond_level": 10, "bond_limit": 11, "remaining": 23000
    }
  },
  "equips": {"9400340": {"lv": 100, "limitBreak": true}}
}
```

- 使用游戏内部 ID。可从工坊 `search` 结果的 `id` 核对。`skillIds` 和 `tdId` 为可选的三项技能版本和宝具版本编号，须和强化进度一致。
- `lv` 是实际等级，`tdLv` 是宝具等级，`limitCount` 是灵基再临阶段 0～4。`skillLvs` 按主动技能顺序填三项，`appendLvs` 按追加技能顺序填五项。0 表示不使用。芙芙填实际加点。
- 助战可额外指定 `"equip1": {"id": 9403520, "lv": 1, "limitBreak": true}`。模拟不依赖无法核对的助战芙芙及额外礼装等级。
- `remaining` 指到当前开放羁绊上限的总差值，`to15` 指到 15 绊的差值。两项均可省略，只有等级时无法精确判断溢出。详见[羁绊预估](bond-forecast.md)。
