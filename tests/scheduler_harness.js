// Shared VM harness and fixture builders for the scheduler tests.
const fs = require('node:fs');
const vm = require('node:vm');

const validatorSrc = fs.readFileSync('contents/ui/UsageValidator.js', 'utf8')
    .replace(/^\s*\.pragma\s+library\s*/m, '');
const sources = {
    qml: fs.readFileSync('contents/ui/UsageController.qml', 'utf8'),
    mainQml: fs.readFileSync('contents/ui/main.qml', 'utf8'),
    resetsQml: fs.readFileSync('contents/ui/CodexResets.qml', 'utf8'),
    windowsQml: fs.readFileSync('contents/ui/WindowsSection.qml', 'utf8'),
    cardQml: fs.readFileSync('contents/ui/UsageWindowCard.qml', 'utf8'),
    barQml: fs.readFileSync('contents/ui/QuotaTimeBar.qml', 'utf8'),
    compactQml: fs.readFileSync('contents/ui/CompactRepresentation.qml', 'utf8'),
    tooltipQml: fs.readFileSync('contents/ui/Tooltip.qml', 'utf8'),
};

const Validator = vm.createContext({});
vm.runInContext(validatorSrc, Validator);

function block(start, source = sources.qml) {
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
    const { qml } = sources;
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
        Validator,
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
    const { cardQml } = sources;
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

function codexWindow(extra = {}) {
    return { id: 'weekly', label: 'weekly', used_percent: 72, left_percent: 28, window_seconds: 604800,
        reset_in: '4d', reset_formatted: 'Friday', remaining_seconds: 345600,
        time_left_percent: 57.5, time_left_text: '4.0d left', limit_reached: false, ...extra };
}

function snapshot(extra = {}) {
    return { ...failure(), status: 'ok', retryable: false, has_data: true,
        plan: 'Pro', used_percent: 72, left_percent: 28,
        windows: [codexWindow()],
        resets: [{ id: 'weekly', label: '7d', kind: 'weekly', countdown: '4d',
            date: 'Friday', detail: '28%', is_urgent: false, remaining_seconds: 345600 }],
        limit_reached: true, updated_at: 111, updated_formatted: '12:34:56', ...extra };
}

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

module.exports = {
    sources, block, harness, evaluateBinding, windowCardBindings,
    failure, codexWindow, snapshot, claudeWindow, claudeSnapshot, claudeHarness, agyHarness, agySnapshot,
};
