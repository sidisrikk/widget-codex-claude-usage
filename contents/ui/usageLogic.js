.pragma library

// Pure UI domain logic shared by QML callers and Node tests (ES5 for Qt 5.15).

var AUTH_STATUSES = ["no_auth", "no_token", "auth_error", "auth_expired"];
var VALID_STATUSES = ["ok", "no_auth", "no_token", "auth_error", "auth_expired", "error", "offline"];
var RETRY_WAITS = [15, 30, 60, 120, 300, 600];
var MAX_TIMER_INTERVAL = 2147483647;

function shellQuote(value) {
    return "'" + String(value).split("'").join("'\\''") + "'";
}

function needsSignIn(status) {
    return AUTH_STATUSES.indexOf(status) >= 0;
}

function colorFor(status, percent, reached, warningThreshold) {
    if (needsSignIn(status) || reached) return "#e74c3c";
    if (status === "offline") return "#f39c12";
    if (percent <= warningThreshold) return "#e74c3c";
    if (percent <= 40) return "#f39c12";
    return "#2ecc71";
}

function finiteNumber(value) {
    return typeof value === "number" && isFinite(value);
}

function validPercent(value) {
    return finiteNumber(value) && value >= 0 && value <= 100;
}

function validReset(reset) {
    if (!reset || typeof reset !== "object") return false;
    var keys = ["id", "label", "kind", "countdown", "date", "detail"];
    for (var i = 0; i < keys.length; i++) if (typeof reset[keys[i]] !== "string") return false;
    return typeof reset.is_urgent === "boolean"
        && (reset.remaining_seconds === null || finiteNumber(reset.remaining_seconds));
}

function validWindow(entry) {
    if (!entry || typeof entry !== "object") return false;
    var keys = ["id", "label", "reset_in", "reset_formatted", "time_left_text"];
    for (var i = 0; i < keys.length; i++) if (typeof entry[keys[i]] !== "string") return false;
    if (!validPercent(entry.used_percent) || !validPercent(entry.left_percent)
            || !validPercent(entry.time_left_percent)
            || !finiteNumber(entry.window_seconds) || entry.window_seconds <= 0) return false;
    return typeof entry.limit_reached === "boolean"
        && (entry.remaining_seconds === null || finiteNumber(entry.remaining_seconds));
}

function validSnapshot(data) {
    if (!data || typeof data !== "object" || typeof data.plan !== "string"
            || typeof data.limit_reached !== "boolean"
            || !validPercent(data.used_percent) || !validPercent(data.left_percent)
            || !finiteNumber(data.updated_at) || data.updated_at < 0
            || typeof data.updated_formatted !== "string"
            || !Array.isArray(data.windows) || data.windows.length === 0) return false;
    for (var i = 0; i < data.windows.length; i++) if (!validWindow(data.windows[i])) return false;
    if (data.resets !== undefined) {
        if (!Array.isArray(data.resets)) return false;
        for (var r = 0; r < data.resets.length; r++) if (!validReset(data.resets[r])) return false;
    }
    return true;
}

function validResponse(data) {
    return !!(data && typeof data === "object" && VALID_STATUSES.indexOf(data.status) >= 0
        && typeof data.retryable === "boolean" && typeof data.has_data === "boolean"
        && typeof data.cached === "boolean" && finiteNumber(data.attempted_at) && data.attempted_at >= 0
        && (data.retry_after_seconds === null || (finiteNumber(data.retry_after_seconds) && data.retry_after_seconds >= 0))
        && (data.retry_after_seconds === null || (data.retryable && data.status === "error"))
        && (data.status !== "ok" || (data.has_data && !data.retryable && !data.cached))
        && (!data.retryable || data.status === "offline" || data.status === "error")
        && (data.error_message === undefined || typeof data.error_message === "string")
        && (data.has_data ? validSnapshot(data) : (data.updated_at === null && data.updated_formatted === null)));
}

// Live success is authoritative even after a backwards clock change;
// failed attempts only hydrate from a strictly newer cache.
function shouldHydrate(currentHasData, currentLastSuccessfulAt, data) {
    return !!(data.has_data && (data.status === "ok" || !currentHasData
        || data.updated_at > currentLastSuccessfulAt));
}

function nextSchedule(nowMs, refreshInterval, retryable, retryCount, retryAfterSeconds) {
    var waitSeconds = Math.max(60, refreshInterval);
    var nextRetryCount = retryCount;
    if (retryable) {
        waitSeconds = RETRY_WAITS[Math.min(retryCount, RETRY_WAITS.length - 1)];
        nextRetryCount = Math.min(retryCount + 1, RETRY_WAITS.length);
    }
    var cooldownUntil = retryAfterSeconds === null ? 0 : nowMs + retryAfterSeconds * 1000;
    return {
        retryCount: nextRetryCount,
        serverCooldownUntil: cooldownUntil,
        nextRefreshAt: Math.max(nowMs + waitSeconds * 1000, cooldownUntil)
    };
}

