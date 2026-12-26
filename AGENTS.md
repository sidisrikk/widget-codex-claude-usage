# PROJECT KNOWLEDGE BASE

**Generated:** 2026-12-15
**Commit:** 4f1a309
**Branch:** main

## OVERVIEW

KDE Plasma 5.27 applet `org.kde.plasma.codexusage` (displayed as "AI Agent Usage") shows Codex/ChatGPT weekly quota (plus optional 5h session) and reset credits alongside Claude session/weekly/model-scoped limits and Antigravity Gemini 5h/weekly and Argon weekly quotas. The three providers are independent. Python 3 fetches strict JSON; QtQuick 2.15 and Plasma/Kirigami QML own presentation and completion-based polling.

## STRUCTURE

```text
widget-codex-usage/
├── contents/
│   ├── scripts/                # One-shot backends; no persistent daemon
│   │   ├── fetch_usage.py        # Codex auth, HTTP, cache, CLI entry
│   │   ├── codex_snapshot.py     # Codex snapshot builder and cache validator
│   │   ├── fetch_claude_usage.py # Claude session/weekly windows (read-only Claude Code token)
│   │   ├── fetch_agy_usage.py    # Antigravity Gemini 5h/weekly and Argon weekly windows (via agy CLI)
│   │   ├── ai_usage_cli.py       # Terminal viewer CLI loop, arg parsing, parallel fetch
│   │   ├── ai_usage_format.py    # Terminal viewer table, bar, resets, and color formatting
│   │   └── usage_common.py       # Shared HTTP, offline pre-flight, retry-after, atomic cache write, windows snapshot helpers
│   ├── ui/                     # Per-provider controller, sections and two representations
│   │   ├── UsageValidator.js     # Stateless ES5 validation, shell quoting, and status colors
│   │   ├── UsageWindowCard.qml   # One tooltip-style table row per quota window
│   │   ├── WindowsSection.qml    # Table rows per window (Claude, Antigravity)
│   ├── config/                 # KConfig schema and category registration
│   └── icons/                  # codex.png, claude.png, antigravity.png, app-icon.svg (applet/tray icon)
├── tests/
│   ├── fetch_usage_support.py  # Shared Codex backend test harness and fixtures
│   ├── test_fetch_usage.py     # Mocked Codex HTTP/auth/offline/cache-write tests
│   ├── test_fetch_usage_snapshot.py # Mocked Codex snapshot/schema/legacy-cache tests
│   ├── test_fetch_claude_usage.py # Mocked Claude backend boundary tests
│   ├── test_fetch_agy_usage.py # Mocked Antigravity backend boundary tests
│   ├── test_ai_usage_cli.py    # Terminal viewer CLI tests
│   ├── test_usage_common.py    # Default-route and pre-flight network helper tests
│   ├── scheduler_harness.js    # Shared QML VM harness and fixture builders
│   ├── scheduler_core_tests.js # Core controller/scheduler/cache tests
│   ├── scheduler_provider_tests.js # Provider/UI/tooltip/hover-refresh tests
│   └── test_scheduler.js       # Node entry point running scheduler test suites
├── docs/ideas/                # Design notes (not shipped)
├── metadata.json              # Plasma plugin identity, main-script pointer, System Tray registration
├── install.sh                 # Package install/upgrade and shell reload
├── uninstall.sh               # Applet removal and shell reload
└── LICENSE                    # MIT License
```

## WHERE TO LOOK

