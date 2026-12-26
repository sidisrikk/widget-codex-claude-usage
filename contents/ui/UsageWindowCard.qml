import QtQuick 2.15
import QtQuick.Layouts 1.15
import QtQuick.Controls 2.15 as QQC2
import org.kde.plasma.core 2.0 as PlasmaCore
import org.kde.plasma.components 3.0 as PlasmaComponents

// One table row per quota window, shaped like the hover tooltip:
//   [logo name] tag [quota/time bar] reset-in [⟳]
// The provider cell and ⟳ show on the first row only; later rows keep their space so columns align.
// Without data, the first row shows the provider status in place of the bar (same row height).
Item {
    id: card

    property var controller
    property var windowData: null
    property var columns
    property bool firstRow: false

    readonly property bool hasData: card.controller.hasData && card.windowData !== null
    readonly property string rawTag: card.windowData ? (card.windowData.tag || card.windowData.label || "") : ""
    readonly property string label: rawTag === "5 hour" ? i18n("5 hour")
        : (rawTag === "weekly" ? i18n("weekly") : rawTag)
    readonly property string fullLabel: card.windowData ? (card.windowData.label || card.windowData.tag || "") : ""
    readonly property string providerName: card.controller.displayName
    readonly property string namePrefix: card.controller.provider
    readonly property url iconSource: card.controller.iconSource
    readonly property real quotaPercent: card.hasData ? card.windowData.left_percent : 0
    readonly property real timePercent: card.hasData ? card.windowData.time_left_percent : 0
    readonly property color quotaColor: card.hasData
        ? card.controller.colorFor(card.quotaPercent, card.windowData.limit_reached)
        : PlasmaCore.Theme.textColor
    readonly property string timeText: card.hasData ? card.windowData.reset_in : "—"
    readonly property string resetDate: card.hasData ? card.windowData.reset_formatted : "--"

    readonly property bool showNotice: firstRow && !hasData
    readonly property string detailText: i18n("%1 · %2% quota left", fullLabel, Math.round(quotaPercent))
        + (resetDate !== "--" ? "\n" + i18n("Resets: %1", resetDate) : "")
    readonly property string refreshHint: controller.isRefreshing ? i18n("Refreshing…")
        : (controller.serverCooldownSeconds > 0
            ? i18n("Server cooldown: refresh available in %1 seconds", controller.serverCooldownSeconds)
            : i18n("Refresh %1 manually (retry backoff can be overridden)", card.providerName))

    Layout.fillWidth: true
    implicitHeight: Math.max(PlasmaCore.Units.gridUnit * 1.3, rowLayout.implicitHeight)

    Accessible.role: Accessible.Row
    Accessible.name: card.hasData
        ? i18n("%1 %2: %3% quota left, resets in %4", card.providerName, card.fullLabel, Math.round(card.quotaPercent), card.timeText)
        : i18n("%1 %2: no data", card.providerName, card.fullLabel)

    MouseArea {
        id: rowHover
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.NoButton
    }

    Rectangle {
        anchors.fill: parent
        radius: 4
        color: Qt.rgba(PlasmaCore.Theme.textColor.r, PlasmaCore.Theme.textColor.g,
            PlasmaCore.Theme.textColor.b, 0.06)
        visible: rowHover.containsMouse
    }

    PlasmaComponents.ToolTip {
        text: card.hasData ? card.detailText : ""
        visible: rowHover.containsMouse && text.length > 0
    }

    RowLayout {
        id: rowLayout
        anchors.fill: parent
        anchors.leftMargin: PlasmaCore.Units.smallSpacing / 2
        anchors.rightMargin: PlasmaCore.Units.smallSpacing / 2
        spacing: card.columns.colGap

        // Provider cell: logo (refresh button) + name, first row only.
        RowLayout {
            Layout.preferredWidth: card.columns.nameWidth
            Layout.maximumWidth: card.columns.nameWidth
            spacing: PlasmaCore.Units.smallSpacing / 2
            opacity: card.firstRow ? 1 : 0

            PlasmaComponents.ToolButton {
                id: titleIcon
                objectName: card.namePrefix + "TitleIcon"
                Layout.preferredWidth: card.columns.buttonWidth
                Layout.preferredHeight: Layout.preferredWidth
                activeFocusOnTab: card.firstRow
                text: i18n("Refresh %1", card.providerName)
                enabled: card.firstRow && card.controller.canRefresh
                onClicked: card.controller.refreshUsage()

                contentItem: Item {
                    implicitWidth: PlasmaCore.Units.iconSizes.small
                    implicitHeight: implicitWidth
                    Image {
                        anchors.fill: parent
                        source: card.iconSource
                        sourceSize.width: width * 2
                        sourceSize.height: height * 2
                        fillMode: Image.PreserveAspectFit
                        smooth: true
                        mipmap: true
                    }
                }

                PlasmaComponents.ToolTip {
                    text: card.refreshHint
                    visible: titleIcon.hovered || titleIcon.activeFocus
                }
            }

            PlasmaComponents.Label {
                objectName: card.namePrefix + "Title"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: card.providerName
                font.bold: true
                elide: Text.ElideRight
                maximumLineCount: 1
            }
        }

        PlasmaComponents.Label {
            Layout.preferredWidth: card.columns.tagWidth
            text: card.label
            opacity: 0.75
            elide: Text.ElideRight
            maximumLineCount: 1
        }

        QuotaTimeBar {
            objectName: card.namePrefix + "Bar"
            visible: !card.showNotice
            Layout.fillWidth: true
            Layout.minimumWidth: PlasmaCore.Units.gridUnit * 2
            Layout.alignment: Qt.AlignVCenter
            quotaPercent: card.hasData ? card.quotaPercent : 0
            timePercent: card.hasData ? card.timePercent : 0
            quotaColor: card.quotaColor
            Accessible.ignored: !card.hasData
        }

        PlasmaComponents.Label {
            objectName: card.namePrefix + "Notice"
            visible: card.showNotice
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: card.showNotice ? card.controller.statusSummary : ""
            font.pointSize: PlasmaCore.Theme.smallestFont.pointSize
            color: card.controller.needsSignIn ? "#e74c3c" : PlasmaCore.Theme.textColor
            opacity: card.controller.needsSignIn ? 1 : 0.75
            elide: Text.ElideRight
            maximumLineCount: 1
        }

        PlasmaComponents.Label {
            objectName: card.namePrefix + "ResetIn"
            Layout.preferredWidth: card.columns.timeWidth
            horizontalAlignment: Text.AlignRight
            text: card.hasData ? card.timeText : "—"
            color: PlasmaCore.Theme.highlightColor
            elide: Text.ElideRight
            maximumLineCount: 1
        }

        PlasmaComponents.ToolButton {
            id: refreshButton
            objectName: card.namePrefix + "Refresh"
            Layout.preferredWidth: card.columns.buttonWidth
            Layout.preferredHeight: Layout.preferredWidth
            opacity: card.firstRow ? 1 : 0
            activeFocusOnTab: card.firstRow
            icon.name: "view-refresh"
            display: QQC2.AbstractButton.IconOnly
            text: i18n("Refresh %1", card.providerName)
            enabled: card.firstRow && card.controller.canRefresh
            onClicked: card.controller.refreshUsage()

            PlasmaComponents.ToolTip {
                objectName: card.namePrefix + "RefreshTooltip"
                text: card.refreshHint
                visible: refreshButton.hovered || refreshButton.activeFocus
            }
        }
    }
}
