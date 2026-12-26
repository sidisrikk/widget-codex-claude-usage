"""
codex_snapshot.py - Codex snapshot building, legacy cache migration, and validation helpers.
"""

import os
import sys
import time
from datetime import datetime, timedelta, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from codex_legacy import migrate_legacy_cache  # noqa: E402,F401
from usage_common import (  # noqa: E402
    format_relative_time,
    number,
    parse_iso_time,
    valid_windows_snapshot,
    window_entry,
    windows_snapshot,
)


def valid_cached_snapshot(data):
    """Match the frontend windows snapshot contract (with required resets list)."""
    return valid_windows_snapshot(data) and isinstance(data.get("resets"), list)


def _parse_window(window, default_seconds, prefix=""):
    used_pct = window["used_percent"]
    reset_at = window.get("reset_at")
    reset_seconds = window.get("reset_after_seconds", 0)
    limit_window = window.get("limit_window_seconds", default_seconds)
    for value in (used_pct, reset_seconds, limit_window):
        if not number(value):
            raise ValueError(f"Invalid {prefix}quota number")
    if not 0.0 <= used_pct <= 100.0:
        raise ValueError(f"Invalid {prefix}used percentage")
    if reset_seconds < 0 or limit_window <= 0:
        raise ValueError(f"Invalid {prefix}quota duration")
    reset_formatted = "--"
    if reset_at:
        try:
            dt = datetime.fromtimestamp(reset_at, tz=timezone.utc).astimezone()
            reset_formatted = dt.strftime("%a, %d %b %H:%M")
        except Exception:
            pass
    reset_in = format_relative_time(reset_seconds) if reset_seconds else "--"
    return used_pct, reset_seconds, limit_window, reset_in, reset_formatted


def _to_window_entry(window_id, label, parsed, now_utc):
    used_pct, reset_seconds, limit_window, reset_in, reset_formatted = parsed
    reset_dt = (now_utc + timedelta(seconds=reset_seconds)) if reset_seconds > 0 else None
    entry = window_entry(window_id, label, limit_window, used_pct, reset_dt, now_utc)
    entry["reset_in"] = reset_in
    entry["reset_formatted"] = reset_formatted
    return entry


def _window_reset(reset_id, label, kind, entry):
    return {
        "id": reset_id,
        "label": label,
        "kind": kind,
        "countdown": entry["reset_in"],
        "date": entry["reset_formatted"],
        "detail": f"{entry['left_percent']}% quota left",
        "is_urgent": entry["left_percent"] < 20,
        "remaining_seconds": entry["remaining_seconds"],
    }


def _build_credit_resets(credits_list, data, now_utc):
    entries = []
    valid_credits = [credit for credit in credits_list if isinstance(credit, dict)] if isinstance(credits_list, list) else []
    for idx, credit in enumerate(valid_credits):
        exp_iso = credit.get("expires_at")
        exp_countdown = "Available"
        exp_date_str = "--"
        sec_left = None

        if exp_iso:
            exp_dt = parse_iso_time(exp_iso)
            if exp_dt:
                sec_left = int((exp_dt - now_utc).total_seconds())
                exp_date_str = exp_dt.astimezone().strftime("%a, %d %b %H:%M")
                exp_countdown = format_relative_time(sec_left) if sec_left > 0 else "Expired"

        is_urgent = False
        remaining_sec = None
        if sec_left is not None and sec_left > 0:
            remaining_sec = sec_left
            is_urgent = sec_left < 86400

        if sec_left is not None:
            exp_status = "Expired" if sec_left <= 0 else "Expires"
        else:
            exp_status = "Credit token"

        entries.append({
            "id": credit["id"] if isinstance(credit.get("id"), str) else f"credit_{idx}",
            "label": "Credit",
            "kind": "credit",
            "countdown": exp_countdown,
            "date": exp_date_str,
            "detail": exp_status,
            "is_urgent": is_urgent,
            "remaining_seconds": remaining_sec,
        })

    if not valid_credits:
        credit_summary = data.get("rate_limit_reset_credits")
        available_credits = credit_summary.get("available_count", 0) if isinstance(credit_summary, dict) else 0
        if isinstance(available_credits, bool) or not isinstance(available_credits, int) or available_credits < 0:
            available_credits = 0
        for i in range(available_credits):
            entries.append({
                "id": f"credit_fallback_{i}",
                "label": "Credit",
                "kind": "credit",
                "countdown": "Ready",
                "date": "Available",
                "detail": "Credit token",
                "is_urgent": False,
                "remaining_seconds": None,
            })
    return entries


def build_snapshot(data, credits_list):
    rate_limit = data.get("rate_limit", {})
    candidates = [
        rate_limit[key]
        for key in ("primary_window", "secondary_window")
        if isinstance(rate_limit.get(key), dict) and "used_percent" in rate_limit[key]
    ]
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
        limit_sec = w.get("limit_window_seconds", 604800)
        if not number(limit_sec) or limit_sec <= 0:
            raise ValueError("Invalid quota duration")
        if limit_sec <= 21600:
            if session_window is None:
                session_window = w
        elif weekly_window is None:
            weekly_window = w

    if weekly_window is None and session_window is None:
        raise ValueError("Invalid rate limit windows")
    if weekly_window is None:
        weekly_window, session_window = session_window, None

    now_utc = datetime.now(timezone.utc)
    weekly_parsed = _parse_window(weekly_window, 604800)
    weekly_entry = _to_window_entry("weekly", "weekly", weekly_parsed, now_utc)
    windows = []
    resets = []

    if session_window is not None:
        session_parsed = _parse_window(session_window, 18000, prefix="session ")
        session_entry = _to_window_entry("session", "5 hour", session_parsed, now_utc)
        windows.append(session_entry)
        resets.append(_window_reset("reset_session", "5 hour", "session", session_entry))

    windows.append(weekly_entry)
    resets.append(_window_reset("reset_weekly", "weekly", "weekly", weekly_entry))
    resets.extend(_build_credit_resets(credits_list, data, now_utc))
    resets.sort(key=lambda r: r["remaining_seconds"] if r["remaining_seconds"] is not None else float("inf"))

    return windows_snapshot(windows, plan, int(time.time()), resets=resets, limit_reached=limit_reached)
