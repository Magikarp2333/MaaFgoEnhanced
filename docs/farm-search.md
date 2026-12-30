# 国服周回候选搜索

输入为[账号 BOX](farm-box.md)、已核对的关卡小节和工坊目录。搜索器只提议操作，候选还须通过 Laplace 逐面回放、羁绊补位和最终编队回放。

## 搜索范围

- 每波一回合，连续 1～3 波，每回合由一名打手开一次宝具。支持单核连发和不同打手分面输出。多个敌人优先匹配群体宝具，单敌波次也会试单体宝具。
- 每队只借一位助战，允许自有与助战同名。指定打手时，必须由该从者至少开一次宝具。排除名单只作用于自有从者。
- 按职阶克制、宝具色卡、倍率、等级、充能及辅助技能效果缩小候选。保留无指定礼装组合，再尝试初始 NP 礼装和宝具威力礼装。同一自有礼装 ID 只分配一次。
- 以技能释放者、技能号、下一次可用回合和各人 NP 为线索，分支尝试不同充能组合。支持双光狐减冷却，以及末面换入奥伯龙。蓝卡和绿卡连发会尝试几档预计回收量，最终以 Laplace 回放给出的逐面实际 NP 为准。
- 不主动使用需要手动菜单选择、牺牲队友或随机即死的技能和宝具。目录数据可能缺少特殊机制，此时需检查回放和出击配置。

## 如何解读结果

默认最多验证 24 套候选。为了让不同阵容获得试算机会，先轮流尝试不同核心队伍，再比较礼装和技能变体。候选预筛、每波技能组合及回溯次数都有上限，未找到合格队伍并不能排除其他可行打法。提高 `--max-trials` 可扩大回放范围。

自有从者和助战的技能、追加技能、宝具版本、实际礼装会影响结果。出击前尤其应核对满破、技能强化和助战。若使用日服敌方样本补全国服缺失记录，需要明确给出对应样本标识并核对实际关卡。

## 离线验证

安装本地 Laplace 组件后，在项目目录运行以下测试。测试使用构造的 BOX、国服冬木关卡 93000003 第三阶段和指定的同关日服敌人样本，验证学姐双光狐和泳装伊吹双术呆的三回合操作。测试不连接设备，不消耗 AP。

```powershell
$env:MAAFGO_TEST_LAPLACE = '1'
python -B -X utf8 -m unittest discover -s tests -p test_farm_search.py -v
```

### 冠位回放回归

已构建[冠位组件](farm.md#冠位回放组件)且备有公开数据时，可在项目根目录运行骑冠Ⅰ的六敌人回放。环境变量指向含 `CN` 与 `JP` 两个目录的 `public` 缓存。测试使用模拟的满级德雷克、黑之圣杯、黄金船舵和迦勒底午餐时光，核对初始 NP、两条开场技能和逐目标伤害。测试固定使用同关日服敌人样本 `1_0613_f3050c0`，不会读取个人 BOX 或下载缺失数据。

```sh
MAAFGO_TEST_GRAND_PUBLIC="$PWD/config/Farm/public" PYTHONPATH=tests .venv/bin/python -B -m unittest test_farm_flow.FarmFlowTests.test_real_grand_rider_three_ce_six_enemies
```

同时备有常驻版 `94149831` 的国服关卡和同关日服敌人样本时，可核对固定队伍另存、预算不足拦截、满绊替换和重新回放。控制器和结算采用模拟数据。

```sh
MAAFGO_TEST_GRAND_PUBLIC="$PWD/config/Farm/public" PYTHONPATH=tests .venv/bin/python -B -m unittest \
  test_farm_flow.FarmFlowTests.test_active_grand_prepare_requires_pod_budget_and_unchanged_preset \
  test_farm_route.AutomationTests.test_grand_rotation_replays_new_reserve_preserves_owner_and_support \
  test_farm_route.AutomationTests.test_grand_replan_cannot_replace_capped_owner_with_support
```
