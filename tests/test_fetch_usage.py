import copy
import http.client
import json
from pathlib import Path
import ssl
import unittest
import urllib.error
from unittest.mock import patch

from fetch_usage_support import FetchUsageCase, NOW, USAGE, backend, http_error, response


class FetchUsageTests(FetchUsageCase):
    def test_success_and_strict_json_credit_fallback(self):
        self.urlopen.side_effect = [response(USAGE), http_error(503)]
        result = self.run_fetch()
        self.assertEqual(result["status"], "ok")
        self.assertFalse(result["retryable"])
        self.assertFalse(result["cached"])
        self.assertTrue(result["has_data"])
        self.assertEqual(result["updated_at"], NOW)
        self.assertEqual(result["left_percent"], 75)
        self.assertEqual(len(result["resets"]), 3)
        self.assertIsNone(result["resets"][-1]["remaining_seconds"])
        self.assertEqual(json.loads(self.cache.read_text()), result)
        self.assertEqual(self.urlopen.call_count, 2)
        self.assertEqual([call.kwargs["timeout"] for call in self.urlopen.call_args_list], [10, 6])

    def test_optional_credit_failures_do_not_invalidate_quota(self):
        for credit in (TimeoutError(), response(b"bad json"), response({"credits": [None]}),
                       response({"credits": None}), response({"credits": [{"expires_at": "invalid"}]})):
            with self.subTest(credit=credit):
                self.urlopen.side_effect = [response(USAGE), credit]
                self.assertEqual(self.run_fetch()["status"], "ok")

    def test_http_classification_and_full_snapshot_preservation(self):
        snapshot = self.seed_cache()
        for code in (408, 429, 500, 502, 503, 599, 401, 403, 400, 404, 302):
            with self.subTest(code=code):
                self.urlopen.reset_mock()
                self.urlopen.side_effect = http_error(code, "60")
                result = self.run_fetch()
                self.assertEqual(result["retryable"], code in (408, 429) or 500 <= code <= 599)
                expected_status = "auth_expired" if code == 401 else "auth_error" if code == 403 else "error"
                self.assertEqual(result["status"], expected_status)
                self.assertEqual(result["retry_after_seconds"], 60 if code == 429 else None)
                if code in (401, 403):
                    self.assertIn("log", result["error_message"])
                self.assertEqual(self.urlopen.call_count, 1)
                self.assert_preserved(result, snapshot)

    def test_malformed_optional_credit_ids_and_details_preserve_quota(self):
        for credit_id in (None, 42, True, [], {}, "valid"):
            with self.subTest(credit_id=credit_id):
                self.urlopen.side_effect = [response(USAGE), response({"credits": [
                    None, {"id": credit_id, "expires_at": {"invalid": "date"}},
                ]})]
                result = self.run_fetch()
                self.assertEqual(result["status"], "ok")
                self.assertEqual(result["left_percent"], 75)
                credit = next(item for item in result["resets"] if item["kind"] == "credit")
                self.assertIsInstance(credit["id"], str)
                self.assertEqual(json.loads(self.cache.read_text()), result)

    def test_malformed_optional_credit_fallback_preserves_quota(self):
        for summary in (None, [], "bad", {"available_count": None},
                        {"available_count": "2"}, {"available_count": 2.5},
                        {"available_count": True}, {"available_count": -1},
                        {"available_count": {}}):
            with self.subTest(summary=summary):
                usage = copy.deepcopy(USAGE)
                usage["rate_limit_reset_credits"] = summary
                self.urlopen.side_effect = [response(usage), http_error(503)]
                result = self.run_fetch()
                self.assertEqual(result["status"], "ok")
                self.assertEqual(result["left_percent"], 75)
                self.assertEqual(len(result["resets"]), 1)

    def test_network_timeout_tls_and_unexpected_errors(self):
        snapshot = self.seed_cache()
        for error, retryable in (
            (urllib.error.URLError("DNS unavailable"), True),
            (urllib.error.URLError(TimeoutError()), True),
            (TimeoutError(), True), (ConnectionResetError(), True),
            (http.client.IncompleteRead(b"partial", 10), True),
            (urllib.error.URLError(http.client.IncompleteRead(b"partial", 10)), True),
            (ssl.SSLEOFError("interrupted"), True),
            (urllib.error.URLError(ssl.SSLEOFError("interrupted")), True),
            (ssl.SSLError("TLS validation"), False),
            (urllib.error.URLError(ssl.SSLError("TLS validation")), False),
            (ssl.SSLCertVerificationError("certificate"), False),
            (urllib.error.URLError(ssl.SSLCertVerificationError("certificate")), False),
            (ValueError("parse failure"), False), (RuntimeError("unexpected"), False),
        ):
            with self.subTest(error=error):
                self.urlopen.side_effect = error
                result = self.run_fetch()
                self.assertEqual(result["retryable"], retryable)
                self.assertIsNone(result["retry_after_seconds"])
                self.assert_preserved(result, snapshot)

    def test_credentials_failures_preserve_cache_without_requests(self):
        snapshot = self.seed_cache()
        for text, status in ((None, "no_auth"), ("bad json", "auth_error"),
                             ('{"tokens": {}}', "no_token"), ('[]', "auth_error"),
                             ('{"tokens": null}', "auth_error")):
            with self.subTest(text=text):
                if text is None:
                    self.auth.unlink()
                else:
                    self.auth.write_text(text)
                result = self.run_fetch()
                self.assertEqual(result["status"], status)
                self.assertFalse(result["retryable"])
                self.assert_preserved(result, snapshot)
        self.urlopen.assert_not_called()
        self.ensure_online.assert_not_called()

    def test_unreadable_auth(self):
        self.auth.unlink()
        self.auth.mkdir()
        result = self.run_fetch()
        self.assertEqual(result["status"], "auth_error")
        self.assertFalse(result["has_data"])
        self.urlopen.assert_not_called()
        self.ensure_online.assert_not_called()

    def test_preflight_offline_preserves_cache_without_http_requests(self):
        snapshot = self.seed_cache()
        self.ensure_online.side_effect = OSError("No default network route")
        result = self.run_fetch()
        self.assertEqual(result["status"], "offline")
        self.assertTrue(result["retryable"])
        self.assert_preserved(result, snapshot)
        self.ensure_online.assert_called_once_with("chatgpt.com")
        self.urlopen.assert_not_called()

    def test_retry_after_seconds_date_past_and_invalid(self):
        from email.utils import formatdate
        for header, expected in (("120", 120), (" 0 ", 0),
                                 (formatdate(NOW + 90, usegmt=True), 90),
                                 (formatdate(NOW - 90, usegmt=True), 0),
                                 ("-1", None), ("1.5", None), ("NaN", None),
                                 ("tomorrow", None), (None, None), ("", None)):
            with self.subTest(header=header):
                self.urlopen.side_effect = http_error(429, header)
                self.assertEqual(self.run_fetch()["retry_after_seconds"], expected)

    def test_cache_write_failure_logs_only_stderr(self):
        self.cache.mkdir()
        self.urlopen.side_effect = [response(USAGE), response({"credits": []})]
        self.assertEqual(self.run_fetch()["status"], "ok")

    def test_cache_write_is_fsynced_and_atomically_replaced(self):
        snapshot = backend.build_snapshot(copy.deepcopy(USAGE), [])
        self.cache.write_text('{"old": true}')
        real_fsync = backend.os.fsync
        real_replace = backend.os.replace
        with patch.object(backend.os, "fsync", wraps=real_fsync) as fsync_mock, \
             patch.object(backend.os, "replace", wraps=real_replace) as replace_mock:
            backend.save_cache(snapshot)
        fsync_mock.assert_called_once()
        replace_mock.assert_called_once()
        temporary, destination = replace_mock.call_args.args
        self.assertEqual(Path(temporary).parent, self.cache.parent)
        self.assertNotEqual(Path(temporary), self.cache)
        self.assertEqual(Path(destination), self.cache)
        self.assertFalse(Path(temporary).exists())
        self.assertEqual(json.loads(self.cache.read_text()), snapshot)

    def test_unexpected_failure_is_json(self):
        with patch.object(backend, "load_cache", side_effect=RuntimeError("unexpected")):
            result = self.run_fetch()
        self.assertEqual(result["status"], "error")
        self.assertFalse(result["retryable"])
        self.assertFalse(result["has_data"])


if __name__ == "__main__":
    unittest.main()
