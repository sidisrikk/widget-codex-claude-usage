"""
codex_legacy.py - Legacy Codex cache normalization and flat-to-windows[] migration.
"""

import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from usage_common import format_time_left, number, valid_reset, window_tag  # noqa: E402

LEGACY_FLAT_KEYS = frozenset({
    "weekly_used_percent", "weekly_left_percent", "has_session",
    "session_used_percent", "session_left_percent", "session_reset_in",
    "session_reset_formatted", "session_time_left_percent", "session_time_left_text",
    "cycle_elapsed_percent", "cycle_elapsed_days", "cycle_remaining_days",
    "reset_in", "reset_formatted", "allowed",
})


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
