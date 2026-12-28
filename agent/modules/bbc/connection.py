"""BBC device settings. A managed queue is always pinned to a loopback ADB endpoint."""
import re


def endpoint(device):
    match = (re.fullmatch(r"(?:localhost|127\.0\.0\.1):([1-9][0-9]{0,4})", device, re.I)
             if isinstance(device, str) else None)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ValueError("BBC 需要本实例的本机 ADB 地址和端口，不能使用自动选设备")
    return f"127.0.0.1:{match[1]}"


def project_matches(device, data, *, idle=True):
    if not isinstance(data, dict) or data.get("connected") is not True:
        return False
    if idle and data.get("running") is not False:
        return False
    info = data.get("device_info")
    params = info.get("emulator_params") if isinstance(info, dict) else None
    if not isinstance(params, dict) or not isinstance(params.get("ip"), str):
        return False
    try:
        return endpoint(params["ip"]) == device
    except ValueError:
        return False


def connection_options(attach, *, verifying=False):
    """Legacy automatic mode checks existing parameters before requesting auto-connect."""
    command = attach.get("connect", "auto")
    if command == "connect_mumu":
        args = {
            "path": attach.get("mumu_path", ""),
            "index": int(attach.get("mumu_index", 0)),
            "pkg": attach.get("mumu_pkg", "com.bilibili.fatego"),
            "app_index": int(attach.get("mumu_app_index", 0)),
        }
    elif command == "connect_ld":
        args = {"path": attach.get("ld_path", ""), "index": int(attach.get("ld_index", 0))}
    elif command == "connect_adb":
        args = {"ip": attach.get("manual_port", "")}
    elif command == "auto" and not verifying:
        args = {"mode": "auto"}
    else:
        args = {}
    return command, args


def params_match(connect_cmd, expected_args, actual_params):
    """Compare legacy UI parameters only. Native queues must use project_matches."""
    if connect_cmd == 'connect_mumu':
        # MuMu: 检查 path, index, pkg, app_index
        path_match = expected_args.get('path', '') == actual_params.get('mumu_path', '')
        index_match = expected_args.get('index', 0) == actual_params.get('emulator_index', 0)
        pkg_match = expected_args.get('pkg', '') == actual_params.get('pkg', '')
        app_index_match = expected_args.get('app_index', 0) == actual_params.get('app_index', 0)
        return path_match and index_match and pkg_match and app_index_match

    elif connect_cmd == 'connect_ld':
        # LD: 检查 path, index
        path_match = expected_args.get('path', '') == actual_params.get('ld_path', '')
        index_match = expected_args.get('index', 0) == actual_params.get('emulator_index', 0)
        return path_match and index_match

    elif connect_cmd == 'connect_adb':
        # ADB: 检查 IP
        expected_ip = expected_args.get('ip', '')
        actual_ip = actual_params.get('ip', '')
        return expected_ip == actual_ip

    elif connect_cmd == 'auto':
        # auto 模式，只要有参数就算匹配
        return bool(actual_params)

    return False
