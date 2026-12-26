import contextlib
import io
import json
import time
import unittest
from unittest.mock import patch

from _helpers import load_script

cli = load_script("ai_usage_cli")


CODEX_OK = {
    "status": "ok",
    "has_data": True,
    "left_percent": 65,
    "used_percent": 35,
    "limit_reached": False,
    "windows": [
        {"id": "session", "label": "5 hour", "tag": "5 hour", "left_percent": 80,
         "time_left_percent": 45.0, "reset_in": "2h 15m", "limit_reached": False},
        {"id": "weekly", "label": "weekly", "tag": "weekly", "left_percent": 65,
         "time_left_percent": 60.0, "reset_in": "4d 3h 10m", "limit_reached": False},
    ],
    "resets": [
        {"id": "reset_session", "label": "5 hour", "kind": "session",
         "countdown": "2h 15m", "date": "Sat, 26 Dec 15:30", "is_urgent": False},
        {"id": "reset_weekly", "label": "weekly", "kind": "weekly",
         "countdown": "4d 3h 10m", "date": "Wed, 30 Dec 16:25", "is_urgent": False},
        {"id": "c1", "label": "Credit", "kind": "credit",
         "countdown": "2d 4h 0m", "date": "Mon, 28 Dec 17:15", "is_urgent": False},
        {"id": "c2", "label": "Credit", "kind": "credit",
         "countdown": "9d 1h 0m", "date": "Mon, 04 Jan 14:15", "is_urgent": False},
    ],
}

CLAUDE_OK = {
    "status": "ok",
    "has_data": True,
    "left_percent": 30,
    "used_percent": 70,
    "limit_reached": False,
    "windows": [
        {"id": "session", "label": "5 hour", "tag": "5 hour", "left_percent": 90,
         "time_left_percent": 75.0, "reset_in": "3h 40m", "limit_reached": False},
        {"id": "weekly", "label": "weekly", "tag": "weekly", "left_percent": 30,
         "time_left_percent": 72.5, "reset_in": "5d 1h 0m", "limit_reached": False},
    ],
}

AGY_OFFLINE = {
    "status": "offline",
    "has_data": False,
    "error_message": "Network unreachable or timed out.",
}


