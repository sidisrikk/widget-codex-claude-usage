# AI Agent Usage (Codex, Claude & Antigravity) - KDE Plasma Widget (Ubuntu 24.04 LTS)

A native KDE Plasma 5.27 widget that shows three providers side by side:

- **Codex / ChatGPT**: weekly usage percentage remaining, countdown until reset, subscription tier and available reset credits.
- **Claude**: the 5-hour session limit and weekly limit from your Claude Code login, plus the per-model weekly limits (Sonnet, Opus, Fable) when your plan has them.
- **Antigravity**: the Gemini 5-hour, Gemini weekly, and Argon weekly quotas from your local `agy` CLI. Third-party Claude and GPT models within Antigravity are ignored to avoid duplicating Claude usage.

<p align="center">
  <img src="contents/icons/codex.png" alt="Codex Usage Icon" width="96" height="96" />
  <img src="contents/icons/claude.png" alt="Claude Usage Icon" width="96" height="96" />
  <img src="contents/icons/antigravity.png" alt="Antigravity Usage Icon" width="96" height="96" />
</p>

## Features

- **Weekly % Remaining**: Automatically tracks your Codex 7-day rolling quota (e.g. `56% left`).
- **Claude limits**: One Quota/Time pair per Claude limit window (Session 5h, Weekly, and per-model weekly limits when present). Each pair's header shows its own reset countdown (e.g. `resets 3h 12m`); hover it for the local reset date.
- **Antigravity windows**: Three focused Quota/Time pairs tracking Gemini 5h, Gemini Weekly, and Argon Weekly quotas from `agy -p /usage --output-format json`. Fully available buckets report "Not started" without a floating countdown.
- **Reset Countdown**: Shows humanized remaining time (e.g. `6d 11h 47m`) and local reset timestamp (`Sun, 11 Oct 12:34`).
- **Dynamic Color Indicator**:
  - 🟢 **Green**: More than 40% remaining and above the warning threshold.
  - 🟠 **Orange**: Above the warning threshold and at most 40% remaining, or offline.
  - 🔴 **Red**: At or below the warning threshold (20% by default), a reached limit, or an authentication error.
- **Flexible Representations**:
  - **Panel / Taskbar**: Three rings side by side (Codex, Claude, and Antigravity), each with its own percentage badge and status color. On vertical panels they are stacked. The Codex ring shows its weekly quota; the Claude and Antigravity rings show their lowest remaining window. The percentage can show remaining or used quota.
  - **System Tray**: Registered for the Plasma System Tray (Notification Area), where it displays a compact app icon instead of the three gauges.
  - **Rich Tooltip & Hover Refresh**: Hovering the panel or tray icon opens a summary tooltip with one row per provider (`5h` or `7d` window tag plus one two-color bar) and automatically refreshes any provider whose last fetch is at least 60 seconds old (without bypassing active requests or server cooldowns).
  - **Desktop / Popup**: One compact table shaped like the hover tooltip, sized to its contents (it scrolls vertically when the host, such as the System Tray, gives it less height). Each quota window is one row: provider logo and name (first row only), window tag (`5h` or `7d`), the two-color bar and a **Reset In** countdown. The bar's upper fill shows quota remaining in the status color; the lower fill shows time until reset in the theme accent color. Hover a row for its full label, exact quota percentage and reset date. The logo and ⟳ on each provider's first row refresh only that provider (click, or focus and press Space). A fixed-height footer shows the combined status and one status icon per provider.
- **Low Footprint**: Driven directly by Plasma's event engine and Python 3 without running background Node or Electron daemons.
- **Offline & Cache Tolerant**: Saves snapshots to `~/.cache/codex_usage.json`, `~/.cache/claude_usage.json`, and `~/.cache/agy_usage.json` for instant cold starts.
- **Independent providers**: Each provider has its own request, retry backoff and server cooldown, so an outage on one never blocks refreshes on the others.
- **Stable Layout & Optional Resets**: Each row shows an empty bar and a “—” countdown until data arrives; the provider's first row shows its status (for example `Sign-in required`) in place of the bar. Long labels and status summaries are elided to fit the available width. The **Codex Resets** section can be shown or hidden in settings.
- **Transparent retries**: The footer identifies retained quota as saved and shows a short status or retry countdown. Hover or keyboard-focus a provider's footer status icon for the full saved date/time, error, and cooldown explanation. Server cooldowns disable manual refresh; ordinary retry backoff can be overridden manually.
- **Progressive recovery**: Temporary failures wait 15, 30, 60, 120, 300, then 600 seconds between attempts, measured from completion. HTTP 429 cooldowns are a minimum wait. Successful quota resets the schedule; credential and permanent failures retain normal polling.

