import QtQuick 2.15
import org.kde.plasma.core 2.0 as PlasmaCore

Rectangle {
    id: track

    property real quotaPercent: 0
    property real timePercent: 0
    property color quotaColor: PlasmaCore.Theme.textColor

    Accessible.role: Accessible.ProgressBar
    Accessible.name: i18n("%1% quota remaining", quotaPercent)

    implicitHeight: PlasmaCore.Units.smallSpacing * 2 + 1
    radius: height / 2
    color: Qt.rgba(PlasmaCore.Theme.textColor.r, PlasmaCore.Theme.textColor.g,
        PlasmaCore.Theme.textColor.b, 0.14)

    Rectangle {
        anchors.left: parent.left
        anchors.top: parent.top
        width: track.width * Math.max(0, Math.min(100, track.quotaPercent)) / 100
        height: (track.height - 1) / 2
        radius: Math.min(width, height) / 2
        color: track.quotaColor
    }

    Rectangle {
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        width: track.width * Math.max(0, Math.min(100, track.timePercent)) / 100
        height: (track.height - 1) / 2
        radius: Math.min(width, height) / 2
        color: PlasmaCore.Theme.highlightColor
    }
}
