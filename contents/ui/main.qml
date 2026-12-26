import QtQuick 2.15
import QtQuick.Layouts 1.15
import org.kde.plasma.plasmoid 2.0
import org.kde.plasma.core 2.0 as PlasmaCore
import "usageLogic.js" as Logic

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
        return Logic.providerSummary(usage);
    }

    function providerToolTip(usage) {
        return Logic.providerToolTip(usage, i18n);
    }

    function action_refresh() {
        for (var i = 0; i < root.providers.length; i++) {
            root.providers[i].refreshUsage();
        }
    }

    function refreshStale(minAgeMs) {
        var age = minAgeMs !== undefined ? minAgeMs : 60000;
        for (var i = 0; i < root.providers.length; i++) {
            root.providers[i].refreshIfStale(age);
        }
    }

    UsageController {
        id: codexUsage
        provider: "codex"
        scriptName: "fetch_usage.py"
        displayName: i18n("Codex")
        iconSource: Qt.resolvedUrl("../icons/codex.png")
        refreshInterval: root.refreshInterval
        warningThreshold: root.warningThreshold
    }

    UsageController {
        id: claudeUsage
        provider: "claude"
        scriptName: "fetch_claude_usage.py"
        displayName: i18n("Claude")
        iconSource: Qt.resolvedUrl("../icons/claude.png")
        refreshInterval: root.refreshInterval
        warningThreshold: root.warningThreshold
    }

    UsageController {
        id: agyUsage
        provider: "agy"
        scriptName: "fetch_agy_usage.py"
        displayName: i18n("Antigravity")
        iconSource: Qt.resolvedUrl("../icons/antigravity.png")
        placeholderWindows: [
            {id: "gemini_5h", label: i18n("Gemini · 5 hour"), tag: i18n("5 hour")},
            {id: "gemini_weekly", label: i18n("Gemini · weekly"), tag: i18n("weekly")}
        ]
        refreshInterval: root.refreshInterval
        warningThreshold: root.warningThreshold
    }

    Component.onCompleted: {
        Plasmoid.setAction("refresh", i18n("Refresh"), "view-refresh");
    }
}
