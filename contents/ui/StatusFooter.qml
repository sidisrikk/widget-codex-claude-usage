import QtQuick 2.15
import QtQuick.Layouts 1.15
import org.kde.plasma.core 2.0 as PlasmaCore
import org.kde.plasma.components 3.0 as PlasmaComponents

// Fixed-height popup footer: one combined status line plus one status icon per provider.
// Hover or keyboard-focus an icon for that provider's full saved-quota, error and cooldown details.
RowLayout {
    id: footer

    function hasIssue(usage) {
        return usage.isRefreshing || usage.status !== "ok" || !usage.hasData || usage.serverCooldownSeconds > 0;
    }

    function statusIcon(usage) {
        if (usage.isRefreshing) return "view-refresh";
        if (usage.needsSignIn) return "dialog-password";
        if (usage.status === "offline") return "network-disconnect";
        if (usage.serverCooldownSeconds > 0 || usage.isRetryWaiting) return "chronometer";
        return usage.status === "ok" && usage.hasData ? "dialog-ok-apply" : "dialog-warning";
    }

    function summaryText() {
        var issues = [];
        var latest = 0;
        for (var i = 0; i < root.providers.length; i++) {
            var usage = root.providers[i];
            latest = Math.max(latest, usage.lastSuccessfulAt);
            if (hasIssue(usage)) issues.push(usage.displayName + ": " + usage.statusSummary);
        }
        if (issues.length > 0) return issues.join(" · ");
        return latest > 0
            ? i18n("All up to date · %1", Qt.formatDateTime(new Date(latest * 1000), "hh:mm"))
            : i18n("All up to date");
    }

    readonly property string summary: summaryText()
    readonly property bool anyIssue: root.providers.some(hasIssue)
    readonly property bool anySignIn: root.providers.some(function(usage) { return usage.needsSignIn; })

    objectName: "statusFooter"
    Layout.fillWidth: true
    Layout.minimumHeight: PlasmaCore.Units.gridUnit * 1.4
    Layout.maximumHeight: Layout.minimumHeight
    spacing: PlasmaCore.Units.smallSpacing

    PlasmaComponents.Label {
        objectName: "statusFooterSummary"
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        text: footer.summary
        font.pointSize: PlasmaCore.Theme.smallestFont.pointSize
        color: footer.anySignIn ? "#e74c3c" : (footer.anyIssue ? "#f39c12" : PlasmaCore.Theme.textColor)
        opacity: footer.anyIssue ? 1 : 0.7
        elide: Text.ElideRight
        maximumLineCount: 1
    }

    Repeater {
        model: root.providers

        delegate: Item {
            id: chip
            readonly property var usage: modelData
            objectName: usage.provider + "StatusIcon"
            Layout.preferredWidth: PlasmaCore.Units.iconSizes.small
            Layout.preferredHeight: Layout.preferredWidth
            activeFocusOnTab: true
            Accessible.role: Accessible.StaticText
            Accessible.name: usage.displayName + ": " + usage.statusSummary
            Accessible.description: usage.statusDetails

            PlasmaCore.IconItem {
                anchors.fill: parent
                source: footer.statusIcon(chip.usage)
                colorGroup: PlasmaCore.Theme.NormalColorGroup
            }

            MouseArea {
                id: chipHover
                anchors.fill: parent
                hoverEnabled: true
                acceptedButtons: Qt.NoButton
            }

            PlasmaComponents.ToolTip {
                text: chip.usage.displayName + ": " + chip.usage.statusSummary + "\n" + chip.usage.statusDetails
                visible: chipHover.containsMouse || chip.activeFocus
            }
        }
    }
}