function chunkInterval(nowMs, nextRefreshAt) {
    return Math.max(1, Math.min(MAX_TIMER_INTERVAL, Math.ceil(nextRefreshAt - nowMs)));
}

function isStale(nowMs, lastRefreshAt, minAgeMs) {
    var elapsed = nowMs - lastRefreshAt;
    return !(lastRefreshAt > 0 && elapsed >= 0 && elapsed < minAgeMs);
}

function buildNoticeText(state, i18nFn, formatDateFn) {
    var parts = [];
    if (!state.hasData) parts.push(i18nFn("Quota unavailable"));
    else if (state.status !== "ok") parts.push(i18nFn("Showing saved quota from %1", formatDateFn(state.lastSuccessfulAt)));
    if (state.isRefreshing) parts.push(i18nFn("Refreshing…"));
    else if (state.retryable && state.isRetryWaiting) parts.push(i18nFn("Retry in %1 seconds", state.nextRefreshSeconds));
    if (state.serverCooldownSeconds > 0) parts.push(i18nFn("Server cooldown: refresh available in %1 seconds", state.serverCooldownSeconds));
    if (state.errorMessage && state.errorMessage.length > 0) parts.push(state.errorMessage);
    if (parts.length === 0) parts.push(i18nFn("Click to open dashboard"));
    return parts.join(" • ");
}

function buildStatusSummary(state, i18nFn) {
    var summary;
    if (state.isRefreshing) summary = i18nFn("Refreshing…");
    else if (state.serverCooldownSeconds > 0) summary = i18nFn("Server cooldown · %1s", state.serverCooldownSeconds);
    else if (state.needsSignIn) summary = i18nFn("Sign-in required");
    else if (state.status === "offline") summary = state.isRetryWaiting
        ? i18nFn("Offline · retry in %1s", state.nextRefreshSeconds) : i18nFn("Offline");
    else if (state.isRetryWaiting) summary = i18nFn("Retry in %1s", state.nextRefreshSeconds);
    else if (state.status === "error") summary = i18nFn("Update failed");
    else if (!state.hasData) summary = i18nFn("Quota unavailable");
    else summary = i18nFn("Up to date");
    return state.showingSavedQuota ? i18nFn("%1 · saved quota", summary) : summary;
}

function buildStatusDetails(state, i18nFn, formatDateFn) {
    if (state.status === "ok" && state.hasData) {
        var savedAt = formatDateFn(state.lastSuccessfulAt);
        return state.isRefreshing
            ? i18nFn("Showing saved quota from %1", savedAt) + "\n" + state.noticeText
            : i18nFn("Quota updated at %1", savedAt);
    }
    return state.noticeText;
}

function providerSummary(usage) {
    if (usage.status !== "ok" || !usage.hasData) {
        return { ok: false, displayName: usage.displayName, noticeText: usage.noticeText };
    }
    var tag = "";
    var quotaLeft = usage.leftPercent;
    var reached = usage.limitReached;
    var timeLeftPct = 0;
    var timeText = "—";
    var entries = usage.windowsList || [];
    var blocking = null, blockingHasTimer = false;
    var preferred = null, preferredHasTimer = false;
    for (var i = 0; i < entries.length; i++) {
        var entry = entries[i];
        if (!entry || entry.window_seconds > 7 * 86400) continue;
        var hasTimer = entry.remaining_seconds !== null
            && entry.reset_in && entry.reset_in !== "--" && entry.reset_in !== "Not started";
        var isBlocking = entry.limit_reached || entry.left_percent <= 0;
        if (isBlocking && (!blocking || entry.window_seconds > blocking.window_seconds
                || (entry.window_seconds === blocking.window_seconds && hasTimer && !blockingHasTimer))) {
            blocking = entry;
            blockingHasTimer = hasTimer;
        }
        if (!preferred || entry.window_seconds < preferred.window_seconds
                || (entry.window_seconds === preferred.window_seconds && hasTimer && !preferredHasTimer)) {
            preferred = entry;
            preferredHasTimer = hasTimer;
        }
    }
    var chosen = blocking || preferred;
    if (chosen) {
        tag = chosen.window_seconds <= 6 * 3600 ? "5 hour" : "weekly";
        quotaLeft = chosen.left_percent;
        reached = chosen.limit_reached || quotaLeft <= 0 || usage.limitReached;
        if (chosen.remaining_seconds !== null && chosen.reset_in
                && chosen.reset_in !== "--" && chosen.reset_in !== "Not started") {
            timeLeftPct = chosen.time_left_percent;
            timeText = chosen.reset_in;
        }
    }
    var roundedQuota = Math.round(quotaLeft);
    return {
        ok: true,
        displayName: usage.displayName,
        tag: tag,
        quotaLeft: roundedQuota,
        quotaColor: colorFor(usage.status, roundedQuota, reached, usage.warningThreshold),
        timeLeftPct: Math.max(0, Math.min(100, timeLeftPct)),
        timeText: timeText
    };
}

