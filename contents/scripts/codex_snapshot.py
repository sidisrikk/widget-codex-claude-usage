"""
codex_snapshot.py - Codex snapshot building and cache validation helpers.
"""

import json
import os
import sys
import time
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from usage_common import format_relative_time, format_time_left, number, parse_iso_time  # noqa: E402


def valid_cached_snapshot(data):
    """Match the frontend snapshot contract before attaching cached quota."""
    if (not isinstance(data, dict) or data.get("has_data") is not True
            or not isinstance(data.get("resets"), list)):
        return False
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
    return used_pct, 100 - used_pct, reset_seconds, limit_window, reset_in, reset_formatted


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
        if w.get("limit_window_seconds", 604800) <= 21600:
            if session_window is None:
                session_window = w
        elif weekly_window is None:
            weekly_window = w

    if weekly_window is None and session_window is None:
        raise ValueError("Invalid rate limit windows")
    if weekly_window is None and len(candidates) == 1:
        weekly_window, session_window = session_window, None

    (weekly_used_pct, weekly_left_pct, weekly_reset_seconds,
     weekly_limit_window, reset_in_str, reset_formatted) = _parse_window(weekly_window, 604800)

    elapsed_seconds = max(0, weekly_limit_window - weekly_reset_seconds)
    cycle_elapsed_pct = min(100.0, max(0.0, (elapsed_seconds / float(weekly_limit_window)) * 100.0)) if weekly_limit_window > 0 else 0
    elapsed_days = round(elapsed_seconds / 86400.0, 1)
    remaining_days = round(weekly_reset_seconds / 86400.0, 1)

    has_session = session_window is not None
    session_used_pct, session_left_pct = 0, 100
    session_reset_in_str, session_reset_formatted = "--", "--"
    session_time_left_pct, session_time_left_text, session_reset_seconds = 0.0, "—", 0

    if has_session:
        (session_used_pct, session_left_pct, session_reset_seconds,
         session_limit_window, session_reset_in_str, session_reset_formatted) = _parse_window(
            session_window, 18000, prefix="session ")
        if session_reset_seconds > 0 and session_limit_window > 0:
            session_time_left_pct = round(min(100.0, session_reset_seconds * 100.0 / float(session_limit_window)), 1)
            session_time_left_text = format_time_left(session_reset_seconds)

    # Top-level used/left tracks the bottleneck window
    left_pct = min(session_left_pct, weekly_left_pct) if has_session else weekly_left_pct
    used_pct = max(session_used_pct, weekly_used_pct) if has_session else weekly_used_pct

    resets = []
    if has_session:
        resets.append({
            "id": "reset_session",
            "label": "5 hour",
            "kind": "session",
            "countdown": session_reset_in_str,
            "date": session_reset_formatted,
            "detail": f"{session_left_pct}% quota left",
            "is_urgent": session_left_pct < 20,
            "remaining_seconds": session_reset_seconds if session_reset_seconds > 0 else None,
        })
    resets.append({
        "id": "reset_weekly",
        "label": "weekly",
        "kind": "weekly",
        "countdown": reset_in_str,
        "date": reset_formatted,
        "detail": f"{weekly_left_pct}% quota left",
        "is_urgent": weekly_left_pct < 20,
        "remaining_seconds": weekly_reset_seconds if weekly_reset_seconds > 0 else None,
    })
    resets.extend(_build_credit_resets(credits_list, data, datetime.now(timezone.utc)))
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
