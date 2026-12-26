import QtQuick 2.15
import QtQuick.Layouts 1.15
import org.kde.plasma.plasmoid 2.0
import org.kde.plasma.core 2.0 as PlasmaCore

Item {
    id: root

    // Applet configuration defaults
    property int refreshInterval: Plasmoid.configuration.refreshInterval || 600
    property bool showPercentageLeft: Plasmoid.configuration.showPercentageLeft !== undefined ? Plasmoid.configuration.showPercentageLeft : true
    property bool showAllResets: Plasmoid.configuration.showAllResets !== undefined ? Plasmoid.configuration.showAllResets : true
    property int warningThreshold: Plasmoid.configuration.warningThreshold || 20

    readonly property bool inSystemTray: Boolean(Plasmoid.containmentDisplayHints & PlasmaCore.Types.ContainmentDrawsPlasmoidHeading)

    // Independent per-provider state; each section refreshes only its own controller.
    readonly property var codex: codexUsage
    readonly property var claude: claudeUsage
    readonly property var agy: agyUsage
    readonly property var providers: [codexUsage, claudeUsage, agyUsage]

    Plasmoid.icon: Qt.resolvedUrl("../icons/app-icon.svg")
    Plasmoid.toolTipMainText: i18n("AI Agent Usage")
    Plasmoid.toolTipTextFormat: Text.PlainText
    Plasmoid.toolTipSubText: providers.map(providerToolTip).join("\n")
    Plasmoid.toolTipItem: Loader {
        Layout.minimumWidth: item ? item.implicitWidth : 0
        Layout.maximumWidth: item ? item.implicitWidth : 0
        Layout.minimumHeight: item ? item.implicitHeight : 0
        Layout.maximumHeight: item ? item.implicitHeight : 0
        source: "Tooltip.qml"
    }

    Plasmoid.compactRepresentation: CompactRepresentation {}
    Plasmoid.fullRepresentation: FullRepresentation {}

    function providerSummary(usage) {
        if (usage.status !== "ok" || !usage.hasData) {
            return {
                ok: false,
                displayName: usage.displayName,
                noticeText: usage.noticeText
            };
        }
        var tag = "";
        var quotaLeft = usage.leftPercent;
        var reached = usage.limitReached;
        var timeLeftPct = 0;
        var timeText = "—";
        if (usage.provider === "codex") {
            // An exhausted 7d window blocks use until it resets, whatever 5h has left: show the blocking 7d row.
            var weeklyBlocks = usage.hasSession && usage.weeklyLeftPercent <= 0;
            if (!weeklyBlocks && usage.hasSession && usage.sessionResetIn && usage.sessionResetIn !== "--") {
                tag = "5 hour";
                quotaLeft = usage.sessionLeftPercent;
                reached = quotaLeft <= 0 || usage.limitReached;
                timeLeftPct = usage.sessionTimeLeftPercent;
                timeText = usage.sessionResetIn;
            } else if (usage.resetIn && usage.resetIn !== "--") {
                tag = "weekly";
                quotaLeft = usage.weeklyLeftPercent;
                reached = quotaLeft <= 0 || usage.limitReached;
                timeLeftPct = Math.max(0, Math.min(100, 100.0 - usage.cycleElapsedPercent));
                timeText = usage.resetIn;
            } else {
                var showSession = usage.hasSession && !weeklyBlocks;
                tag = showSession ? "5 hour" : "weekly";
                quotaLeft = showSession ? usage.sessionLeftPercent : usage.weeklyLeftPercent;
                reached = quotaLeft <= 0 || usage.limitReached;
            }
        } else {
            var best = null;
            var fallback = null;
            var entries = usage.windowsList || [];
            for (var i = 0; i < entries.length; i++) {
                var entry = entries[i];
                if (!entry || entry.window_seconds > 7 * 86400) continue;
                var hasTimer = entry.remaining_seconds !== null
                    && entry.reset_in && entry.reset_in !== "--" && entry.reset_in !== "Not started";
                if (hasTimer && (!best || entry.window_seconds < best.window_seconds)) {
                    best = entry;
                }
                if (!fallback || entry.window_seconds < fallback.window_seconds) {
                    fallback = entry;
                }
            }
            var chosen = best || fallback;
            if (chosen) {
                tag = chosen.window_seconds <= 5 * 3600 ? "5 hour" : "weekly";
                quotaLeft = chosen.left_percent;
                reached = chosen.limit_reached || quotaLeft <= 0;
                if (chosen.remaining_seconds !== null && chosen.reset_in && chosen.reset_in !== "--") {
                    timeLeftPct = chosen.time_left_percent;
                    timeText = chosen.reset_in;
                }
            }
        }
        var roundedQuota = Math.round(quotaLeft);
        return {
            ok: true,
            displayName: usage.displayName,
            tag: tag,
            quotaLeft: roundedQuota,
            quotaColor: usage.colorFor(roundedQuota, reached),
            timeLeftPct: Math.max(0, Math.min(100, timeLeftPct)),
            timeText: timeText
        };
    }

    function providerToolTip(usage) {
        var info = providerSummary(usage);
        if (!info.ok) {
            return info.displayName + ": " + info.noticeText;
        }
        if (info.tag && info.timeText !== "—") {
            return i18n("%1: %2% left · %3 resets %4", info.displayName, info.quotaLeft, info.tag, info.timeText);
        }
        return i18n("%1: %2% left", info.displayName, info.quotaLeft);
    }

    function action_refresh() {
        codexUsage.refreshUsage();
        claudeUsage.refreshUsage();
        agyUsage.refreshUsage();
    }

    function refreshStale(minAgeMs) {
        var age = minAgeMs !== undefined ? minAgeMs : 60000;
        codexUsage.refreshIfStale(age);
        claudeUsage.refreshIfStale(age);
        agyUsage.refreshIfStale(age);
    }

    UsageController {
        id: codexUsage
        provider: "codex"
        scriptName: "fetch_usage.py"
        displayName: i18n("Codex")
        refreshInterval: root.refreshInterval
        warningThreshold: root.warningThreshold
    }

    UsageController {
        id: claudeUsage
        provider: "claude"
        scriptName: "fetch_claude_usage.py"
        displayName: i18n("Claude")
        refreshInterval: root.refreshInterval
        warningThreshold: root.warningThreshold
    }

    UsageController {
        id: agyUsage
        provider: "agy"
        scriptName: "fetch_agy_usage.py"
        displayName: i18n("Antigravity")
        refreshInterval: root.refreshInterval
        warningThreshold: root.warningThreshold
    }

    Component.onCompleted: {
        Plasmoid.setAction("refresh", i18n("Refresh"), "view-refresh");
    }
}