| Task | Location | Notes |
|------|----------|-------|
| Codex auth, HTTP, cache, payload | `contents/scripts/fetch_usage.py`, `contents/scripts/codex_snapshot.py` | Stdlib only; `fetch_usage.py` owns auth/HTTP/cache I/O and re-exports `build_snapshot`/`valid_cached_snapshot` from `codex_snapshot.py` |
| Claude auth, HTTP, cache, windows | `contents/scripts/fetch_claude_usage.py` | Reads `~/.claude/.credentials.json` only; expired token → `auth_expired` without request; adds `7d Fable` from `limits[]` (`weekly_scoped`, model `Fable`, no surface); validates 0..100% and strict boolean `has_data` |
| Antigravity execution, cache, windows | `contents/scripts/fetch_agy_usage.py` | Runs `agy -p /usage --output-format json`; filters strictly to `gemini-5h`, `gemini-weekly`, and `gemini-argon*`; ignores third-party Claude/GPT buckets |
| Terminal viewer CLI | `contents/scripts/ai_usage_cli.py`, `contents/scripts/ai_usage_format.py` | `ai_usage_cli.py` owns args, parallel live fetch, watch loop, and frame rendering; `ai_usage_format.py` owns ANSI colors, table/bar/resets layout |
| Shared fetch helpers | `contents/scripts/usage_common.py` | `ensure_online(host)` probes default route and TCP (proxy-aware) before any HTTP/CLI call; `run()` classifies failures (401 → `auth_expired`, 403 → `auth_error`) and prints one JSON object; `write_json_atomic()` fsyncs and replaces caches; windows contract validators and builders |
| State, retries, response validation | `contents/ui/UsageController.qml`, `contents/ui/UsageValidator.js` | One controller per provider; delegates pure validation, `shellQuote` (URL-decoded upstream), and `colorFor` to stateless `.pragma library` `UsageValidator.js` |
| Provider wiring, tooltip, refresh action | `contents/ui/main.qml` | Exposes `root.codex`, `root.claude`, `root.agy`, `root.providers`, `providerSummary`, `refreshStale` |
| Rich tooltip | `contents/ui/Tooltip.qml` | One row per provider from `root.providerSummary`: 5h or 7d tag, quota-left and time-left bars |
| Panel gauges and percentages | `contents/ui/CompactRepresentation.qml`, `contents/ui/UsageRing.qml` | One ring per provider; horizontal/vertical layouts; hides unavailable quota; in the System Tray shows only `app-icon.svg` |
| Popup layout | `contents/ui/FullRepresentation.qml` | One table: column headers, `CodexSection`, Claude and Antigravity `WindowsSection`, `CodexResets`, `StatusFooter`; owns shared column widths (`nameWidth`, `tagWidth`, `timeWidth`, `buttonWidth`); vertical-only `ScrollView` |
| Table row, logo/⟳ refresh buttons | `contents/ui/UsageWindowCard.qml` | `[logo name] tag QuotaTimeBar reset-in [⟳]`; provider cell and ⟳ on the first row only (later rows keep the space); no data → first row shows `statusSummary` in place of the bar; `objectName`s prefixed `codex`/`claude`/`agy` |
| Codex rows | `contents/ui/CodexSection.qml` | 5h session row (when `hasSession`) + 7d row |
| Codex resets | `contents/ui/CodexResets.qml` | Session, weekly and soonest credit; gated by `root.showAllResets` |
| Windows rows | `contents/ui/WindowsSection.qml` | Parameterized by controller, title, namePrefix, iconSource, placeholders; `shortTag` keeps only the window duration (`5h`, `7d`), full label in the row tooltip |
| Popup status | `contents/ui/StatusFooter.qml` | Fixed height; combined summary + one status icon per provider (hover/focus for details) |
| Settings | `contents/ui/configGeneral.qml`, `contents/config/main.xml` | Keep `cfg_*` aliases and schema names aligned |
| Settings category | `contents/config/config.qml` | Registers `configGeneral.qml` as General |
| Plugin entry and packaging | `metadata.json`, `install.sh` | `X-Plasma-MainScript` is `ui/main.qml` |
| Fast regressions | `tests/fetch_usage_support.py`, `tests/test_fetch_usage.py`, `tests/test_fetch_usage_snapshot.py`, `tests/test_fetch_claude_usage.py`, `tests/test_fetch_agy_usage.py`, `tests/test_ai_usage_cli.py`, `tests/test_usage_common.py`, `tests/scheduler_harness.js`, `tests/scheduler_core_tests.js`, `tests/scheduler_provider_tests.js`, `tests/test_scheduler.js` | Mocked HTTP/subproc/time, fsync/atomic replace, strict validation, CLI formatting, and production-function VM |
| Development check commands | `README.md` | Mocked checks and local `plasmawindowed` preview |

## CODE MAP

Python definitions/imports were checked with AST search; JavaScript symbols/references with LSP. Python LSP is not installed; Python and QML semantic centrality is unmeasured.

