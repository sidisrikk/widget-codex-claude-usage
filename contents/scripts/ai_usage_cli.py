#!/usr/bin/env python3
"""
ai_usage_cli.py - Terminal viewer for Codex, Claude and Antigravity usage.
Fetch-only (never reads cached snapshots on failure); fixed-grid layout with
live startup/refresh animation, Codex Resets, and dedicated status line.
"""

import argparse
import concurrent.futures
import json
import os
import select
import shutil
import sys
import termios
import time
import tty
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.realpath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import fetch_agy_usage  # noqa: E402
import fetch_claude_usage  # noqa: E402
import fetch_usage  # noqa: E402
from usage_common import execute  # noqa: E402

DEFAULT_REFRESH_MINUTES = 5.0
REFRESH_STEPS = (1, 2, 5, 10, 20, 30)
AUTO_HOLD_DELAY = 2.0
AUTO_FADE_DURATION = 1.0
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
REVERSE_GREEN = "\033[1;30;102m"
CYAN = "\033[36m"
BRIGHT_CYAN = "\033[96m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"
SPINNER_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")
SPINNER_INTERVAL = 0.1
AUTO_HOLD_COLOR = REVERSE_GREEN
AUTO_FADE_COLORS = (
    BOLD + BRIGHT_GREEN,
    GREEN,
    BOLD,
    "",
)

AUTH_STATUSES = ("auth_error", "auth_expired", "no_auth", "no_token")

PROVIDERS = (
    ("codex", "Codex", fetch_usage,
     "Auth token expired. Please run 'codex login'.",
     "Access denied. Check your Codex account and log in again."),
    ("claude", "Claude", fetch_claude_usage,
     fetch_claude_usage.EXPIRED_MESSAGE,
     "Access denied. Log in to Claude Code again."),
    ("agy", "Antigravity", fetch_agy_usage,
     fetch_agy_usage.SIGN_IN_MESSAGE,
     fetch_agy_usage.SIGN_IN_MESSAGE),
)


def positive_minutes(value):
    try:
        minutes = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("refresh interval must be a number")
    if not (minutes > 0 and minutes < float("inf")):
        raise argparse.ArgumentTypeError("refresh interval must be > 0")
    return minutes


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="ai-usage",
        description="Show live AI agent quota usage for Codex, Claude, and Antigravity.",
    )
    parser.add_argument(
        "--refresh",
        type=positive_minutes,
        default=DEFAULT_REFRESH_MINUTES,
        metavar="MINUTES",
        help="Auto-refresh interval in minutes while open (default: 5).",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Fetch once, print output, and exit immediately.",
    )
    parser.add_argument(
        "--provider",
        choices=[p[0] for p in PROVIDERS],
        help="Query only one provider.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output raw JSON instead of a formatted table.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color output.",
    )
    return parser.parse_args(argv)


def fetch_provider(spec):
    key, _label, module, expired_msg, denied_msg = spec
    # Never read cached snapshots; live fetch still refreshes caches on success.
    result = execute(lambda: None, module.fetch_result, expired_msg, denied_msg)
    return key, result


def fetch_all(provider_filter=None, on_progress=None, tick_interval=SPINNER_INTERVAL):
    selected = [p for p in PROVIDERS if provider_filter is None or p[0] == provider_filter]
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(selected)) as pool:
        future_to_key = {pool.submit(fetch_provider, spec): spec[0] for spec in selected}
        pending = set(future_to_key)
        frame = 0
        if on_progress:
            on_progress([(spec[0], spec[1], None) for spec in selected], frame)
            frame += 1
        while pending:
            done, pending = concurrent.futures.wait(
                pending,
                timeout=tick_interval if on_progress else None,
                return_when=concurrent.futures.FIRST_COMPLETED,
            )
            for fut in done:
                key, data = fut.result()
                results[key] = data
            if on_progress and pending:
                snapshot = [(spec[0], spec[1], results.get(spec[0])) for spec in selected]
                on_progress(snapshot, frame)
                frame += 1
    return [(spec[0], spec[1], results[spec[0]]) for spec in selected]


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


def next_refresh_step(current):
    for step in REFRESH_STEPS:
        if step > current:
            return float(step)
    return float(REFRESH_STEPS[0])


