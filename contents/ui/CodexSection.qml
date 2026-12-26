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
        visible: !codex.hasData || codex.hasSession
        firstRow: true
        controller: codex
        iconSource: Qt.resolvedUrl("../icons/codex.png")
        providerName: i18n("Codex")
        namePrefix: "codex"
        label: i18n("5 hour")
        fullLabel: i18n("5 hour")
        hasData: codex.hasData
        quotaPercent: codex.sessionLeftPercent
        quotaColor: codex.colorFor(quotaPercent, quotaPercent <= 0)
        timePercent: codex.sessionTimeLeftPercent
        timeText: codex.sessionResetIn
        resetDate: codex.sessionResetFormatted
    }

    UsageWindowCard {
        objectName: "cycleCard"
        firstRow: codex.hasData && !codex.hasSession
        controller: codex
        iconSource: Qt.resolvedUrl("../icons/codex.png")
        providerName: i18n("Codex")
        namePrefix: "codex"
        label: i18n("weekly")
        fullLabel: i18n("weekly")
        hasData: codex.hasData
        quotaPercent: codex.weeklyLeftPercent
        quotaColor: codex.colorFor(quotaPercent, quotaPercent <= 0)
        timePercent: 100 - codex.cycleElapsedPercent
        timeText: codex.resetIn
        resetDate: codex.resetFormatted
    }
}
