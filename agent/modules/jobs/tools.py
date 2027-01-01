"""Public native MCP tool descriptors and input validation. No transport, host or session."""
from copy import deepcopy

from ..box.stages import SCOPES
from ..farm.team import GRAND_CLASSES, LIMITS
from .native import KINDS


TOOLS = {
    "farm_weekly": ("离线选择国服周常 Free 本，优先使用绑定账号的登录快照和战后复核，手动剩余量按 ID 覆盖。缺项按未完成估算，不启动周回。",
                    {"date": "string", "remaining": "object", "questIds": "array", "maxWarId": "integer"}, []),
    "farm_quest": ("只读核对国服小节和敌方来源。国服缺敌人时自动匹配同关同小节的日服敌人。",
                   {"questId": "integer", "phase": "integer", "offline": "boolean"}, ["questId", "phase"]),
    "farm_search": ("国服 BOX 搜索与羁绊优化。已登记本人冠位时按冠位预设、刻痕和关卡机制回放，未登记时仅按职阶预览。异步返回 searchId，不连接设备。",
                    {"questId": "integer", "phase": "integer", "options": "object"}, ["questId", "phase"]),
    "farm_status": ("查看进度、失败原因或配队结果。grand.verified 表示冠位伤害回放通过。previewOnly 为 true 时不能调用 farm_prepare。", {"searchId": "string"}, ["searchId"]),
    "farm_cancel": ("中断本实例的配队搜索，不影响原生任务。", {"searchId": "string"}, ["searchId"]),
    "farm_prepare": ("将可执行的已验证方案另存为新作业，返回 preview_job 的 request，不启动。必耗风暴罐的冠位关卡需另设 options.maxStormPods，默认 0。",
                     {"searchId": "string"}, ["searchId"]),
    "capabilities": ("先查本工程、区服、绑定设备、原生任务、融合开关、桌面配对配置与工具分组。不会连接设备。", {}, []),
    "enhancement_guide": ("读取增强模块的本机用法、作业示例、条件和模板约定。", {"topic": "string"}, ["topic"]),
    "projects": ("列出本机作业", {}, []),
    "read_project": ("读取普通或冠位作业及版本哈希", {"name": "string"}, ["name"]),
    "export_android_grand": ("将已核验且绑定当前账号的国服固定队导出到本实例 config/Exports/AndroidGrand，返回本机路径。"
                             "含本队练度和账号核验信息，不含授权。仅在用户要求导出时调用。",
                             {"name": "string", "hash": "string"}, ["name", "hash"]),
    "job_drafts": ("列出当前实例和账号的会话内任务草稿。与工坊方案草稿分开，断开会话后清除。", {}, []),
    "save_job_draft": ("暂存一份尚未完成的 preview_job 输入。新建用 revision=0，更新传当前修订号并提交整份 request。"
                       "不保存 confirmRisks 或 stormPodExchange，不预检、不运行。",
                       {"id": "string", "revision": "integer", "request": "object"}, ["id", "revision", "request"]),
    "read_job_draft": ("读取会话内任务草稿和修订号。使用 preview_job 时传 kind、draftId 和 draftRevision。",
                       {"id": "string"}, ["id"]),
    "discard_job_draft": ("按修订号放弃当前会话的任务草稿，不删除已保存的方案。",
                          {"id": "string", "revision": "integer"}, ["id", "revision"]),
    "batch_remainder": ("按 runId 核对最新任务的整批完成回执，返回剩余场数。不能据此直接启动任务。",
                        {"runId": "string"}, ["runId"]),
    "catalog": ("按名称、图鉴编号或 ID 查询从者、礼装及御主礼装", {"query": "string"}, ["query"]),
    "import_bbc": ("预览 BBC 导入结果，不写文件", {"config": "object"}, ["config"]),
    "export_bbc": ("转换为 BBC 配置。导入过的动态作业另传原始 sourceConfig，回写后重新导入比对，无法等价时拒绝。",
                   {"data": "object", "sourceConfig": "object"}, ["data"]),
    "import_chaldea": ("预览本地作业文件名、Chaldea 官方分享链接、分享 ID 或编码，可能联网。", {"source": "string"}, ["source"]),
    "inventory": ("查看本工程个人库存状态，指定 kind 后按 ID、名称或关键词分页。与图鉴区分。",
                  {"kind": "string", "query": "string", "page": "integer", "pageSize": "integer"}, []),
    "training": ("查询玩家在本工程声明的从者练度，非游戏实测。", {}, []),
    "bond_settings": ("查询羁绊补位的默认参数和库存可用性。", {}, []),
    "drafts": ("列出本工程编辑器草稿。", {}, []),
    "read_draft": ("读取指定草稿及修订号。", {"id": "string"}, ["id"]),
    "save_draft": ("保存未完成方案。新草稿 revision 为 0，更新须提供当前修订号。",
                   {"id": "string", "revision": "integer", "data": "object",
                    "editorState": "object", "sourceName": "string", "sourceHash": "string"}, ["id", "revision", "data"]),
    "favorite": ("设置作业收藏标记。", {"name": "string", "favorite": "boolean"}, ["name", "favorite"]),
    "update_project": ("校验后备份并更新已有作业。hash 须来自 read_project。旧资源授权随内容变更失效。",
                       {"name": "string", "hash": "string", "data": "object"}, ["name", "hash", "data"]),
    "validate": ("验证编队和动态战术", {"data": "object"}, ["data"]),
    "inspect_tactics": ("只读检查保存的作业、资源授权绑定和模板缺口。可指定版本 hash。",
                        {"name": "string", "hash": "string"}, ["name"]),
    "status_templates": ("列出当前安装可用于主界面状态、层数与剩余回合的模板及配置问题，不采集设备。", {}, []),
    "autofill": ("用本机库存和 COST 预览羁绊补全，不保存", {"data": "object", "options": "object"}, ["data"]),
    "bond_forecast": ("估算固定阵容羁绊。传入 data 或作业 name，options 必填 bondBase，可选 runs、teaRuns、"
                      "teaMultiplier、frontBonus、eventPercent、useInventory 和 slots（1～6 号自有位的 remaining、to15、eventPercent）",
                      {"data": "object", "name": "string", "options": "object"}, ["options"]),
    "create_project": ("校验后新建 JSON 文件，不覆盖现有作业", {"name": "string", "data": "object"}, ["name", "data"]),
    "preview_job": ("预检原生任务，不执行。kind=project 按 options.tasks 列表执行本机项目或内置任务，无需 MXU。"
                    "同关超大目标用 target 字符串，每批最多 999 场。用 batch_remainder 核对后再传 afterRunId。"
                    "普通周回可选 吃苹果=limited，设置本次苹果使用上限。任务草稿使用 draftId 和 draftRevision。"
                    "国服终端 weekly 自动周常和 farm_rotate 同关周回都需 count，后者还需 questId。AP 和 COST 上限默认自动计算。"
                    "全自动周回设 autoStrategy 为 native 通用挂机、speed 效率优先或 bond 羁绊优先。"
                    "用 inspect_mxu_task(instance_id='native') 查名称与选项。先看 validation.steps 和 requiredConfirmations，"
                    "获得对应授权后才用 options.confirmRisks 重新预检。battle 和 formation 必须提供 name、hash，tower 和 ooku 可选作业。"
                    "国服 story、strengthening 只用自然 AP，默认按 Box 换下满绊成员并保存当前游戏队伍，可设 bondHandling=check 只查。"
                    "四种活动必须设 options.limit。先核对 risks、effects、policy 和 blockers，再用 start_job。",
                    {"kind": "string", "name": "string", "hash": "string", "options": "object", "fusion": "object",
                     "target": "string", "afterRunId": "string", "draftId": "string", "draftRevision": "integer"}, ["kind"]),
    "start_job": ("执行刚预览的原生任务。需用户明确要求执行。一次性 planId 有效期 5 分钟，超时先查 status。",
                  {"planId": "string", "request_id": "string"}, ["planId"]),
    "start": ("兼容旧客户端。直接执行指定版本作业，会消耗 AP 和已授权资源。新任务优先 preview_job 再 start_job。",
              {"name": "string", "hash": "string", "count": "integer", "automatic": "boolean"}, ["name", "hash"]),
    "status": ("读取当前场次、回合、手牌、技能、已知从者和平均耗时", {}, []),
    "job_history": ("查询本工程跨会话原生任务及调度票据，按 runId 读取详情，或按 request_id 查启动回执。unconfirmed 需核对现场。",
                    {"runId": "string", "limit": "integer", "request_id": "string"}, []),
    "preview_recovery": ("仅预览最新中断周回的剩余场次。先由玩家确认已回到同关入口、累计完成场次及各目标掉落数。"
                         "不续接战斗动作，关闭补体、梦火、令咒和重启。仍消耗 AP，须重新确认 start_job。",
                         {"runId": "string", "confirmedCompleted": "integer", "confirmedDrops": "object"},
                         ["runId", "confirmedCompleted"]),
    "battle_state": ("读取运行中的或最后一次原生战斗观察，包括身份、HP、NP、状态、手牌和时间。"
                     "只读已有采样，空值为未知。可指定 runId、scene 和新鲜度秒数 maxAgeSeconds。",
                     {"runId": "string", "scene": "string", "maxAgeSeconds": "integer"}, []),
    "capture_battle": ("仅在没有原生任务时采集绑定设备的当前战斗画面，返回结构化识别，不点击或保存截图。"
                       "需要玩家允许读取设备。可传最近中断的 runId，用新鲜画面复核原前排身份。",
                       {"runId": "string"}, []),
    "capture_quest": ("在空闲的国服实例只读识别唯一可见的关卡卡片，使用本地关卡索引匹配活动、自由和日常本。"
                      "需允许读取设备。不会点击、联网、保存截图或开始战斗。仅 matched 可用于查询队伍。", {}, []),
    "stop": ("停止本服务的原生任务，建议传 runId 防止误停。用 status 复查。", {"runId": "string"}, []),
    "pause": ("请求在下一次战斗或活动观察时暂停。以 progress.paused 为准。", {"runId": "string"}, []),
    "resume": ("恢复并重新观察画面。", {"runId": "string"}, []),
    "workshop_state": ("读取本会话的工坊方案预览和离线 MXU 队列，不访问桌面标签。", {}, []),
    "compile_workshop": ("把当前已确认的工坊方案编译为 Chaldea 作业，返回 data、validation 和 warnings，不保存或执行。", {}, []),
    "reset_workshop": ("清空本会话工坊预览、队伍搜索缓存与离线队列，不改作业和游戏。", {}, []),
}
TYPES = {"string": str, "object": dict, "integer": int, "boolean": bool, "array": list}
GUIDES = {"weekly": "weekly-vision", "vision": "weekly-vision",
          "data_import": "data-import", "farm": "farm", "tactics": "native-tactics", "cards": "card-fusion", "np": "np-fusion", "state": "battle-state",
          "equip": "equip-fusion", "bond": "bond-forecast", "mcp": "agent-mcp", "modules": "enhancement-status"}
