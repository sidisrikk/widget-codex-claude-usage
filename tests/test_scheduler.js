// Execute the production QML JavaScript, with only Qt objects and time mocked.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { execFileSync } = require('node:child_process');
const qml = fs.readFileSync('contents/ui/UsageController.qml', 'utf8');
const mainQml = fs.readFileSync('contents/ui/main.qml', 'utf8');
const fullQml = fs.readFileSync('contents/ui/CodexSection.qml', 'utf8');
const resetsQml = fs.readFileSync('contents/ui/CodexResets.qml', 'utf8');
const windowsQml = fs.readFileSync('contents/ui/WindowsSection.qml', 'utf8');
const cardQml = fs.readFileSync('contents/ui/UsageWindowCard.qml', 'utf8');
const barQml = fs.readFileSync('contents/ui/QuotaTimeBar.qml', 'utf8');
const compactQml = fs.readFileSync('contents/ui/CompactRepresentation.qml', 'utf8');

function block(start, source = qml) {
    const open = source.indexOf('{', start);
    let depth = 1, quote = '', comment = '';
    for (let i = open + 1; i < source.length; i++) {
        const ch = source[i], next = source[i + 1];
        if (comment) {
            if (comment === 'line' && ch === '\n') comment = '';
            else if (comment === 'block' && ch === '*' && next === '/') { comment = ''; i++; }
        } else if (quote) {
            if (ch === '\\') i++;
            else if (ch === quote) quote = '';
        } else if (ch === '"' || ch === "'") quote = ch;
        else if (ch === '/' && next === '/') { comment = 'line'; i++; }
        else if (ch === '/' && next === '*') { comment = 'block'; i++; }
        else if (ch === '{') depth++;
        else if (ch === '}' && --depth === 0) return source.slice(open + 1, i);
    }
    throw Error('Unclosed production block');
}

function harness(provider = 'codex') {
    let now = 1000000;
    const launches = [], disconnects = [];
    const timer = { running: false, interval: 0, starts: 0,
        stop() { this.running = false; },
        restart() { this.running = true; this.starts++; } };
    const root = {};
    const header = { controller: root };
    function MockDate(...args) { return args.length ? new Date(...args) : new Date(now); }
    MockDate.now = () => now;
    const context = vm.createContext({ controller: root, codex: root, claude: root, header, pollTimer: timer, Date: MockDate,
        Qt: { resolvedUrl: url => 'file:///mock%20dir/' + url.split('/').pop(), formatDateTime: date => `saved@${date.getTime() / 1000}` },
        Plasmoid: { configuration: { showPercentageLeft: true }, setAction() {} },
        i18n: (text, ...args) => args.reduce((result, value, index) => result.replace(`%${index + 1}`, value), text),
        console: { warn() {} },
        executableSource: { connectSource: s => launches.push(s) },
        disconnectSource: s => disconnects.push(s) });
    for (const match of qml.matchAll(/^\s*(readonly )?property \w+ (\w+): (.+)$/gm)) {
        if (match[1]) Object.defineProperty(root, match[2], {
            get: () => vm.runInContext(`(function() { with (controller) { return (${match[3]}); } })()`, context) });
        else root[match[2]] = vm.runInContext(match[3], context);
    }
    for (const match of qml.matchAll(/function (\w+)\(([^)]*)\)\s*\{/g)) {
        const fn = vm.runInContext(`(function(${match[2]}) {${block(match.index)}})`, context);
        root[match[1]] = context[match[1]] = fn;
    }
    root.provider = provider;
    const completion = vm.runInContext(`(function(sourceName, data) {${block(qml.indexOf('onNewData:'))}})`, context);
    const pollStart = qml.indexOf('id: pollTimer');
    const poll = vm.runInContext(`(function() {${block(qml.indexOf('onTriggered:', pollStart))}})`, context);
    const startup = vm.runInContext(`(function() {${block(qml.indexOf('Component.onCompleted:'))}})`, context);
    const clockStart = qml.indexOf('interval: 1000', pollStart);
    const clockExpression = qml.slice(clockStart).match(/onTriggered: (.+)/)[1];
    const clock = () => vm.runInContext(clockExpression, context);
    return { root, context, timer, launches, disconnects, poll, startup, clock,
        advance(ms) { now += ms; }, now: () => now,
        deliver(data, source = root.activeUsageSource, exitCode = 0) {
            completion(source, { stdout: typeof data === 'string' ? data : JSON.stringify(data), 'exit code': exitCode });
        } };
}

function evaluateBinding(source, expression, h) {
    return vm.runInContext(`(function() { return (${expression}); })()`, h.context);
}

