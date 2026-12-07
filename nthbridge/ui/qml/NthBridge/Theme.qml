pragma Singleton
import QtQuick

/*
  Single source of truth for colour, spacing, type and motion.

  The palette runs warm: a crimson accent over a background that fades from
  deep oxblood at the top of the window to near-black at the bottom. Surfaces
  climb by ~4 levels of luminance so depth reads without borders, and borders
  are reserved for interactive elements. Numbers use a mono family so live
  values do not jitter as digits change.

  Every colour here is a solid value or an rgba() of one, never a shader
  effect: the interface paints on the Qt thread while forwarding runs
  elsewhere, and animated gradients are cheap where blur is not.
*/
QtObject {
    id: theme

    // -- background ramp ---------------------------------------------------
    // The window gradient is defined once here and reused by Backdrop so the
    // window chrome, the page background and the overlay never drift apart.
    readonly property color bgTop: "#3A0A16"
    readonly property color bgMid: "#170A0E"
    readonly property color bgBottom: "#050405"
    readonly property color bg: "#0A0607"

    // Warm glows layered over the ramp by Backdrop.
    readonly property color glowWarm: Qt.rgba(1.0, 0.18, 0.24, 0.20)
    readonly property color glowCool: Qt.rgba(0.62, 0.06, 0.14, 0.22)

    // -- surfaces ---------------------------------------------------------
    readonly property color surface: "#130C0F"
    readonly property color card: "#191013"
    readonly property color cardTop: "#241419"
    readonly property color raised: "#2A181D"
    readonly property color sunken: "#0C0709"

    readonly property color stroke: "#2B1B20"
    readonly property color strokeBright: "#412830"

    // -- text -------------------------------------------------------------
    readonly property color text: "#F3EBEC"
    readonly property color textMuted: "#BFAEB1"
    readonly property color textFaint: "#9C8A8B"

    // -- accent & signal --------------------------------------------------
    readonly property color accent: "#FF2D55"
    readonly property color accentBright: "#FF6B84"
    readonly property color accentDim: "#9E1229"
    readonly property color accentDeep: "#3B0710"
    readonly property color accentGlow: Qt.rgba(1.0, 0.176, 0.333, 0.20)
    readonly property color good: "#37D6A0"
    readonly property color goodDim: "#175C46"
    readonly property color warn: "#FFB648"
    readonly property color bad: "#FF6B4A"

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
    readonly property int durAmbient: 16000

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