class AiUsageCliTests(unittest.TestCase):
    def test_defaults_and_args(self):
        args = cli.parse_args([])
        self.assertEqual(args.refresh, 5.0)
        self.assertFalse(args.once)
        self.assertIsNone(args.provider)
        self.assertFalse(args.json)

        args2 = cli.parse_args(["--refresh", "15", "--once", "--provider", "claude", "--json"])
        self.assertEqual(args2.refresh, 15.0)
        self.assertTrue(args2.once)
        self.assertEqual(args2.provider, "claude")
        self.assertTrue(args2.json)

    def test_invalid_refresh_rejected(self):
        for bad in ("0", "-5", "nan", "abc"):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                cli.parse_args(["--refresh", bad])

    def test_fetch_provider_never_reads_cache(self):
        seen_cached = []

        def fake_fetch(cached):
            seen_cached.append(cached)
            raise OSError("offline")

        spec = cli.fetch_usage.SPEC
        entry = (spec, type("M", (), {"fetch_result": staticmethod(fake_fetch)}))
        key, result = cli.fetch_provider(entry)
        self.assertEqual(key, "codex")
        self.assertEqual(seen_cached, [None])
        self.assertEqual(result["status"], "offline")
        self.assertFalse(result["has_data"])
        self.assertFalse(result["cached"])

    def test_fixed_layout_keeps_two_rows_per_provider_and_resets_and_status(self):
        loading_entries = [
            ("codex", "Codex", None),
            ("claude", "Claude", None),
            ("agy", "Antigravity", None),
        ]
        done_entries = [
            ("codex", "Codex", CODEX_OK),
            ("claude", "Claude", CLAUDE_OK),
            ("agy", "Antigravity", AGY_OFFLINE),
        ]
        loading_table = cli.format_table(loading_entries, use_color=False, footer="Updated --:--:--", spinner="⠋")
        done_table = cli.format_table(done_entries, use_color=False, footer="Updated 12:00:00", reset_rows=3)

        # Loading frame reserves 2 rows per provider (6 table rows) without a Status line.
        self.assertIn("⠋ Fetching", loading_table)
        self.assertNotIn("Status:", loading_table)

        # Done frame shows normalized "5 hour" / "weekly", matching 40-char quota + time bars,
        # Codex Resets with Credit (+1), short "Offline" tag, and no Status line.
        self.assertIn("Quota / Time Left", done_table.splitlines()[0])
        self.assertNotIn("%", done_table)
        self.assertIn("█" * 32 + "░" * 8, done_table)   # 80% quota left (Codex 5h)
        self.assertIn("█" * 18 + "░" * 22, done_table)  # 45% time left (Codex 5h)
        self.assertIn("█" * 12 + "░" * 28, done_table)  # 30% quota left (Claude weekly)
        self.assertIn("█" * 29 + "░" * 11, done_table)  # 72.5% time left (Claude weekly)
        self.assertIn("5 hour", done_table)
        self.assertIn("weekly", done_table)
        self.assertIn("Offline", done_table)
        self.assertIn("Codex Resets", done_table)
        self.assertIn("Credit (+1)", done_table)
        self.assertNotIn("Status:", done_table)

        # Table header and column positions are identical between loading and finished states.
        loading_lines = loading_table.splitlines()
        done_lines = done_table.splitlines()
        self.assertEqual(loading_lines[0], done_lines[0])
        self.assertEqual(loading_lines[1], done_lines[1])
        # Provider rows stay at the exact same line indices (2 lines/window + 1 gap + divider).
        for idx, name in ((2, "Codex"), (8, "Claude"), (14, "Antigravity")):
            self.assertTrue(loading_lines[idx].startswith(name))
            self.assertTrue(done_lines[idx].startswith(name))
        # Blank gap between 5 hour and weekly; dim divider between providers.
        for gap_idx in (4, 10, 16):
            self.assertEqual(done_lines[gap_idx], "")
        for div_idx in (7, 13):
            self.assertEqual(done_lines[div_idx], done_lines[1])

    def test_format_table_renders_real_codex_backend_snapshot(self):
        raw_usage = {
            "plan_type": "plus",
            "rate_limit": {
                "allowed": True,
                "limit_reached": False,
                "primary_window": {
                    "used_percent": 15,
                    "limit_window_seconds": 18000,
                    "reset_after_seconds": 7200,
                    "reset_at": int(time.time()) + 7200,
                },
                "secondary_window": {
                    "used_percent": 40,
                    "limit_window_seconds": 604800,
                    "reset_after_seconds": 259200,
                    "reset_at": int(time.time()) + 259200,
                },
            },
        }
        snapshot = cli.fetch_usage.build_snapshot(raw_usage, [{"id": "c1", "expires_at": "2099-01-01T00:00:00Z"}])
        table = cli.format_table([("codex", "Codex", snapshot)], use_color=False, footer="Updated 12:00:00")
        self.assertIn("5 hour", table)
        self.assertIn("weekly", table)
        self.assertIn("Codex Resets", table)
        self.assertIn("Credit", table)

    def test_paired_bars_render_quota_and_time_in_plain_and_color(self):
        fmt = load_script("ai_usage_format")
        self.assertEqual(fmt.render_bar(80, fmt.GREEN, False), "█" * 32 + "░" * 8)
        self.assertEqual(fmt.render_bar(45, fmt.CYAN, False), "█" * 18 + "░" * 22)
        self.assertEqual(fmt.render_bar(0, fmt.RED, False), "░" * 40)
        self.assertEqual(fmt.render_bar(None, fmt.CYAN, False), "░" * 40)

        # Color mode: quota line uses status color, time line and Reset In use cyan.
        colored_table = cli.format_table([("codex", "Codex", CODEX_OK)], use_color=True)
        lines = colored_table.splitlines()
        self.assertIn(f"{fmt.GREEN}{'█' * 32}{fmt.RESET}", lines[2])
        self.assertIn(f"{fmt.CYAN}{'2h 15m':>{fmt.COL_RESET}}{fmt.RESET}", lines[2])
        self.assertIn(f"{fmt.CYAN}{'█' * 18}{fmt.RESET}{fmt.DIM}{'░' * 22}{fmt.RESET}", lines[3])
        self.assertEqual(lines[4], "")  # blank gap between 5 hour and weekly

    def test_cli_renders_canonical_window_tag_for_argon(self):
        agy = {
            "status": "ok", "has_data": True, "left_percent": 95, "used_percent": 5, "limit_reached": False,
            "windows": [
                {"id": "argon_weekly", "label": "Argon · weekly", "tag": "weekly",
                 "left_percent": 95, "reset_in": "4d 0h 0m", "limit_reached": False},
            ],
        }
        table = cli.format_table([("agy", "Antigravity", agy)], use_color=False, footer="Updated 12:00:00")
        self.assertIn("weekly", table)
        self.assertNotIn("Argon · weekly", table)

    def test_codex_resets_hidden_when_only_standard_windows(self):
        codex_no_credits = dict(CODEX_OK, resets=[
            {"id": "reset_session", "label": "5 hour", "kind": "session",
             "countdown": "2h 15m", "date": "Sat, 26 Dec 15:30", "is_urgent": False},
            {"id": "reset_weekly", "label": "weekly", "kind": "weekly",
             "countdown": "4d 3h 10m", "date": "Wed, 30 Dec 16:25", "is_urgent": False},
        ])
        table = cli.format_table([("codex", "Codex", codex_no_credits)], use_color=False, footer="Updated 12:00:00")
        self.assertNotIn("Codex Resets", table)
        self.assertFalse(cli.has_extra_resets(codex_no_credits))
        self.assertTrue(cli.has_extra_resets(CODEX_OK))

    def test_fetch_all_progress_reports_partial_mixed_results_until_all_done(self):
        def fake_fetch_provider(entry):
            key = entry[0].key
            if key == "codex":
                return key, CODEX_OK
            if key == "claude":
                time.sleep(0.05)
                return key, AGY_OFFLINE
            time.sleep(0.10)
            return key, CLAUDE_OK

        frames = []
        with patch.object(cli, "fetch_provider", side_effect=fake_fetch_provider):
            final = cli.fetch_all(on_progress=lambda snap, idx: frames.append((snap, idx)), tick_interval=0.02)

        self.assertEqual(len(final), 3)
        self.assertGreaterEqual(len(frames), 2)
        self.assertTrue(all(data is None for _k, _l, data in frames[0][0]))
        self.assertTrue(any(
            any(d is not None for _k, _l, d in snap) and any(d is None for _k, _l, d in snap)
            for snap, _idx in frames
        ))
        self.assertEqual(final[0][2]["status"], "ok")
        self.assertEqual(final[1][2]["status"], "offline")
        self.assertEqual(final[2][2]["status"], "ok")

    def test_main_once_json(self):
        entries = [("codex", "Codex", CODEX_OK)]
        buf = io.StringIO()
        with patch.object(cli, "fetch_all", return_value=entries), contextlib.redirect_stdout(buf):
            rc = cli.main(["--once", "--json", "--provider", "codex"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["codex"]["windows"][1]["left_percent"], 65)

    def test_main_once_all_failed_returns_nonzero(self):
        entries = [("agy", "Antigravity", AGY_OFFLINE)]
        buf = io.StringIO()
        with patch.object(cli, "fetch_all", return_value=entries), contextlib.redirect_stdout(buf):
            rc = cli.main(["--once", "--provider", "agy", "--no-color"])
        self.assertEqual(rc, 1)

    def test_main_watch_loop_refreshes_and_quits(self):
        entries = [("codex", "Codex", CODEX_OK)]
        buf = io.StringIO()
        with (patch.object(cli, "fetch_all", return_value=entries) as mock_fetch,
              patch.object(cli, "wait_for_next", side_effect=["refresh", "quit"]) as mock_wait,
              contextlib.redirect_stdout(buf)):
            rc = cli.main(["--refresh", "2", "--no-color"])
        self.assertEqual(rc, 0)
        self.assertEqual(mock_fetch.call_count, 2)
        self.assertEqual(mock_wait.call_count, 2)
        self.assertEqual(mock_wait.call_args.args[0], 120.0)

    def test_next_refresh_step_cycles_round_robin(self):
        self.assertEqual(cli.next_refresh_step(1), 2.0)
        self.assertEqual(cli.next_refresh_step(2), 5.0)
        self.assertEqual(cli.next_refresh_step(5), 10.0)
        self.assertEqual(cli.next_refresh_step(10), 20.0)
        self.assertEqual(cli.next_refresh_step(20), 30.0)
        self.assertEqual(cli.next_refresh_step(30), 1.0)
        self.assertEqual(cli.next_refresh_step(7), 10.0)
        self.assertEqual(cli.next_refresh_step(60), 1.0)

    def test_controls_line_selecting_uses_text_color_only(self):
        selecting = cli.format_controls_line("12:00:00", False, 10, use_color=True, auto_state="selecting")
        self.assertIn(f"{cli.AUTO_HOLD_COLOR}10m{cli.RESET}", selecting)
        self.assertNotIn(";102m", selecting)
        self.assertIn("[a] auto", selecting)

        # No extra characters added between normal and selecting states.
        normal_plain = cli.format_controls_line("12:00:00", False, 10, use_color=False, auto_state=None)
        selecting_plain = cli.format_controls_line("12:00:00", False, 10, use_color=False, auto_state="selecting")
        self.assertEqual(normal_plain, selecting_plain)

    def test_wait_for_next_a_holds_and_commits(self):
        state = {"refresh": 5.0}
        events = []
        # Press 'a' twice (5 -> 10 -> 20), wait through hold until committed, then quit.
        pressed = [b"a", b"a"]

        def fake_read(_fd, timeout):
            if pressed:
                return pressed.pop(0)
            if state["refresh"] == 20.0:
                return b"q"
            time.sleep(timeout)
            return b""

        with (patch.object(cli.sys.stdin, "isatty", return_value=True),
              patch.object(cli.sys.stdin, "fileno", return_value=0),
              patch.object(cli.termios, "tcgetattr", return_value=[]),
              patch.object(cli.termios, "tcsetattr"),
              patch.object(cli.tty, "setcbreak"),
              patch.object(cli, "_read_key_nonblocking", side_effect=fake_read)):
            action = cli.wait_for_next(
                300.0,
                state=state,
                on_redraw=lambda mins, st: events.append((mins, st)),
                hold_delay=0.04,
            )

        self.assertEqual(action, "quit")
        self.assertEqual(state["refresh"], 20.0)
        self.assertEqual(events, [
            (10.0, "selecting"),
            (20.0, "selecting"),
            (20.0, None),
        ])

    def test_read_key_nonblocking_timeout_eof_and_arrow_escape(self):
        with patch.object(cli.select, "select", return_value=([], [], [])):
            self.assertEqual(cli._read_key_nonblocking(0, 0.1), b"")

        with (patch.object(cli.select, "select", return_value=([0], [], [])),
              patch.object(cli.os, "read", return_value=b"")):
            self.assertEqual(cli._read_key_nonblocking(0, 0.1), b"\x04")

        with (patch.object(cli.select, "select", return_value=([0], [], [])),
              patch.object(cli.os, "read", side_effect=[b"\x1b", b"[", b"A"])):
            self.assertEqual(cli._read_key_nonblocking(0, 0.1), b"\x1b[A")

    def test_wait_for_next_ignores_arrow_escape_and_quits_on_eof(self):
        state = {"refresh": 5.0}
        events = []
        with (patch.object(cli.sys.stdin, "isatty", return_value=True),
              patch.object(cli.sys.stdin, "fileno", return_value=0),
              patch.object(cli.termios, "tcgetattr", return_value=[]),
              patch.object(cli.termios, "tcsetattr"),
              patch.object(cli.tty, "setcbreak"),
              patch.object(cli, "_read_key_nonblocking", side_effect=[b"\x1b[A", b"\x04"])):
            action = cli.wait_for_next(
                300.0, state=state, on_redraw=lambda mins, st: events.append((mins, st)),
            )
        self.assertEqual(action, "quit")
        self.assertEqual(state["refresh"], 5.0)
        self.assertEqual(events, [])

    def test_update_layout_state_tracks_high_water_marks_and_resets_toggle(self):
        row_counts = {}
        claude_3 = dict(CLAUDE_OK, windows=CLAUDE_OK["windows"] + [
            {"id": "weekly_opus", "label": "weekly Opus", "tag": "weekly Opus", "left_percent": 50,
             "time_left_percent": 50.0, "reset_in": "3d", "limit_reached": False},
        ])
        reset_rows, show_resets = cli.update_layout_state(
            [("codex", "Codex", CODEX_OK), ("claude", "Claude", claude_3)], row_counts, 2, False)
        self.assertEqual(row_counts, {"codex": 2, "claude": 3})
        self.assertEqual((reset_rows, show_resets), (3, True))

        codex_no_credits = dict(CODEX_OK, resets=CODEX_OK["resets"][:2])
        reset_rows, show_resets = cli.update_layout_state(
            [("codex", "Codex", codex_no_credits), ("claude", "Claude", CLAUDE_OK)],
            row_counts, reset_rows, show_resets)
        self.assertEqual(row_counts["claude"], 3)
        self.assertEqual((reset_rows, show_resets), (3, False))


if __name__ == "__main__":
    unittest.main()
