#!/usr/bin/env python3
"""
fetch_usage.py - Codex / ChatGPT rate limit & usage fetcher for KDE Plasma widget
Fetches weekly rate limit window and individual reset credit expiration dates,
and outputs an enumerated resets list for a clean, minimal UI.
"""

import sys
import os
import json
import time
import ssl
import math
import urllib.parse
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from usage_common import (format_relative_time, format_time_left, parse_iso_time, parse_retry_after,  # noqa: E402,F401
                          ensure_online, failure, request_json, run, write_json_atomic)

CACHE_FILE = os.path.expanduser("~/.cache/codex_usage.json")
AUTH_FILE = os.path.expanduser("~/.codex/auth.json")
USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
CREDITS_URL = "https://chatgpt.com/backend-api/wham/rate-limit-reset-credits"

def valid_cached_snapshot(data):
    """Match the frontend snapshot contract before attaching cached quota."""
    if (not isinstance(data, dict) or data.get("has_data") is not True
            or not isinstance(data.get("resets"), list)):
        return False
    def number(value):
        return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
    if not all(isinstance(data.get(key), str) for key in
               ("plan", "reset_in", "reset_formatted", "updated_formatted")):
        return False
    if not all(number(data.get(key)) for key in
               ("used_percent", "left_percent", "cycle_elapsed_percent",
                "cycle_elapsed_days", "cycle_remaining_days", "updated_at")):
        return False
    if not all(0 <= data[key] <= 100 for key in ("used_percent", "left_percent")):
        return False
    if data["updated_at"] < 0 or not all(isinstance(data.get(key), bool) for key in ("allowed", "limit_reached")):
        return False
    if "has_session" in data:
        if not isinstance(data["has_session"], bool):
            return False
        if data["has_session"]:
            if not all(number(data.get(key)) for key in ("session_used_percent", "session_left_percent")):
                return False
            if not all(0 <= data[key] <= 100 for key in ("session_used_percent", "session_left_percent")):
                return False
            if not all(isinstance(data.get(key), str) for key in ("session_reset_in", "session_reset_formatted")):
                return False
            if "session_time_left_percent" in data and not number(data["session_time_left_percent"]):
                return False
            if "session_time_left_text" in data and not isinstance(data["session_time_left_text"], str):
                return False
    if "weekly_left_percent" in data and (not number(data["weekly_left_percent"]) or not (0 <= data["weekly_left_percent"] <= 100)):
        return False
    if "weekly_used_percent" in data and (not number(data["weekly_used_percent"]) or not (0 <= data["weekly_used_percent"] <= 100)):
        return False
    for reset in data["resets"]:
        if not isinstance(reset, dict) or not all(isinstance(reset.get(key), str) for key in
                                                ("id", "label", "kind", "countdown", "date", "detail")):
            return False
        if not isinstance(reset.get("is_urgent"), bool) or "remaining_seconds" not in reset:
            return False
        if reset["remaining_seconds"] is not None and not number(reset["remaining_seconds"]):
            return False
    return True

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

