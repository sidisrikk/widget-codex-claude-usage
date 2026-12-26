const assert = require('node:assert/strict');
const fs = require('node:fs');
const { execFileSync } = require('node:child_process');
const {
    Logic, i18n, harness, failure, codexWindow, snapshot,
    claudeWindow, claudeSnapshot, claudeHarness, agyHarness, agySnapshot,
} = require('./scheduler_harness');

function registerProviderTests(test) {
    test('null reset remaining_seconds is unknown, not expired', () => {
        assert.equal(Logic.resetIsExpired({ countdown: 'Unknown', remaining_seconds: null }), false);
        assert.equal(Logic.resetIsExpired({ countdown: 'Expired', remaining_seconds: 100 }), true);
        assert.equal(Logic.resetIsExpired({ countdown: '0m', remaining_seconds: 0 }), true);
        assert.equal(Logic.resetIsExpired({ countdown: '2d', remaining_seconds: 172800 }), false);
    });

    test('Codex dual-window snapshot validates and hydrates windows', () => {
        const h = harness('codex'); h.startup();
        const dualSnapshot = {
            ...snapshot(),
            plan: 'Plus',
            used_percent: 40,
            left_percent: 60,
            windows: [
                codexWindow({ id: 'session', label: '5 hour', tag: '5 hour', window_seconds: 18000, used_percent: 5, left_percent: 95,
                    reset_in: '4h 30m', reset_formatted: 'Thu 14:00', remaining_seconds: 16200,
                    time_left_percent: 90.0, time_left_text: '4.5h left' }),
                codexWindow({ used_percent: 40, left_percent: 60 }),
            ],
            resets: [
                { id: 'session', label: '5 hour', kind: 'session', countdown: '4h 30m', date: 'Thu 14:00', detail: '95%', is_urgent: false, remaining_seconds: 16200 },
                { id: 'weekly', label: 'weekly', kind: 'weekly', countdown: '4d', date: 'Friday', detail: '60%', is_urgent: false, remaining_seconds: 345600 }
            ]
        };
        h.deliver(dualSnapshot);
        assert.equal(h.root.windowsList.length, 2);
        assert.equal(Logic.windowById(h.root.windowsList, 'session').left_percent, 95);
        assert.equal(Logic.windowById(h.root.windowsList, 'weekly').left_percent, 60);
        assert.equal(h.root.leftPercent, 60);
    });

    test('Codex compact resets filter keeps only soonest credit and tracks hidden credits', () => {
        const resets = [
            { id: 'weekly', label: '7d', kind: 'weekly', countdown: '4d', date: 'Friday', detail: '60%', is_urgent: false, remaining_seconds: 345600 },
            { id: 'c1', label: 'Credit', kind: 'credit', countdown: '25d', date: 'Dec 1', detail: 'Expires', is_urgent: false, remaining_seconds: 2160000 },
            { id: 'c2', label: 'Credit', kind: 'credit', countdown: '26d', date: 'Dec 2', detail: 'Expires', is_urgent: false, remaining_seconds: 2246400 },
            { id: 'c3', label: 'Credit', kind: 'credit', countdown: '27d', date: 'Dec 3', detail: 'Expires', is_urgent: false, remaining_seconds: 2332800 },
        ];
        const compactList = Logic.compactResets(true, resets, i18n);
        assert.equal(compactList.length, 2);
        assert.equal(compactList[0].id, 'weekly');
        assert.equal(compactList[1].id, 'c1');

        const hiddenList = Logic.hiddenCredits(true, resets);
        assert.equal(hiddenList.length, 2);
        assert.equal(hiddenList[0].id, 'c2');
        assert.equal(hiddenList[1].id, 'c3');

        assert.equal(Logic.hasExtraResets(true, resets), true);
        assert.equal(Logic.hasExtraResets(true, resets.slice(0, 1)), false);
        assert.equal(Logic.hasExtraResets(false, resets), false);
        assert.equal(Logic.compactResets(false, [], i18n).length, 2);
        assert.equal(Logic.hiddenCredits(false, resets).length, 0);
    });

    test('Claude snapshots validate and hydrate windows', () => {
        const h = claudeHarness(); h.startup();
        h.deliver(claudeSnapshot());
        assert.equal(h.root.status, 'ok'); assert.equal(h.root.hasData, true);
        assert.equal(h.root.leftPercent, 36); assert.equal(h.root.plan, 'Pro');
        assert.equal(JSON.stringify(h.root.windowsList), JSON.stringify(claudeSnapshot().windows));
        assert.equal(JSON.stringify(h.root.resetsList), '[]');
        assert.equal(h.timer.interval, 600000);
        const invalid = [claudeSnapshot({ windows: [] }), claudeSnapshot({ windows: [null] }),
            claudeSnapshot({ windows: [claudeWindow({ time_left_percent: '1' })] }),
            claudeSnapshot({ windows: [claudeWindow({ remaining_seconds: undefined })] }),
            claudeSnapshot({ windows: [claudeWindow({ limit_reached: 'no' })] }),
            claudeSnapshot({ windows: [claudeWindow({ reset_in: null })] }),
            claudeSnapshot({ resets: [null] }),
            claudeSnapshot({ left_percent: Infinity }), claudeSnapshot({ plan: 7 })];
        for (const data of invalid) {
            const fresh = claudeHarness(); fresh.startup(); fresh.deliver(data);
            assert.equal(fresh.root.status, 'error'); assert.equal(fresh.root.hasData, false);
            h.root.refreshUsage(); h.deliver(data);
            assert.equal(h.root.leftPercent, 36); assert.equal(h.root.windowsList.length, 2);
        }
        const unknown = claudeHarness(); unknown.startup();
        unknown.deliver(claudeSnapshot({ windows: [claudeWindow({ remaining_seconds: null })] }));
        assert.equal(unknown.root.status, 'ok');
    });

    test('Antigravity snapshots validate and hydrate windows', () => {
        const h = agyHarness(); h.startup();
        h.deliver(agySnapshot());
        assert.equal(h.root.status, 'ok'); assert.equal(h.root.hasData, true);
        assert.equal(h.root.leftPercent, 60); assert.equal(h.root.plan, 'Antigravity');
        assert.equal(h.root.windowsList.length, 3);
        assert.equal(h.root.windowsList[0].id, 'gemini_5h');
        assert.equal(h.root.windowsList[1].id, 'gemini_weekly');
        assert.equal(h.root.windowsList[2].id, 'argon_weekly');
        assert.equal(JSON.stringify(h.root.resetsList), '[]');
    });

    test('StatusFooter logic handles ok, refreshing, sign-in, offline, cooldown, and retry', () => {
        const fmt = ts => `t${ts}`;
        const ok = { displayName: 'Codex', status: 'ok', hasData: true, isRefreshing: false,
            needsSignIn: false, serverCooldownSeconds: 0, isRetryWaiting: false,
            lastSuccessfulAt: 100, statusSummary: 'Up to date' };
        const claude = { ...ok, displayName: 'Claude', lastSuccessfulAt: 200 };
        assert.equal(Logic.footerHasIssue(ok), false);
        assert.equal(Logic.footerStatusIcon(ok), 'dialog-ok-apply');
        assert.equal(Logic.footerSummary([ok, claude], i18n, fmt), 'All up to date · t200');
        assert.equal(Logic.footerSummary([{ ...ok, lastSuccessfulAt: 0 }], i18n, fmt), 'All up to date');

        const refreshing = { ...ok, isRefreshing: true, statusSummary: 'Refreshing…' };
        const signIn = { ...ok, status: 'auth_expired', needsSignIn: true, statusSummary: 'Sign-in required' };
        const offline = { ...ok, status: 'offline', isRetryWaiting: true, statusSummary: 'Offline · retry in 15s' };
        const cooldown = { ...ok, status: 'error', serverCooldownSeconds: 60, statusSummary: 'Server cooldown · 60s' };
        const noData = { ...ok, status: 'error', hasData: false, statusSummary: 'Update failed' };
        assert.equal(Logic.footerStatusIcon(refreshing), 'view-refresh');
        assert.equal(Logic.footerStatusIcon(signIn), 'dialog-password');
        assert.equal(Logic.footerStatusIcon(offline), 'network-disconnect');
        assert.equal(Logic.footerStatusIcon(cooldown), 'chronometer');
        assert.equal(Logic.footerStatusIcon(noData), 'dialog-warning');
        assert.equal(Logic.footerHasIssue(signIn), true);
        assert.equal(Logic.footerSummary([ok, signIn, offline], i18n, fmt),
            'Codex: Sign-in required · Codex: Offline · retry in 15s');
    });

    test('providerSummary and providerToolTip use one blocking-window rule across providers', () => {
        const summary = usage => ({ ...Logic.providerSummary(usage) });

        // Codex with 5h session prefers 5h; without 5h falls back to 7d.
        const codex5h = harness(); codex5h.startup();
        codex5h.deliver(snapshot({ limit_reached: false, windows: [
            codexWindow({ id: 'session', label: '5 hour', tag: '5 hour', window_seconds: 18000, used_percent: 72, left_percent: 28,
                reset_in: '2h 15m', reset_formatted: 'Today 20:00', remaining_seconds: 8100, time_left_percent: 45 }),
            codexWindow({ used_percent: 10, left_percent: 90 }),
        ] }));
        assert.deepEqual(summary(codex5h.root), {
            ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 28, quotaColor: '#f39c12', timeLeftPct: 45, timeText: '2h 15m'
        });
        assert.equal(Logic.providerToolTip(codex5h.root, i18n), 'Codex: 28% left · 5 hour resets 2h 15m');

        const codex7d = harness(); codex7d.startup();
        codex7d.deliver(snapshot({ windows: [codexWindow({ reset_in: '4d 6h', time_left_percent: 60 })] }));
        assert.deepEqual(summary(codex7d.root), {
            ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 28, quotaColor: '#e74c3c', timeLeftPct: 60, timeText: '4d 6h'
        });

        // Exhausted 7d blocks use even if 5h has quota left.
        const codexWeeklyBlocked = harness(); codexWeeklyBlocked.startup();
        codexWeeklyBlocked.deliver(snapshot({ used_percent: 100, left_percent: 0, limit_reached: true, windows: [
            codexWindow({ id: 'session', label: '5 hour', tag: '5 hour', window_seconds: 18000, used_percent: 5, left_percent: 95,
                reset_in: '4h 30m', reset_formatted: 'Today 20:00', remaining_seconds: 16200, time_left_percent: 90 }),
            codexWindow({ used_percent: 100, left_percent: 0, limit_reached: true, reset_in: '4d', time_left_percent: 57.5 }),
        ] }));
        assert.deepEqual(summary(codexWeeklyBlocked.root), {
            ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 57.5, timeText: '4d'
        });

        // Exhausted 5h with remaining 7d keeps 5h.
        const codexSessionBlocked = harness(); codexSessionBlocked.startup();
        codexSessionBlocked.deliver(snapshot({ used_percent: 100, left_percent: 0, limit_reached: true, windows: [
            codexWindow({ id: 'session', label: '5 hour', tag: '5 hour', window_seconds: 18000, used_percent: 100, left_percent: 0,
                limit_reached: true, reset_in: '1h 10m', reset_formatted: 'Today 18:00', remaining_seconds: 4200, time_left_percent: 23 }),
            codexWindow({ used_percent: 40, left_percent: 60 }),
        ] }));
        assert.deepEqual(summary(codexSessionBlocked.root), {
            ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 23, timeText: '1h 10m'
        });

        // Both exhausted: longer 7d window wins.
        const codexBothBlocked = harness(); codexBothBlocked.startup();
        codexBothBlocked.deliver(snapshot({ used_percent: 100, left_percent: 0, limit_reached: true, windows: [
            codexWindow({ id: 'session', label: '5 hour', tag: '5 hour', window_seconds: 18000, used_percent: 100, left_percent: 0,
                limit_reached: true, reset_in: '1h 10m', reset_formatted: 'Today 18:00', remaining_seconds: 4200, time_left_percent: 23 }),
            codexWindow({ used_percent: 100, left_percent: 0, limit_reached: true, reset_in: '4d', time_left_percent: 57.5 }),
        ] }));
        assert.deepEqual(summary(codexBothBlocked.root), {
            ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 57.5, timeText: '4d'
        });

        // No reset timers: exhausted 7d still wins.
        const codexNoTimer = harness(); codexNoTimer.startup();
        codexNoTimer.deliver(snapshot({ used_percent: 100, left_percent: 0, limit_reached: true, windows: [
            codexWindow({ id: 'session', label: '5 hour', tag: '5 hour', window_seconds: 18000, used_percent: 5, left_percent: 95,
                reset_in: '--', reset_formatted: '--', remaining_seconds: null, time_left_percent: 0 }),
            codexWindow({ used_percent: 100, left_percent: 0, limit_reached: true,
                reset_in: '--', remaining_seconds: null, time_left_percent: 0 }),
        ] }));
        assert.deepEqual(summary(codexNoTimer.root), {
            ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 0, timeText: '—'
        });

        // Server limit_reached with quota left turns 5h row red.
        const codexServerLimit = harness(); codexServerLimit.startup();
        codexServerLimit.deliver(snapshot({ used_percent: 40, left_percent: 60, limit_reached: true, windows: [
            codexWindow({ id: 'session', label: '5 hour', tag: '5 hour', window_seconds: 18000, used_percent: 20, left_percent: 80,
                reset_in: '3h', reset_formatted: 'Today 21:00', remaining_seconds: 10800, time_left_percent: 60 }),
            codexWindow({ used_percent: 40, left_percent: 60 }),
        ] }));
        assert.deepEqual(summary(codexServerLimit.root), {
            ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 80, quotaColor: '#e74c3c', timeLeftPct: 60, timeText: '3h'
        });

        // Claude with exhausted 7d and remaining 5h shows the blocking 7d row too.
        const claudeWeeklyBlocked = claudeHarness(); claudeWeeklyBlocked.startup();
        claudeWeeklyBlocked.deliver(claudeSnapshot({ left_percent: 0, limit_reached: true, windows: [
            claudeWindow({ id: 'session', label: '5 hour', tag: '5 hour', used_percent: 10, left_percent: 90, window_seconds: 18000,
                reset_in: '2h', remaining_seconds: 7200, time_left_percent: 40 }),
            claudeWindow({ id: 'weekly', label: 'weekly', used_percent: 100, left_percent: 0, window_seconds: 604800,
                reset_in: '4d 6h', remaining_seconds: 367200, time_left_percent: 60.7, limit_reached: true }),
        ] }));
        assert.deepEqual(summary(claudeWeeklyBlocked.root), {
            ok: true, displayName: 'Claude', tag: 'weekly', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 60.7, timeText: '4d 6h'
        });

        // Codex with idle 5h session and active weekly intentionally prefers 5h (same as Claude/Antigravity).
        const codex5hIdle = harness(); codex5hIdle.startup();
        codex5hIdle.deliver(snapshot({ used_percent: 50, left_percent: 50, limit_reached: false, windows: [
            codexWindow({ id: 'session', label: '5 hour', tag: '5 hour', window_seconds: 18000, used_percent: 0, left_percent: 100,
                reset_in: '--', reset_formatted: '--', remaining_seconds: null, time_left_percent: 0, time_left_text: '—' }),
            codexWindow({ used_percent: 50, left_percent: 50, reset_in: '1d 0h 0m', remaining_seconds: 86400, time_left_percent: 14.3 }),
        ] }));
        assert.deepEqual(summary(codex5hIdle.root), {
            ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 100, quotaColor: '#2ecc71', timeLeftPct: 0, timeText: '—'
        });

        // Claude prefers 5h even when 5h is idle.
        const claude5hIdle = claudeHarness(); claude5hIdle.startup();
        claude5hIdle.deliver(claudeSnapshot({ left_percent: 82, windows: [
            claudeWindow({ id: 'session', label: '5 hour', tag: '5 hour', used_percent: 0, left_percent: 100, window_seconds: 18000,
                reset_in: 'Not started', reset_formatted: '--', remaining_seconds: null, time_left_percent: 0, time_left_text: '—' }),
            claudeWindow({ id: 'weekly', label: 'weekly', used_percent: 18, left_percent: 82, window_seconds: 604800,
                reset_in: '4d 6h', remaining_seconds: 367200, time_left_percent: 60.7 }),
        ] }));
        assert.deepEqual(summary(claude5hIdle.root), {
            ok: true, displayName: 'Claude', tag: '5 hour', quotaLeft: 100, quotaColor: '#2ecc71', timeLeftPct: 0, timeText: '—'
        });

        // Antigravity idle reports 100% and empty time bar.
        const agyIdle = agyHarness(); agyIdle.startup();
        agyIdle.deliver(agySnapshot({ left_percent: 100, windows: [
            { id: 'gemini_5h', label: 'Gemini · 5 hour', tag: '5 hour', used_percent: 0, left_percent: 100, window_seconds: 18000,
              reset_in: 'Not started', reset_formatted: '--', remaining_seconds: null, time_left_percent: 0,
              time_left_text: '—', limit_reached: false },
            { id: 'gemini_weekly', label: 'Gemini · weekly', tag: 'weekly', used_percent: 0, left_percent: 100, window_seconds: 604800,
              reset_in: 'Not started', reset_formatted: '--', remaining_seconds: null, time_left_percent: 0,
              time_left_text: '—', limit_reached: false }
        ] }));
        assert.deepEqual(summary(agyIdle.root), {
            ok: true, displayName: 'Antigravity', tag: '5 hour', quotaLeft: 100, quotaColor: '#2ecc71', timeLeftPct: 0, timeText: '—'
        });
        assert.equal(Logic.providerToolTip(agyIdle.root, i18n), 'Antigravity: 100% left');
    });

    test('hover refreshIfStale caches for 1 minute, respects cooldown and backwards clock', () => {
        const codex = harness(); codex.startup(); codex.deliver(snapshot());
        const claude = claudeHarness(); claude.startup(); claude.deliver(claudeSnapshot());
        codex.advance(59999); claude.advance(59999);
        assert.equal(codex.root.refreshIfStale(60000), false);
        assert.equal(claude.root.refreshIfStale(60000), false);

        codex.advance(1); claude.advance(1);
        assert.equal(codex.root.refreshIfStale(60000), true);
        assert.equal(claude.root.refreshIfStale(60000), true);
        codex.deliver(failure({ status: 'error', retry_after_seconds: 120 }));
        claude.deliver(claudeSnapshot({ updated_at: 222 }));

        codex.advance(60000); claude.advance(60000);
        assert.equal(codex.root.refreshIfStale(60000), false);
        assert.equal(claude.root.refreshIfStale(60000), true);
        claude.deliver(claudeSnapshot({ updated_at: 333 }));
        claude.advance(-20000);
        assert.equal(claude.root.refreshIfStale(60000), true);
    });

    test('synthetic Claude backend JSON passes production validation', () => {
        const payloads = JSON.parse(execFileSync('python3', ['-c', `
import contextlib, importlib.util, io, json, time
from unittest.mock import Mock, mock_open, patch
spec = importlib.util.spec_from_file_location('claude', 'contents/scripts/fetch_claude_usage.py')
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)
future = int((time.time() + 3600) * 1000)
usage = {'five_hour': {'utilization': 64.0, 'resets_at': '2099-01-01T00:00:00+00:00'},
         'seven_day': {'utilization': 18.5, 'resets_at': None, 'locked_reason': None},
         'seven_day_sonnet': {'utilization': 100, 'resets_at': '2000-01-01T00:00:00Z'},
         'seven_day_opus': None, 'extra_usage': {'utilization': None}, 'limits': []}
results = []
for expires in (future, 0, None):
    creds = {'claudeAiOauth': {'accessToken': 'synthetic', 'expiresAt': expires, 'subscriptionType': 'max'}}
    out = io.StringIO()
    with patch.object(backend, 'load_cache', return_value=None), \\
         patch.object(backend.os.path, 'exists', return_value=True), \\
         patch('builtins.open', mock_open(read_data=json.dumps(creds))), \\
         patch.object(backend.ssl, 'create_default_context', return_value=Mock()), \\
         patch.object(backend, 'ensure_online'), \\
         patch.object(backend, 'request_json', return_value=usage), \\
         patch.object(backend, 'save_cache'), contextlib.redirect_stdout(out):
        backend.fetch()
    results.append(json.loads(out.getvalue()))
print(json.dumps(results, allow_nan=False))
`], { encoding: 'utf8' }));
        assert.deepEqual(payloads.map(payload => payload.status), ['ok', 'auth_expired', 'ok']);
        for (const payload of payloads) {
            const h = claudeHarness(); h.startup(); h.deliver(payload);
            assert.equal(h.root.status, payload.status);
            assert.equal(h.root.hasData, payload.status === 'ok');
            if (payload.status !== 'ok') continue;
            assert.equal(Logic.validSnapshot(payload), true);
            assert.equal(h.root.plan, 'Max'); assert.equal(h.root.leftPercent, 0);
            assert.equal(h.root.limitReached, true);
            assert.equal(h.root.windowsList.map(window => window.id).join(), 'session,weekly,weekly_sonnet');
        }
    });
    test('UI components have no ambient fullRoot leaks and read root.showPercentageLeft', () => {
        for (const name of fs.readdirSync('contents/ui')) {
            if (!name.endsWith('.qml') || name === 'FullRepresentation.qml') continue;
            const src = fs.readFileSync(`contents/ui/${name}`, 'utf8');
            assert.doesNotMatch(src, /\bfullRoot\b/, name);
        }
        const compact = fs.readFileSync('contents/ui/CompactRepresentation.qml', 'utf8');
        assert.match(compact, /\broot\.showPercentageLeft\b/);
        assert.doesNotMatch(compact, /Plasmoid\.configuration\.showPercentageLeft/);
        for (const file of ['UsageWindowCard.qml', 'Tooltip.qml']) {
            const src = fs.readFileSync(`contents/ui/${file}`, 'utf8');
            assert.match(src, /i18n\("5 hour"\)/, file);
            assert.match(src, /i18n\("weekly"\)/, file);
        }
    });
}

module.exports = { registerProviderTests };
