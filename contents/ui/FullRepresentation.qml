import QtQuick 2.15
import QtQuick.Layouts 1.15
import org.kde.plasma.core 2.0 as PlasmaCore
import org.kde.plasma.components 3.0 as PlasmaComponents

// Popup: one tooltip-style table (one row per quota window, grouped by provider),
// then Codex resets and one status footer.
// The popup asks for its full content height; when the host gives less (System Tray), content scrolls.
Item {
    id: fullRoot

    readonly property real padding: root.inSystemTray ? PlasmaCore.Units.smallSpacing : PlasmaCore.Units.largeSpacing
    readonly property real contentHeight: mainCol.implicitHeight + padding * 2

    // Shared table columns: every row uses the same widths, so all providers line up.
    readonly property real colGap: PlasmaCore.Units.smallSpacing * 1.5
    readonly property real rowGap: PlasmaCore.Units.smallSpacing / 2
    readonly property real nameWidth: PlasmaCore.Units.gridUnit * 5.6
    readonly property real tagWidth: PlasmaCore.Units.gridUnit * 3.4
    readonly property real timeWidth: PlasmaCore.Units.gridUnit * 5.2
    readonly property real buttonWidth: PlasmaCore.Units.iconSizes.small + PlasmaCore.Units.smallSpacing * 2

    Layout.minimumWidth: PlasmaCore.Units.gridUnit * 24
    Layout.minimumHeight: Math.min(contentHeight, PlasmaCore.Units.gridUnit * 12)
    Layout.preferredWidth: Layout.minimumWidth
    Layout.preferredHeight: contentHeight
    implicitWidth: Layout.preferredWidth
    implicitHeight: Layout.preferredHeight

    PlasmaComponents.ScrollView {
        id: scrollView
        anchors.fill: parent
        // Avoid Qt 5.15 horizontal scrollbar artifact (QTBUG-83890)
        PlasmaComponents.ScrollBar.horizontal.policy: PlasmaComponents.ScrollBar.AlwaysOff
        contentWidth: availableWidth

        Flickable {
            id: flickable
            objectName: "popupFlickable"
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            contentHeight: fullRoot.contentHeight

            // Content shrinks when resets hide or windows disappear: never leave a blank scroll gap.
            onContentHeightChanged: {
                var maxY = Math.max(0, contentHeight - height);
                if (contentY > maxY) {
                    contentY = maxY;
                }
            }

            ColumnLayout {
                id: mainCol
                x: fullRoot.padding
                y: fullRoot.padding
                width: flickable.width - fullRoot.padding * 2
                height: implicitHeight
                spacing: PlasmaCore.Units.smallSpacing

                // Column headers, aligned with the row columns.
                RowLayout {
                    Layout.fillWidth: true
                    Layout.leftMargin: PlasmaCore.Units.smallSpacing / 2
                    Layout.rightMargin: PlasmaCore.Units.smallSpacing / 2
                    spacing: fullRoot.colGap

                    Item {
                        Layout.preferredWidth: fullRoot.nameWidth + fullRoot.colGap + fullRoot.tagWidth
                        Layout.preferredHeight: 1
                    }

                    PlasmaComponents.Label {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: i18n("Quota left")
                        font.pointSize: PlasmaCore.Theme.smallestFont.pointSize
                        opacity: 0.7
                        elide: Text.ElideRight
                    }

                    PlasmaComponents.Label {
                        Layout.preferredWidth: fullRoot.timeWidth
                        horizontalAlignment: Text.AlignRight
                        text: i18n("Reset In")
                        font.pointSize: PlasmaCore.Theme.smallestFont.pointSize
                        opacity: 0.7
                        elide: Text.ElideRight
                    }

                    Item {
                        Layout.preferredWidth: fullRoot.buttonWidth
                        Layout.preferredHeight: 1
                    }
                }

                WindowsSection {
                    objectName: "codexSection"
                    namePrefix: "codex"
                    controller: root.codex
                    iconSource: Qt.resolvedUrl("../icons/codex.png")
                    title: i18n("Codex")
                    placeholderWindows: [
                        {id: "session", label: i18n("5 hour")},
                        {id: "weekly", label: i18n("weekly")}
                    ]
                }

                WindowsSection {
                    objectName: "claudeSection"
                    Layout.topMargin: PlasmaCore.Units.mediumSpacing
                    namePrefix: "claude"
                    controller: root.claude
                    iconSource: Qt.resolvedUrl("../icons/claude.png")
                    title: i18n("Claude")
                    placeholderWindows: [
                        {id: "session", label: i18n("5 hour")},
                        {id: "weekly", label: i18n("weekly")}
                    ]
                }

                WindowsSection {
                    objectName: "agySection"
                    Layout.topMargin: PlasmaCore.Units.mediumSpacing
                    namePrefix: "agy"
                    controller: root.agy
                    iconSource: Qt.resolvedUrl("../icons/antigravity.png")
                    title: i18n("Antigravity")
                    placeholderWindows: [
                        {id: "gemini_5h", label: i18n("Gemini · 5 hour")},
                        {id: "gemini_weekly", label: i18n("Gemini · weekly")}
                    ]
                }

                CodexResets {
                    objectName: "codexResets"
                    visible: root.showAllResets && hasExtraResets
                    Layout.topMargin: PlasmaCore.Units.smallSpacing
                }

                StatusFooter {}
            }
        }
    }
}
