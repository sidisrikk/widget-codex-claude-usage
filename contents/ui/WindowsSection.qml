import QtQuick 2.15
import QtQuick.Layouts 1.15
import org.kde.plasma.core 2.0 as PlasmaCore

// Table rows for one windows provider (Claude, Antigravity): one row per rate-limit window.
ColumnLayout {
    id: windowsSection

    property var controller
    property url iconSource
    property string title
    property string namePrefix: "claude"
    // Placeholder rows keep the section's size stable until quota arrives.
    property var placeholderWindows: [
        {id: "session", label: i18n("5 hour")},
        {id: "weekly", label: i18n("weekly")}
    ]

    function formatQuotaLabel(label) {
        if (!label) return "";
        return label.replace(/^Session\s*\((.*?)\)$/, "$1")
                    .replace(" · ", " ")
                    .replace("(", "")
                    .replace(")", "")
                    .trim();
    }

    // Column tag: normalized window duration ("5 hour" or "weekly").
    // The row tooltip shows the full label.
    function shortTag(label) {
        var cleaned = formatQuotaLabel(label);
        if (/\b5\s*h(our)?\b/i.test(cleaned)) return i18n("5 hour");
        if (/\b(7d|weekly)\b/i.test(cleaned)) return i18n("weekly");
        return cleaned;
    }

    Layout.fillWidth: true
    spacing: fullRoot.rowGap

    Repeater {
        id: windowsRepeater
        objectName: windowsSection.namePrefix + "Windows"
        model: windowsSection.controller.hasData ? windowsSection.controller.windowsList : windowsSection.placeholderWindows

        delegate: UsageWindowCard {
            objectName: windowsSection.namePrefix + "Card"
            firstRow: index === 0
            controller: windowsSection.controller
            iconSource: windowsSection.iconSource
            providerName: windowsSection.title
            namePrefix: windowsSection.namePrefix
            label: windowsSection.shortTag(modelData.label)
            fullLabel: windowsSection.formatQuotaLabel(modelData.label)
            hasData: windowsSection.controller.hasData
            quotaPercent: hasData ? modelData.left_percent : 0
            quotaColor: hasData
                ? windowsSection.controller.colorFor(quotaPercent, modelData.limit_reached)
                : PlasmaCore.Theme.textColor
            timePercent: hasData ? modelData.time_left_percent : 0
            timeText: hasData ? modelData.reset_in : "—"
            resetDate: hasData ? modelData.reset_formatted : "--"
        }
    }
}
