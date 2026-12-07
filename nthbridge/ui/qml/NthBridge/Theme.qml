pragma Singleton
import QtQuick

/*
  Single source of truth for colour, spacing, type and motion.

  The interface uses a strict black, white and grey palette. State changes
  use luminance, labels and motion instead of color. Numbers use a mono family
  so live values do not jitter as digits change.

  Every colour here is a solid value or an rgba() of one, never a shader
  effect: the interface paints on the Qt thread while forwarding runs
  elsewhere, and animated gradients are cheap where blur is not.
*/
QtObject {
    id: theme

    // -- background ramp ---------------------------------------------------
    readonly property color bgTop: "#050505"
    readonly property color bgMid: "#0A0A0A"
    readonly property color bgBottom: "#111111"
    readonly property color bg: "#070707"

    readonly property color glowWarm: Qt.rgba(1.0, 1.0, 1.0, 0.14)
    readonly property color glowCool: Qt.rgba(1.0, 1.0, 1.0, 0.10)

    // -- surfaces ---------------------------------------------------------
    readonly property color surface: "#101010"
    readonly property color card: "#151515"
    readonly property color cardTop: "#1C1C1C"
    readonly property color raised: "#252525"
    readonly property color sunken: "#080808"

    readonly property color stroke: "#303030"
    readonly property color strokeBright: "#646464"

    // -- text -------------------------------------------------------------
    readonly property color text: "#F5F5F5"
    readonly property color textMuted: "#BEBEBE"
    readonly property color textFaint: "#858585"

    // -- accent & signal --------------------------------------------------
    readonly property color accent: "#F5F5F5"
    readonly property color accentBright: "#FFFFFF"
    readonly property color accentDim: "#A5A5A5"
    readonly property color accentDeep: "#151515"
    readonly property color accentGlow: Qt.rgba(1.0, 1.0, 1.0, 0.16)
    readonly property color good: "#FFFFFF"
    readonly property color goodDim: "#777777"
    readonly property color warn: "#BEBEBE"
    readonly property color bad: "#8A8A8A"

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
    // Text should never animate longer than it takes to read it; ambient
    // motion is separate and deliberately slow, so it reads as a living
    // surface rather than a loading spinner.
    readonly property int durFast: 110
    readonly property int durBase: 220
    readonly property int durSlow: 460
    readonly property int durAmbient: 7600

    // -- helpers ----------------------------------------------------------

    // Linear mix, used where a gradient stop has to be computed at runtime.
    function mix(a, b, t) {
        return Qt.rgba(a.r + (b.r - a.r) * t,
                       a.g + (b.g - a.g) * t,
                       a.b + (b.b - a.b) * t,
                       a.a + (b.a - a.a) * t)
    }

    // Tint an accent for capsule fills and hairlines without hard-coding rgba.
    function alpha(c, a) {
        return Qt.rgba(c.r, c.g, c.b, a)
    }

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
