"""Exercise the Agent listener check without opening a real socket."""
import errno
import unittest
from unittest.mock import patch

if __package__:
    from .agent_tcp import require_agent_tcp
else:
    from agent_tcp import require_agent_tcp


class AgentTcpTests(unittest.TestCase):
    def test_denied_bind_or_listen_skips_the_test(self):
        for operation in ("bind", "listen"):
            with self.subTest(operation=operation), patch("socket.socket") as create:
                probe = create.return_value.__enter__.return_value
                getattr(probe, operation).side_effect = PermissionError(errno.EPERM, "denied")
                with self.assertRaisesRegex(unittest.SkipTest, r"127\.0\.0\.1"):
                    require_agent_tcp()

    def test_other_socket_errors_are_reported(self):
        with patch("socket.socket") as create:
            probe = create.return_value.__enter__.return_value
            probe.bind.side_effect = OSError(errno.EADDRINUSE, "address in use")
            with self.assertRaises(OSError) as raised:
                require_agent_tcp()
            self.assertEqual(raised.exception.errno, errno.EADDRINUSE)


if __name__ == "__main__":
    unittest.main()
