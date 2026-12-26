import http.client
import importlib.util
import json
import ssl
import urllib.error
from datetime import datetime, timezone
from email.utils import formatdate
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch


spec = importlib.util.spec_from_file_location(
    "usage_common", Path(__file__).resolve().parents[1] / "contents/scripts/usage_common.py")
usage_common = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usage_common)


class UsageCommonHelpersTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name) / "cache.json"

    def _snapshot(self):
        now_utc = datetime.fromtimestamp(1800000000, tz=timezone.utc)
        reset_dt = datetime.fromtimestamp(1800007200, tz=timezone.utc)
        win = usage_common.window_entry("session", "5 hour", 18000, 25, reset_dt, now_utc)
        return usage_common.windows_snapshot([win], "Test", 1800000000)

    def test_format_relative_time_and_parse_iso_time(self):
        self.assertEqual(usage_common.format_relative_time(0), "now")
        self.assertEqual(usage_common.format_relative_time(-10), "now")
        self.assertEqual(usage_common.format_relative_time(90061.9), "1d 1h 1m")
        self.assertEqual(usage_common.format_relative_time(3660), "1h 1m")
        dt = usage_common.parse_iso_time("2027-01-15T10:00:00Z")
        self.assertIsNotNone(dt)
        self.assertEqual(dt.tzinfo, timezone.utc)
        self.assertIsNotNone(usage_common.parse_iso_time("2027-01-15T10:00:00").tzinfo)
        self.assertIsNone(usage_common.parse_iso_time("not-a-date"))

    def test_parse_retry_after_seconds_date_and_invalid(self):
        now = 1800000000
        with patch.object(usage_common.time, "time", return_value=now):
            self.assertEqual(usage_common.parse_retry_after("120"), 120)
            self.assertEqual(usage_common.parse_retry_after(" 0 "), 0)
            self.assertEqual(usage_common.parse_retry_after(formatdate(now + 90, usegmt=True)), 90)
            self.assertEqual(usage_common.parse_retry_after(formatdate(now - 90, usegmt=True)), 0)
            for bad in ("-1", "1.5", "NaN", "tomorrow", "", None, 42):
                self.assertIsNone(usage_common.parse_retry_after(bad), bad)

    def test_load_json_cache_valid_migrate_and_rejects_bad(self):
        self.assertIsNone(usage_common.load_json_cache(str(self.cache)))
        snap = self._snapshot()
        self.cache.write_text(json.dumps(snap), encoding="utf-8")
        self.assertEqual(usage_common.load_json_cache(str(self.cache)), snap)

        migrated = usage_common.load_json_cache(
            str(self.cache),
            migrate=lambda d: {**d, "plan": "Migrated"},
        )
        self.assertEqual(migrated["plan"], "Migrated")
        self.assertIsNone(usage_common.load_json_cache(str(self.cache), migrate=lambda _d: None))

        for content in ("not json", '{"left_percent": NaN}', "{}"):
            self.cache.write_text(content, encoding="utf-8")
            self.assertIsNone(usage_common.load_json_cache(str(self.cache)))

    def test_write_json_atomic_fsyncs_replaces_and_cleans_on_error(self):
        snap = self._snapshot()
        real_fsync, real_replace = usage_common.os.fsync, usage_common.os.replace
        with patch.object(usage_common.os, "fsync", wraps=real_fsync) as fsync_mock, \
             patch.object(usage_common.os, "replace", wraps=real_replace) as replace_mock:
            usage_common.write_json_atomic(str(self.cache), snap)
        fsync_mock.assert_called_once()
        replace_mock.assert_called_once()
        self.assertEqual(json.loads(self.cache.read_text(encoding="utf-8")), snap)

        with patch.object(usage_common.os, "replace", side_effect=OSError("disk full")):
            usage_common.write_json_atomic(str(self.cache), {"ok": True})
        self.assertEqual(list(Path(self.temp.name).glob("*.tmp")), [])

    def test_execute_provider_classifies_errors_and_preserves_cache(self):
        snap = self._snapshot()
        spec_obj = usage_common.ProviderSpec("demo", "Demo", "expired-msg", "denied-msg")
        cases = [
            (urllib.error.HTTPError("https://x", 401, "u", {}, None), "auth_expired", False, "expired-msg", None),
            (urllib.error.HTTPError("https://x", 403, "f", {}, None), "auth_error", False, "denied-msg", None),
            (urllib.error.HTTPError("https://x", 429, "r", {"Retry-After": "45"}, None), "error", True, "HTTP Error 429", 45),
            (urllib.error.HTTPError("https://x", 503, "s", {}, None), "error", True, "HTTP Error 503", None),
            (urllib.error.HTTPError("https://x", 404, "n", {}, None), "error", False, "HTTP Error 404", None),
            (http.client.IncompleteRead(b"x", 1), "offline", True, "Network connection interrupted.", None),
            (ssl.SSLEOFError("eof"), "offline", True, "Network connection interrupted.", None),
            (ssl.SSLCertVerificationError("bad"), "error", False, "TLS verification failed.", None),
            (urllib.error.URLError(ssl.SSLCertVerificationError("bad")), "error", False, "TLS verification failed.", None),
            (urllib.error.URLError("dns"), "offline", True, "Network unreachable.", None),
            (TimeoutError("t"), "offline", True, "Network unreachable or timed out.", None),
            (RuntimeError("boom"), "error", False, "Invalid response or unexpected fetch failure.", None),
        ]
        for err, status, retryable, message, retry_after in cases:
            with self.subTest(err=type(err).__name__, status=status):
                res = usage_common.execute_provider(
                    spec_obj, Mock(side_effect=err), load_cache=lambda: snap)
                self.assertEqual(res["status"], status)
                self.assertEqual(res["retryable"], retryable)
                self.assertEqual(res["error_message"], message)
                self.assertEqual(res["retry_after_seconds"], retry_after)
                self.assertTrue(res["cached"])
                self.assertTrue(res["has_data"])
                self.assertEqual(res["windows"], snap["windows"])

    def test_windows_snapshot_contract_validation(self):
        snap = self._snapshot()
        self.assertTrue(usage_common.valid_windows_snapshot(snap))
        self.assertEqual(snap["left_percent"], 75)
        self.assertEqual(snap["windows"][0]["tag"], "5 hour")
        self.assertEqual(snap["windows"][0]["time_left_percent"], 40.0)
        self.assertEqual(snap["windows"][0]["time_left_text"], "2.0h left")
        self.assertEqual(usage_common.window_tag(5 * 3600), "5 hour")
        self.assertEqual(usage_common.window_tag(7 * 86400), "weekly")
        self.assertEqual(usage_common.window_tag(30 * 86400), "30d 0h 0m")
        self.assertFalse(usage_common.valid_windows_snapshot({**snap, "has_data": 1}))
        self.assertFalse(usage_common.valid_windows_snapshot({**snap, "left_percent": 101}))
        self.assertFalse(usage_common.valid_windows_snapshot({**snap, "windows": []}))
        self.assertFalse(usage_common.valid_windows_snapshot({**snap, "resets": [None]}))
        for bad_seconds in (0, -1):
            bad_win = {**snap, "windows": [{**snap["windows"][0], "window_seconds": bad_seconds}]}
            self.assertFalse(usage_common.valid_windows_snapshot(bad_win))
            self.cache.write_text(json.dumps(bad_win), encoding="utf-8")
            self.assertIsNone(usage_common.load_json_cache(str(self.cache)))
        missing_tag = {**snap, "windows": [{k: v for k, v in snap["windows"][0].items() if k != "tag"}]}
        self.assertFalse(usage_common.valid_windows_snapshot(missing_tag))
        self.cache.write_text(json.dumps(missing_tag), encoding="utf-8")
        loaded = usage_common.load_json_cache(str(self.cache))
        self.assertEqual(loaded["windows"][0]["tag"], "5 hour")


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
