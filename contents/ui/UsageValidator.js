.pragma library

// Stateless validation, quoting, and status-color helpers shared by UsageController.qml.

function shellQuote(value) {
    return "'" + String(value).split("'").join("'\\''") + "'";
}

function colorFor(status, percent, reached, warningThreshold) {
    if (status === "auth_error" || status === "auth_expired"
            || status === "no_auth" || status === "no_token" || reached) {
        return "#e74c3c"; // Red
    }
    if (status === "offline") {
        return "#f39c12"; // Orange
    }
    if (percent <= warningThreshold) {
        return "#e74c3c"; // Red (low quota)
    }
    if (percent <= 40) {
        return "#f39c12"; // Amber / Orange
    }
    return "#2ecc71"; // Green (healthy)
}

function finiteNumber(value) {
    return typeof value === "number" && isFinite(value);
}

function validCodexSnapshot(data) {
    if (typeof data.plan !== "string" || typeof data.reset_in !== "string"
            || typeof data.reset_formatted !== "string" || !Array.isArray(data.resets)
            || typeof data.allowed !== "boolean" || typeof data.limit_reached !== "boolean"
            || !finiteNumber(data.updated_at) || data.updated_at < 0
            || typeof data.updated_formatted !== "string") {
        return false;
    }
    var numbers = ["used_percent", "left_percent", "cycle_elapsed_percent",
                   "cycle_elapsed_days", "cycle_remaining_days"];
    for (var i = 0; i < numbers.length; i++) {
        if (!finiteNumber(data[numbers[i]])) return false;
    }
    if (data.has_session !== undefined) {
        if (typeof data.has_session !== "boolean") return false;
        if (data.has_session) {
            if (!finiteNumber(data.session_used_percent) || !finiteNumber(data.session_left_percent)
                    || typeof data.session_reset_in !== "string"
                    || typeof data.session_reset_formatted !== "string") {
                return false;
            }
            if (data.session_time_left_percent !== undefined && !finiteNumber(data.session_time_left_percent)) {
                return false;
            }
            if (data.session_time_left_text !== undefined && typeof data.session_time_left_text !== "string") {
                return false;
            }
        }
    }
    if (data.weekly_left_percent !== undefined && !finiteNumber(data.weekly_left_percent)) return false;
    if (data.weekly_used_percent !== undefined && !finiteNumber(data.weekly_used_percent)) return false;
    for (var j = 0; j < data.resets.length; j++) {
        var reset = data.resets[j];
        if (!reset || typeof reset !== "object") return false;
        var strings = ["id", "label", "kind", "countdown", "date", "detail"];
        for (var k = 0; k < strings.length; k++) {
            if (typeof reset[strings[k]] !== "string") return false;
        }
        if (typeof reset.is_urgent !== "boolean"
                || !(reset.remaining_seconds === null || finiteNumber(reset.remaining_seconds))) return false;
    }
    return true;
}

function validWindowsSnapshot(data) {
    if (typeof data.plan !== "string" || typeof data.limit_reached !== "boolean"
            || !finiteNumber(data.used_percent) || !finiteNumber(data.left_percent)
            || !finiteNumber(data.updated_at) || data.updated_at < 0
            || typeof data.updated_formatted !== "string"
            || !Array.isArray(data.windows) || data.windows.length === 0) {
        return false;
    }
    for (var j = 0; j < data.windows.length; j++) {
        var entry = data.windows[j];
        if (!entry || typeof entry !== "object") return false;
        var strings = ["id", "label", "reset_in", "reset_formatted", "time_left_text"];
        for (var k = 0; k < strings.length; k++) {
            if (typeof entry[strings[k]] !== "string") return false;
        }
        var numbers = ["used_percent", "left_percent", "window_seconds", "time_left_percent"];
        for (var n = 0; n < numbers.length; n++) {
            if (!finiteNumber(entry[numbers[n]])) return false;
        }
        if (typeof entry.limit_reached !== "boolean"
                || !(entry.remaining_seconds === null || finiteNumber(entry.remaining_seconds))) return false;
    }
    return true;
}

function validSnapshot(provider, data) {
    return provider === "codex" ? validCodexSnapshot(data) : validWindowsSnapshot(data);
}

function validResponse(provider, data) {
    var statuses = ["ok", "no_auth", "no_token", "auth_error", "auth_expired", "error", "offline"];
    return !!(data && typeof data === "object" && statuses.indexOf(data.status) >= 0
            && typeof data.retryable === "boolean" && typeof data.has_data === "boolean"
            && typeof data.cached === "boolean" && finiteNumber(data.attempted_at) && data.attempted_at >= 0
            && (data.retry_after_seconds === null || (finiteNumber(data.retry_after_seconds) && data.retry_after_seconds >= 0))
            && (data.retry_after_seconds === null || (data.retryable && data.status === "error"))
            && (data.status !== "ok" || (data.has_data && !data.retryable && !data.cached))
            && (!data.retryable || data.status === "offline" || data.status === "error")
            && (data.error_message === undefined || typeof data.error_message === "string")
            && (data.has_data ? validSnapshot(provider, data) : (data.updated_at === null && data.updated_formatted === null)));
}
