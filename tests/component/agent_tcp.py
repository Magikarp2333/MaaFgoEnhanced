"""Check the local listener required by real Maa Agent tests."""
import socket
import unittest


def require_agent_tcp():
    # MaaAgentClientCreateTcp can abort the interpreter on a denied bind.
    # Probe the same loopback address in Python before entering native code.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            probe.listen(1)
    except PermissionError as exc:
        raise unittest.SkipTest(f"当前环境不允许 Maa Agent 监听本机端口 127.0.0.1（{exc}）") from exc
