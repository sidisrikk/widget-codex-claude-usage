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

function validReset(reset) {
    if (!reset || typeof reset !== "object") return false;
    var strings = ["id", "label", "kind", "countdown", "date", "detail"];
    for (var k = 0; k < strings.length; k++) {
        if (typeof reset[strings[k]] !== "string") return false;
    }
    return typeof reset.is_urgent === "boolean"
        && (reset.remaining_seconds === null || finiteNumber(reset.remaining_seconds));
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
    if (data.resets !== undefined) {
        if (!Array.isArray(data.resets)) return false;
        for (var r = 0; r < data.resets.length; r++) {
            if (!validReset(data.resets[r])) return false;
        }
    }
    return true;
}

function validSnapshot(data) {
    return validWindowsSnapshot(data);
}

function validResponse(data) {
    var statuses = ["ok", "no_auth", "no_token", "auth_error", "auth_expired", "error", "offline"];
    return !!(data && typeof data === "object" && statuses.indexOf(data.status) >= 0
            && typeof data.retryable === "boolean" && typeof data.has_data === "boolean"
            && typeof data.cached === "boolean" && finiteNumber(data.attempted_at) && data.attempted_at >= 0
            && (data.retry_after_seconds === null || (finiteNumber(data.retry_after_seconds) && data.retry_after_seconds >= 0))
            && (data.retry_after_seconds === null || (data.retryable && data.status === "error"))
            && (data.status !== "ok" || (data.has_data && !data.retryable && !data.cached))
            && (!data.retryable || data.status === "offline" || data.status === "error")
            && (data.error_message === undefined || typeof data.error_message === "string")
            && (data.has_data ? validSnapshot(data) : (data.updated_at === null && data.updated_formatted === null)));
}
