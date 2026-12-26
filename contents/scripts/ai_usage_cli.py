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

from ai_usage_format import (  # noqa: E402,F401
    AUTO_HOLD_COLOR,
    RESERVED_RESET_ROWS,
    RESERVED_ROWS,
    RESET,
    SPINNER_FRAMES,
    extract_codex_resets,
    extract_rows,
    format_controls_line,
    format_table,
    has_extra_resets,
)
import fetch_agy_usage  # noqa: E402
import fetch_claude_usage  # noqa: E402
import fetch_usage  # noqa: E402
from usage_common import execute  # noqa: E402

DEFAULT_REFRESH_MINUTES = 5.0
REFRESH_STEPS = (1, 2, 5, 10, 20, 30)
AUTO_HOLD_DELAY = 2.0
SPINNER_INTERVAL = 0.1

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


def next_refresh_step(current):
    for step in REFRESH_STEPS:
        if step > current:
            return float(step)
    return float(REFRESH_STEPS[0])


def _read_key_nonblocking(fd, timeout):
    ready, _, _ = select.select([fd], [], [], max(0.0, timeout))
    return os.read(fd, 1) if ready else b""


def wait_for_next(seconds, state=None, on_redraw=None, hold_delay=AUTO_HOLD_DELAY):
    """Sleep up to `seconds`, returning 'quit' on q/Ctrl-C or 'refresh' on r/timeout.
    Pressing 'a' highlights the interval, holds for hold_delay (2s), and commits."""
    deadline = time.monotonic() + seconds
    if not sys.stdin.isatty():
        time.sleep(seconds)
        return "refresh"

    pending_minutes = None
    selected_at = None
    fd = sys.stdin.fileno()
    old_attrs = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while True:
            now = time.monotonic()
            if pending_minutes is not None:
                elapsed = now - selected_at
                if elapsed >= hold_delay:
                    committed = pending_minutes
                    if state is not None:
                        state["refresh"] = committed
                    deadline = now + committed * 60.0
                    pending_minutes = None
                    selected_at = None
                    if on_redraw:
                        on_redraw(committed, None)
                    continue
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
                if on_redraw:
                    on_redraw(pending_minutes, "selecting")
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

            def controls_footer(ts, minutes=None, auto_state=None):
                mins = state["refresh"] if minutes is None else minutes
                return format_controls_line(
                    ts, args.once, mins, use_color=use_color,
                    auto_state=auto_state, max_width=term_width,
                )

            def render_table(target_entries, ts, minutes=None, auto_state=None, spinner=None):
                return format_table(
                    target_entries,
                    use_color=use_color,
                    footer=controls_footer(ts, minutes=minutes, auto_state=auto_state),
                    footer_styled=True,
                    spinner=spinner,
                    row_counts=row_counts,
                    reset_rows=reset_rows,
                    show_resets=show_resets,
                    max_width=term_width,
                )

            def on_progress(snapshot, frame):
                nonlocal prev_lines
                spinner = SPINNER_FRAMES[frame % len(SPINNER_FRAMES)]
                prev_lines = render_frame(render_table(snapshot, last_updated, spinner=spinner),
                                          full_screen, prev_lines)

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
                print(json.dumps({key: data for key, _label, data in entries}, allow_nan=False), flush=True)
            else:
                last_updated = datetime.now().strftime("%H:%M:%S")
                table = render_table(entries, last_updated)
                if animate:
                    prev_lines = render_frame(table, full_screen, prev_lines)
                else:
                    print(table, flush=True)

            if args.once:
                return 1 if all(data.get("status") != "ok" for _k, _l, data in entries) else 0

            def on_auto_redraw(mins, auto_state):
                nonlocal prev_lines
                if animate:
                    prev_lines = render_frame(
                        render_table(entries, last_updated, minutes=mins, auto_state=auto_state),
                        full_screen, prev_lines)

            if wait_for_next(state["refresh"] * 60.0, state=state, on_redraw=on_auto_redraw) == "quit":
                return 0
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
