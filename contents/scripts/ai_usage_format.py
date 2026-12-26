"""
ai_usage_format.py - Rendering, layout, and color helpers for ai_usage_cli.py.
"""

WARNING_THRESHOLD = 20

# Fixed column widths prevent horizontal shift while providers finish asynchronously.
COL_PROVIDER = 11
COL_WINDOW = 14
COL_BAR = 40
COL_RESET = 11
TABLE_WIDTH = COL_PROVIDER + 2 + COL_WINDOW + 2 + COL_BAR + 2 + COL_RESET

RESERVED_ROWS = 2
RESERVED_RESET_ROWS = 2
DEFAULT_WINDOW_LABELS = ("5 hour", "weekly")

RED = "\033[31m"
YELLOW = "\033[33m"
GREEN = "\033[32m"
BRIGHT_GREEN = "\033[92m"
CYAN = "\033[36m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"
SPINNER_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
AUTO_HOLD_COLOR = BOLD + BRIGHT_GREEN

AUTH_STATUSES = ("auth_error", "auth_expired", "no_auth", "no_token")


def color_for(status, left_percent, limit_reached):
    if status == "loading":
        return CYAN
    if status == "placeholder":
        return DIM
    if status in AUTH_STATUSES or limit_reached:
        return RED
    if status == "offline":
        return YELLOW
    if left_percent is None:
        return RED
    if left_percent <= WARNING_THRESHOLD:
        return RED
    if left_percent <= 40:
        return YELLOW
    return GREEN


def paint(text, code, use_color):
    return f"{code}{text}{RESET}" if use_color and code else text


def fit(text, width):
    if len(text) <= width:
        return text
    return text[: max(1, width - 1)] + "…"


def short_status_tag(status):
    if status in AUTH_STATUSES:
        return "Sign-in"
    if status == "offline":
        return "Offline"
    return "Error"


def normalize_window_label(win_id, label):
    if win_id == "gemini_5h":
        return "5 hour"
    if win_id == "gemini_weekly":
        return "weekly"
    return label or "—"


def render_bar(left_percent, color_code, use_color):
    filled = max(0, min(COL_BAR, int(round(left_percent / 100.0 * COL_BAR))))
    empty = COL_BAR - filled
    return paint("█" * filled, color_code, use_color) + paint("░" * empty, DIM, use_color)


def placeholder_row(provider, window_label):
    return (provider, window_label, None, None, "—", "placeholder", False)


def pad_rows(rows, min_rows):
    while len(rows) < min_rows:
        fallback = DEFAULT_WINDOW_LABELS[len(rows)] if len(rows) < len(DEFAULT_WINDOW_LABELS) else "—"
        rows.append(placeholder_row("", fallback))
    return rows


def extract_rows(key, label, data, spinner=None, min_rows=RESERVED_ROWS):
    min_rows = max(RESERVED_ROWS, min_rows)
    if data is None:
        frame = spinner if spinner is not None else SPINNER_FRAMES[0]
        rows = [(label, DEFAULT_WINDOW_LABELS[0], None, f"{frame} Fetching", "—", "loading", False)]
        return pad_rows(rows, min_rows)

    status = data.get("status", "error")
    if status != "ok" or data.get("has_data") is not True:
        rows = [(label, DEFAULT_WINDOW_LABELS[0], None, short_status_tag(status), "—", status, False)]
        return pad_rows(rows, min_rows)

    if key == "codex":
        rows = []
        if data.get("has_session"):
            rows.append((
                label,
                "5 hour",
                int(round(data["session_left_percent"])),
                None,
                data.get("session_reset_in", "--"),
                status,
                data.get("session_used_percent", 0) >= 100,
            ))
        weekly_left = data.get("weekly_left_percent", data.get("left_percent", 0))
        weekly_used = data.get("weekly_used_percent", data.get("used_percent", 0))
        rows.append((
            "" if rows else label,
            "weekly",
            int(round(weekly_left)),
            None,
            data.get("reset_in", "--"),
            status,
            bool(data.get("limit_reached")) or weekly_used >= 100,
        ))
        return pad_rows(rows, min_rows)

    rows = []
    for idx, win in enumerate(data.get("windows", [])):
        rows.append((
            label if idx == 0 else "",
            normalize_window_label(win.get("id"), win.get("label")),
            int(round(win["left_percent"])),
            None,
            win.get("reset_in", "--"),
            status,
            bool(win.get("limit_reached")),
        ))
    if not rows:
        rows = [(label, DEFAULT_WINDOW_LABELS[0], None, "No data", "—", "error", False)]
    return pad_rows(rows, min_rows)


def has_extra_resets(data):
    """True only when Codex has manual/credit resets beyond standard 5h and weekly windows."""
    if data is None or data.get("status") != "ok" or data.get("has_data") is not True:
        return False
    return any(
        isinstance(r, dict) and r.get("kind") not in ("session", "weekly")
        for r in (data.get("resets") or [])
    )