def format_controls_line(updated, once, refresh_minutes, use_color=True,
                         auto_state=None, auto_frame=0, max_width=None):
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

    if auto_state == "fading":
        color_code = AUTO_FADE_COLORS[auto_frame % len(AUTO_FADE_COLORS)]
        if not use_color:
            plain = f"{prefix}{iv}{suffix}"
            return fit(plain, max_width) if max_width else plain
        return (paint(prefix, DIM, True)
                + paint(iv, color_code, True)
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


def _read_key_nonblocking(fd, timeout):
    ready, _, _ = select.select([fd], [], [], max(0.0, timeout))
    return os.read(fd, 1) if ready else b""


def wait_for_next(seconds, state=None, on_redraw=None,
                  hold_delay=AUTO_HOLD_DELAY, fade_duration=AUTO_FADE_DURATION):
    """Sleep up to `seconds`, returning 'quit' on q/Ctrl-C or 'refresh' on r/timeout.
    Pressing 'a' highlights immediately, holds for hold_delay (2s), then fades down
    over fade_duration (1s) and commits the value."""
    deadline = time.monotonic() + seconds
    if not sys.stdin.isatty():
        time.sleep(seconds)
        return "refresh"

    pending_minutes = None
    selected_at = None
    last_fade_frame = -1
    fade_step = fade_duration / len(AUTO_FADE_COLORS) if fade_duration > 0 else 0.0
    fd = sys.stdin.fileno()
    old_attrs = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while True:
            now = time.monotonic()
            if pending_minutes is not None:
                elapsed = now - selected_at
                total_delay = hold_delay + fade_duration
                if elapsed >= total_delay:
                    committed = pending_minutes
                    if state is not None:
                        state["refresh"] = committed
                    deadline = now + committed * 60.0
                    pending_minutes = None
                    selected_at = None
                    last_fade_frame = -1
                    if on_redraw:
                        on_redraw(committed, None, 0)
                    continue
                if elapsed >= hold_delay:
                    frame_idx = (
                        min(len(AUTO_FADE_COLORS) - 1, int((elapsed - hold_delay) / fade_step))
                        if fade_step > 0 else len(AUTO_FADE_COLORS) - 1
                    )
                    if frame_idx != last_fade_frame:
                        last_fade_frame = frame_idx
                        if on_redraw:
                            on_redraw(pending_minutes, "fading", frame_idx)
                    next_tick = selected_at + hold_delay + (frame_idx + 1) * fade_step
                    wait_slice = min(max(0.01, next_tick - now), 0.1)
                else:
                    wait_slice = min(hold_delay - elapsed, 0.1)
            else:
                if now >= deadline:
                    return "refresh"
                wait_slice = min(deadline - now, 0.5)

            ch = _read_key_nonblocking(fd, wait_slice)
            if not ch:
                continue
            if ch in (b"q", b"Q", b"\x03", b"\x04"):
                return "quit"
            if ch in (b"r", b"R"):
                if pending_minutes is not None and state is not None:
                    state["refresh"] = pending_minutes
                return "refresh"
            if ch in (b"a", b"A") and state is not None:
                base = pending_minutes if pending_minutes is not None else state["refresh"]
                pending_minutes = next_refresh_step(base)
                selected_at = time.monotonic()
                last_fade_frame = -1
                if on_redraw:
                    on_redraw(pending_minutes, "selecting", 0)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)


def render_frame(text, full_screen, prev_lines):
    if full_screen:
        sys.stdout.write("\033[2J\033[H")
    elif prev_lines > 0:
        sys.stdout.write(f"\033[{prev_lines}F\033[J")
    sys.stdout.write(text + "\n")
    sys.stdout.flush()
    return text.count("\n") + 1


def main(argv=None):
    args = parse_args(argv)
    is_tty = sys.stdout.isatty()
    use_color = (not args.no_color and not args.json
                 and is_tty and "NO_COLOR" not in os.environ)
    animate = is_tty and not args.json
    full_screen = animate and not args.once
    state = {"refresh": args.refresh}
    row_counts = {}
    reset_rows = RESERVED_RESET_ROWS
    show_resets = False
    last_updated = "--:--:--"

    try:
        while True:
            prev_lines = 0
            term_width = shutil.get_terminal_size((80, 24)).columns - 1 if is_tty else None

            def controls_footer(ts, minutes=None, auto_state=None, auto_frame=0):
                mins = state["refresh"] if minutes is None else minutes
                return format_controls_line(
                    ts, args.once, mins, use_color=use_color,
                    auto_state=auto_state, auto_frame=auto_frame, max_width=term_width,
                )

            def on_progress(snapshot, frame):
                nonlocal prev_lines
                spinner = SPINNER_FRAMES[frame % len(SPINNER_FRAMES)]
                table = format_table(
                    snapshot,
                    use_color=use_color,
                    footer=controls_footer(last_updated),
                    footer_styled=True,
                    spinner=spinner,
                    row_counts=row_counts,
                    reset_rows=reset_rows,
                    show_resets=show_resets,
                    max_width=term_width,
                )
                prev_lines = render_frame(table, full_screen, prev_lines)

            entries = fetch_all(args.provider, on_progress=on_progress if animate else None)

            # Remember expanded row counts so subsequent refreshes never shrink/jump.
            for key, label, data in entries:
                actual = len(extract_rows(key, label, data, min_rows=RESERVED_ROWS))
                row_counts[key] = max(row_counts.get(key, RESERVED_ROWS), actual)
            codex_entry = next((d for k, _l, d in entries if k == "codex"), None)
            if has_extra_resets(codex_entry):
                show_resets = True
                reset_rows = max(reset_rows, len(extract_codex_resets(codex_entry, min_rows=RESERVED_RESET_ROWS)))
            elif codex_entry is not None:
                show_resets = False

            if args.json:
                payload = {key: data for key, _label, data in entries}
                print(json.dumps(payload, allow_nan=False), flush=True)
            else:
                last_updated = datetime.now().strftime("%H:%M:%S")
                table = format_table(
                    entries,
                    use_color=use_color,
                    footer=controls_footer(last_updated),
                    footer_styled=True,
                    row_counts=row_counts,
                    reset_rows=reset_rows,
                    show_resets=show_resets,
                    max_width=term_width,
                )
                if animate:
                    prev_lines = render_frame(table, full_screen, prev_lines)
                else:
                    print(table, flush=True)

            if args.once:
                all_failed = all(data.get("status") != "ok" for _k, _l, data in entries)
                return 1 if all_failed else 0

            def on_auto_redraw(mins, auto_state, auto_frame):
                nonlocal prev_lines
                if not animate:
                    return
                updated_table = format_table(
                    entries,
                    use_color=use_color,
                    footer=controls_footer(last_updated, minutes=mins,
                                           auto_state=auto_state, auto_frame=auto_frame),
                    footer_styled=True,
                    row_counts=row_counts,
                    reset_rows=reset_rows,
                    show_resets=show_resets,
                    max_width=term_width,
                )
                prev_lines = render_frame(updated_table, full_screen, prev_lines)

            if wait_for_next(state["refresh"] * 60.0, state=state, on_redraw=on_auto_redraw) == "quit":
                return 0
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
