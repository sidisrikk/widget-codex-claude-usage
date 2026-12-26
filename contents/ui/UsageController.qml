import QtQuick 2.15
import org.kde.plasma.core 2.0 as PlasmaCore
import "UsageValidator.js" as Validator

// One provider's fetch state and completion-based scheduler; main.qml owns one per provider.
Item {
    id: controller

    // Provider identity and shared settings, bound by main.qml
    property string provider: "codex"
    property string scriptName: "fetch_usage.py"
    property string displayName: "Codex"
    property int refreshInterval: 600
    property int warningThreshold: 20

    // Live Metrics
    property string status: "loading"
    property string plan: "Loading..."
    property int usedPercent: 0
    property int leftPercent: 100
    property real cycleElapsedPercent: 0.0
    property real cycleElapsedDays: 0.0
    property real cycleRemainingDays: 7.0
    property string resetIn: "--"
    property string resetFormatted: "--"
    property var resetsList: []
    property bool hasSession: false
    property int sessionUsedPercent: 0
    property int sessionLeftPercent: 100
    property string sessionResetIn: "--"
    property string sessionResetFormatted: "--"
    property real sessionTimeLeftPercent: 0.0
    property string sessionTimeLeftText: "—"
    property int weeklyLeftPercent: 100
    property int weeklyUsedPercent: 0
    property var windowsList: []
    property bool allowed: true
    property bool limitReached: false
    property string errorMessage: ""
    property string lastUpdated: "--:--:--"
    property bool isRefreshing: false
    property bool hasData: false
    property real lastSuccessfulAt: 0
    property real attemptedAt: 0
    property bool cached: false
    property bool retryable: false
    property var retryAfterSeconds: null
    property int retryCount: 0
    property string activeUsageSource: ""
    // Real millisecond deadlines avoid QML int overflow for long Retry-After values.
    property real nextRefreshAt: 0
    property real serverCooldownUntil: 0
    property real lastRefreshAt: 0
    property real clockNow: Date.now()
    readonly property real nextRefreshSeconds: nextRefreshAt > 0 ? Math.max(0, Math.ceil((nextRefreshAt - clockNow) / 1000)) : 0
    readonly property real serverCooldownSeconds: Math.max(0, Math.ceil((serverCooldownUntil - clockNow) / 1000))
    readonly property bool isRetryWaiting: retryable && !isRefreshing && nextRefreshAt > 0
    readonly property bool needsSignIn: ["no_auth", "no_token", "auth_error", "auth_expired"].indexOf(status) >= 0
    readonly property bool showingSavedQuota: hasData && (status !== "ok" || isRefreshing)
    readonly property bool canRefresh: !isRefreshing && serverCooldownSeconds <= 0
    readonly property string noticeText: buildNoticeText()
    readonly property string statusSummary: buildStatusSummary()
    readonly property string statusDetails: buildStatusDetails()

    // Status-aware gauge color for any quota percentage owned by this provider.
    function colorFor(percent, reached) {
        return Validator.colorFor(controller.status, percent, reached, controller.warningThreshold);
    }

    function getStatusColor() {
        return colorFor(controller.leftPercent, controller.limitReached);
    }

    function buildNoticeText() {
        var parts = [];
        if (!controller.hasData) {
            parts.push(i18n("Quota unavailable"));
        } else if (controller.status !== "ok") {
            var savedAt = Qt.formatDateTime(new Date(controller.lastSuccessfulAt * 1000), "ddd, dd MMM yyyy hh:mm:ss");
            parts.push(i18n("Showing saved quota from %1", savedAt));
        }
        if (controller.isRefreshing) {
            parts.push(i18n("Refreshing…"));
        } else if (controller.retryable && controller.isRetryWaiting) {
            parts.push(i18n("Retry in %1 seconds", controller.nextRefreshSeconds));
        }
        if (controller.serverCooldownSeconds > 0) {
            parts.push(i18n("Server cooldown: refresh available in %1 seconds", controller.serverCooldownSeconds));
        }
        if (controller.errorMessage.length > 0) parts.push(controller.errorMessage);
        if (parts.length === 0) parts.push(i18n("Click to open dashboard"));
        return parts.join(" • ");
    }

    function buildStatusSummary() {
        var summary;
        if (controller.isRefreshing) summary = i18n("Refreshing…");
        else if (controller.serverCooldownSeconds > 0) summary = i18n("Server cooldown · %1s", controller.serverCooldownSeconds);
        else if (controller.needsSignIn) summary = i18n("Sign-in required");
        else if (controller.status === "offline") summary = controller.isRetryWaiting
            ? i18n("Offline · retry in %1s", controller.nextRefreshSeconds) : i18n("Offline");
        else if (controller.isRetryWaiting) summary = i18n("Retry in %1s", controller.nextRefreshSeconds);
        else if (controller.status === "error") summary = i18n("Update failed");
        else if (!controller.hasData) summary = i18n("Quota unavailable");
        else summary = i18n("Up to date");
        return controller.showingSavedQuota ? i18n("%1 · saved quota", summary) : summary;
    }

    function buildStatusDetails() {
        if (controller.status === "ok" && controller.hasData) {
            var savedAt = Qt.formatDateTime(new Date(controller.lastSuccessfulAt * 1000), "ddd, dd MMM yyyy hh:mm:ss");
            return controller.isRefreshing
                ? i18n("Showing saved quota from %1", savedAt) + "\n" + controller.noticeText
                : i18n("Quota updated at %1", savedAt);
        }
        return controller.noticeText;
    }

    function refreshUsage() {
        controller.clockNow = Date.now();
        if (controller.isRefreshing || controller.clockNow < controller.serverCooldownUntil) {
            return false;
        }
        pollTimer.stop();
        controller.nextRefreshAt = 0;
        controller.lastRefreshAt = controller.clockNow;
        controller.isRefreshing = true;
        var scriptUrl = Qt.resolvedUrl("../scripts/" + controller.scriptName).toString();
        // QUrl strings escape spaces and other characters; decode before shell quoting.
        var scriptPath = decodeURIComponent(scriptUrl.replace(/^file:\/\//, ""));
        controller.activeUsageSource = "python3 " + controller.shellQuote(scriptPath);
        executableSource.connectSource(controller.activeUsageSource);
        return true;
    }

    function refreshIfStale(minAgeMs) {
        controller.clockNow = Date.now();
        var elapsed = controller.clockNow - controller.lastRefreshAt;
        if (controller.lastRefreshAt > 0 && elapsed >= 0 && elapsed < minAgeMs) {
            return false;
        }
        return controller.refreshUsage();
    }

    function shellQuote(value) {
        return Validator.shellQuote(value);
    }

    function launchCodex() {
        executableSource.connectSource("nohup /usr/lib/chatgpt/ChatGPT >/dev/null 2>&1 &");
    }

    function validSnapshot(data) {
        return Validator.validSnapshot(controller.provider, data);
    }

    function parseUsageOutput(raw) {
        try {
            var data = JSON.parse(raw);
            if (!Validator.validResponse(controller.provider, data)) {
                throw new Error("Invalid usage response");
            }
            controller.status = data.status;
            controller.attemptedAt = data.attempted_at;
            controller.cached = data.cached;
            controller.retryable = data.retryable;
            controller.retryAfterSeconds = data.retry_after_seconds;
            // Live success is authoritative even after a backwards clock change.
            // Failed attempts may only hydrate memory from a strictly newer cache.
            // Same-second cache writes can fail, leaving older quota with equal timestamps.
            if (data.has_data && (data.status === "ok" || !controller.hasData
                    || data.updated_at > controller.lastSuccessfulAt)) {
                controller.hasData = true;
                controller.plan = data.plan;
                controller.usedPercent = data.used_percent;
                controller.leftPercent = data.left_percent;
                controller.limitReached = data.limit_reached;
                if (controller.provider !== "codex") {
                    controller.windowsList = data.windows;
                } else {
                    controller.cycleElapsedPercent = data.cycle_elapsed_percent;
                    controller.cycleElapsedDays = data.cycle_elapsed_days;
                    controller.cycleRemainingDays = data.cycle_remaining_days;
                    controller.resetIn = data.reset_in;
                    controller.resetFormatted = data.reset_formatted;
                    controller.resetsList = data.resets;
                    controller.allowed = data.allowed;
                    controller.hasSession = data.has_session === true;
                    controller.sessionUsedPercent = data.session_used_percent !== undefined ? data.session_used_percent : 0;
                    controller.sessionLeftPercent = data.session_left_percent !== undefined ? data.session_left_percent : 100;
                    controller.sessionResetIn = data.session_reset_in || "--";
                    controller.sessionResetFormatted = data.session_reset_formatted || "--";
                    controller.sessionTimeLeftPercent = data.session_time_left_percent !== undefined ? data.session_time_left_percent : 0.0;
                    controller.sessionTimeLeftText = data.session_time_left_text || "—";
                    controller.weeklyLeftPercent = data.weekly_left_percent !== undefined ? data.weekly_left_percent : data.left_percent;
                    controller.weeklyUsedPercent = data.weekly_used_percent !== undefined ? data.weekly_used_percent : data.used_percent;
                }
                controller.lastSuccessfulAt = data.updated_at;
                controller.lastUpdated = data.updated_formatted;
            }
            controller.errorMessage = data.error_message || "";
            if (data.status === "ok") controller.retryCount = 0;
        } catch (err) {
            console.warn("Failed to parse " + controller.provider + " usage JSON:", err);
            controller.status = "error";
            controller.errorMessage = i18n("Invalid usage response");
            controller.retryable = false;
            controller.retryAfterSeconds = null;
        }
    }

    function armSchedule() {
        controller.clockNow = Date.now();
        // Timer.interval is an int; wake in chunks without truncating the deadline.
        pollTimer.interval = Math.max(1, Math.min(2147483647, Math.ceil(controller.nextRefreshAt - controller.clockNow)));
        pollTimer.restart();
    }

    function scheduleAfterCompletion() {
        controller.clockNow = Date.now();
        var waitSeconds = Math.max(60, controller.refreshInterval);
        if (controller.retryable) {
            var waits = [15, 30, 60, 120, 300, 600];
            waitSeconds = waits[Math.min(controller.retryCount, waits.length - 1)];
            controller.retryCount = Math.min(controller.retryCount + 1, waits.length);
        }
        controller.serverCooldownUntil = controller.retryAfterSeconds === null ? 0 : controller.clockNow + controller.retryAfterSeconds * 1000;
        controller.nextRefreshAt = Math.max(controller.clockNow + waitSeconds * 1000, controller.serverCooldownUntil);
        armSchedule();
    }

    // Plasma executable data engine
    PlasmaCore.DataSource {
        id: executableSource
        engine: "executable"
        connectedSources: []

        onNewData: (sourceName, data) => {
            disconnectSource(sourceName);
            if (!controller.isRefreshing || sourceName !== controller.activeUsageSource) return;
            controller.activeUsageSource = "";
            controller.isRefreshing = false;
            if (data["exit code"] !== 0) {
                controller.status = "error";
                controller.errorMessage = i18n("Usage fetch failed");
                controller.retryable = false;
                controller.retryAfterSeconds = null;
                controller.attemptedAt = Date.now() / 1000;
            } else {
                controller.parseUsageOutput(data["stdout"] || "");
            }
            controller.scheduleAfterCompletion();
        }
    }

    // Only completions create the next poll/retry deadline.
    Timer {
        id: pollTimer
        repeat: false
        onTriggered: {
            controller.clockNow = Date.now();
            if (controller.clockNow < controller.nextRefreshAt) controller.armSchedule();
            else controller.refreshUsage();
        }
    }

    Timer {
        interval: 1000
        running: true
        repeat: true
        onTriggered: controller.clockNow = Date.now()
    }

    Component.onCompleted: {
        controller.refreshUsage();
    }
}
