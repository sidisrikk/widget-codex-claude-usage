import QtQuick 2.15
import QtQuick.Layouts 1.15
import org.kde.plasma.core 2.0 as PlasmaCore
import org.kde.plasma.components 3.0 as PlasmaComponents
import org.kde.plasma.extras 2.0 as PlasmaExtras

Item {
    id: tooltipRoot

    readonly property real nameWidth: PlasmaCore.Units.gridUnit * 5.2
    readonly property real tagWidth: PlasmaCore.Units.gridUnit * 3.2
    readonly property real barWidth: PlasmaCore.Units.gridUnit * 6.4
    readonly property real timeWidth: PlasmaCore.Units.gridUnit * 3.8
    readonly property real colGap: PlasmaCore.Units.smallSpacing * 2

    readonly property bool anyRefreshing: root.providers.some(function(p) { return p.isRefreshing; })

    onVisibleChanged: {
        if (visible) root.refreshStale(60000);
    }

    implicitWidth: mainLayout.implicitWidth + PlasmaCore.Units.gridUnit
    implicitHeight: mainLayout.implicitHeight + PlasmaCore.Units.gridUnit

    LayoutMirroring.enabled: Qt.application.layoutDirection === Qt.RightToLeft
    LayoutMirroring.childrenInherit: true
    PlasmaCore.ColorScope.colorGroup: PlasmaCore.Theme.NormalColorGroup
    PlasmaCore.ColorScope.inherit: false

    ColumnLayout {
        id: mainLayout
        anchors {
            left: parent.left
            top: parent.top
            margins: PlasmaCore.Units.gridUnit / 2
        }
        spacing: PlasmaCore.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            spacing: tooltipRoot.colGap

            PlasmaExtras.Heading {
                level: 3
                text: i18n("AI Agent Usage")
                textFormat: Text.PlainText
                Layout.fillWidth: true
            }

            PlasmaComponents.Label {
                visible: tooltipRoot.anyRefreshing
                text: i18n("Refreshing…")
                font.pointSize: PlasmaCore.Theme.smallestFont.pointSize
                color: PlasmaCore.Theme.highlightColor
            }
        }

        // Column headers (no "Provider" label)
        RowLayout {
            spacing: tooltipRoot.colGap

            Item {
                Layout.preferredWidth: tooltipRoot.nameWidth + tooltipRoot.tagWidth + tooltipRoot.barWidth + tooltipRoot.colGap * 2
                Layout.preferredHeight: 1
            }

            PlasmaComponents.Label {
                Layout.preferredWidth: tooltipRoot.timeWidth
                horizontalAlignment: Text.AlignRight
                text: i18n("Reset In")
                font.pointSize: PlasmaCore.Theme.smallestFont.pointSize
                opacity: 0.7
                elide: Text.ElideRight
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: PlasmaCore.Units.mediumSpacing

            Repeater {
                model: root.providers

                delegate: RowLayout {
                    id: row
                    readonly property var usage: modelData
                    readonly property var info: root.providerSummary(usage)
                    spacing: tooltipRoot.colGap

                    PlasmaComponents.Label {
                        Layout.preferredWidth: tooltipRoot.nameWidth
                        text: row.info.displayName
                        font.bold: true
                        elide: Text.ElideRight
                        maximumLineCount: 1
                    }

                    // Error / refreshing / no-data state
                    PlasmaComponents.Label {
                        visible: !row.info.ok
                        Layout.preferredWidth: tooltipRoot.tagWidth + tooltipRoot.barWidth
                            + tooltipRoot.timeWidth + tooltipRoot.colGap * 2
                        text: row.info.ok ? "" : row.info.noticeText
                        opacity: 0.75
                        elide: Text.ElideRight
                        maximumLineCount: 1
                    }

                    // Window tag (5 hour or weekly)
                    PlasmaComponents.Label {
                        visible: row.info.ok
                        Layout.preferredWidth: tooltipRoot.tagWidth
                        text: !row.info.ok ? ""
                            : (row.info.tag === "5 hour" ? i18n("5 hour")
                                : (row.info.tag === "weekly" ? i18n("weekly") : row.info.tag))
                        opacity: 0.75
                    }

                    QuotaTimeBar {
                        visible: row.info.ok
                        Layout.preferredWidth: tooltipRoot.barWidth
                        Layout.alignment: Qt.AlignVCenter
                        quotaPercent: row.info.ok ? row.info.quotaLeft : 0
                        timePercent: row.info.ok ? row.info.timeLeftPct : 0
                        quotaColor: row.info.ok ? row.info.quotaColor : PlasmaCore.Theme.textColor
                    }

                    // Time Left timer
                    PlasmaComponents.Label {
                        visible: row.info.ok
                        Layout.preferredWidth: tooltipRoot.timeWidth
                        horizontalAlignment: Text.AlignRight
                        text: row.info.ok ? row.info.timeText : ""
                        color: PlasmaCore.Theme.highlightColor
                        elide: Text.ElideRight
                        maximumLineCount: 1
                    }
                }
            }
        }
    }
}
