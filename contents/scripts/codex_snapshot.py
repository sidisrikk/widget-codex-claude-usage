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

from usage_common import (  # noqa: E402
    format_relative_time,
    format_time_left,
    number,
    parse_iso_time,
    valid_reset,
    valid_windows_snapshot,
    window_entry,
    window_tag,
    windows_snapshot,
)

LEGACY_FLAT_KEYS = frozenset({
    "weekly_used_percent", "weekly_left_percent", "has_session",
    "session_used_percent", "session_left_percent", "session_reset_in",
    "session_reset_formatted", "session_time_left_percent", "session_time_left_text",
    "cycle_elapsed_percent", "cycle_elapsed_days", "cycle_remaining_days",
    "reset_in", "reset_formatted", "allowed",
})


def valid_cached_snapshot(data):
    """Match the frontend windows snapshot contract (with required resets list)."""
    return valid_windows_snapshot(data) and isinstance(data.get("resets"), list)


def _normalize_resets(data):
    if isinstance(data, dict) and isinstance(data.get("resets"), list):
        for index, reset in enumerate(data["resets"]):
            if not isinstance(reset, dict):
                continue
            if reset.get("remaining_seconds") == float("inf"):
                reset["remaining_seconds"] = None
            if reset.get("kind") == "credit" and not isinstance(reset.get("id"), str):
                reset["id"] = f"credit_{index}"


def _valid_legacy_flat(data):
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
    if not all(0 <= data[key] <= 100 for key in ("used_percent", "left_percent", "cycle_elapsed_percent")):
        return False
    if data["updated_at"] < 0 or not all(isinstance(data.get(key), bool) for key in ("allowed", "limit_reached")):
        return False
    if "has_session" in data:
        if not isinstance(data["has_session"], bool):
            return False
        if data["has_session"]:
            if not all(number(data.get(k)) and 0 <= data[k] <= 100
                       for k in ("session_used_percent", "session_left_percent")):
                return False
            if not all(isinstance(data.get(k), str) for k in ("session_reset_in", "session_reset_formatted")):
                return False
            if "session_time_left_percent" in data and not (
                    number(data["session_time_left_percent"]) and 0 <= data["session_time_left_percent"] <= 100):
                return False
            if "session_time_left_text" in data and not isinstance(data["session_time_left_text"], str):
                return False
    for key in ("weekly_left_percent", "weekly_used_percent"):
        if key in data and (not number(data[key]) or not (0 <= data[key] <= 100)):
            return False
    return all(valid_reset(reset) for reset in data["resets"])


def _legacy_window_entry(window_id, label, window_seconds, used, left, reset_in,
                         reset_formatted, time_left_pct, time_left_text, remaining_seconds):
    return {
        "id": window_id, "label": label, "tag": window_tag(window_seconds),
        "window_seconds": window_seconds,
        "used_percent": round(float(used), 1), "left_percent": int(max(0, min(100, round(left)))),
        "reset_in": reset_in, "reset_formatted": reset_formatted,
        "remaining_seconds": remaining_seconds, "time_left_percent": round(float(time_left_pct), 1),
        "time_left_text": time_left_text, "limit_reached": used >= 100,
    }


def migrate_legacy_cache(data):
    """Normalize resets and upgrade legacy flat Codex cache snapshots to windows[]."""
    if not isinstance(data, dict):
        return None
    _normalize_resets(data)
    if "windows" in data:
        return data
    if not _valid_legacy_flat(data):
        return None

    reset_by_kind = {
        r["kind"]: r.get("remaining_seconds")
        for r in data["resets"]
        if isinstance(r, dict) and r.get("kind") in ("session", "weekly")
    }
    windows = []
    if data.get("has_session") is True:
        s_rem = reset_by_kind.get("session")
        s_time_pct = data.get("session_time_left_percent", 0.0)
        s_time_text = data.get("session_time_left_text") or (
            format_time_left(s_rem) if number(s_rem) and s_rem > 0 else "—")
        windows.append(_legacy_window_entry(
            "session", "5 hour", 18000,
            data["session_used_percent"], data["session_left_percent"],
            data["session_reset_in"], data["session_reset_formatted"],
            s_time_pct, s_time_text, s_rem,
        ))
    w_used = data.get("weekly_used_percent", data["used_percent"])
    w_left = data.get("weekly_left_percent", data["left_percent"])
    w_rem = reset_by_kind.get("weekly")
    w_time_pct = max(0.0, min(100.0, 100.0 - data["cycle_elapsed_percent"]))
    w_time_text = format_time_left(w_rem) if number(w_rem) and w_rem > 0 else "—"
    windows.append(_legacy_window_entry(
        "weekly", "weekly", 604800,
        w_used, w_left,
        data["reset_in"], data["reset_formatted"],
        w_time_pct, w_time_text, w_rem,
    ))

    migrated = {k: v for k, v in data.items() if k not in LEGACY_FLAT_KEYS}
    migrated["windows"] = windows
    return migrated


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


def _to_window_entry(window_id, label, parsed, now_utc):
    used_pct, _left_pct, reset_seconds, limit_window, reset_in, reset_formatted = parsed
    reset_dt = (now_utc + timedelta(seconds=reset_seconds)) if reset_seconds > 0 else None
    entry = window_entry(window_id, label, limit_window, used_pct, reset_dt, now_utc)
    entry["reset_in"] = reset_in
    entry["reset_formatted"] = reset_formatted
    return entry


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

    now_utc = datetime.now(timezone.utc)
    weekly_parsed = _parse_window(weekly_window, 604800)
    weekly_entry = _to_window_entry("weekly", "weekly", weekly_parsed, now_utc)
    windows = []
    resets = []

    if session_window is not None:
        session_parsed = _parse_window(session_window, 18000, prefix="session ")
        session_entry = _to_window_entry("session", "5 hour", session_parsed, now_utc)
        windows.append(session_entry)
        resets.append({
            "id": "reset_session",
            "label": "5 hour",
            "kind": "session",
            "countdown": session_entry["reset_in"],
            "date": session_entry["reset_formatted"],
            "detail": f"{session_entry['left_percent']}% quota left",
            "is_urgent": session_entry["left_percent"] < 20,
            "remaining_seconds": session_entry["remaining_seconds"],
        })

    windows.append(weekly_entry)
    resets.append({
        "id": "reset_weekly",
        "label": "weekly",
        "kind": "weekly",
        "countdown": weekly_entry["reset_in"],
        "date": weekly_entry["reset_formatted"],
        "detail": f"{weekly_entry['left_percent']}% quota left",
        "is_urgent": weekly_entry["left_percent"] < 20,
        "remaining_seconds": weekly_entry["remaining_seconds"],
    })
    resets.extend(_build_credit_resets(credits_list, data, now_utc))
    resets.sort(key=lambda r: r["remaining_seconds"] if r["remaining_seconds"] is not None else float("inf"))

    return windows_snapshot(windows, plan, int(time.time()), resets=resets, limit_reached=limit_reached)