---

## Requirements

- **OS**: Ubuntu 24.04 LTS with KDE Plasma 5.27+
- **Python**: Python 3.8+ (uses standard library only)
- **Codex / ChatGPT**: Authenticated session in `~/.codex/auth.json` (created automatically by `codex login` or the ChatGPT desktop app).
- **Claude**: A Claude Code login (`claude` → `/login`) with a Pro/Max subscription, stored in `~/.claude/.credentials.json`. The widget only reads this file. It never refreshes or rewrites tokens. Claude Code renews its access token while it runs. If the token has expired, the Claude section shows *Sign-in required* and keeps your last saved numbers until Claude Code refreshes the token. Usage comes from `https://api.anthropic.com/api/oauth/usage`, the same undocumented endpoint Claude Code's `/usage` uses, so it may change without notice.
- **Antigravity**: Antigravity CLI (`agy`) installed and signed in. The widget executes `agy -p /usage --output-format json` directly. It never reads or refreshes Google credentials directly; `agy` manages its own authentication.

---

## Installation

1. In the repository directory, run:
```bash
./install.sh
```

This installs the widget into `~/.local/share/plasma/plasmoids/org.kde.plasma.codexusage` and registers it with KDE Plasma.

---

## How to Use

### Terminal CLI (`ai-usage`)
`./install.sh` also installs the `ai-usage` command to `~/.local/bin/ai-usage`. It always fetches live data in parallel (never reading cached fallback on failure) and auto-refreshes while open:

```bash
ai-usage                   # live watch, auto-refresh every 5 minutes ([a] cycle 1/2/5/10/20/30m, [r] refresh, [q] quit)
ai-usage --refresh 15      # live watch, auto-refresh every 15 minutes
ai-usage --once            # fetch once and exit
ai-usage --once --json     # print combined JSON and exit
ai-usage --provider claude # query only one provider (codex, claude, or agy)
```

Exiting the terminal command stops all refreshing immediately (no background daemon).

### Quick Preview
To test the widget right away in a floating test window:
```bash
plasmawindowed org.kde.plasma.codexusage
```

### Add to KDE Panel (Taskbar)
1. Right-click an empty area on your KDE Panel.
2. Select **Add Widgets...** (or press <kbd>Ctrl</kbd> + <kbd>F12</kbd>).
3. Search for **AI Agent Usage**.
4. Drag and drop it onto your panel.

### Show in System Tray
1. Right-click the System Tray arrow on your panel and select **Configure System Tray...**.
2. Open **Entries**, find **AI Agent Usage**, and set its visibility (e.g. **Always shown**).

### Add to Desktop
1. Right-click on your desktop wallpaper.
2. Select **Add Widgets...**.
3. Drag and drop **AI Agent Usage** onto your desktop.

---

## Configuration

Right-click the widget and select **Configure AI Agent Usage...** to customize these settings, which apply across providers:
- **Refresh Interval**: Default 10 minutes (`600s`).
- **Display Style**: Toggle between `% Remaining` and `% Used`.
- **Show "All Resets" section**: Show or hide the Codex reset credits list (enabled by default).
- **Alert Threshold**: Define low quota warning percentage.

---

## Uninstallation

To remove the widget completely:
```bash
./uninstall.sh
```

Alternatively, you can remove it manually via:
```bash
kpackagetool5 --type Plasma/Applet --remove org.kde.plasma.codexusage
```

---

## Development Checks

These mocked checks need Python 3 and Node.js, but do not access live credentials or the API:

```bash
python3 -m unittest discover -s tests -v
node tests/test_scheduler.js
python3 -m py_compile contents/scripts/*.py
```

The scheduler checks execute production QML functions/bindings, including synthetic backend payloads. To test UI rendering directly on your Plasma desktop, run `./install.sh` and preview with `plasmawindowed org.kde.plasma.codexusage`.

---

## License

This project is licensed under the [MIT License](LICENSE).
