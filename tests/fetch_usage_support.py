import copy
import json

from _helpers import FetcherTestCase, NOW, http_error as _http_error, load_script, mock_response as response

backend = load_script("fetch_usage")

USAGE = {
    "plan_type": "Plus",
    "rate_limit": {
        "primary_window": {"used_percent": 25, "reset_after_seconds": 86400,
                           "reset_at": NOW + 86400, "limit_window_seconds": 604800},
        "allowed": True, "limit_reached": False,
    },
    "rate_limit_reset_credits": {"available_count": 2},
}


def http_error(code, retry_after=None):
    return _http_error(backend.USAGE_URL, code, retry_after)


class FetchUsageCase(FetcherTestCase):
    def setUp(self):
        self.setup_fetcher(
            backend,
            auth_name="auth.json",
            auth_text=json.dumps({"tokens": {"access_token": "mock-token"}}),
            mock_http=True,
        )

    def seed_cache(self):
        snapshot = backend.build_snapshot(copy.deepcopy(USAGE), [])
        snapshot.update(updated_at=NOW - 100, updated_formatted="old time",
                        future_snapshot_field={"nested": [1, 2, 3]})
        self.cache.write_text(json.dumps(snapshot))
        return snapshot

    def assert_preserved(self, result, snapshot, check_cache_file=True):
        super().assert_preserved(result, snapshot, check_cache_file=check_cache_file)
