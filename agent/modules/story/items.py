"""Read item policies without importing the native action decorators."""
CONFIG_NODE = "原生战斗-茶壶配置"
POD_CONFIG_NODE = "原生战斗-风暴罐配置"


def tea_setting(context):
    node = context.get_node_data(CONFIG_NODE) or {}
    value = (node.get("attach") or {}).get("use_teapot", False)
    if type(value) is not bool and value != "skip":
        raise ValueError("无法读取茶壶选项，不能确定是否需要调整茶壶。请在“是否使用茶壶”中重新选择“使用”“不使用”或“不检测”后重试")
    return value


def pod_mode(context):
    node = context.get_node_data(POD_CONFIG_NODE) or {}
    mode = (node.get("attach") or {}).get("use_storm_pod", "auto")
    if mode is not False and mode not in ("auto", "skip"):
        raise ValueError("风暴罐保护设置无效，请选择自动、关闭或沿用游戏设置。")
    return mode


def story_item_override(context):
    """Only native story/rank-up callers inherit CN protection from an explicit tea-off policy."""
    mode = pod_mode(context)
    if mode == "skip":
        return {}
    if mode == "auto":
        package = (context.get_node_data("资源包配置") or {}).get("attach") or {}
        tea = (context.get_node_data(CONFIG_NODE) or {}).get("attach") or {}
        if package.get("loaded_resource_package") != "cn" or tea.get("use_teapot") is not False:
            return {}
    # These routes normally jump directly to identity capture, bypassing the item guard.
    return {
        POD_CONFIG_NODE: {"attach": {"use_storm_pod": False}},
        "进本-限制编队直接开战": {"next": ["风暴罐-限制编队未核实"], "on_error": []},
        "进本-限制编队确认开始": {"next": ["风暴罐-限制编队未核实"], "on_error": []},
    }