| Symbol | Type | Location | Refs | Role |
|--------|------|----------|------|------|
| `run` | Function | `contents/scripts/usage_common.py` | Unmeasured | Classifies failures (401, 403, network, TLS) and prints one JSON result |
| `write_json_atomic` | Function | `contents/scripts/usage_common.py` | Unmeasured | Fsyncs temporary file and replaces destination cache atomically |
| `format_relative_time` | Function | `contents/scripts/usage_common.py` | Unmeasured | Formats fractional durations as whole integer seconds |
| `fetch` | Function | `contents/scripts/fetch_usage.py`, `fetch_claude_usage.py` | Unmeasured | Calls `run` with provider-specific loaders/messages |
| `fetch_result` | Function | `contents/scripts/fetch_usage.py` | Unmeasured | Reads credentials and requests live quota |
| `build_snapshot` | Function | `contents/scripts/codex_snapshot.py` | Unmeasured | Builds quota, cycle and sorted reset entries; validates 0..100% and durations |
| `valid_cached_snapshot` | Function | `contents/scripts/codex_snapshot.py`, `fetch_claude_usage.py` | Unmeasured | Enforces strict boolean `has_data is True` and `0 <= used_percent, left_percent <= 100` |
| `ensure_online` | Function | `contents/scripts/usage_common.py` | 3 fetchers | Raises `OSError` when offline so `run` returns `offline` fast |
| `parse_retry_after` | Function | `contents/scripts/usage_common.py` | Unmeasured | Parses seconds or HTTP date for 429 cooldown |
| `build_window` | Function | `contents/scripts/fetch_claude_usage.py` | Unmeasured | Maps one Claude limit window to a quota/time pair |
| `shellQuote` | Function | `contents/ui/UsageValidator.js` | Unmeasured | Single-quotes decoded script paths safely including apostrophes |
| `harness` | Function | `tests/scheduler_harness.js` | Unmeasured | Runs extracted `UsageController.qml` functions/bindings per provider with fake time |

## CONVENTIONS

- Settings defaults: `refreshInterval=600`, `showPercentageLeft=true`, `showAllResets=true`, `warningThreshold=20`; shared by all providers; `main.qml` mirrors each as a `root` property with the default as fallback; the form binds strictly through `cfg_<entryName>` aliases.
- Use `PlasmaCore.Units` and `PlasmaCore.Theme` for layout/font/theming changes; wrap QML user-facing text in `i18n`.
- Status colors (`UsageController.colorFor`): red for auth errors (`auth_error`, `auth_expired`, `no_auth`, `no_token`), reached limits or quota at/below configured threshold; offline is orange; remaining quota above threshold through 40% is orange, above 40% green. Claude's top-level `left_percent` is the lowest window.
- Every fetcher calls `ensure_online` first, so an offline machine yields `offline` without a slow HTTP or `agy` timeout.
- Window labels are compact: `Session (5h)`, `7d`, `7d Sonnet`, `7d Opus`, `7d Fable`.
- Fetcher stdout is one finite JSON object. Diagnostics use stderr; serialization uses `allow_nan=False`.
- Percentage ranges: `used_percent` and `left_percent` must be finite numbers in `0..100` across live snapshots and cache validators.
- Cache writes: always use atomic replacement (`usage_common.write_json_atomic`) via temporary sibling file, explicit `fsync`, and `os.replace`.
- Cache validation: `has_data` must be boolean `True` strictly (`data.get("has_data") is True`), rejecting truthy strings or objects.
- Script paths: `UsageController` resolves script URLs via `Qt.resolvedUrl`, decodes URI encoding (`decodeURIComponent`), and shell-quotes via `shellQuote` to handle spaces and apostrophes safely.
- Relative durations: fractional seconds are truncated to whole integer seconds before formatting as compact countdown strings.
- Unknown reset countdowns use JSON `null`, never Infinity; credit records require string IDs. Legacy cache normalization happens in `load_cache`.
- File size limits: production source files under `contents/` must stay at or below 300 LOC; test files under `tests/` must stay at or below 500 LOC. Split cohesive helper modules rather than growing monolithic files.

## ANTI-PATTERNS (THIS PROJECT)

