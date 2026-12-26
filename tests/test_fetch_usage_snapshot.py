import copy
import json
import unittest

from fetch_usage_support import FetchUsageCase, NOW, USAGE, backend, http_error, response


class FetchUsageSnapshotTests(FetchUsageCase):
    def test_legacy_credit_id_is_normalized_without_losing_network_retry(self):
        snapshot = self.seed_cache()
        snapshot["resets"].append({"id": None, "label": "Credit", "kind": "credit",
                                  "countdown": "Available", "date": "--", "detail": "Credit token",
                                  "is_urgent": False, "remaining_seconds": float("inf")})
        self.cache.write_text(json.dumps(snapshot))
        self.urlopen.side_effect = TimeoutError()
        result = self.run_fetch()
        self.assertTrue(result["retryable"])
        self.assertTrue(result["has_data"])
        self.assertEqual(result["updated_at"], snapshot["updated_at"])
        self.assertIsInstance(result["resets"][-1]["id"], str)
        self.assertIsNone(result["resets"][-1]["remaining_seconds"])

    def test_legacy_flat_cache_migrates_single_and_dual_windows(self):
        legacy_single = {
            "status": "ok", "cached": False, "has_data": True, "retryable": False,
            "retry_after_seconds": None, "attempted_at": NOW - 100, "plan": "Plus",
            "used_percent": 25, "left_percent": 75, "cycle_elapsed_percent": 40.0,
            "cycle_elapsed_days": 2.8, "cycle_remaining_days": 4.2,
            "reset_in": "4d 4h 48m", "reset_formatted": "Friday", "allowed": True,
            "limit_reached": False, "updated_at": NOW - 100, "updated_formatted": "old time",
            "resets": [{"id": "reset_weekly", "label": "weekly", "kind": "weekly",
                        "countdown": "4d 4h 48m", "date": "Friday", "detail": "75% quota left",
                        "is_urgent": False, "remaining_seconds": 362880}],
        }
        migrated_single = backend.migrate_legacy_cache(copy.deepcopy(legacy_single))
        self.assertTrue(backend.valid_cached_snapshot(migrated_single))
        self.assertEqual([w["id"] for w in migrated_single["windows"]], ["weekly"])
        self.assertEqual(migrated_single["windows"][0]["left_percent"], 75)
        self.assertEqual(migrated_single["windows"][0]["time_left_percent"], 60.0)
        self.assertNotIn("cycle_elapsed_percent", migrated_single)

        legacy_dual = copy.deepcopy(legacy_single)
        legacy_dual.update({
            "has_session": True, "session_used_percent": 10, "session_left_percent": 90,
            "session_reset_in": "2h 0m", "session_reset_formatted": "Today 20:00",
            "session_time_left_percent": 40.0, "session_time_left_text": "2.0h left",
            "weekly_used_percent": 25, "weekly_left_percent": 75,
        })
        legacy_dual["resets"].insert(0, {
            "id": "reset_session", "label": "5 hour", "kind": "session",
            "countdown": "2h 0m", "date": "Today 20:00", "detail": "90% quota left",
            "is_urgent": False, "remaining_seconds": 7200,
        })
        migrated_dual = backend.migrate_legacy_cache(legacy_dual)
        self.assertTrue(backend.valid_cached_snapshot(migrated_dual))
        self.assertEqual([w["id"] for w in migrated_dual["windows"]], ["session", "weekly"])
        self.assertEqual(migrated_dual["windows"][0]["left_percent"], 90)
        self.assertEqual(migrated_dual["windows"][1]["left_percent"], 75)
        self.assertNotIn("has_session", migrated_dual)

        invalid_legacy = copy.deepcopy(legacy_single)
        invalid_legacy["cycle_elapsed_days"] = "old"
        self.assertIsNone(backend.migrate_legacy_cache(invalid_legacy))

    def test_invalid_cache_schema_does_not_poison_network_retry(self):
        for field, value in (("plan", None), ("updated_at", -1), ("used_percent", True),
                             ("used_percent", -0.1), ("left_percent", 100.1),
                             ("has_data", 1), ("has_data", False),
                             ("windows", []), ("resets", [None]), ("limit_reached", "no")):
            with self.subTest(field=field):
                snapshot = self.seed_cache()
                snapshot[field] = value
                self.cache.write_text(json.dumps(snapshot))
                self.urlopen.side_effect = TimeoutError()
                result = self.run_fetch()
                self.assertTrue(result["retryable"])
                self.assertFalse(result["has_data"])
                self.assertIsNone(result["updated_at"])

        for bad_seconds in (0, -1):
            with self.subTest(window_seconds=bad_seconds):
                snapshot = self.seed_cache()
                snapshot["windows"][0]["window_seconds"] = bad_seconds
                self.cache.write_text(json.dumps(snapshot))
                self.urlopen.side_effect = TimeoutError()
                result = self.run_fetch()
                self.assertEqual(result["status"], "offline")
                self.assertTrue(result["retryable"])
                self.assertFalse(result["has_data"])
                self.assertIsNone(result["updated_at"])

    def test_cached_percentages_and_has_data_use_strict_validation(self):
        snapshot = backend.build_snapshot(copy.deepcopy(USAGE), [])
        self.assertTrue(backend.valid_cached_snapshot(snapshot))
        for field, value in (("used_percent", -0.1), ("used_percent", 100.1),
                             ("left_percent", -0.1), ("left_percent", 100.1),
                             ("used_percent", float("inf")), ("left_percent", float("nan")),
                             ("has_data", 1), ("has_data", "true"), ("has_data", False),
                             ("has_data", None)):
            with self.subTest(field=field, value=value):
                candidate = copy.deepcopy(snapshot)
                if value is None:
                    candidate.pop(field)
                else:
                    candidate[field] = value
                self.assertFalse(backend.valid_cached_snapshot(candidate))

    def test_missing_corrupt_unreadable_cache_has_no_pretend_quota(self):
        for kind in ("missing", "corrupt", "unreadable", "nonfinite", "empty"):
            with self.subTest(kind=kind):
                if self.cache.is_dir():
                    self.cache.rmdir()
                elif self.cache.exists():
                    self.cache.unlink()
                if kind == "unreadable":
                    self.cache.mkdir()
                elif kind == "corrupt":
                    self.cache.write_text("bad json")
                elif kind == "nonfinite":
                    self.cache.write_text('{"left_percent": NaN, "used_percent": 0}')
                elif kind == "empty":
                    self.cache.write_text("{}")
                self.urlopen.side_effect = http_error(429)
                result = self.run_fetch()
                self.assertFalse(result["has_data"])
                self.assertFalse(result["cached"])
                self.assertNotIn("left_percent", result)
                self.assertNotIn("used_percent", result)
                self.assertIsNone(result["updated_at"])
                self.assertIsNone(result["updated_formatted"])

    def test_parsing_and_nonfinite_responses_are_permanent(self):
        for data in (b"not json", b"\xff", [], {},
                     {"rate_limit": {"primary_window": {"used_percent": float("nan")}}},
                     {"rate_limit": {"primary_window": {"used_percent": "25"}}}):
            with self.subTest(data=data):
                self.urlopen.side_effect = [response(data), response({"credits": []})]
                result = self.run_fetch()
                self.assertEqual(result["status"], "error")
                self.assertFalse(result["retryable"])
                self.assertFalse(result["has_data"])
                self.assertFalse(self.cache.exists())

    def test_invalid_cycle_durations_are_rejected_as_invalid_responses(self):
        for reset_after, window in ((-1, 604800), (1, 0), (1, -604800)):
            with self.subTest(reset_after=reset_after, window=window):
                usage = copy.deepcopy(USAGE)
                primary = usage["rate_limit"]["primary_window"]
                primary["reset_after_seconds"] = reset_after
                primary["limit_window_seconds"] = window
                self.urlopen.side_effect = [response(usage), response({"credits": []})]
                result = self.run_fetch()
                self.assertEqual(result["status"], "error")
                self.assertFalse(result["has_data"])
                self.assertFalse(result["retryable"])
                self.assertFalse(self.cache.exists())

    def test_used_percentage_must_be_within_quota_range(self):
        for used_percent in (-0.1, 100.1):
            with self.subTest(used_percent=used_percent):
                usage = copy.deepcopy(USAGE)
                usage["rate_limit"]["primary_window"]["used_percent"] = used_percent
                with self.assertRaises(ValueError):
                    backend.build_snapshot(usage, [])
                self.urlopen.side_effect = [response(usage), response({"credits": []})]
                result = self.run_fetch()
                self.assertEqual(result["status"], "error")
                self.assertFalse(result["has_data"])
                self.assertFalse(self.cache.exists())
        for used_percent in (0.0, 100.0):
            with self.subTest(boundary=used_percent):
                usage = copy.deepcopy(USAGE)
                usage["rate_limit"]["primary_window"]["used_percent"] = used_percent
                snapshot = backend.build_snapshot(usage, [])
                self.assertEqual(snapshot["used_percent"], used_percent)
                self.assertEqual(snapshot["left_percent"], 100.0 - used_percent)

    def test_invalid_quota_metadata_is_not_cached_as_success(self):
        for field, value in (("plan_type", {"unexpected": "object"}),
                             ("allowed", "yes"), ("limit_reached", 0)):
            with self.subTest(field=field):
                usage = copy.deepcopy(USAGE)
                if field == "plan_type":
                    usage[field] = value
                else:
                    usage["rate_limit"][field] = value
                self.urlopen.side_effect = [response(usage), response({"credits": []})]
                result = self.run_fetch()
                self.assertEqual(result["status"], "error")
                self.assertFalse(result["has_data"])
                self.assertFalse(self.cache.exists())

    def test_fractional_relative_time_is_formatted_as_whole_seconds(self):
        self.assertEqual(backend.format_relative_time(90061.9), "1d 1h 1m")

    def test_zero_reset_and_credit_dates_emit_finite_json(self):
        usage = copy.deepcopy(USAGE)
        usage["rate_limit"]["primary_window"]["reset_after_seconds"] = 0
        self.urlopen.side_effect = [response(usage), response({"credits": [
            {"id": "expired", "expires_at": "2020-01-01T00:00:00Z"},
            {"id": "naive", "expires_at": "2099-01-01T00:00:00"},
            {"id": "unknown"},
        ]})]
        result = self.run_fetch()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["resets"]), 4)

    def test_legacy_infinite_countdowns_preserve_snapshot(self):
        snapshot = self.seed_cache()
        legacy = copy.deepcopy(snapshot)
        for reset in legacy["resets"]:
            if reset["remaining_seconds"] is None:
                reset["remaining_seconds"] = float("inf")
        self.cache.write_text(json.dumps(legacy))
        before = self.cache.read_text()
        self.urlopen.side_effect = http_error(503)
        result = self.run_fetch()
        for key, value in snapshot.items():
            if key not in {"status", "cached", "retryable", "attempted_at"}:
                self.assertEqual(result[key], value, key)
        self.assertTrue(result["has_data"])
        self.assertEqual(self.cache.read_text(), before)

    def test_dual_window_plus_plan_extracts_session_and_weekly_with_bottleneck(self):
        dual_usage = {
            "plan_type": "plus",
            "rate_limit": {
                "allowed": True,
                "limit_reached": False,
                "primary_window": {
                    "used_percent": 3,
                    "limit_window_seconds": 18000,
                    "reset_after_seconds": 17500,
                    "reset_at": NOW + 17500,
                },
                "secondary_window": {
                    "used_percent": 32,
                    "limit_window_seconds": 604800,
                    "reset_after_seconds": 223000,
                    "reset_at": NOW + 223000,
                },
            },
            "rate_limit_reset_credits": {"available_count": 0},
        }
        self.urlopen.side_effect = [response(dual_usage), http_error(503)]
        result = self.run_fetch()
        self.assertEqual(result["status"], "ok")
        self.assertEqual([w["id"] for w in result["windows"]], ["session", "weekly"])
        session, weekly = result["windows"]
        self.assertEqual((session["used_percent"], session["left_percent"]), (3.0, 97))
        self.assertEqual((weekly["used_percent"], weekly["left_percent"]), (32.0, 68))
        self.assertEqual(result["left_percent"], 68)
        self.assertEqual(result["used_percent"], 32.0)
        labels = [r["label"] for r in result["resets"]]
        self.assertIn("5 hour", labels)
        self.assertIn("weekly", labels)
        self.assertEqual(result["resets"][0]["label"], "5 hour")
        self.assertEqual(result["resets"][1]["label"], "weekly")
        self.assertTrue(backend.valid_cached_snapshot(result))

    def test_cached_windows_validation(self):
        dual_usage = {
            "plan_type": "plus",
            "rate_limit": {
                "allowed": True,
                "limit_reached": False,
                "primary_window": {
                    "used_percent": 5,
                    "limit_window_seconds": 18000,
                    "reset_after_seconds": 10000,
                    "reset_at": NOW + 10000,
                },
                "secondary_window": {
                    "used_percent": 20,
                    "limit_window_seconds": 604800,
                    "reset_after_seconds": 200000,
                    "reset_at": NOW + 200000,
                },
            },
            "rate_limit_reset_credits": {"available_count": 0},
        }
        snapshot = backend.build_snapshot(dual_usage, [])
        self.assertTrue(backend.valid_cached_snapshot(snapshot))
        for field, value in (("used_percent", -1), ("used_percent", 101),
                             ("left_percent", -1), ("left_percent", 101),
                             ("reset_in", 123), ("reset_formatted", None),
                             ("time_left_percent", 101), ("limit_reached", "no")):
            with self.subTest(field=field, value=value):
                candidate = copy.deepcopy(snapshot)
                candidate["windows"][0][field] = value
                self.assertFalse(backend.valid_cached_snapshot(candidate))
        bad_resets = copy.deepcopy(snapshot)
        bad_resets.pop("resets")
        self.assertFalse(backend.valid_cached_snapshot(bad_resets))

    def test_two_short_windows_do_not_crash_and_invalid_duration_rejected(self):
        two_short = {
            "plan_type": "plus",
            "rate_limit": {
                "allowed": True,
                "limit_reached": False,
                "primary_window": {"used_percent": 12, "limit_window_seconds": 18000, "reset_after_seconds": 3600},
                "secondary_window": {"used_percent": 40, "limit_window_seconds": 18000, "reset_after_seconds": 7200},
            },
        }
        snapshot = backend.build_snapshot(two_short, [])
        self.assertTrue(backend.valid_cached_snapshot(snapshot))
        self.assertEqual(len(snapshot["windows"]), 1)
        self.assertEqual(snapshot["left_percent"], 88)

        for bad in ("5h", True, None, 0, -10):
            with self.subTest(limit_window_seconds=bad):
                usage = copy.deepcopy(USAGE)
                usage["rate_limit"]["primary_window"]["limit_window_seconds"] = bad
                with self.assertRaises(ValueError):
                    backend.build_snapshot(usage, [])
                self.urlopen.side_effect = [response(usage), response({"credits": []})]
                result = self.run_fetch()
                self.assertEqual(result["status"], "error")
                self.assertFalse(result["retryable"])


if __name__ == "__main__":
    unittest.main()