function windowCardBindings(h, source, start) {
    const bindings = block(start, source);
    h.context.card = {};
    for (const name of ['hasData', 'fullLabel', 'quotaPercent', 'timePercent', 'timeText', 'resetDate']) {
        const expression = bindings.match(new RegExp(`\\b${name}: (.+)`))[1];
        const value = evaluateBinding(source, expression, h);
        h.context.card[name] = value;
        h.context[name] = value;
    }
    const detail = cardQml.match(/readonly property string detailText: ([\s\S]+?)\n    readonly /)[1];
    h.context.card.detailText = vm.runInContext(`(function() { with (card) { return (${detail}); } })()`, h.context);
    return [...cardQml.matchAll(/text: (card\.hasData .+)/g)]
        .map(match => evaluateBinding(cardQml, match[1], h));
}

function failure(extra = {}) {
    return { status: 'offline', retryable: true, retry_after_seconds: null,
        has_data: false, cached: false, attempted_at: 123, updated_at: null,
        updated_formatted: null, error_message: 'Unavailable', ...extra };
}
function snapshot(extra = {}) {
    return { ...failure(), status: 'ok', retryable: false, has_data: true,
        plan: 'Pro', used_percent: 72, left_percent: 28, cycle_elapsed_percent: 42.5,
        cycle_elapsed_days: 3, cycle_remaining_days: 4, reset_in: '4d', reset_formatted: 'Friday',
        resets: [{ id: 'weekly', label: '7d', kind: 'weekly', countdown: '4d',
            date: 'Friday', detail: '28%', is_urgent: false, remaining_seconds: 345600 }],
        allowed: false, limit_reached: true, updated_at: 111, updated_formatted: '12:34:56', ...extra };
}

const tests = [];
function test(name, fn) { tests.push([name, fn]); }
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
test('unconditional disconnect, duplicate completions and launchCodex isolation', () => {
    const h = harness(); h.startup(); const source = h.root.activeUsageSource;
    h.root.launchCodex(); const codex = h.launches[1];
    h.deliver(snapshot(), codex); assert.equal(h.root.isRefreshing, true);
    assert.equal(h.timer.starts, 0); assert.equal(h.root.hasData, false);
    h.deliver(failure(), source); const deadline = h.root.nextRefreshAt;
    h.deliver(snapshot(), source); h.deliver('', codex);
    assert.equal(h.root.nextRefreshAt, deadline); assert.equal(h.root.retryCount, 1);
    assert.equal(h.timer.starts, 1); assert.equal(h.disconnects.length, 4);
    assert.equal(h.root.hasData, false);
});

test('executable paths are shell-quoted including apostrophes', () => {
    const h = harness(); h.startup();
    assert.equal(h.launches[0], "python3 '/mock dir/fetch_usage.py'");
    assert.equal(h.root.shellQuote("/tmp/Codex user's/fetch usage.py"),
        "'/tmp/Codex user'\\''s/fetch usage.py'");
});
test('all authentication and sign-in states are red', () => {
    const h = harness();
    const start = qml.indexOf('function getStatusColor');
    const getStatusColor = vm.runInContext(
        `(function() { with (controller) {${block(start)}} })`, h.context);
    h.root.leftPercent = 75; h.root.limitReached = false;
    for (const status of ['auth_error', 'auth_expired', 'no_auth', 'no_token']) {
        h.root.status = status;
        assert.equal(getStatusColor(), '#e74c3c', status);
    }
});
test('full cache hydration on startup, no-data and invalid-snapshot memory preservation', () => {
    const h = harness(); h.startup();
    const cached = snapshot({ status: 'offline', retryable: true, cached: true });
    h.deliver(cached);
    const mapping = { plan: 'plan', usedPercent: 'used_percent', leftPercent: 'left_percent',
        cycleElapsedPercent: 'cycle_elapsed_percent', cycleElapsedDays: 'cycle_elapsed_days',
        cycleRemainingDays: 'cycle_remaining_days', resetIn: 'reset_in', resetFormatted: 'reset_formatted',
        resetsList: 'resets', allowed: 'allowed', limitReached: 'limit_reached',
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
    // All filesystem, credentials, TLS and HTTP dependencies are mocked in-process.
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
        assert.equal(h.root.validSnapshot(payload), true);
        h.deliver(payload);
        assert.equal(h.root.status, 'ok'); assert.equal(h.root.hasData, true);
        assert.equal(h.root.leftPercent, 75);
    }
    const h = harness();
    assert.equal(h.root.validSnapshot(snapshot({ resets: [{ ...snapshot().resets[0], id: null }] })), false);
});