- Never leave a source connected after `onNewData`: disconnect before filtering the active usage command, including unrelated launcher completions.
- Never start overlapping fetches or bypass server cooldown. Only request completion creates the next poll/retry deadline.
- Never replace live in-memory quota with same-age/older cached quota on failure. Live success is authoritative even after a backwards clock change.
- Never turn missing quota into a displayed 100% balance; `hasData` gates quota content.
- Never let optional reset-credit failures invalidate an otherwise successful quota request.
- Never refresh, rotate or write Claude Code credentials; Claude Code owns token renewal.
- Never read or refresh Antigravity (agy) Google credentials; agy owns its sign-in.
- Never include third-party (Claude/GPT) buckets in the Antigravity snapshot.
- Never couple providers: one provider's request, backoff or cooldown must not block another's refresh.
- Never write cache files in place without atomic fsync and replace (`write_json_atomic`).
- Never evaluate cache `has_data` with loose truthiness; enforce `has_data is True`.
- Never accept unconstrained percentages outside 0..100 in quota payloads or cache validation.
- Never map HTTP 403 to generic error: 403 is `auth_error` requiring re-login.
- Never pass raw, unquoted, or URL-escaped script paths to `executableSource`.
- Never make popup geometry depend on fetch status: keep placeholder rows and the fixed-height status footer; a no-data provider shows its status in the first row, not a collapsed row. The popup scrolls vertically when the host gives less height; Claude placeholders reserve the two-window size.
- Never let a production file under `contents/` exceed 300 lines or a test file under `tests/` exceed 500 lines; extract focused modules before crossing the limit.
- Keep `contents/scripts/fetch_*.py`, `contents/scripts/ai_usage_cli.py`, `install.sh` and `uninstall.sh` executable.

## UNIQUE STYLES

- `main.qml` exposes the shared `root` context (`root.codex`, `root.claude`, `root.agy`) consumed by both representation components; each `UsageController` runs its own completion-based schedule.
- Polling is single-shot and completion-based: retry waits are 15/30/60/120/300/600 seconds, capped at 600; ordinary polling has a 60-second minimum.
- Server `Retry-After` sets a minimum deadline; manual refresh can override ordinary backoff but not an active request or cooldown.
- Hover refresh: panel hover and tooltip display call `root.refreshStale(60000)`; each `UsageController.refreshIfStale` fetches only when its last request is at least 60 seconds old (a backwards clock jump counts as stale).
- Deadlines are QML `real` milliseconds; timer intervals wake in signed-int-sized chunks without truncating the deadline.
- Payload distinguishes `attempted_at` from successful `updated_at`, and failure metadata from retained snapshot fields.
- The popup is one table shaped like the hover tooltip: `[logo] <Provider>  tag  [quota/time bar]  reset-in  [⟳]`, no percentage text (the bar is the percentage). The logo and ⟳ on each provider's first row are keyboard-accessible manual-refresh buttons for that provider only, disabled during its requests and server cooldown. The footer shows one elided summary plus a status icon per provider; hover or keyboard-focus an icon for full saved-quota date/time, error and cooldown details. Hover a row for its full label, exact quota % and reset date.

## COMMANDS

Run from the repository root:

```bash
python3 -m unittest discover -s tests -v
node tests/test_scheduler.js
python3 -m py_compile contents/scripts/*.py
./install.sh
plasmawindowed org.kde.plasma.codexusage
```

## NOTES

- Codex auth comes from `~/.codex/auth.json`; successful snapshots go to `~/.cache/codex_usage.json`. Claude auth comes from `~/.claude/.credentials.json` (`claudeAiOauth`); snapshots go to `~/.cache/claude_usage.json`. Antigravity snapshots go to `~/.cache/agy_usage.json`. Direct backend execution uses real credentials/API and can update those caches.
- Claude usage endpoint `GET https://api.anthropic.com/api/oauth/usage` (header `anthropic-beta: oauth-2025-04-20`) is undocumented; `five_hour`, `seven_day`, `seven_day_sonnet`, `seven_day_opus` carry `utilization` and `resets_at`; other keys are ignored.
- Installer uses `kpackagetool5` when available, otherwise copies into the user plasmoid directory; it clears `~/.cache/plasmashell/qmlcache` and restarts `plasma-plasmashell.service` only when active.
- Reopening without clearing compiled QML cache/restarting the shell can show stale edits; `install.sh` performs that refresh.
- All tracked-content directories including root were analyzed at depth at most 3. Child scores stayed below 8, so this file covers the repository without redundant nested guidance.
