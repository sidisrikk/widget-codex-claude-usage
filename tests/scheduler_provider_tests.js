const assert = require('node:assert/strict');
const vm = require('node:vm');
const { execFileSync } = require('node:child_process');
const {
    sources, block, harness, evaluateBinding, windowCardBindings,
    failure, codexWindow, snapshot, claudeWindow, claudeSnapshot, claudeHarness, agyHarness, agySnapshot,
} = require('./scheduler_harness');

const { mainQml, resetsQml, windowsQml, cardQml, tooltipQml } = sources;

function registerProviderTests(test) {
    test('null reset remaining_seconds is unknown, not expired', () => {
        const tooltipBlock = resetsQml.slice(resetsQml.indexOf('text: {', resetsQml.indexOf('PlasmaComponents.ToolTip')));
        const expression = tooltipBlock.match(/var isExp = (.*);/)[1];
        const context = vm.createContext({ modelData: { countdown: 'Unknown', remaining_seconds: null } });
        assert.equal(vm.runInContext(expression, context), false);
    });

    test('Codex dual-window snapshot validates, hydrates windows, and drives window bindings', () => {
        const h = harness('codex'); h.startup();
        const dualSnapshot = {
            ...snapshot(),
            plan: 'Plus',
            used_percent: 40,
            left_percent: 60,
            windows: [
                codexWindow({ id: 'session', label: '5 hour', window_seconds: 18000, used_percent: 5, left_percent: 95,
                    reset_in: '4h 30m', reset_formatted: 'Thu 14:00', remaining_seconds: 16200,
                    time_left_percent: 90.0, time_left_text: '4.5h left' }),
                codexWindow({ used_percent: 40, left_percent: 60 }),
            ],
            resets: [
                { id: 'session', label: 'Session (5h)', kind: 'session', countdown: '4h 30m', date: 'Thu 14:00', detail: '95%', is_urgent: false, remaining_seconds: 16200 },
                { id: 'weekly', label: '7d', kind: 'weekly', countdown: '4d', date: 'Friday', detail: '60%', is_urgent: false, remaining_seconds: 345600 }
            ]
        };
        h.deliver(dualSnapshot);
        assert.equal(h.root.windowsList.length, 2);
        assert.equal(h.root.windowsList[0].left_percent, 95);
        assert.equal(h.root.windowsList[0].reset_in, '4h 30m');
        assert.equal(h.root.windowsList[1].left_percent, 60);
        assert.equal(h.root.leftPercent, 60);

        const windowCard = windowsQml.indexOf('delegate: UsageWindowCard');
        const i18nFn = (text, ...args) => args.reduce((result, value, index) => result.replace(`%${index + 1}`, value), text);
        const formatQuota = vm.runInContext(`(function(label) { ${block(windowsQml.indexOf('function formatQuotaLabel(label) {'), windowsQml)} })`, vm.createContext({ i18n: i18nFn }));
        const shortTag = vm.runInContext(`(function(label) { ${block(windowsQml.indexOf('function shortTag(label) {'), windowsQml)} })`, vm.createContext({ formatQuotaLabel: formatQuota, i18n: i18nFn }));
        h.context.windowsSection = { controller: h.root, formatQuotaLabel: formatQuota, shortTag };
        h.context.modelData = h.root.windowsList[0];
        assert.deepEqual(windowCardBindings(h, windowsQml, windowCard), ['5 hour · 95% quota left\nResets: Thu 14:00', '4h 30m']);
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

    test('Claude snapshots validate per provider and hydrate only windows', () => {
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
        const codex = harness(); codex.startup(); codex.deliver(claudeSnapshot());
        assert.equal(codex.root.status, 'ok'); assert.equal(codex.root.hasData, true);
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
        codex5h.deliver(snapshot({ limit_reached: false, windows: [
            codexWindow({ id: 'session', label: '5 hour', window_seconds: 18000, used_percent: 72, left_percent: 28,
                reset_in: '2h 15m', reset_formatted: 'Today 20:00', remaining_seconds: 8100, time_left_percent: 45 }),
            codexWindow({ used_percent: 10, left_percent: 90 }),
        ] }));
        assert.deepEqual(summary(codex5h.root), {
            ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 28, quotaColor: '#f39c12', timeLeftPct: 45, timeText: '2h 15m'
        });

        const codex7d = harness(); codex7d.startup();
        codex7d.deliver(snapshot({ windows: [codexWindow({ reset_in: '4d 6h', time_left_percent: 60 })] }));
        assert.deepEqual(summary(codex7d.root), {
            ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 28, quotaColor: '#e74c3c', timeLeftPct: 60, timeText: '4d 6h'
        });

        // Codex with exhausted 7d and remaining 5h shows the blocking 7d row, not a green 5h row.
        const codexWeeklyBlocked = harness(); codexWeeklyBlocked.startup();
        codexWeeklyBlocked.deliver(snapshot({ used_percent: 100, left_percent: 0, limit_reached: true, windows: [
            codexWindow({ id: 'session', label: '5 hour', window_seconds: 18000, used_percent: 5, left_percent: 95,
                reset_in: '4h 30m', reset_formatted: 'Today 20:00', remaining_seconds: 16200, time_left_percent: 90 }),
            codexWindow({ used_percent: 100, left_percent: 0, limit_reached: true, reset_in: '4d', time_left_percent: 57.5 }),
        ] }));
        assert.deepEqual(summary(codexWeeklyBlocked.root), {
            ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 57.5, timeText: '4d'
        });

        // Codex with exhausted 5h and remaining 7d keeps the blocking 5h row.
        const codexSessionBlocked = harness(); codexSessionBlocked.startup();
        codexSessionBlocked.deliver(snapshot({ used_percent: 100, left_percent: 0, limit_reached: true, windows: [
            codexWindow({ id: 'session', label: '5 hour', window_seconds: 18000, used_percent: 100, left_percent: 0,
                limit_reached: true, reset_in: '1h 10m', reset_formatted: 'Today 18:00', remaining_seconds: 4200, time_left_percent: 23 }),
            codexWindow({ used_percent: 40, left_percent: 60 }),
        ] }));
        assert.deepEqual(summary(codexSessionBlocked.root), {
            ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 23, timeText: '1h 10m'
        });

        // Both windows exhausted: 7d is the later reset, so show 7d.
        const codexBothBlocked = harness(); codexBothBlocked.startup();
        codexBothBlocked.deliver(snapshot({ used_percent: 100, left_percent: 0, limit_reached: true, windows: [
            codexWindow({ id: 'session', label: '5 hour', window_seconds: 18000, used_percent: 100, left_percent: 0,
                limit_reached: true, reset_in: '1h 10m', reset_formatted: 'Today 18:00', remaining_seconds: 4200, time_left_percent: 23 }),
            codexWindow({ used_percent: 100, left_percent: 0, limit_reached: true, reset_in: '4d', time_left_percent: 57.5 }),
        ] }));
        assert.deepEqual(summary(codexBothBlocked.root), {
            ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 57.5, timeText: '4d'
        });

        // No reset timers: exhausted 7d still wins the fallback row.
        const codexNoTimer = harness(); codexNoTimer.startup();
        codexNoTimer.deliver(snapshot({ used_percent: 100, left_percent: 0, limit_reached: true, windows: [
            codexWindow({ id: 'session', label: '5 hour', window_seconds: 18000, used_percent: 5, left_percent: 95,
                reset_in: '--', reset_formatted: '--', remaining_seconds: null, time_left_percent: 0 }),
            codexWindow({ used_percent: 100, left_percent: 0, limit_reached: true,
                reset_in: '--', remaining_seconds: null, time_left_percent: 0 }),
        ] }));
        assert.deepEqual(summary(codexNoTimer.root), {
            ok: true, displayName: 'Codex', tag: 'weekly', quotaLeft: 0, quotaColor: '#e74c3c', timeLeftPct: 0, timeText: '—'
        });

        // Server limit_reached with quota left in both windows: 5h row turns red like the ring.
        const codexServerLimit = harness(); codexServerLimit.startup();
        codexServerLimit.deliver(snapshot({ used_percent: 40, left_percent: 60, limit_reached: true, windows: [
            codexWindow({ id: 'session', label: '5 hour', window_seconds: 18000, used_percent: 20, left_percent: 80,
                reset_in: '3h', reset_formatted: 'Today 21:00', remaining_seconds: 10800, time_left_percent: 60 }),
            codexWindow({ used_percent: 40, left_percent: 60 }),
        ] }));
        assert.deepEqual(summary(codexServerLimit.root), {
            ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 80, quotaColor: '#e74c3c', timeLeftPct: 60, timeText: '3h'
        });

        // Claude with exhausted 7d and remaining 5h shows the blocking 7d row too.
        const claudeWeeklyBlocked = claudeHarness(); claudeWeeklyBlocked.startup();
        claudeWeeklyBlocked.deliver(claudeSnapshot({ left_percent: 0, limit_reached: true, windows: [
            claudeWindow({ id: 'session', label: '5 hour', used_percent: 10, left_percent: 90, window_seconds: 18000,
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
            codexWindow({ id: 'session', label: '5 hour', window_seconds: 18000, used_percent: 0, left_percent: 100,
                reset_in: '--', reset_formatted: '--', remaining_seconds: null, time_left_percent: 0, time_left_text: '—' }),
            codexWindow({ used_percent: 50, left_percent: 50, reset_in: '1d 0h 0m', remaining_seconds: 86400, time_left_percent: 14.3 }),
        ] }));
        assert.deepEqual(summary(codex5hIdle.root), {
            ok: true, displayName: 'Codex', tag: '5 hour', quotaLeft: 100, quotaColor: '#2ecc71', timeLeftPct: 0, timeText: '—'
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
}

module.exports = { registerProviderTests };