test('stale and unavailable notices, cooldown button, compact quota guards, and recovery', () => {
    const h = harness(); h.startup(); h.deliver(snapshot());
    h.root.refreshUsage(); h.deliver(failure({ status: 'error', retry_after_seconds: 30 }));
    assert.match(h.root.noticeText, /Showing saved quota from saved@111/);
    assert.match(h.root.noticeText, /Retry in 30 seconds/);
    const enabled = cardQml.match(/enabled: (.+)/)[1];
    h.context.card = { firstRow: true, controller: h.root };
    assert.equal(evaluateBinding(cardQml, enabled, h), false);
    h.advance(10000); h.clock();
    assert.match(h.root.noticeText, /Retry in 20 seconds/);
    assert.match(h.root.noticeText, /Server cooldown: refresh available in 20 seconds/);

    const noData = harness(); noData.startup(); noData.deliver(failure());
    assert.match(noData.root.noticeText, /Quota unavailable/);
    assert.match(noData.root.noticeText, /Retry in 15 seconds/);
    assert.equal(noData.root.leftPercent, 100); // Stored default is never presented as a quota.
    const displayExpression = compactQml.match(/function displayPercent\(usage\) \{\s*return (.+);/)[1]
        .replace(/usage\./g, 'controller.');
    assert.equal(evaluateBinding(compactQml, displayExpression, noData), 0);
    assert.equal(evaluateBinding(compactQml, displayExpression, h), 28);
    const cycleCard = fullQml.indexOf('UsageWindowCard {', fullQml.indexOf('objectName: "sessionCard"'));
    const widths = [...barQml.matchAll(/width: (track\.width .+)/g)];
    assert.equal(widths.length, 2); // Quota half, then time half.
    for (const [state, expectedLabels, expectedWidths] of [
        [noData, ['', '—'], [0, 0]],
        [h, ['weekly · 28% quota left\nResets: Friday', '4d'], [28, 57.5]]
    ]) {
        assert.deepEqual(windowCardBindings(state, fullQml, cycleCard), expectedLabels);
        state.context.track = { width: 100 };
        for (const name of ['quotaPercent', 'timePercent']) {
            const expression = cardQml.match(new RegExp(`\\b${name}: (card\\.hasData .+)`))[1];
            state.context.track[name] = evaluateBinding(cardQml, expression, state);
        }
        assert.deepEqual(widths.map(match => evaluateBinding(barQml, match[1], state)), expectedWidths);
    }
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
    h.context.card = { firstRow: true, controller: h.root };
    assert.equal(evaluateBinding(cardQml, enabled, h), true);
    h.context.card = { firstRow: false, controller: h.root };
    assert.equal(evaluateBinding(cardQml, enabled, h), false); // Later rows never refresh.
});

test('null reset remaining_seconds is unknown, not expired', () => {
    const tooltipBlock = resetsQml.slice(resetsQml.indexOf('text: {', resetsQml.indexOf('PlasmaComponents.ToolTip')));
    const expression = tooltipBlock.match(/var isExp = (.*);/)[1];
    const context = vm.createContext({ modelData: { countdown: 'Unknown', remaining_seconds: null } });
    assert.equal(vm.runInContext(expression, context), false);
});

test('Codex dual-window snapshot validates, hydrates session metrics, and drives session bindings', () => {
    const h = harness('codex'); h.startup();
    const dualSnapshot = {
        ...snapshot(),
        plan: 'Plus',
        has_session: true,
        session_used_percent: 5,
        session_left_percent: 95,
        session_reset_in: '4h 30m',
        session_reset_formatted: 'Thu 14:00',
        session_time_left_percent: 90.0,
        session_time_left_text: '4.5h left',
        weekly_used_percent: 40,
        weekly_left_percent: 60,
        used_percent: 40,
        left_percent: 60,
        resets: [
            { id: 'session', label: 'Session (5h)', kind: 'session', countdown: '4h 30m', date: 'Thu 14:00', detail: '95%', is_urgent: false, remaining_seconds: 16200 },
            { id: 'weekly', label: '7d', kind: 'weekly', countdown: '4d', date: 'Friday', detail: '60%', is_urgent: false, remaining_seconds: 345600 }
        ]
    };
    h.deliver(dualSnapshot);
    assert.equal(h.root.hasSession, true);
    assert.equal(h.root.sessionLeftPercent, 95);
    assert.equal(h.root.sessionUsedPercent, 5);
    assert.equal(h.root.sessionResetIn, '4h 30m');
    assert.equal(h.root.weeklyLeftPercent, 60);
    assert.equal(h.root.leftPercent, 60);

    const sessionCard = fullQml.indexOf('UsageWindowCard {');
    assert.deepEqual(windowCardBindings(h, fullQml, sessionCard), ['5 hour · 95% quota left\nResets: Thu 14:00', '4h 30m']);
});

test('Codex compact resets filter keeps only soonest credit and exposes extra credits in tooltip', () => {
    const h = harness('codex'); h.startup();
    const multiCreditSnapshot = {
        ...snapshot(),
        resets: [
            { id: 'weekly', label: '7d', kind: 'weekly', countdown: '4d', date: 'Friday', detail: '60%', is_urgent: false, remaining_seconds: 345600 },
            { id: 'c1', label: 'Credit', kind: 'credit', countdown: '25d', date: 'Dec 1', detail: 'Expires', is_urgent: false, remaining_seconds: 2160000 },
            { id: 'c2', label: 'Credit', kind: 'credit', countdown: '26d', date: 'Dec 2', detail: 'Expires', is_urgent: false, remaining_seconds: 2246400 },
            { id: 'c3', label: 'Credit', kind: 'credit', countdown: '27d', date: 'Dec 3', detail: 'Expires', is_urgent: false, remaining_seconds: 2332800 },
        ]
    };
    h.deliver(multiCreditSnapshot);

    const compactExpr = block(resetsQml.indexOf('readonly property var compactResets:'), resetsQml);
    const compactList = vm.runInContext(`(function() { ${compactExpr} })()`, h.context);
    assert.equal(compactList.length, 2); // 1 weekly + 1 soonest credit
    assert.equal(compactList[0].id, 'weekly');
    assert.equal(compactList[1].id, 'c1');

    const hiddenExpr = block(resetsQml.indexOf('readonly property var hiddenCredits:'), resetsQml);
    const hiddenList = vm.runInContext(`(function() { ${hiddenExpr} })()`, h.context);
    assert.equal(hiddenList.length, 2); // c2 and c3
    assert.equal(hiddenList[0].id, 'c2');
    assert.equal(hiddenList[1].id, 'c3');

    const extraExpr = block(resetsQml.indexOf('readonly property bool hasExtraResets:'), resetsQml);
    assert.equal(vm.runInContext(`(function() { ${extraExpr} })()`, h.context), true);

    const standardOnly = harness('codex'); standardOnly.startup();
    standardOnly.deliver({
        ...snapshot(),
        resets: [
            { id: 'session', label: '5 hour', kind: 'session', countdown: '2h', date: 'Today', detail: '80%', is_urgent: false, remaining_seconds: 7200 },
            { id: 'weekly', label: 'weekly', kind: 'weekly', countdown: '4d', date: 'Friday', detail: '60%', is_urgent: false, remaining_seconds: 345600 },
        ]
    });
    assert.equal(vm.runInContext(`(function() { ${extraExpr} })()`, standardOnly.context), false);

    // Verify label displays (+2)
    h.context.modelData = compactList[1];
    h.context.codexResets = { hiddenCredits: hiddenList };
    const labelExpr = resetsQml.match(/objectName: "resetLabel"\s+text: (.+)/)[1];
    assert.equal(evaluateBinding(resetsQml, labelExpr, h), 'Credit (+2)');
});

function claudeWindow(extra = {}) {
    return { id: 'weekly', label: '7d', used_percent: 18, left_percent: 82, window_seconds: 604800,
        reset_in: '4d 6h 10m', reset_formatted: 'Fri, 30 Oct 20:00', remaining_seconds: 367800,
        time_left_percent: 60.8, time_left_text: '4.3d left', limit_reached: false, ...extra };
}
function claudeSnapshot(extra = {}) {
    return { ...failure(), status: 'ok', retryable: false, has_data: true, plan: 'Pro',
        used_percent: 64, left_percent: 36, limit_reached: false,
        windows: [claudeWindow({ id: 'session', label: 'Session (5h)', used_percent: 64, left_percent: 36,
            window_seconds: 18000, reset_in: '3h 12m', reset_formatted: 'Wed, 28 Oct 23:40',
            remaining_seconds: 11520, time_left_percent: 64, time_left_text: '3.2h left' }), claudeWindow()],
        updated_at: 111, updated_formatted: '12:34:56', ...extra };
}
function claudeHarness() {
    const h = harness('claude'); h.root.displayName = 'Claude'; h.root.scriptName = 'fetch_claude_usage.py';
    return h;
}

test('Claude snapshots validate per provider and hydrate only windows', () => {
    const h = claudeHarness(); h.startup();
    h.deliver(claudeSnapshot());
    assert.equal(h.root.status, 'ok'); assert.equal(h.root.hasData, true);
    assert.equal(h.root.leftPercent, 36); assert.equal(h.root.plan, 'Pro');
    assert.equal(JSON.stringify(h.root.windowsList), JSON.stringify(claudeSnapshot().windows));
    assert.equal(JSON.stringify(h.root.resetsList), '[]');
    assert.equal(h.timer.interval, 600000);
    const invalid = [snapshot(), claudeSnapshot({ windows: [] }), claudeSnapshot({ windows: [null] }),
        claudeSnapshot({ windows: [claudeWindow({ time_left_percent: '1' })] }),
        claudeSnapshot({ windows: [claudeWindow({ remaining_seconds: undefined })] }),
        claudeSnapshot({ windows: [claudeWindow({ limit_reached: 'no' })] }),
        claudeSnapshot({ windows: [claudeWindow({ reset_in: null })] }),
        claudeSnapshot({ left_percent: Infinity }), claudeSnapshot({ plan: 7 })];
    for (const data of invalid) {
        const fresh = claudeHarness(); fresh.startup(); fresh.deliver(data);
        assert.equal(fresh.root.status, 'error'); assert.equal(fresh.root.hasData, false);
        h.root.refreshUsage(); h.deliver(data);
        assert.equal(h.root.leftPercent, 36); assert.equal(h.root.windowsList.length, 2);
    }
    const codex = harness(); codex.startup(); codex.deliver(claudeSnapshot());
    assert.equal(codex.root.status, 'error'); assert.equal(codex.root.hasData, false);
    const unknown = claudeHarness(); unknown.startup();
    unknown.deliver(claudeSnapshot({ windows: [claudeWindow({ remaining_seconds: null })] }));
    assert.equal(unknown.root.status, 'ok');
});

test('Claude pairs gate placeholders, reset labels and per-window colors', () => {
    const noData = claudeHarness(); noData.startup(); noData.deliver(failure({ status: 'auth_expired', retryable: false }));
    const live = claudeHarness(); live.startup(); live.deliver(claudeSnapshot());
    const modelExpression = windowsQml.match(/model: (windowsSection\.controller\.hasData .+)/)[1];
    const windowCard = windowsQml.indexOf('delegate: UsageWindowCard');
    const placeholders = [{ id: 'session', label: '5 hour' }, { id: 'weekly', label: 'weekly' }];
    const i18nFn = (text, ...args) => args.reduce((result, value, index) => result.replace(`%${index + 1}`, value), text);
    const formatQuotaExpr = block(windowsQml.indexOf('function formatQuotaLabel(label) {'), windowsQml);
    const formatQuota = vm.runInContext(`(function(label) { ${formatQuotaExpr} })`, vm.createContext({ i18n: i18nFn }));
    const shortTagExpr = block(windowsQml.indexOf('function shortTag(label) {'), windowsQml);
    const shortTag = vm.runInContext(`(function(label) { ${shortTagExpr} })`, vm.createContext({ formatQuotaLabel: formatQuota, i18n: i18nFn }));
    for (const h of [noData, live]) {
        h.context.windowsSection = { controller: h.root, namePrefix: 'claude', placeholderWindows: placeholders,
            formatQuotaLabel: formatQuota, shortTag };
    }
    assert.deepEqual(['5 hour', 'weekly', 'weekly Sonnet', 'weekly Fable', 'Gemini · 5 hour', 'Gemini · weekly', 'Argon · weekly', 'Session (5h)', '7d'].map(shortTag),
        ['5 hour', 'weekly', 'weekly', 'weekly', '5 hour', 'weekly', 'weekly', '5 hour', 'weekly']);
    assert.equal(formatQuota('Session (5h)'), '5h');
    assert.equal(formatQuota('weekly'), 'weekly');
    assert.equal(formatQuota('Gemini · 5 hour'), 'Gemini 5 hour');
    assert.equal(formatQuota('Gemini · weekly'), 'Gemini weekly');
    assert.equal(formatQuota('Argon · weekly'), 'Argon weekly');

    const models = evaluateBinding(windowsQml, modelExpression, noData);
    assert.equal(models, placeholders);
    assert.equal(noData.root.needsSignIn, true);
    assert.equal(noData.root.statusSummary, 'Sign-in required');
    for (const modelData of models) {
        noData.context.modelData = modelData;
        assert.deepEqual(windowCardBindings(noData, windowsQml, windowCard), ['', '—']);
    }
    const expected = ['3h 12m', '4d 6h 10m']; // Reset In column, as in the hover tooltip.
    evaluateBinding(windowsQml, modelExpression, live).forEach((modelData, index) => {
        live.context.modelData = modelData;
        assert.equal(windowCardBindings(live, windowsQml, windowCard)[1], expected[index]);
        assert.equal(live.context.card.quotaPercent, modelData.left_percent);
    });
    live.context.modelData = claudeWindow({ reset_formatted: 'Fri, 30 Oct 20:00' });
    assert.equal(windowCardBindings(live, windowsQml, windowCard)[0], '7d · 82% quota left\nResets: Fri, 30 Oct 20:00');
    assert.equal(live.root.colorFor(82, false), '#2ecc71');
    assert.equal(live.root.colorFor(36, false), '#f39c12');
    assert.equal(live.root.colorFor(20, false), '#e74c3c');
    assert.equal(live.root.colorFor(90, true), '#e74c3c');
    live.root.refreshUsage(); live.deliver({ ...claudeSnapshot(), status: 'offline', retryable: true, cached: true });
    assert.equal(live.root.colorFor(90, false), '#f39c12');
    assert.equal(noData.root.colorFor(90, false), '#e74c3c');
});

function agyHarness() {
    const h = harness('agy'); h.root.displayName = 'Antigravity'; h.root.scriptName = 'fetch_agy_usage.py';
    return h;
}

function agySnapshot(extra = {}) {
    return { ...failure(), status: 'ok', retryable: false, has_data: true, plan: 'Antigravity',
        used_percent: 40.0, left_percent: 60, limit_reached: false,
        windows: [
            { id: 'gemini_5h', label: 'Gemini · 5h', used_percent: 40.0, left_percent: 60,
              window_seconds: 18000, reset_in: '3h 0m', reset_formatted: 'Wed, 28 Oct 23:40',
              remaining_seconds: 10800, time_left_percent: 60.0, time_left_text: '3.0h left', limit_reached: false },
            { id: 'gemini_weekly', label: 'Gemini · 7d', used_percent: 15.0, left_percent: 85,
              window_seconds: 604800, reset_in: '5d 0h 0m', reset_formatted: 'Sun, 01 Nov 20:00',
              remaining_seconds: 432000, time_left_percent: 71.4, time_left_text: '5.0d left', limit_reached: false },
            { id: 'argon_weekly', label: 'Argon · 7d', used_percent: 5.0, left_percent: 95,
              window_seconds: 604800, reset_in: '4d 0h 0m', reset_formatted: 'Sat, 31 Oct 20:00',
              remaining_seconds: 345600, time_left_percent: 57.1, time_left_text: '4.0d left', limit_reached: false }
        ],
        updated_at: 111, updated_formatted: '12:34:56', ...extra };
}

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

test('main refresh action and tooltip keep providers independent', () => {
    const codex = harness(); codex.startup(); codex.deliver(snapshot());
    codex.root.refreshUsage(); codex.deliver(failure({ status: 'error', retry_after_seconds: 120 }));
    const claude = claudeHarness(); claude.startup(); claude.deliver(claudeSnapshot());
    const agy = agyHarness(); agy.startup(); agy.deliver(agySnapshot());
    const main = vm.createContext({ codexUsage: codex.root, claudeUsage: claude.root, agyUsage: agy.root,
        i18n: (text, ...args) => args.reduce((result, value, index) => result.replace(`%${index + 1}`, value), text) });
    const refreshAll = vm.runInContext(`(function() {${block(mainQml.indexOf('function action_refresh'), mainQml)}})`, main);
    main.providerSummary = vm.runInContext(`(function(usage) {${block(mainQml.indexOf('function providerSummary'), mainQml)}})`, main);
    const toolTip = vm.runInContext(`(function(usage) {${block(mainQml.indexOf('function providerToolTip'), mainQml)}})`, main);
    const enabled = cardQml.match(/enabled: (.+)/)[1];
    codex.context.card = { firstRow: true, controller: codex.root };
    claude.context.card = { firstRow: true, controller: claude.root };
    agy.context.card = { firstRow: true, controller: agy.root };
    assert.equal(evaluateBinding(cardQml, enabled, codex), false);
    assert.equal(evaluateBinding(cardQml, enabled, claude), true);
    assert.equal(evaluateBinding(cardQml, enabled, agy), true);
    refreshAll();
    assert.equal(codex.launches.length, 2); assert.equal(codex.root.isRefreshing, false);
    assert.equal(claude.launches.length, 2); assert.equal(claude.root.isRefreshing, true);
    assert.equal(agy.launches.length, 2); assert.equal(agy.root.isRefreshing, true);
    assert.match(claude.launches[1], /fetch_claude_usage\.py/);
    assert.match(agy.launches[1], /fetch_agy_usage\.py/);
    assert.equal(evaluateBinding(cardQml, enabled, claude), false);
    assert.equal(evaluateBinding(cardQml, enabled, agy), false);
    claude.deliver(claudeSnapshot({ updated_at: 222 }));
    agy.deliver(agySnapshot({ updated_at: 222 }));
    assert.equal(toolTip(claude.root), 'Claude: 36% left · 5 hour resets 3h 12m');
    assert.equal(toolTip(agy.root), 'Antigravity: 60% left · 5 hour resets 3h 0m');
    assert.match(toolTip(codex.root), /^Codex: Showing saved quota/);
    assert.equal(codex.root.serverCooldownSeconds, 120); assert.equal(claude.root.serverCooldownSeconds, 0); assert.equal(agy.root.serverCooldownSeconds, 0);
});

test('providerSummary and Tooltip.qml drive a shared quota and time bar (5h or 7d)', () => {
    const tooltipQml = fs.readFileSync('contents/ui/Tooltip.qml', 'utf8');
    assert.equal((tooltipQml.match(/QuotaTimeBar \{/g) || []).length, 1);
    assert.match(tooltipQml, /quotaPercent: .*row\.info\.quotaLeft/);
    assert.match(tooltipQml, /timePercent: .*row\.info\.timeLeftPct/);
    assert.doesNotMatch(tooltipQml, /i18n\("Provider"\)/);

    const main = vm.createContext({
        i18n: (text, ...args) => args.reduce((result, value, index) => result.replace(`%${index + 1}`, value), text)
    });
    const rawSummary = vm.runInContext(`(function(usage) {${block(mainQml.indexOf('function providerSummary'), mainQml)}})`, main);
    const summary = usage => ({ ...rawSummary(usage) });

    // Codex with 5h session prefers 5h; without 5h falls back to 7d.
    const codex5h = harness(); codex5h.startup();
    codex5h.deliver(snapshot({ limit_reached: false, has_session: true, session_used_percent: 72, session_left_percent: 28,
        session_reset_in: '2h 15m', session_reset_formatted: 'Today 20:00', session_time_left_percent: 45 }));
    assert.deepEqual(summary(codex5h.root), {
        ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 28, quotaColor: '#f39c12', timeLeftPct: 45, timeText: '2h 15m'
    });

    const codex7d = harness(); codex7d.startup();
    codex7d.deliver(snapshot({ has_session: false, reset_in: '4d 6h', cycle_elapsed_percent: 40 }));
    assert.deepEqual(summary(codex7d.root), {
        ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 28, quotaColor: '#e74c3c', timeLeftPct: 60, timeText: '4d 6h'
    });

    // Codex with exhausted 7d and remaining 5h shows the blocking 7d row, not a green 5h row.
    const codexWeeklyBlocked = harness(); codexWeeklyBlocked.startup();
    codexWeeklyBlocked.deliver(snapshot({ used_percent: 100, left_percent: 0,
        weekly_used_percent: 100, weekly_left_percent: 0, limit_reached: true,
        reset_in: '4d', cycle_elapsed_percent: 42.5,
        has_session: true, session_used_percent: 5, session_left_percent: 95,
        session_reset_in: '4h 30m', session_reset_formatted: 'Today 20:00', session_time_left_percent: 90 }));
    assert.deepEqual(summary(codexWeeklyBlocked.root), {
        ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 57.5, timeText: '4d'
    });

    // Codex with exhausted 5h and remaining 7d keeps the blocking 5h row.
    const codexSessionBlocked = harness(); codexSessionBlocked.startup();
    codexSessionBlocked.deliver(snapshot({ used_percent: 100, left_percent: 0,
        weekly_used_percent: 40, weekly_left_percent: 60, limit_reached: true,
        has_session: true, session_used_percent: 100, session_left_percent: 0,
        session_reset_in: '1h 10m', session_reset_formatted: 'Today 18:00', session_time_left_percent: 23 }));
    assert.deepEqual(summary(codexSessionBlocked.root), {
        ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 23, timeText: '1h 10m'
    });

    // Both windows exhausted: 7d is the later reset, so show 7d.
    const codexBothBlocked = harness(); codexBothBlocked.startup();
    codexBothBlocked.deliver(snapshot({ used_percent: 100, left_percent: 0,
        weekly_used_percent: 100, weekly_left_percent: 0, limit_reached: true, reset_in: '4d',
        has_session: true, session_used_percent: 100, session_left_percent: 0,
        session_reset_in: '1h 10m', session_reset_formatted: 'Today 18:00', session_time_left_percent: 23 }));
    assert.deepEqual(summary(codexBothBlocked.root), {
        ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 57.5, timeText: '4d'
    });

    // No reset timers: exhausted 7d still wins the fallback row.
    const codexNoTimer = harness(); codexNoTimer.startup();
    codexNoTimer.deliver(snapshot({ used_percent: 100, left_percent: 0,
        weekly_used_percent: 100, weekly_left_percent: 0, limit_reached: true, reset_in: '--',
        has_session: true, session_used_percent: 5, session_left_percent: 95, session_reset_in: '--', session_reset_formatted: '--' }));
    assert.deepEqual(summary(codexNoTimer.root), {
        ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 0, timeText: '—'
    });

    // Server limit_reached with quota left in both windows: 5h row turns red like the ring.
    const codexServerLimit = harness(); codexServerLimit.startup();
    codexServerLimit.deliver(snapshot({ used_percent: 40, left_percent: 60,
        weekly_used_percent: 40, weekly_left_percent: 60, limit_reached: true,
        has_session: true, session_used_percent: 20, session_left_percent: 80,
        session_reset_in: '3h', session_reset_formatted: 'Today 21:00', session_time_left_percent: 60 }));
    assert.deepEqual(summary(codexServerLimit.root), {
        ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 80, quotaColor: '#e74c3c', timeLeftPct: 60, timeText: '3h'
    });

    // Claude prefers 5h even when 5h has not started and 7d has an active timer.
    const claude5hIdle = claudeHarness(); claude5hIdle.startup();
    claude5hIdle.deliver(claudeSnapshot({ left_percent: 82, windows: [
        { id: 'session', label: '5 hour', used_percent: 0, left_percent: 100, window_seconds: 18000,
          reset_in: 'Not started', reset_formatted: '--', remaining_seconds: null, time_left_percent: 0,
          time_left_text: '—', limit_reached: false },
        { id: 'weekly', label: 'weekly', used_percent: 18, left_percent: 82, window_seconds: 604800,
          reset_in: '4d 6h', reset_formatted: 'Fri, 19 Dec 12:00', remaining_seconds: 367200,
          time_left_percent: 60.7, time_left_text: '4.2d left', limit_reached: false }
    ] }));
    assert.deepEqual(summary(claude5hIdle.root), {
        ok: true, displayName: 'Claude', tag: '5 hour', quotaLeft: 100, quotaColor: '#2ecc71', timeLeftPct: 0, timeText: '—'
    });

    // Claude falls back to 7d only when no 5h window is present.
    const claude7dOnly = claudeHarness(); claude7dOnly.startup();
    claude7dOnly.deliver(claudeSnapshot({ left_percent: 82, windows: [
        { id: 'weekly', label: 'weekly', used_percent: 18, left_percent: 82, window_seconds: 604800,
          reset_in: '4d 6h', reset_formatted: 'Fri, 19 Dec 12:00', remaining_seconds: 367200,
          time_left_percent: 60.7, time_left_text: '4.2d left', limit_reached: false }
    ] }));
    assert.deepEqual(summary(claude7dOnly.root), {
        ok: true, displayName: 'Claude', tag: 'weekly', quotaLeft: 82, quotaColor: '#2ecc71', timeLeftPct: 60.7, timeText: '4d 6h'
    });

    // Antigravity shows 100% and empty time bar when all windows are idle.
    const agyIdle = agyHarness(); agyIdle.startup();
    agyIdle.deliver(agySnapshot({ left_percent: 100, windows: [
        { id: 'gemini_5h', label: 'Gemini · 5 hour', used_percent: 0, left_percent: 100, window_seconds: 18000,
          reset_in: 'Not started', reset_formatted: '--', remaining_seconds: null, time_left_percent: 0,
          time_left_text: '—', limit_reached: false },
        { id: 'gemini_weekly', label: 'Gemini · weekly', used_percent: 0, left_percent: 100, window_seconds: 604800,
          reset_in: 'Not started', reset_formatted: '--', remaining_seconds: null, time_left_percent: 0,
          time_left_text: '—', limit_reached: false }
    ] }));
    assert.deepEqual(summary(agyIdle.root), {
        ok: true, displayName: 'Antigravity', tag: '5 hour', quotaLeft: 100, quotaColor: '#2ecc71', timeLeftPct: 0, timeText: '—'
    });
});

test('hover refreshStale caches for 1 minute and keeps providers independent', () => {
    const codex = harness(); codex.startup(); codex.deliver(snapshot());
    const claude = claudeHarness(); claude.startup(); claude.deliver(claudeSnapshot());
    const agy = agyHarness(); agy.startup(); agy.deliver(agySnapshot());
    const main = vm.createContext({ codexUsage: codex.root, claudeUsage: claude.root, agyUsage: agy.root });
    const refreshStale = vm.runInContext(`(function(minAgeMs) {${block(mainQml.indexOf('function refreshStale'), mainQml)}})`, main);

    // Within 60s: cached, no fetches launched.
    codex.advance(59999); claude.advance(59999); agy.advance(59999);
    refreshStale(60000);
    assert.equal(codex.launches.length, 1);
    assert.equal(claude.launches.length, 1);
    assert.equal(agy.launches.length, 1);

    // At 60s: all three providers refresh.
    codex.advance(1); claude.advance(1); agy.advance(1);
    refreshStale(60000);
    assert.equal(codex.launches.length, 2); assert.equal(codex.root.isRefreshing, true);
    assert.equal(claude.launches.length, 2); assert.equal(claude.root.isRefreshing, true);
    assert.equal(agy.launches.length, 2); assert.equal(agy.root.isRefreshing, true);

    // Complete with Codex in 120s server cooldown; Claude and Agy succeed.
    codex.deliver(failure({ status: 'error', retry_after_seconds: 120 }));
    claude.deliver(claudeSnapshot({ updated_at: 222 }));
    agy.deliver(agySnapshot({ updated_at: 222 }));

    // After 60s: Codex stays blocked by server cooldown; Claude and Agy refresh.
    codex.advance(60000); claude.advance(60000); agy.advance(60000);
    refreshStale(60000);
    assert.equal(codex.launches.length, 2); assert.equal(codex.root.isRefreshing, false);
    assert.equal(claude.launches.length, 3); assert.equal(claude.root.isRefreshing, true);
    assert.equal(agy.launches.length, 3); assert.equal(agy.root.isRefreshing, true);

    // Immediate re-hover is cached (no overlapping or redundant fetch).
    claude.deliver(claudeSnapshot({ updated_at: 333 }));
    claude.advance(5000);
    assert.equal(claude.root.refreshIfStale(60000), false);
    assert.equal(claude.launches.length, 3);

    // Backwards clock jump does not permanently lock out hover refresh.
    claude.advance(-20000);
    assert.equal(claude.root.refreshIfStale(60000), true);
    assert.equal(claude.launches.length, 4);
});

test('synthetic Claude backend JSON passes production validation', () => {
    // Credentials, cache, TLS and HTTP are mocked in-process; the token is synthetic.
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
        assert.equal(h.root.validSnapshot(payload), true);
        assert.equal(h.root.plan, 'Max'); assert.equal(h.root.leftPercent, 0);
        assert.equal(h.root.limitReached, true);
        assert.equal(h.root.windowsList.map(window => window.id).join(), 'session,weekly,weekly_sonnet');
    }
});

for (const [name, fn] of tests) { fn(); console.log(`PASS ${name}`); }
console.log(`${tests.length} focused scheduler tests passed (production functions/handlers).`);
