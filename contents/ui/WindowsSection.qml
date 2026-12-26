import QtQuick 2.15
import QtQuick.Layouts 1.15

// Table rows for one provider: one row per rate-limit window.
ColumnLayout {
    id: windowsSection

    property var controller
    property var columns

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
            windowData: windowsSection.controller.hasData ? modelData : null
            columns: windowsSection.columns
            firstRow: index === 0
            label: windowsSection.shortTag(modelData.label)
            fullLabel: windowsSection.formatQuotaLabel(modelData.label)
        }
    }
}
