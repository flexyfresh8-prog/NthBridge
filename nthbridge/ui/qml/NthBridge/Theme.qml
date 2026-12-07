pragma Singleton
import QtQuick

/*
  Single source of truth for colour, spacing and type.

  The palette is graphite with one blue accent: surfaces climb by ~4 levels of
  luminance so depth reads without borders, and borders are reserved for
  interactive elements. Numbers use a tabular-friendly family so live values do
  not jitter as digits change.
*/
QtObject {
    id: theme

    // -- surfaces ---------------------------------------------------------
    readonly property color bg: "#0A0C0F"
    readonly property color surface: "#101317"
    readonly property color card: "#15191F"
    readonly property color raised: "#1B2027"
    readonly property color sunken: "#0D1014"

    readonly property color stroke: "#232932"
    readonly property color strokeBright: "#313945"

    // -- text -------------------------------------------------------------
    readonly property color text: "#E9EDF3"
    readonly property color textMuted: "#98A3B2"
    readonly property color textFaint: "#66707E"

    // -- accent & signal --------------------------------------------------
    readonly property color accent: "#4C8DFF"
    readonly property color accentDim: "#2B5CA8"
    readonly property color accentGlow: "#334C8DFF"
    readonly property color good: "#3FD69B"
    readonly property color goodDim: "#1D5C46"
    readonly property color warn: "#F0B457"
    readonly property color bad: "#F2686B"

    // -- geometry ---------------------------------------------------------
    readonly property int radiusS: 8
    readonly property int radiusM: 12
    readonly property int radiusL: 18
    readonly property int radiusXL: 24

    readonly property int space1: 4
    readonly property int space2: 8
    readonly property int space3: 12
    readonly property int space4: 16
    readonly property int space5: 24
    readonly property int space6: 32
    readonly property int space7: 48

    // -- type -------------------------------------------------------------
    readonly property string fontFamily: Qt.platform.os === "windows" ? "Segoe UI Variable Text" : "Inter"
    readonly property string displayFamily: Qt.platform.os === "windows" ? "Segoe UI Variable Display" : "Inter"
    readonly property string monoFamily: Qt.platform.os === "windows" ? "Cascadia Mono" : "DejaVu Sans Mono"

    readonly property int fsMicro: 10
    readonly property int fsCaption: 11
    readonly property int fsBody: 13
    readonly property int fsLabel: 12
    readonly property int fsTitle: 16
    readonly property int fsHeading: 20
    readonly property int fsHero: 28

    // -- motion -----------------------------------------------------------
    // Short and eased: nothing on screen should animate longer than it takes
    // to read it.
    readonly property int durFast: 120
    readonly property int durBase: 180
    readonly property int durSlow: 320

    function tone(value, kind) {
        // kind: "quality" | "status"
        if (kind === "quality") {
            if (value === null || value === undefined)
                return textFaint
            if (value >= 0.85)
                return good
            if (value >= 0.55)
                return warn
            return bad
        }
        return text
    }
}
