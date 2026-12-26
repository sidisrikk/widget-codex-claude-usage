const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { Logic, harness, failure, snapshot, codexWindow } = require('./scheduler_harness');

function registerCoreTests(test) {
    test('completion-based 15/30/60/120/300/600/600; busy and success reset', () => {
        const h = harness(); h.startup();
        assert.equal(h.launches.length, 1); assert.equal(h.timer.running, false);
        for (const seconds of [15, 30, 60, 120, 300, 600, 600]) {
            assert.equal(h.root.refreshUsage(), false);
            h.advance(4500); // Fetch duration must not consume any of the wait.
            h.deliver(failure());
            assert.equal(h.root.nextRefreshAt, h.now() + seconds * 1000);
            assert.equal(h.timer.interval, seconds * 1000);
            assert.equal(h.root.isRetryWaiting, true); assert.equal(h.root.isRefreshing, false);
            h.advance(seconds * 1000 - 1); h.poll(); assert.equal(h.root.isRefreshing, false);
            h.advance(1); h.poll(); assert.equal(h.root.isRefreshing, true);
        }
        h.deliver(snapshot()); assert.equal(h.root.retryCount, 0);
        assert.equal(h.timer.interval, 600000); assert.equal(h.root.isRetryWaiting, false);
        h.root.refreshUsage(); h.deliver(failure()); assert.equal(h.timer.interval, 15000);
    });

    test('permanent, malformed and unexpected responses use normal waits without resetting backoff', () => {
        const h = harness(); h.root.refreshInterval = 90;
        h.root.refreshUsage(); h.deliver(failure());
        const invalid = ['{', '', 'null', '{}', '[]', snapshot({ status: 'surprise' }),
            snapshot({ left_percent: '28' }), snapshot({ resets: [null] }),
            snapshot({ updated_at: null }), failure({ retry_after_seconds: -1 }),
            failure({ retryable: 'true' }), failure({ status: 'no_auth' }),
            failure({ status: 'error', retryable: false })];
        for (const data of invalid) {
            h.root.refreshUsage(); h.deliver(data);
            assert.equal(h.timer.interval, 90000); assert.equal(h.root.retryCount, 1);
            assert.equal(h.root.isRetryWaiting, false);
        }
        h.root.refreshUsage(); h.deliver(failure()); assert.equal(h.timer.interval, 30000);
    });

    test('429 later-of backoff/cooldown, manual guard, reactive countdown and long timer chunks', () => {
        const h = harness(); h.root.refreshUsage();
        h.deliver(failure({ status: 'error', retry_after_seconds: 2 }));
        assert.equal(h.timer.interval, 15000); assert.equal(h.root.refreshUsage(), false);
        h.advance(2000); h.clock(); assert.equal(h.root.serverCooldownSeconds, 0);
        assert.equal(h.root.nextRefreshSeconds, 13);
        assert.equal(h.root.refreshUsage(), true); assert.equal(h.root.refreshUsage(), false);
        h.deliver(failure({ status: 'error', retry_after_seconds: 1800 }));
        assert.equal(h.timer.interval, 1800000); assert.equal(h.root.refreshUsage(), false);
        h.advance(1800000); h.poll(); assert.equal(h.root.isRefreshing, true);
        const longSeconds = 5000000;
        h.deliver(failure({ status: 'error', retry_after_seconds: longSeconds }));
        const deadline = h.root.nextRefreshAt;
        assert.equal(deadline, h.now() + longSeconds * 1000);
        assert.equal(h.timer.interval, 2147483647);
        while (h.now() < deadline) {
            h.advance(h.timer.interval); h.poll();
            assert.equal(h.root.nextRefreshAt, h.now() < deadline ? deadline : 0);
        }
        assert.equal(h.root.isRefreshing, true);
    });

    test('unconditional disconnect, duplicate completions and unrelated source isolation', () => {
        const h = harness(); h.startup(); const source = h.root.activeUsageSource;
        const unrelated = 'unrelated-command';
        assert.equal(h.root.launchCodex, undefined);
        h.deliver(snapshot(), unrelated); assert.equal(h.root.isRefreshing, true);
        assert.equal(h.timer.starts, 0); assert.equal(h.root.hasData, false);
        h.deliver(failure(), source); const deadline = h.root.nextRefreshAt;
        h.deliver(snapshot(), source); h.deliver('', unrelated);
        assert.equal(h.root.nextRefreshAt, deadline); assert.equal(h.root.retryCount, 1);
        assert.equal(h.timer.starts, 1); assert.equal(h.disconnects.length, 4);
        assert.equal(h.root.hasData, false);
    });

    test('1s clock timer runs only during retry wait or server cooldown', () => {
        const h = harness(); h.startup();
        assert.equal(h.clockRunning(), false);
        h.deliver(snapshot());
        assert.equal(h.clockRunning(), false);
        h.root.refreshUsage(); h.deliver(failure());
        assert.equal(h.clockRunning(), true);
        h.root.refreshUsage(); h.deliver(snapshot());
        assert.equal(h.clockRunning(), false);
        h.root.refreshUsage(); h.deliver(failure({ status: 'error', retryable: true, retry_after_seconds: 2 }));
        assert.equal(h.clockRunning(), true);
        h.advance(2000); h.clock();
        assert.equal(h.root.serverCooldownSeconds, 0);
        assert.equal(h.clockRunning(), true); // Still waiting on retry backoff.
        h.root.refreshUsage(); h.deliver(snapshot());
        assert.equal(h.clockRunning(), false);
    });

    test('executable paths are shell-quoted including apostrophes', () => {
        const h = harness(); h.startup();
        assert.equal(h.launches[0], "python3 '/mock dir/fetch_usage.py'");
        assert.equal(Logic.shellQuote("/tmp/Codex user's/fetch usage.py"),
            "'/tmp/Codex user'\\''s/fetch usage.py'");
    });

    test('usageLogic validates 0..100 percentages and positive window_seconds', () => {
        assert.equal(Logic.validSnapshot(snapshot()), true);
        for (const field of ['used_percent', 'left_percent']) {
            assert.equal(Logic.validSnapshot(snapshot({ [field]: -0.1 })), false, `${field} < 0`);
            assert.equal(Logic.validSnapshot(snapshot({ [field]: 100.1 })), false, `${field} > 100`);
            assert.equal(Logic.validSnapshot(snapshot({ windows: [codexWindow({ [field]: -1 })] })), false);
            assert.equal(Logic.validSnapshot(snapshot({ windows: [codexWindow({ [field]: 101 })] })), false);
        }
        assert.equal(Logic.validSnapshot(snapshot({ windows: [codexWindow({ time_left_percent: -1 })] })), false);
        assert.equal(Logic.validSnapshot(snapshot({ windows: [codexWindow({ time_left_percent: 101 })] })), false);
        assert.equal(Logic.validSnapshot(snapshot({ windows: [codexWindow({ window_seconds: 0 })] })), false);
        assert.equal(Logic.validSnapshot(snapshot({ windows: [codexWindow({ window_seconds: -18000 })] })), false);
        assert.equal(Logic.validSnapshot(snapshot({ windows: [codexWindow({ tag: undefined })] })), false);
        assert.equal(Logic.validSnapshot(snapshot({ windows: [codexWindow({ tag: 123 })] })), false);
        assert.equal(Logic.validResponse(snapshot({ windows: [codexWindow({ used_percent: 105 })] })), false);
    });

    test('all authentication and sign-in states are red', () => {
        for (const status of ['auth_error', 'auth_expired', 'no_auth', 'no_token']) {
            assert.equal(Logic.needsSignIn(status), true, status);
            assert.equal(Logic.colorFor(status, 75, false, 20), '#e74c3c', status);
        }
    });

    test('full cache hydration on startup, no-data and invalid-snapshot memory preservation', () => {
        const h = harness(); h.startup();
        const cached = snapshot({ status: 'offline', retryable: true, cached: true });
        h.deliver(cached);
        const mapping = { plan: 'plan', usedPercent: 'used_percent', leftPercent: 'left_percent',
            windowsList: 'windows', resetsList: 'resets', limitReached: 'limit_reached',
            lastSuccessfulAt: 'updated_at', lastUpdated: 'updated_formatted' };
        const check = () => {
            assert.equal(h.root.hasData, true);
            for (const [key, field] of Object.entries(mapping)) {
                assert.equal(JSON.stringify(h.root[key]), JSON.stringify(cached[field]), key);
            }
        };
        check(); assert.equal(h.root.cached, true); assert.equal(h.root.attemptedAt, 123);
        h.root.refreshUsage(); h.deliver(failure()); check();
        h.root.refreshUsage(); h.deliver(snapshot({ resets: [{}], plan: 'bad' })); check();
        assert.equal(h.root.status, 'error'); assert.equal(h.timer.interval, 600000);
    });

    test('nonzero process exit is a permanent error even with valid stdout', () => {
        const h = harness(); h.startup(); h.deliver(snapshot());
        h.root.refreshUsage(); h.deliver(failure());
        h.root.refreshUsage(); h.deliver(snapshot({ left_percent: 99 }), h.root.activeUsageSource, 1);
        assert.equal(h.root.leftPercent, 28);
        assert.equal(h.root.status, 'error');
        assert.equal(h.root.errorMessage, 'Usage fetch failed');
        assert.equal(h.root.retryCount, 1);
        assert.equal(h.timer.interval, 600000);
    });

    test('older disk cache cannot replace memory; newer cache and backwards-clock success can', () => {
        const h = harness(); h.startup();
        const current = snapshot({ updated_at: 200, left_percent: 80, plan: 'new' });
        h.deliver(current);
        const older = snapshot({ status: 'offline', retryable: true, cached: true,
            updated_at: 100, left_percent: 28, plan: 'old', attempted_at: 300 });
        h.root.refreshUsage(); h.deliver(older);
        assert.equal(h.root.leftPercent, 80); assert.equal(h.root.plan, 'new');
        assert.equal(h.root.lastSuccessfulAt, 200);
        assert.equal(h.root.status, 'offline'); assert.equal(h.root.attemptedAt, 300);
        assert.equal(h.root.retryable, true); assert.equal(h.timer.interval, 15000);
        assert.match(h.root.noticeText, /saved@200/);
        h.root.refreshUsage(); h.deliver({ ...older, updated_at: 200, left_percent: 70 });
        assert.equal(h.root.leftPercent, 80); // An older disk snapshot can share the success's second.
        h.root.refreshUsage(); h.deliver({ ...older, updated_at: 250, left_percent: 60 });
        assert.equal(h.root.leftPercent, 60); assert.equal(h.root.lastSuccessfulAt, 250);
        h.root.refreshUsage(); h.deliver(snapshot({ updated_at: 50, left_percent: 90 }));
        assert.equal(h.root.leftPercent, 90); assert.equal(h.root.lastSuccessfulAt, 50);
        assert.equal(h.root.retryCount, 0); assert.equal(h.timer.interval, 600000);
    });

    test('legacy and invalid cache cannot poison production network recovery', () => {
        const payloads = JSON.parse(execFileSync('python3', ['-c', `
import contextlib, importlib.util, io, json
from unittest.mock import mock_open, patch
spec = importlib.util.spec_from_file_location('backend', 'contents/scripts/fetch_usage.py')
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)
results = []
for invalid in (False, True):
    cached = backend.build_snapshot({'rate_limit': {'primary_window': {'used_percent': 25}}}, [])
    cached['updated_at'] = 100
    cached['resets'].append({'id': None, 'label': 'Credit', 'kind': 'credit',
                            'countdown': 'Available', 'date': '--', 'detail': 'Credit token',
                            'is_urgent': False, 'remaining_seconds': float('inf')})
    if invalid:
        cached['plan'] = None
    out = io.StringIO()
    with patch.object(backend.os.path, 'exists', return_value=True), \\
         patch('builtins.open', mock_open(read_data=json.dumps(cached))), \\
         patch.object(backend, 'fetch_result', side_effect=TimeoutError()), contextlib.redirect_stdout(out):
        backend.fetch()
    results.append(json.loads(out.getvalue()))
print(json.dumps(results, allow_nan=False))
`], { encoding: 'utf8' }));
        for (const [index, payload] of payloads.entries()) {
            const h = harness(); h.startup(); h.deliver(payload);
            assert.equal(h.root.status, 'offline');
            assert.equal(h.root.hasData, index === 0);
            assert.equal(h.timer.interval, 15000);
            const memory = harness(); memory.startup();
            memory.deliver(snapshot({ updated_at: 200, left_percent: 80 }));
            memory.root.refreshUsage(); memory.deliver(payload);
            assert.equal(memory.root.leftPercent, 80);
            assert.equal(memory.root.lastSuccessfulAt, 200);
            assert.equal(memory.timer.interval, 15000);
        }
    });

    test('synthetic backend fetch JSON with malformed optional credits passes production validation', () => {
        const payloads = JSON.parse(execFileSync('python3', ['-c', `
import contextlib, importlib.util, io, json
from unittest.mock import Mock, mock_open, patch
spec = importlib.util.spec_from_file_location('backend', 'contents/scripts/fetch_usage.py')
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)
results = []
for summary in (None, [], 'bad', {'available_count': None}, {'available_count': '2'},
                {'available_count': 2.5}, {'available_count': True}, {'available_count': -1}):
    for credits in ([], [None], None, [{'id': value, 'expires_at': {'bad': 'date'}}
                                     for value in (None, 42, True, [], {}, 'valid')]):
        usage = {'plan_type': 'Plus', 'rate_limit': {'primary_window': {'used_percent': 25}},
                 'rate_limit_reset_credits': summary}
        out = io.StringIO()
        with patch.object(backend, 'load_cache', return_value=None), \\
             patch.object(backend.os.path, 'exists', return_value=True), \\
             patch('builtins.open', mock_open(read_data='{"tokens":{"access_token":"synthetic"}}')), \\
             patch.object(backend.ssl, 'create_default_context', return_value=Mock()), \\
             patch.object(backend, 'ensure_online'), \\
             patch.object(backend, 'request_json', side_effect=[usage, {'credits': credits}]), \\
             patch.object(backend, 'save_cache'), contextlib.redirect_stdout(out):
            backend.fetch()
        results.append(json.loads(out.getvalue()))
print(json.dumps(results, allow_nan=False))
`], { encoding: 'utf8' }));
        assert.equal(payloads.length, 32);
        for (const payload of payloads) {
            const h = harness(); h.startup();
            assert.equal(payload.status, 'ok');
            assert.equal(Logic.validSnapshot(payload), true);
            h.deliver(payload);
            assert.equal(h.root.status, 'ok'); assert.equal(h.root.hasData, true);
            assert.equal(h.root.leftPercent, 75);
        }
        assert.equal(Logic.validSnapshot(snapshot({ resets: [{ ...snapshot().resets[0], id: null }] })), false);
    });

    test('stale and unavailable notices, cooldown guard, and recovery', () => {
        const h = harness(); h.startup(); h.deliver(snapshot());
        h.root.refreshUsage(); h.deliver(failure({ status: 'error', retry_after_seconds: 30 }));
        assert.match(h.root.noticeText, /Showing saved quota from saved@111/);
        assert.match(h.root.noticeText, /Retry in 30 seconds/);
        assert.equal(h.root.canRefresh, false);
        h.advance(10000); h.clock();
        assert.match(h.root.noticeText, /Retry in 20 seconds/);
        assert.match(h.root.noticeText, /Server cooldown: refresh available in 20 seconds/);

        const noData = harness(); noData.startup(); noData.deliver(failure());
        assert.match(noData.root.noticeText, /Quota unavailable/);
        assert.match(noData.root.noticeText, /Retry in 15 seconds/);
        noData.root.isRefreshing = true;
        assert.match(noData.root.noticeText, /Quota unavailable/);
        assert.match(noData.root.noticeText, /Refreshing…/);

        h.advance(20000); h.clock();
        h.root.refreshUsage();
        assert.match(h.root.noticeText, /Showing saved quota from saved@111/);
        assert.match(h.root.noticeText, /Refreshing…/);
        assert.doesNotMatch(h.root.noticeText, /Retry in/);
        h.deliver(snapshot());
        assert.doesNotMatch(h.root.noticeText, /saved@|Retry in|Server cooldown/);
        assert.equal(h.root.canRefresh, true);
    });
}

module.exports = { registerCoreTests };
