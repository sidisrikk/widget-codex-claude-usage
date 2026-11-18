import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch


spec = importlib.util.spec_from_file_location(
    "usage_common", Path(__file__).resolve().parents[1] / "contents/scripts/usage_common.py")
usage_common = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usage_common)


class UsageCommonNetworkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.v4 = Path(self.temp.name) / "route"
        self.v6 = Path(self.temp.name) / "ipv6_route"

    def write_routes(self, v4_lines=(), v6_lines=()):
        header = "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
        self.v4.write_text(header + "".join(f"{line}\n" for line in v4_lines), encoding="utf-8")
        self.v6.write_text("".join(f"{line}\n" for line in v6_lines), encoding="utf-8")

    def test_has_default_route_ipv4_ipv6_and_loopback_only(self):
        # Empty / link-local only -> False
        self.write_routes(
            v4_lines=["docker0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0"],
            v6_lines=["00000000000000000000000000000000 00 00000000000000000000000000000000 00 00000000000000000000000000000000 ffffffff 00000001 00000000 00200200 lo"],
        )
        self.assertFalse(usage_common.has_default_route(str(self.v4), str(self.v6)))

        # IPv4 default route (up flag 0003) -> True
        self.write_routes(
            v4_lines=["wlp0s20f3\t00000000\t3A45720A\t0003\t0\t0\t600\t00000000\t0\t0\t0"],
            v6_lines=[],
        )
        self.assertTrue(usage_common.has_default_route(str(self.v4), str(self.v6)))

        # IPv4 default route down (flags 0000), IPv6 default route up on eth0 -> True
        self.write_routes(
            v4_lines=["wlp0s20f3\t00000000\t3A45720A\t0000\t0\t0\t600\t00000000\t0\t0\t0"],
            v6_lines=["00000000000000000000000000000000 00 00000000000000000000000000000000 00 00000000000000000000000000000000 00000100 00000001 00000000 00000003 eth0"],
        )
        self.assertTrue(usage_common.has_default_route(str(self.v4), str(self.v6)))

    def test_has_default_route_missing_proc_returns_none(self):
        self.assertIsNone(usage_common.has_default_route(str(self.v4), str(self.v6)))

    def test_ensure_online_fails_fast_without_route(self):
        with patch.object(usage_common.urllib.request, "getproxies", return_value={}), \
             patch.object(usage_common.urllib.request, "proxy_bypass", return_value=False), \
             patch.object(usage_common, "has_default_route", return_value=False), \
             patch.object(usage_common.socket, "create_connection") as connect:
            with self.assertRaises(OSError):
                usage_common.ensure_online("chatgpt.com")
        connect.assert_not_called()

    def test_ensure_online_probes_target_and_propagates_socket_error(self):
        conn = Mock()
        conn.__enter__ = Mock(return_value=conn)
        conn.__exit__ = Mock(return_value=False)
        with patch.object(usage_common.urllib.request, "getproxies", return_value={}), \
             patch.object(usage_common.urllib.request, "proxy_bypass", return_value=False), \
             patch.object(usage_common, "has_default_route", return_value=True), \
             patch.object(usage_common.socket, "create_connection", return_value=conn) as connect:
            usage_common.ensure_online("api.anthropic.com", timeout=2.5)
        connect.assert_called_once_with(("api.anthropic.com", 443), timeout=2.5)

        with patch.object(usage_common.urllib.request, "getproxies", return_value={}), \
             patch.object(usage_common.urllib.request, "proxy_bypass", return_value=False), \
             patch.object(usage_common, "has_default_route", return_value=None), \
             patch.object(usage_common.socket, "create_connection", side_effect=TimeoutError("timed out")):
            with self.assertRaises(TimeoutError):
                usage_common.ensure_online("oauth2.googleapis.com")

    def test_ensure_online_honors_https_proxy_and_no_proxy(self):
        conn = Mock()
        conn.__enter__ = Mock(return_value=conn)
        conn.__exit__ = Mock(return_value=False)
        # Localhost proxy bypasses default-route check and probes proxy port directly.
        with patch.object(usage_common.urllib.request, "getproxies", return_value={"https": "http://127.0.0.1:8080"}), \
             patch.object(usage_common.urllib.request, "proxy_bypass", return_value=False), \
             patch.object(usage_common, "has_default_route", return_value=False), \
             patch.object(usage_common.socket, "create_connection", return_value=conn) as connect:
            usage_common.ensure_online("chatgpt.com")
        connect.assert_called_once_with(("127.0.0.1", 8080), timeout=3.0)

        # Remote proxy checks default route before probing proxy.
        with patch.object(usage_common.urllib.request, "getproxies", return_value={"https": "http://proxy.corp:3128"}), \
             patch.object(usage_common.urllib.request, "proxy_bypass", return_value=False), \
             patch.object(usage_common, "has_default_route", return_value=False), \
             patch.object(usage_common.socket, "create_connection") as connect:
            with self.assertRaises(OSError):
                usage_common.ensure_online("chatgpt.com")
        connect.assert_not_called()

        # no_proxy bypasses proxy and probes target directly.
        with patch.object(usage_common.urllib.request, "getproxies", return_value={"https": "http://127.0.0.1:8080"}), \
             patch.object(usage_common.urllib.request, "proxy_bypass", return_value=True), \
             patch.object(usage_common, "has_default_route", return_value=True), \
             patch.object(usage_common.socket, "create_connection", return_value=conn) as connect:
            usage_common.ensure_online("chatgpt.com")
        connect.assert_called_once_with(("chatgpt.com", 443), timeout=3.0)


if __name__ == "__main__":
    unittest.main()