WORKSHOP = {"search", "get_servant", "get_equip", "get_quest", "estimate_damage", "search_teams",
            "get_team", "lookup_bond", "record_training", "plan_mxu_tasks", "write_plan", "optimize_bond"}
WRITES = {"create_project", "update_project", "favorite", "save_draft", "reset_workshop",
          "save_job_draft", "discard_job_draft", "export_android_grand",
          "farm_search", "farm_prepare", "farm_cancel",
          "start", "start_job", "stop", "pause", "resume", "record_training",
          "plan_mxu_tasks", "write_plan", "optimize_bond"}


# UI hints for the union of native job options. These are presentation data
# only. Every request still goes through build_job and its individual checks.
def job_forms():
    farm = [*LIMITS, "maxAP", "rotation", "offline", "exclude", "jpEnemyHashes"]
    return {
        "battle": {"title": "同关周回", "project": "required",
                   "fields": ["count", "automatic", "useCurrentTeam", "stopOnBondMax",
                              "supportRefreshInterval", "spectrumAlpha", "maxStormPods", "stormPodExchange", "limits"]},
        "formation": {"title": "仅编队", "project": "required",
                      "fields": ["autoEquip", "substituteSupport"]},
        "weekly": {"title": "御主周常", "cn": True, "required": ["count"],
                   "fields": [*farm, "weeklyStrategy", "maxWarId", "questIds"]},
        "farm_rotate": {"title": "满绊轮换", "cn": True, "required": ["count", "questId"],
                        "fields": ["questId", "phase", "maxStormPods", "autoStrategy", *farm]},
        "story": {"title": "推进主线", "cn": True, "fields": ["count", "bondHandling"]},
        "strengthening": {"title": "强化关卡", "cn": True, "fields": ["count", "bondHandling"]},
        "inventory": {"title": "扫描 BOX", "fields": ["importScope", "boxStage", "pageLimit",
                                                   "detailLimit", "scope", "bondOnly"]},
        "project": {"title": "组合任务", "required": ["tasks"], "fields": ["tasks", "confirmRisks"]},
        "tower": {"title": "爬塔", "project": "optional", "required": ["limit"], "fields": ["limit"]},
        "ooku": {"title": "大奥", "project": "optional", "required": ["limit"], "fields": ["limit", "skip"]},
        "chocolate": {"title": "巧克力兑换", "required": ["limit"], "fields": ["limit", "side", "ten", "skip"]},
        "mine": {"title": "挖矿", "required": ["limit"],
                 "fields": ["limit", "oneClick", "items", "bonuses", "probe", "resets"]},
    }


