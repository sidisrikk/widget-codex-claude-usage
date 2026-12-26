import QtQuick 2.15
import QtQuick.Layouts 1.15

// Table rows for one provider: one row per rate-limit window.
ColumnLayout {
    id: windowsSection

    property var controller
    property var columns

    Layout.fillWidth: true
    spacing: windowsSection.columns.rowGap

    Repeater {
        id: windowsRepeater
        objectName: windowsSection.controller.provider + "Windows"
        model: windowsSection.controller.hasData
            ? windowsSection.controller.windowsList
            : windowsSection.controller.placeholderWindows

        delegate: UsageWindowCard {
            objectName: windowsSection.controller.provider + "Card"
            controller: windowsSection.controller
            windowData: modelData
            columns: windowsSection.columns
            firstRow: index === 0
        }
    }
}