def extract_codex_resets(data, min_rows=RESERVED_RESET_ROWS):
    """Mirror CodexResets.qml: session, weekly, and soonest credit (+N)."""
    min_rows = max(RESERVED_RESET_ROWS, min_rows)
    if data is None or data.get("status") != "ok" or data.get("has_data") is not True:
        rows = [
            ("weekly Reset", "—", "", "placeholder", False),
            ("Credit", "—", "", "placeholder", False),
        ]
        while len(rows) < min_rows:
            rows.append(("—", "—", "", "placeholder", False))
        return rows

    resets = data.get("resets") or []
    credits = [r for r in resets if isinstance(r, dict) and r.get("kind") == "credit"]
    compact = []
    seen_credit = False
    for item in resets:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind", "")
        if kind == "credit":
            if seen_credit:
                continue
            seen_credit = True
            extra = len(credits) - 1
            item_label = f"{item.get('label', 'Credit')} (+{extra})" if extra > 0 else item.get("label", "Credit")
        else:
            item_label = item.get("label", "—")
        date_str = item.get("date", "")
        if date_str in ("--", "Available"):
            date_str = ""
        compact.append((
            item_label,
            item.get("countdown", "—"),
            date_str,
            kind,
            bool(item.get("is_urgent")),
        ))

    if not compact:
        compact.append(("No resets", "—", "", "placeholder", False))
    while len(compact) < min_rows:
        compact.append(("—", "—", "", "placeholder", False))
    return compact


def format_codex_resets(codex_data, use_color=True, min_rows=RESERVED_RESET_ROWS):
    title = "Codex Resets "
    header = paint(title, BOLD, use_color) + paint("─" * max(4, TABLE_WIDTH - len(title)), DIM, use_color)
    lines = ["", header]
    for label, countdown, date_str, kind, urgent in extract_codex_resets(codex_data, min_rows=min_rows):
        if kind == "placeholder":
            dot = paint("●", DIM, use_color)
            lbl = paint(f"{fit(label, 22):<22}", DIM, use_color)
            cnt = paint(f"{fit(countdown, 11):>11}", DIM, use_color)
            lines.append(f"  {dot} {lbl}  {cnt}")
            continue
        if urgent:
            dot_color = YELLOW
        elif kind == "credit":
            dot_color = CYAN
        else:
            dot_color = GREEN
        dot = paint("●", dot_color, use_color)
        lbl = f"{fit(label, 22):<22}"
        cnt = paint(f"{fit(countdown, 11):>11}", YELLOW if urgent else "", use_color)
        date_part = paint(f"  ({fit(date_str, 16)})", DIM, use_color) if date_str else ""
        lines.append(f"  {dot} {lbl}  {cnt}{date_part}")
    return lines


def format_interval(minutes):
    if minutes == int(minutes):
        return f"{int(minutes)}m"
    return f"{minutes:g}m"


def format_controls_line(updated, once, refresh_minutes, use_color=True,
                         auto_state=None, max_width=None):
    if once:
        text = f"Updated {updated}"
        return paint(fit(text, max_width) if max_width else text, DIM, use_color)

    iv = format_interval(refresh_minutes)
    prefix = f"Updated {updated}  ·  Auto-refresh "
    suffix = "  ·  [a] auto  [r] refresh  [q] quit"

    if auto_state == "selecting":
        if not use_color:
            plain = f"{prefix}{iv}{suffix}"
            return fit(plain, max_width) if max_width else plain
        return (paint(prefix, DIM, True)
                + paint(iv, AUTO_HOLD_COLOR, True)
                + paint(suffix, DIM, True))

    plain = f"{prefix}{iv}{suffix}"
    return paint(fit(plain, max_width) if max_width else plain, DIM, use_color)


def format_table(entries, use_color=True, footer=None, footer_styled=False, spinner=None,
                 row_counts=None, reset_rows=RESERVED_RESET_ROWS, show_resets=False, max_width=None):
    row_counts = row_counts or {}

    header = (f"{'Provider':<{COL_PROVIDER}}  {'Window':<{COL_WINDOW}}  "
              f"{'Quota Left':<{COL_BAR}}  Reset In")
    divider = "─" * TABLE_WIDTH

    lines = [
        paint(header, BOLD, use_color),
        paint(divider, DIM, use_color),
    ]
    for group_idx, (key, label, data) in enumerate(entries):
        if group_idx > 0:
            lines.append("")
        group_rows = extract_rows(key, label, data, spinner=spinner,
                                  min_rows=row_counts.get(key, RESERVED_ROWS))
        for provider, window, left_pct, bar_tag, reset_text, status, reached in group_rows:
            color = color_for(status, left_pct, reached)
            p_col = f"{fit(provider, COL_PROVIDER):<{COL_PROVIDER}}"
            w_col = f"{fit(window, COL_WINDOW):<{COL_WINDOW}}"
            r_col = f"{fit(reset_text, COL_RESET):<{COL_RESET}}"
            if left_pct is None:
                if bar_tag is not None:
                    bar_col = paint(f"{fit(bar_tag, COL_BAR):<{COL_BAR}}", color, use_color)
                else:
                    bar_col = paint("░" * COL_BAR, DIM, use_color)
                if status == "placeholder":
                    w_col = paint(w_col, DIM, use_color)
                    r_col = paint(r_col, DIM, use_color)
                lines.append(f"{p_col}  {w_col}  {bar_col}  {r_col}")
            else:
                bar_str = render_bar(left_pct, color, use_color)
                lines.append(f"{p_col}  {w_col}  {bar_str}  {r_col}")

    codex_entry = next((data for key, _lbl, data in entries if key == "codex"), None)
    if has_extra_resets(codex_entry) or (codex_entry is None and show_resets):
        lines.extend(format_codex_resets(codex_entry, use_color=use_color, min_rows=reset_rows))

    if footer:
        lines.append("")
        if footer_styled:
            lines.append(footer)
        else:
            lines.append(paint(fit(footer, max_width) if max_width else footer, DIM, use_color))
    return "\n".join(lines)
