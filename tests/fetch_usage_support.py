import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
import urllib.request
from unittest.mock import Mock, patch


spec = importlib.util.spec_from_file_location(
    "fetch_usage", Path(__file__).resolve().parents[1] / "contents/scripts/fetch_usage.py")
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)

NOW = 1800000000
USAGE = {
    "plan_type": "Plus",
    "rate_limit": {
        "primary_window": {"used_percent": 25, "reset_after_seconds": 86400,
                           "reset_at": NOW + 86400, "limit_window_seconds": 604800},
        "allowed": True, "limit_reached": False,
    },
    "rate_limit_reset_credits": {"available_count": 2},
}


def response(data):
    resp = Mock()
    resp.__enter__ = Mock(return_value=resp)
    resp.__exit__ = Mock(return_value=False)
    resp.read.return_value = data if isinstance(data, bytes) else json.dumps(data).encode()
    return resp


def http_error(code, retry_after=None):
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return urllib.error.HTTPError(backend.USAGE_URL, code, "mock", headers, None)


class FetchUsageCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.auth = Path(self.temp.name) / "auth.json"
        self.cache = Path(self.temp.name) / "cache.json"
        self.auth.write_text(json.dumps({"tokens": {"access_token": "mock-token"}}))
        for target, value in (("AUTH_FILE", str(self.auth)), ("CACHE_FILE", str(self.cache))):
            p = patch.object(backend, target, value)
            p.start()
            self.addCleanup(p.stop)
        self.clock = patch.object(backend.time, "time", return_value=NOW)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.tls = patch.object(backend.ssl, "create_default_context", return_value=Mock())
        self.tls.start()
        self.addCleanup(self.tls.stop)
        self.network = patch.object(urllib.request, "urlopen")
        self.urlopen = self.network.start()
        self.addCleanup(self.network.stop)
        self.urlopen.side_effect = AssertionError("Unconfigured mock request")
        self.online = patch.object(backend, "ensure_online")
        self.ensure_online = self.online.start()
        self.addCleanup(self.online.stop)

    def run_fetch(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            backend.fetch()
        text = stdout.getvalue()
        self.assertEqual(len(text.splitlines()), 1)

        def reject_constant(value):
            raise AssertionError(f"Nonfinite JSON: {value}")

        result = json.loads(text, parse_constant=reject_constant)
        json.dumps(result, allow_nan=False)
        self.assertIsInstance(result["retryable"], bool)
        self.assertIsInstance(result["has_data"], bool)
        self.assertEqual(result["attempted_at"], NOW)
        delay = result["retry_after_seconds"]
        self.assertTrue(delay is None or delay >= 0)
        return result

    def seed_cache(self):
        snapshot = backend.build_snapshot(copy.deepcopy(USAGE), [])
        snapshot.update(updated_at=NOW - 100, updated_formatted="old time",
                        future_snapshot_field={"nested": [1, 2, 3]})
        self.cache.write_text(json.dumps(snapshot))
        return snapshot

    def assert_preserved(self, result, snapshot):
        overrides = {"status", "error_message", "cached", "has_data", "retryable",
                     "retry_after_seconds", "attempted_at"}
        for key, value in snapshot.items():
            if key not in overrides:
                self.assertEqual(result[key], value, key)
        self.assertTrue(result["cached"])
        self.assertTrue(result["has_data"])
        self.assertEqual(json.loads(self.cache.read_text()), snapshot)