def job_options_schema(draft):
    props = {k: {"type": "boolean"} for k in ("automatic", "useCurrentTeam", "stopOnBondMax", "autoEquip", "substituteSupport", "bondOnly",
                                              "skip", "ten", "oneClick", "probe")}
    props.update({k: {"type": "integer", "minimum": 1, "maximum": 999} for k in ("count", "limit")})
    props.update({k: {"type": "integer", "minimum": lo, "maximum": hi} for k, (lo, hi) in LIMITS.items()})
    props.update(maxAP={"type": "integer", "minimum": 1, "maximum": 99999,
                        "description": "留空按单场 AP × 场次计算。自动周常按候选中最高单场消耗计算上限。"},
                 maxStormPods={"type": "integer", "minimum": 0, "maximum": 999, "default": 0,
                               "description": "冠位钻研战本批强制消耗的风暴罐上限。默认不消耗。"},
                 stormPodExchange={"type": "integer", "minimum": 1, "maximum": 40,
                                   "description": "从国服终端清空冠位风暴罐。仅本次按每罐 10 绿方块授权的兑换个数上限，省略即禁用。count 和 maxStormPods 均须为 9 加本值。"},
                 questId={"type": "integer", "minimum": 1},
                 phase={"type": "integer", "minimum": 1, "maximum": 999},
                 maxWarId={"type": "integer", "minimum": 0, "maximum": 9999},
                 questIds={"type": "array", "items": {"type": "integer", "minimum": 1}, "minItems": 1, "maxItems": 500},
                 exclude={"type": "array", "items": {"type": "integer", "minimum": 1}, "maxItems": 1000},
                 rotation={"type": "string", "enum": ["reserve", "replan"],
                           "description": "默认 reserve 保留战斗核心，replan 允许核心满绊时重搜。"},
                 weeklyStrategy={"type": "string", "enum": ["native", "laplace"],
                                 "description": "weekly 默认在冬木、奥尔良和初级日常使用原生战斗。laplace 使用固定回放验证自由本，初级日常仍用原生战斗。"},
                 autoStrategy={"type": "string", "enum": ["native", "speed", "bond"],
                               "description": "全自动周回专用。native 通用挂机无需模拟，speed 优先减少操作，bond 优先有效羁绊。后两项需要 Laplace。"},
                 offline={"type": "boolean"},
                 jpEnemyHashes={"type": "object", "additionalProperties": {"type": "string"},
                                "description": "可选。锁定指定关卡的日服敌方样本，键为关卡 ID。默认自动匹配。"})
    props["tasks"] = {**deepcopy(draft), "maxItems": 100,
                      "description": "project 专用。传 1～100 个按顺序执行的 {name,options}。无需桌面标签。"}
    props["confirmRisks"] = {"type": "array", "items": {"type": "string"}, "uniqueItems": True,
                            "description": "只填写玩家明确同意的 validation.requiredConfirmations 中的风险代码。"}
    props["bondHandling"] = {"type": "string", "enum": ["check", "reserve", "box"],
                             "description": "国服 story/strengthening 关前满绊处理。check 只检查，reserve 只换后排，默认 box 可替换前后排并保存。"}
    props["spectrumAlpha"] = {"type": "boolean", "description": "国服已核对的 M·光谱 40AP 追忆战α，限定冠位好友，须启用满绊停止。"}
    props["supportRefreshInterval"] = {"type": "integer", "minimum": 1, "maximum": 999,
                                      "description": "仅同关周回，每完成指定场数，在下次选助战前刷新列表。"}
    props.update(scope={"type": "string", "enum": ["both", "servants", "equips"]},
                 importScope={"type": "string", "enum": list(SCOPES), "description": "国服终端首页导入。main 只扫一轮，append 仅追加技能。"},
                 boxStage={"type": "string", "enum": ["bind", "bind_legacy", "full", "repair", "resume", "levels", "skills", "append", "np", "mystic", "equips", "details", "rank", "interlude"]},
                 pageLimit={"type": "integer", "minimum": 0, "maximum": 400},
                 detailLimit={"type": "integer", "minimum": 0, "maximum": 1000},
                 side={"type": "string", "enum": ["female", "male"]},
                 resets={"type": "integer", "minimum": 0, "maximum": 99})
    for k, n in (("items", 15), ("bonuses", 3)):
        props[k] = {"type": "array", "items": {"type": "string"}, "maxItems": n}
    props["limits"] = {"type": "object", "additionalProperties": False,
                       "description": "仅收紧本机额度，补体和梦火号位映射一旦提供将整体替换。可添加或收紧掉落停止目标。",
                       "properties": {"refills": {"type": "object"}, "flameLimits": {"type": "object"},
                                      "seals": {"type": "integer", "minimum": 0, "maximum": 3},
                                      "drops": {"type": "object"}, "disableRecovery": {"type": "boolean"}}}
    return {"type": "object", "properties": props, "additionalProperties": False,
            "description": "battle 用 count/automatic/limits，stopOnBondMax 为自有从者满绊停止，无编队策略需 useCurrentTeam=true。formation 用 autoEquip/substituteSupport，inventory 用 scope/bondOnly，或 boxStage 从指定页面扫描练度。"
                           "活动必填 limit。ooku 可 skip，chocolate 用 side/ten/skip，mine 用 oneClick 或 items/bonuses、probe/resets。"}


