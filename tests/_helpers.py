"""Shared test harness and helpers for provider fetcher and script tests."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
import urllib.request
from unittest.mock import Mock, patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "contents" / "scripts"
NOW = 1800000000


def load_script(name, filename=None):
    path = SCRIPTS_DIR / (filename or f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def mock_response(data):
    resp = Mock()
    resp.__enter__ = Mock(return_value=resp)
    resp.__exit__ = Mock(return_value=False)
    resp.read.return_value = data if isinstance(data, bytes) else json.dumps(data).encode()
    return resp


def http_error(url, code, retry_after=None):
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return urllib.error.HTTPError(url, code, "mock", headers, None)


class FetcherTestCase(unittest.TestCase):
    def setup_fetcher(self, backend, now=NOW, auth_name=None, auth_text=None,
                      mock_http=False, mock_datetime=False):
        self.backend = backend
        self.now = now
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name) / "cache.json"
        patches = [
            patch.object(backend, "CACHE_FILE", str(self.cache)),
            patch.object(backend.time, "time", return_value=now),
            patch.object(backend, "ensure_online"),
        ]
        if auth_name is not None:
            self.auth = Path(self.temp.name) / auth_name
            if auth_text is not None:
                self.auth.write_text(auth_text)
            patches.append(patch.object(backend, "AUTH_FILE", str(self.auth)))
        if mock_datetime:
            now_dt = backend.datetime.fromtimestamp(now, tz=backend.timezone.utc)
            fixed = Mock(wraps=backend.datetime)
            fixed.now = Mock(return_value=now_dt)
            patches.append(patch.object(backend, "datetime", fixed))
        if mock_http:
            patches.append(patch.object(backend.ssl, "create_default_context", return_value=Mock()))
            patches.append(patch.object(urllib.request, "urlopen"))
        started = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.ensure_online = started[2]
        if mock_http:
            self.urlopen = started[-1]
            self.urlopen.side_effect = AssertionError("Unconfigured mock request")

    def run_fetch(self, backend=None):
        target = backend or self.backend
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            target.fetch()
        text = stdout.getvalue()
        self.assertEqual(len(text.splitlines()), 1)

        def reject_constant(value):
            raise AssertionError(f"Nonfinite JSON: {value}")

        result = json.loads(text, parse_constant=reject_constant)
        json.dumps(result, allow_nan=False)
        self.assertIsInstance(result["retryable"], bool)
        self.assertIsInstance(result["has_data"], bool)
        self.assertEqual(result["attempted_at"], self.now)
        delay = result["retry_after_seconds"]
        self.assertTrue(delay is None or delay >= 0)
        return result

    def assert_preserved(self, result, snapshot, check_cache_file=False):
        overrides = {"status", "error_message", "cached", "has_data", "retryable",
                     "retry_after_seconds", "attempted_at"}
        for key, value in snapshot.items():
            if key not in overrides:
                self.assertEqual(result[key], value, key)
        self.assertTrue(result["cached"])
        self.assertTrue(result["has_data"])
        if check_cache_file:
            self.assertEqual(json.loads(self.cache.read_text()), snapshot)
