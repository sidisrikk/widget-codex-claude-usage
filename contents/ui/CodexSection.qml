import QtQuick 2.15
import QtQuick.Layouts 1.15
import org.kde.plasma.core 2.0 as PlasmaCore

// Codex table rows: 5h session (when the plan has one) and the 7d cycle.
ColumnLayout {
    id: codexSection

    readonly property var codex: root.codex

    Layout.fillWidth: true
    spacing: fullRoot.rowGap

    UsageWindowCard {
        objectName: "sessionCard"
        visible: codex.hasSession
        firstRow: true
        controller: codex
        iconSource: Qt.resolvedUrl("../icons/codex.png")
        providerName: i18n("Codex")
        namePrefix: "codex"
        label: i18n("5h")
        fullLabel: i18n("Session (5h)")
        hasData: codex.hasData
        quotaPercent: codex.sessionLeftPercent
        quotaColor: codex.colorFor(quotaPercent, quotaPercent <= 0)
        timePercent: codex.sessionTimeLeftPercent
        timeText: codex.sessionResetIn
        resetDate: codex.sessionResetFormatted
    }

    UsageWindowCard {
        objectName: "cycleCard"
        firstRow: !codex.hasSession
        controller: codex
        iconSource: Qt.resolvedUrl("../icons/codex.png")
        providerName: i18n("Codex")
        namePrefix: "codex"
        label: i18n("7d")
        fullLabel: i18n("7d")
        hasData: codex.hasData
        quotaPercent: codex.weeklyLeftPercent
        quotaColor: codex.colorFor(quotaPercent, quotaPercent <= 0)
        timePercent: 100 - codex.cycleElapsedPercent
        timeText: codex.resetIn
        resetDate: codex.resetFormatted
    }
}