def build_snapshot(data, credits_list):
    # Extract candidate rate limit windows (primary and optional secondary)
    rate_limit = data.get("rate_limit", {})
    candidates = []
    for key in ("primary_window", "secondary_window"):
        w = rate_limit.get(key)
        if isinstance(w, dict) and "used_percent" in w:
            candidates.append(w)
    if not candidates:
        raise ValueError("No rate limit window found")

    plan = data.get("plan_type", "Standard")
    allowed = rate_limit.get("allowed", True)
    limit_reached = rate_limit.get("limit_reached", False)
    if not isinstance(plan, str) or not isinstance(allowed, bool) or not isinstance(limit_reached, bool):
        raise ValueError("Invalid quota metadata")

    # Classify candidate windows dynamically by limit_window_seconds
    session_window = None
    weekly_window = None
    for w in candidates:
        win_sec = w.get("limit_window_seconds", 604800)
        if win_sec <= 21600:
            if session_window is None:
                session_window = w
        else:
            if weekly_window is None:
                weekly_window = w

    if weekly_window is None and session_window is None:
        raise ValueError("Invalid rate limit windows")
    if weekly_window is None and len(candidates) == 1:
        weekly_window = session_window
        session_window = None

    # Weekly window parsing
    weekly_used_pct = weekly_window["used_percent"]
    weekly_reset_at = weekly_window.get("reset_at")
    weekly_reset_seconds = weekly_window.get("reset_after_seconds", 0)
    weekly_limit_window = weekly_window.get("limit_window_seconds", 604800)
    for value in (weekly_used_pct, weekly_reset_seconds, weekly_limit_window):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("Invalid quota number")
    if not 0.0 <= weekly_used_pct <= 100.0:
        raise ValueError("Invalid used percentage")
    if weekly_reset_seconds < 0 or weekly_limit_window <= 0:
        raise ValueError("Invalid quota duration")
    weekly_left_pct = 100 - weekly_used_pct

    # 7-day cycle calculations
    elapsed_seconds = max(0, weekly_limit_window - weekly_reset_seconds)
    cycle_elapsed_pct = min(100.0, max(0.0, (elapsed_seconds / float(weekly_limit_window)) * 100.0)) if weekly_limit_window > 0 else 0
    elapsed_days = round(elapsed_seconds / 86400.0, 1)
    remaining_days = round(weekly_reset_seconds / 86400.0, 1)

    # Weekly reset format
    reset_formatted = "--"
    if weekly_reset_at:
        try:
            dt = datetime.fromtimestamp(weekly_reset_at, tz=timezone.utc).astimezone()
            reset_formatted = dt.strftime("%a, %d %b %H:%M")
        except Exception:
            pass

    reset_in_str = format_relative_time(weekly_reset_seconds) if weekly_reset_seconds else "--"

    # Optional 5-hour session window parsing
    has_session = session_window is not None
    session_used_pct = 0
    session_left_pct = 100
    session_reset_in_str = "--"
    session_reset_formatted = "--"
    session_time_left_pct = 0.0
    session_time_left_text = "—"
    session_reset_seconds = 0

    if has_session:
        session_used_pct = session_window["used_percent"]
        session_reset_at = session_window.get("reset_at")
        session_reset_seconds = session_window.get("reset_after_seconds", 0)
        session_limit_window = session_window.get("limit_window_seconds", 18000)
        for value in (session_used_pct, session_reset_seconds, session_limit_window):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("Invalid session quota number")
        if not 0.0 <= session_used_pct <= 100.0:
            raise ValueError("Invalid session used percentage")
        if session_reset_seconds < 0 or session_limit_window <= 0:
            raise ValueError("Invalid session quota duration")
        session_left_pct = 100 - session_used_pct
        if session_reset_at:
            try:
                s_dt = datetime.fromtimestamp(session_reset_at, tz=timezone.utc).astimezone()
                session_reset_formatted = s_dt.strftime("%a, %d %b %H:%M")
            except Exception:
                pass
        session_reset_in_str = format_relative_time(session_reset_seconds) if session_reset_seconds else "--"
        if session_reset_seconds > 0 and session_limit_window > 0:
            session_time_left_pct = round(min(100.0, session_reset_seconds * 100.0 / float(session_limit_window)), 1)
            session_time_left_text = format_time_left(session_reset_seconds)

    # Top-level used/left tracks the bottleneck window
    if has_session:
        left_pct = min(session_left_pct, weekly_left_pct)
        used_pct = max(session_used_pct, weekly_used_pct)
    else:
        left_pct = weekly_left_pct
        used_pct = weekly_used_pct

    # Enumerate all resets
    resets = []

    if has_session:
        resets.append({
            "id": "reset_session",
            "label": "Session (5h)",
            "kind": "session",
            "countdown": session_reset_in_str,
            "date": session_reset_formatted,
            "detail": f"{session_left_pct}% quota left",
            "is_urgent": session_left_pct < 20,
            "remaining_seconds": session_reset_seconds if session_reset_seconds > 0 else None,
        })

    # Weekly Quota Window
    resets.append({
        "id": "reset_weekly",
        "label": "Weekly",
        "kind": "weekly",
        "countdown": reset_in_str,
        "date": reset_formatted,
        "detail": f"{weekly_left_pct}% quota left",
        "is_urgent": weekly_left_pct < 20,
        "remaining_seconds": weekly_reset_seconds if weekly_reset_seconds > 0 else None,
    })

    # Individual Credit Tokens
    now_utc = datetime.now(timezone.utc)
    credits_list = [credit for credit in credits_list if isinstance(credit, dict)] if isinstance(credits_list, list) else []
    for idx, credit in enumerate(credits_list):
        exp_iso = credit.get("expires_at")
        exp_countdown = "Available"
        exp_date_str = "--"
        sec_left = None

        if exp_iso:
            exp_dt = parse_iso_time(exp_iso)
            if exp_dt:
                sec_left = int((exp_dt - now_utc).total_seconds())
                exp_date_str = exp_dt.astimezone().strftime("%a, %d %b %H:%M")
                if sec_left > 0:
                    exp_countdown = format_relative_time(sec_left)
                else:
                    exp_countdown = "Expired"

        is_urgent = False
        remaining_sec = None
        if sec_left is not None:
            if sec_left > 0:
                remaining_sec = sec_left
                is_urgent = sec_left < 86400
            else:
                remaining_sec = None

        if sec_left is not None:
            exp_status = "Expired" if sec_left <= 0 else "Expires"
        else:
            exp_status = "Credit token"

        resets.append({
            "id": credit["id"] if isinstance(credit.get("id"), str) else f"credit_{idx}",
            "label": "Credit",
            "kind": "credit",
            "countdown": exp_countdown,
            "date": exp_date_str,
            "detail": exp_status,
            "is_urgent": is_urgent,
            "remaining_seconds": remaining_sec,
        })

    # If no individual credits fetched but count > 0, fallback to general items
    if not credits_list:
        credit_summary = data.get("rate_limit_reset_credits")
        available_credits = credit_summary.get("available_count", 0) if isinstance(credit_summary, dict) else 0
        if isinstance(available_credits, bool) or not isinstance(available_credits, int) or available_credits < 0:
            available_credits = 0
        for i in range(available_credits):
            resets.append({
                "id": f"credit_fallback_{i}",
                "label": "Credit",
                "kind": "credit",
                "countdown": "Ready",
                "date": "Available",
                "detail": "Credit token",
                "is_urgent": False,
                "remaining_seconds": None,
            })

    # Sort which resets will reach first (chronological order)
    resets.sort(key=lambda r: r["remaining_seconds"] if r["remaining_seconds"] is not None else float("inf"))

    now_ts = int(time.time())
    result = {
        "status": "ok",
        "cached": False,
        "has_data": True,
        "retryable": False,
        "retry_after_seconds": None,
        "attempted_at": now_ts,
        "plan": plan,
        "used_percent": used_pct,
        "left_percent": left_pct,
        "weekly_used_percent": weekly_used_pct,
        "weekly_left_percent": weekly_left_pct,
        "has_session": has_session,
        "session_used_percent": session_used_pct,
        "session_left_percent": session_left_pct,
        "session_reset_in": session_reset_in_str,
        "session_reset_formatted": session_reset_formatted,
        "session_time_left_percent": session_time_left_pct,
        "session_time_left_text": session_time_left_text,
        "cycle_elapsed_percent": round(cycle_elapsed_pct, 1),
        "cycle_elapsed_days": elapsed_days,
        "cycle_remaining_days": remaining_days,
        "reset_in": reset_in_str,
        "reset_formatted": reset_formatted,
        "resets": resets,
        "allowed": allowed,
        "limit_reached": limit_reached or (has_session and session_used_pct >= 100) or weekly_used_pct >= 100,
        "updated_at": now_ts,
        "updated_formatted": datetime.fromtimestamp(now_ts).strftime("%H:%M:%S"),
    }

    json.dumps(result, allow_nan=False)
    return result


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
