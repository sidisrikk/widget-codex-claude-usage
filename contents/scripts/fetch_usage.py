#!/usr/bin/env python3
"""
fetch_usage.py - Codex / ChatGPT rate limit & usage fetcher for KDE Plasma widget
Fetches weekly rate limit window and individual reset credit expiration dates,
and outputs an enumerated resets list for a clean, minimal UI.
"""

import json
import os
import ssl
import sys
import time  # noqa: F401
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from codex_snapshot import build_snapshot, valid_cached_snapshot  # noqa: E402,F401
from usage_common import (format_relative_time, format_time_left, parse_iso_time, parse_retry_after,  # noqa: E402,F401
                          ensure_online, failure, request_json, run, write_json_atomic)

CACHE_FILE = os.path.expanduser("~/.cache/codex_usage.json")
AUTH_FILE = os.path.expanduser("~/.codex/auth.json")
USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
CREDITS_URL = "https://chatgpt.com/backend-api/wham/rate-limit-reset-credits"


def load_cache():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                # Older successful snapshots used Infinity for unknown countdowns.
                # Migrate that sentinel without discarding the rest of the snapshot.
                if isinstance(data, dict) and isinstance(data.get("resets"), list):
                    for index, reset in enumerate(data["resets"]):
                        if isinstance(reset, dict) and reset.get("remaining_seconds") == float("inf"):
                            reset["remaining_seconds"] = None
                        if isinstance(reset, dict) and reset.get("kind") == "credit" and not isinstance(reset.get("id"), str):
                            reset["id"] = f"credit_{index}"
                json.dumps(data, allow_nan=False)
                if valid_cached_snapshot(data):
                    return data
        except Exception:
            return None
    return None


def save_cache(data):
    write_json_atomic(CACHE_FILE, data)


def fetch_result(cached):
    if not os.path.exists(AUTH_FILE):
        return failure(cached, "no_auth", "Codex credentials not found. Please run 'codex login'.")
    try:
        with open(AUTH_FILE, "r", encoding="utf-8") as f:
            auth = json.load(f)
        tokens = auth.get("tokens", {})
        token = tokens.get("access_token")
        account_id = tokens.get("account_id")
        if not token:
            return failure(cached, "no_token", "No access token found in Codex credentials.")
        if not isinstance(token, str) or (account_id is not None and not isinstance(account_id, str)):
            raise ValueError("Invalid credential fields")
    except Exception:
        return failure(cached, "auth_error", "Failed to read Codex credentials.")

    ensure_online(urllib.parse.urlparse(USAGE_URL).hostname)
    headers = {"Authorization": f"Bearer {token}", "User-Agent": "Codex/0.160.0",
               "Accept": "application/json"}
    if account_id:
        headers["chatgpt-account-id"] = account_id
    ctx = ssl.create_default_context()
    data = request_json(USAGE_URL, headers, ctx, 10)
    # Credits are optional: neither request nor parsing failure invalidates quota.
    try:
        credits = request_json(CREDITS_URL, headers, ctx, 6).get("credits", [])
        result = build_snapshot(data, credits)
    except Exception:
        result = build_snapshot(data, [])
    save_cache(result)
    return result


def fetch():
    run(load_cache, fetch_result, "Auth token expired. Please run 'codex login'.",
        "Access denied. Check your Codex account and log in again.")


if __name__ == "__main__":
    fetch()