function providerToolTip(usage, i18nFn) {
    var info = providerSummary(usage);
    if (!info.ok) return info.displayName + ": " + info.noticeText;
    if (info.tag && info.timeText !== "—") {
        return i18nFn("%1: %2% left · %3 resets %4", info.displayName, info.quotaLeft, info.tag, info.timeText);
    }
    return i18nFn("%1: %2% left", info.displayName, info.quotaLeft);
}

function hasExtraResets(hasData, resetsList) {
    var list = hasData && resetsList ? resetsList : [];
    for (var i = 0; i < list.length; i++) {
        if (list[i] && list[i].kind !== "session" && list[i].kind !== "weekly") return true;
    }
    return false;
}

function compactResets(hasData, resetsList, i18nFn) {
    if (!hasData) return [{ label: i18nFn("weekly Reset"), countdown: "—", kind: "placeholder" },
        { label: i18nFn("No reset data yet"), countdown: "—", kind: "placeholder" }];
    var list = resetsList || [], result = [], foundCredit = false;
    for (var i = 0; i < list.length; i++) {
        var item = list[i];
        if (!item) continue;
        if (item.kind !== "credit") result.push(item);
        else if (!foundCredit) { foundCredit = true; result.push(item); }
    }
    return result;
}

function hiddenCredits(hasData, resetsList) {
    var list = hasData && resetsList ? resetsList : [], credits = [];
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].kind === "credit") credits.push(list[i]);
    return credits.length > 1 ? credits.slice(1) : [];
}

function resetIsExpired(item) {
    return !!(item && (item.countdown === "Expired"
        || (typeof item.remaining_seconds === "number" && item.remaining_seconds <= 0)));
}

function windowById(windowsList, id) {
    var list = windowsList || [];
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].id === id) return list[i];
    return null;
}

function footerHasIssue(usage) {
    return !!(usage.isRefreshing || usage.status !== "ok" || !usage.hasData || usage.serverCooldownSeconds > 0);
}

function footerStatusIcon(usage) {
    if (usage.isRefreshing) return "view-refresh";
    if (usage.needsSignIn) return "dialog-password";
    if (usage.status === "offline") return "network-disconnect";
    if (usage.serverCooldownSeconds > 0 || usage.isRetryWaiting) return "chronometer";
    return usage.status === "ok" && usage.hasData ? "dialog-ok-apply" : "dialog-warning";
}

function footerSummary(providers, i18nFn, formatTimeFn) {
    var issues = [];
    var latest = 0;
    for (var i = 0; i < providers.length; i++) {
        var usage = providers[i];
        latest = Math.max(latest, usage.lastSuccessfulAt);
        if (footerHasIssue(usage)) issues.push(usage.displayName + ": " + usage.statusSummary);
    }
    if (issues.length > 0) return issues.join(" · ");
    return latest > 0
        ? i18nFn("All up to date · %1", formatTimeFn(latest))
        : i18nFn("All up to date");
}

if (typeof module !== "undefined" && module.exports) {
    module.exports = {
        shellQuote: shellQuote, needsSignIn: needsSignIn, colorFor: colorFor,
        finiteNumber: finiteNumber, validPercent: validPercent,
        validReset: validReset, validWindow: validWindow,
        validSnapshot: validSnapshot, validResponse: validResponse,
        shouldHydrate: shouldHydrate, nextSchedule: nextSchedule,
        chunkInterval: chunkInterval, isStale: isStale,
        buildNoticeText: buildNoticeText, buildStatusSummary: buildStatusSummary,
        buildStatusDetails: buildStatusDetails,
        providerSummary: providerSummary, providerToolTip: providerToolTip,
        hasExtraResets: hasExtraResets, compactResets: compactResets,
        hiddenCredits: hiddenCredits, resetIsExpired: resetIsExpired, windowById: windowById,
        footerHasIssue: footerHasIssue, footerStatusIcon: footerStatusIcon,
        footerSummary: footerSummary
    };
}