def project_tools(draft, request):
    for key, (description, args, required) in TOOLS.items():
        props = {k: {"type": t} for k, t in args.items()}
        if "request_id" in props:
            props["request_id"] = dict(request)
        if key == "enhancement_guide":
            props["topic"]["enum"] = list(GUIDES)
        if key == "farm_weekly":
            props["date"].update(description="国服日期 YYYY-MM-DD，默认北京时间今天")
            props["remaining"].update(description="任务 ID 到剩余数量，0 表示已完成",
                                      additionalProperties={"type": "integer", "minimum": 0})
            props["maxWarId"].update(minimum=0, maximum=9999)
            props["questIds"].update(items={"type": "integer", "minimum": 1}, minItems=1, maxItems=500)
        if key == "farm_search":
            props["options"].update(additionalProperties=False, properties={
                **{k: {"type": "integer", "minimum": lo, "maximum": hi} for k, (lo, hi) in LIMITS.items()},
                "offline": {"type": "boolean"}, "jpEnemyHash": {"type": "string"},
                "grandClass": {"type": "string", "enum": sorted(GRAND_CLASSES),
                               "description": "限制全队职阶，含助战与后排。已收录的冠位关卡自动识别。"},
                "grandBondMode": {"type": "string", "enum": ["preset", "auto", "bond", "np50"],
                                  "description": "仅冠位关卡，本人羁绊礼装按预设、自动比较、原效果或初始 50% NP。"},
                "exclude": {"type": "array", "items": {"type": "integer"}},
            })
        if key == "inventory":
            props["kind"]["enum"] = ["servants", "equips"]
            props["pageSize"].update(minimum=1, maximum=50)
            props["page"]["minimum"] = 1
        if key == "preview_job":
            props["kind"]["enum"] = list(KINDS)
            props["target"].update(pattern="^[1-9][0-9]*$", description="同关周回的总场数，用十进制字符串表示。与 afterRunId 互斥。")
            props["afterRunId"].update(description="继续最新完整批次的余数，重新提供相同任务和本批资源额度。")
            props["draftId"].update(description="读取本会话任务草稿。显式提交的 options 字段逐项替换草稿值。")
            props["draftRevision"].update(minimum=1)
            props["fusion"].update(properties={k: {"type": "boolean"} for k in ("cards", "np", "equip")},
                                  additionalProperties=False, description="仅本次运行。普通卡与宝具仅限国服。")
            props["options"] = job_options_schema(draft)
            props["options"]["x-job-forms"] = job_forms()
        if key in ("save_job_draft", "read_job_draft", "discard_job_draft"):
            props["id"].update(minLength=1, maxLength=96)
        if key in ("save_job_draft", "discard_job_draft"):
            props["revision"].update(minimum=0 if key == "save_job_draft" else 1)
        if key == "save_job_draft":
            props["request"].update(required=["kind"], additionalProperties=False, properties={
                "kind": {"type": "string", "enum": list(KINDS)}, "name": {"type": "string"},
                "hash": {"type": "string"}, "fusion": {"type": "object"}, "options": {"type": "object"},
                "target": {"type": "string"},
            })
        if key == "start":
            props["count"].update(minimum=1, maximum=999)
        if key == "job_history":
            props["limit"].update(minimum=1, maximum=100)
        if key == "preview_recovery":
            props["confirmedCompleted"].update(minimum=0, maximum=998)
            props["confirmedDrops"]["additionalProperties"] = {"type": "integer", "minimum": 0}
        if key == "battle_state":
            props["scene"]["enum"] = ["latest", "main_battle", "command_selection"]
            props["maxAgeSeconds"].update(minimum=0, maximum=86400)
        yield {"name": key, "description": description, "annotations": {"readOnlyHint": key not in WRITES},
               "inputSchema": {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}}


def validate_arguments(name, args):
    if name not in TOOLS:
        raise ValueError("未知工具")
    _, specs, required = TOOLS[name]
    if (not isinstance(args, dict) or not set(required) <= args.keys() <= specs.keys()
            or any(type(v) is not TYPES[specs[k]] for k, v in args.items())):
        raise ValueError("工具参数无效")
