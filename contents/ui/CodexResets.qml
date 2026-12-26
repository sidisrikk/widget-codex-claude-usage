import QtQuick 2.15
import QtQuick.Layouts 1.15
import org.kde.plasma.core 2.0 as PlasmaCore
import org.kde.plasma.components 3.0 as PlasmaComponents

// Codex resets list (session, weekly, soonest credit), shown below all provider rows.
ColumnLayout {
    id: codexResets

    readonly property var codex: root.codex
    readonly property bool hasExtraResets: {
        if (!codex.hasData) return false;
        var list = codex.resetsList || [];
        for (var i = 0; i < list.length; i++) {
            var item = list[i];
            if (item && item.kind !== "session" && item.kind !== "weekly") return true;
        }
        return false;
    }
    readonly property real resetRowHeight: Math.max(
        PlasmaCore.Units.gridUnit * (root.inSystemTray ? 1 : 1.35),
        rowMetrics.height + PlasmaCore.Units.smallSpacing)

    readonly property var compactResets: {
        if (!codex.hasData) {
            return [
                {label: i18n("weekly Reset"), countdown: "—", kind: "placeholder"},
                {label: i18n("No reset data yet"), countdown: "—", kind: "placeholder"}
            ];
        }
        var list = codex.resetsList || [];
        var result = [];
        var foundCredit = false;
        for (var i = 0; i < list.length; i++) {
            var item = list[i];
            if (item.kind !== "credit") {
                result.push(item);
            } else if (!foundCredit) {
                foundCredit = true;
                result.push(item);
            }
        }
        return result;
    }

    readonly property var hiddenCredits: {
        if (!codex.hasData) return [];
        var list = codex.resetsList || [];
        var credits = [];
        for (var i = 0; i < list.length; i++) {
            if (list[i].kind === "credit") {
                credits.push(list[i]);
            }
        }
        return credits.length > 1 ? credits.slice(1) : [];
    }

    Layout.fillWidth: true
    spacing: root.inSystemTray ? PlasmaCore.Units.smallSpacing : PlasmaCore.Units.mediumSpacing

    FontMetrics {
        id: rowMetrics
        font: PlasmaCore.Theme.defaultFont
    }

    // Section header for Resets
    RowLayout {
        visible: root.showAllResets
        Layout.fillWidth: true

        PlasmaComponents.Label {
            text: i18n("Codex Resets")
            font.bold: true
            font.pointSize: PlasmaCore.Theme.smallestFont.pointSize
            opacity: 0.7
            Layout.minimumWidth: 0
            elide: Text.ElideRight
            maximumLineCount: 1
        }

        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Qt.rgba(1, 1, 1, 0.08)
        }
    }

    // Show every reset without scrolling; keep room for the empty state.
    ListView {
        id: resetsView
        objectName: "resetsView"
        visible: root.showAllResets
        Layout.fillWidth: true
        Layout.minimumHeight: visible ? (codexResets.resetRowHeight * Math.max(1, count) + spacing * Math.max(0, count - 1)) : 0
        Layout.preferredHeight: Layout.minimumHeight
        Layout.maximumHeight: Layout.minimumHeight
        Layout.minimumWidth: 0
        spacing: PlasmaCore.Units.smallSpacing
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: false
        model: codexResets.compactResets

        PlasmaComponents.Label {
            anchors.centerIn: parent
            width: parent.width
            text: i18n("No resets")
            visible: resetsView.count === 0
            horizontalAlignment: Text.AlignHCenter
            opacity: 0.7
            elide: Text.ElideRight
            maximumLineCount: 1
        }

        delegate: Rectangle {
                width: resetsView.width
                height: codexResets.resetRowHeight
                radius: 4
                color: {
                    if (modelData.is_urgent) return Qt.rgba(0.9, 0.3, 0.1, 0.1);
                    if (hoverArea.containsMouse) return Qt.rgba(1, 1, 1, 0.08);
                    return Qt.rgba(0, 0, 0, 0.04);
                }
                border.color: modelData.is_urgent ? Qt.rgba(0.9, 0.5, 0.1, 0.4) : Qt.rgba(1, 1, 1, 0.05)
                border.width: 1

                MouseArea {
                    id: hoverArea
                    anchors.fill: parent
                    hoverEnabled: true
                    acceptedButtons: Qt.NoButton

                    PlasmaComponents.ToolTip {
                        text: {
                            if (!modelData) return "";
                            if (modelData.kind === "placeholder") return "";
                            var detail = modelData.label + ": " + modelData.countdown;
                            if (modelData.kind === "credit") {
                                var creditInfo = detail;
                                if (modelData.date === "Available") {
                                    creditInfo += "\n" + (modelData.detail || i18n("Available credit"));
                                } else {
                                    var isExp = modelData.countdown === "Expired" || (typeof modelData.remaining_seconds === "number" && modelData.remaining_seconds <= 0);
                                    if (isExp) {
                                        creditInfo += "\n" + (modelData.date && modelData.date !== "--" ? i18n("Expired: %1", modelData.date) : i18n("Expired"));
                                    } else {
                                        creditInfo += "\n" + (modelData.date && modelData.date !== "--" ? i18n("Expires: %1", modelData.date) : i18n("Expires"));
                                    }
                                }
                                if (codexResets.hiddenCredits.length > 0) {
                                    creditInfo += "\n\n" + i18n("Additional reset credits (%1):", codexResets.hiddenCredits.length);
                                    for (var c = 0; c < codexResets.hiddenCredits.length; c++) {
                                        var hc = codexResets.hiddenCredits[c];
                                        creditInfo += "\n• " + hc.countdown + " (" + (hc.date && hc.date !== "--" ? hc.date : hc.detail) + ")";
                                    }
                                }
                                return creditInfo;
                            }
                            if (modelData.kind === "weekly" || modelData.kind === "session") {
                                return detail + (modelData.date && modelData.date !== "--" ? "\n" + i18n("Resets: %1", modelData.date) : "");
                            }
                            return detail + (modelData.date ? "\n" + modelData.date : "") + (modelData.detail ? "\n" + modelData.detail : "");
                        }
                        visible: hoverArea.containsMouse && text.length > 0
                    }
                }

                RowLayout {
                    id: resetRow
                    anchors.fill: parent
                    anchors.leftMargin: PlasmaCore.Units.smallSpacing * 1.5
                    anchors.rightMargin: PlasmaCore.Units.smallSpacing * 1.5
                    spacing: PlasmaCore.Units.smallSpacing

                    // Status dot
                    Rectangle {
                        width: 6
                        height: 6
                        radius: 3
                        color: {
                            if (modelData.is_urgent) return "#e67e22";
                            if (modelData.kind === "placeholder") return PlasmaCore.Theme.disabledTextColor;
                            if (modelData.kind === "session" || modelData.kind === "weekly") {
                                var list = codex.windowsList || [];
                                for (var w = 0; w < list.length; w++) {
                                    if (list[w] && list[w].id === modelData.kind) {
                                        return codex.colorFor(list[w].left_percent, list[w].limit_reached || list[w].left_percent <= 0);
                                    }
                                }
                            }
                            return PlasmaCore.Theme.highlightColor;
                        }
                        Layout.alignment: Qt.AlignVCenter
                    }

                    // Col 1: Reset Label
                    PlasmaComponents.Label {
                        objectName: "resetLabel"
                        text: (modelData.kind === "credit" && codexResets.hiddenCredits.length > 0) ? modelData.label + " (+" + codexResets.hiddenCredits.length + ")" : modelData.label
                        font.bold: true
                        font.pointSize: PlasmaCore.Theme.defaultFont.pointSize
                        Layout.alignment: Qt.AlignVCenter
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        elide: Text.ElideRight
                        maximumLineCount: 1
                    }

                    // Col 2: Countdown
                    PlasmaComponents.Label {
                        objectName: "resetCountdown"
                        text: modelData.countdown
                        font.pointSize: PlasmaCore.Theme.defaultFont.pointSize
                        color: modelData.is_urgent ? "#e67e22" : PlasmaCore.Theme.textColor
                        opacity: modelData.is_urgent ? 1.0 : 0.85
                        Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                        Layout.minimumWidth: 0
                        Layout.preferredWidth: PlasmaCore.Units.gridUnit * 5
                        Layout.maximumWidth: Layout.preferredWidth
                        horizontalAlignment: Text.AlignRight
                        elide: Text.ElideRight
                        maximumLineCount: 1
                    }
                }
            }
    }
}
