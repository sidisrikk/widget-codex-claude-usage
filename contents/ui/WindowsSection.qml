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
        {id: "session", label: i18n("Session (5h)")},
        {id: "weekly", label: i18n("7d")}
    ]

    function formatQuotaLabel(label) {
        if (!label) return "";
        return label.replace(/^Session\s*\((.*?)\)$/, "$1")
                    .replace(" · ", " ")
                    .replace("(", "")
                    .replace(")", "")
                    .trim();
    }

    // Column tag: the window duration only, the same as Codex ("Gemini · 5h" → "5h", "7d Sonnet" → "7d").
    // The row tooltip shows the full label.
    function shortTag(label) {
        var words = formatQuotaLabel(label).split(/\s+/);
        for (var i = 0; i < words.length; i++) {
            if (/^\d+[mhd]$/i.test(words[i])) return words[i];
        }
        return formatQuotaLabel(label);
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
