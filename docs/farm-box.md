# 国服自动周回的 BOX

国服已绑定时，下文的路径均相对于[当前账号的数据目录](box-ocr.md)。未绑定时以工程为根目录，请为各账号分别准备独立工程。搜索读取 `config/Farm/CN/box.json` 和同目录的可选 `overrides.json`。没有 `box.json` 时，读取 `config/Inventory` 里已完成扫描的持有记录和工坊登记的宝具、技能等级。扫描结果通常没有实际等级、追加技能、御主礼装或助战，需要补充。区服冲突会报错。JP 目录只预留数据格式，不能启动日服自动规划。

## 从本机资料导入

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

## 手写数据

`box.json` 使用相同的字段，必须声明 `region`。至少需要五名可用自有从者和一件御主礼装。若未填写助战或列表为空，搜索时允许借光狐、术呆、奥伯龙、术阶或裁阶斯卡蒂。默认要求 90 级、宝具 1、主动技能 10/10/10，不依赖助战追加、芙芙或礼装。设置非空 `supports` 可替换这份名单。下方是主文件中单个自有从者和一件礼装的字段示例，还需补齐其他成员。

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
