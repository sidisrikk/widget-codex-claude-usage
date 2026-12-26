import QtQuick 2.15
import org.kde.plasma.core 2.0 as PlasmaCore
import "usageLogic.js" as Logic

// One provider's fetch state and completion-based scheduler; main.qml owns one per provider.
Item {
    id: controller

    // Provider identity and shared settings, bound by main.qml
    property string provider: "codex"
    property string scriptName: "fetch_usage.py"
    property string displayName: "Codex"
    property url iconSource
    property var placeholderWindows: [{id: "session", label: i18n("5 hour"), tag: i18n("5 hour")}, {id: "weekly", label: i18n("weekly"), tag: i18n("weekly")}]
    property int refreshInterval: 600
    property int warningThreshold: 20

    // Live Metrics
    property string status: "loading"
    property string plan: "Loading..."
    property int usedPercent: 0
    property int leftPercent: 100
    property var windowsList: []
    property var resetsList: []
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
    readonly property bool needsSignIn: Logic.needsSignIn(status)
    readonly property bool showingSavedQuota: hasData && (status !== "ok" || isRefreshing)
    readonly property bool canRefresh: !isRefreshing && serverCooldownSeconds <= 0
    readonly property string noticeText: Logic.buildNoticeText(controller, i18n, formatTimestamp)
    readonly property string statusSummary: Logic.buildStatusSummary(controller, i18n)
    readonly property string statusDetails: Logic.buildStatusDetails(controller, i18n, formatTimestamp)

    function formatTimestamp(seconds) {
        return Qt.formatDateTime(new Date(seconds * 1000), "ddd, dd MMM yyyy hh:mm:ss");
    }

    function colorFor(percent, reached) {
        return Logic.colorFor(controller.status, percent, reached, controller.warningThreshold);
    }

    function getStatusColor() {
        return colorFor(controller.leftPercent, controller.limitReached);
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
        controller.activeUsageSource = "python3 " + Logic.shellQuote(scriptPath);
        executableSource.connectSource(controller.activeUsageSource);
        return true;
    }

    function refreshIfStale(minAgeMs) {
        controller.clockNow = Date.now();
        if (!Logic.isStale(controller.clockNow, controller.lastRefreshAt, minAgeMs)) {
            return false;
        }
        return controller.refreshUsage();
    }

    function launchCodex() {
        executableSource.connectSource("nohup /usr/lib/chatgpt/ChatGPT >/dev/null 2>&1 &");
    }

    function parseUsageOutput(raw) {
        try {
            var data = JSON.parse(raw);
            if (!Logic.validResponse(data)) {
                throw new Error("Invalid usage response");
            }
            controller.status = data.status;
            controller.attemptedAt = data.attempted_at;
            controller.cached = data.cached;
            controller.retryable = data.retryable;
            controller.retryAfterSeconds = data.retry_after_seconds;
            if (Logic.shouldHydrate(controller.hasData, controller.lastSuccessfulAt, data)) {
                controller.hasData = true;
                controller.plan = data.plan;
                controller.usedPercent = data.used_percent;
                controller.leftPercent = data.left_percent;
                controller.limitReached = data.limit_reached;
                controller.windowsList = data.windows;
                controller.resetsList = Array.isArray(data.resets) ? data.resets : [];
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
        pollTimer.interval = Logic.chunkInterval(controller.clockNow, controller.nextRefreshAt);
        pollTimer.restart();
    }

    function scheduleAfterCompletion() {
        controller.clockNow = Date.now();
        var next = Logic.nextSchedule(controller.clockNow, controller.refreshInterval,
            controller.retryable, controller.retryCount, controller.retryAfterSeconds);
        controller.retryCount = next.retryCount;
        controller.serverCooldownUntil = next.serverCooldownUntil;
        controller.nextRefreshAt = next.nextRefreshAt;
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
