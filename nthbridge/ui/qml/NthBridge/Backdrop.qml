import QtQuick
import NthBridge

/*
  Ambient background: a vertical ramp from oxblood to black, two drifting
  glows and a soft top light.

  Two rules keep this affordable. Nothing here uses a shader effect or a
  layer -- blur is expensive on a window that is repainting live numbers at
  10 Hz -- and every animation is a transform or an opacity, both of which the
  scene graph composites without touching the CPU. The animations stop on
  their own when the window is hidden, because Qt suspends the render loop,
  so an overlay or a minimised window costs nothing.

  paintBase is off when the host paints the ramp itself: a rounded Rectangle
  with its own gradient keeps the window's corners round, which a child
  rectangle cannot do.
*/
Item {
    id: root

    property bool paintBase: true
    property real cornerRadius: 0
    property color accent: Theme.accent
    property bool active: false
    property bool alarm: false

    readonly property real glowOpacity: alarm ? 0.5 : (active ? 1.0 : 0.7)

    // -- base ramp ---------------------------------------------------------
    Rectangle {
        anchors.fill: parent
        radius: root.cornerRadius
        visible: root.paintBase
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.bgTop }
            GradientStop { position: 0.42; color: Theme.bgMid }
            GradientStop { position: 1.0; color: Theme.bgBottom }
        }
    }

    // -- warm glow, upper left --------------------------------------------
    // Painted once on a Canvas with a real radial gradient and then animated
    // as a transform. Qt Quick 6 has no RadialGradient item (it lives in the
    // Qt5 compatibility module, which is not a dependency here), and a Canvas
    // repaints only when its size changes, so this stays cheaper than a
    // shader effect and far cheaper than a blur.
    Item {
        width: Math.max(root.width, 320) * 0.92
        height: width
        anchors.horizontalCenter: root.horizontalCenter
        anchors.horizontalCenterOffset: -root.width * 0.30
        anchors.verticalCenter: root.verticalCenter
        anchors.verticalCenterOffset: -root.height * 0.58

        Canvas {
            anchors.fill: parent
            opacity: root.glowOpacity
            Behavior on opacity {
                NumberAnimation { duration: Theme.durSlow; easing.type: Easing.OutCubic }
            }

            onPaint: {
                var ctx = getContext("2d")
                ctx.reset()
                var c = root.accent
                var grad = ctx.createRadialGradient(width / 2, height / 2, 0,
                                                    width / 2, height / 2, width / 2)
                grad.addColorStop(0.0, Qt.rgba(c.r, c.g, c.b, 0.34))
                grad.addColorStop(0.38, Qt.rgba(c.r, c.g, c.b, 0.10))
                grad.addColorStop(0.72, Qt.rgba(c.r, c.g, c.b, 0.03))
                grad.addColorStop(1.0, Qt.rgba(c.r, c.g, c.b, 0.0))
                ctx.fillStyle = grad
                ctx.fillRect(0, 0, width, height)
            }

            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()

            SequentialAnimation on scale {
                running: true
                loops: Animation.Infinite
                NumberAnimation { from: 0.92; to: 1.04; duration: Theme.durAmbient; easing.type: Easing.InOutSine }
                NumberAnimation { from: 1.04; to: 0.92; duration: Theme.durAmbient; easing.type: Easing.InOutSine }
            }
        }
    }

    // -- cool glow, lower right -------------------------------------------
    Item {
        width: Math.max(root.width, 320) * 0.85
        height: width
        anchors.horizontalCenter: root.horizontalCenter
        anchors.horizontalCenterOffset: root.width * 0.36
        anchors.verticalCenter: root.verticalCenter
        anchors.verticalCenterOffset: root.height * 0.62

        Canvas {
            anchors.fill: parent
            opacity: root.alarm ? 0.4 : 0.55
            Behavior on opacity { NumberAnimation { duration: Theme.durSlow } }

            onPaint: {
                var ctx = getContext("2d")
                ctx.reset()
                var c = Theme.accentDeep
                var grad = ctx.createRadialGradient(width / 2, height / 2, 0,
                                                    width / 2, height / 2, width / 2)
                grad.addColorStop(0.0, Qt.rgba(0.62, 0.06, 0.14, 0.30))
                grad.addColorStop(0.5, Qt.rgba(c.r, c.g, c.b, 0.5))
                grad.addColorStop(1.0, Qt.rgba(c.r, c.g, c.b, 0.0))
                ctx.fillStyle = grad
                ctx.fillRect(0, 0, width, height)
            }

            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()

            SequentialAnimation on scale {
                running: true
                loops: Animation.Infinite
                NumberAnimation { from: 1.06; to: 0.94; duration: Theme.durAmbient + 5000; easing.type: Easing.InOutSine }
                NumberAnimation { from: 0.94; to: 1.06; duration: Theme.durAmbient + 5000; easing.type: Easing.InOutSine }
            }
        }
    }

    // -- top light ---------------------------------------------------------
    // A single hairline across the top edge sells the window as a physical
    // surface without adding a border.
    Rectangle {
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: root.cornerRadius
        anchors.rightMargin: root.cornerRadius
        height: 1
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 0.18; color: Theme.alpha(root.accent, 0.50) }
            GradientStop { position: 0.5; color: Theme.alpha(Theme.accentBright, 0.32) }
            GradientStop { position: 0.84; color: Theme.alpha(root.accent, 0.18) }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }

    // -- vignette ----------------------------------------------------------
    // Darkens the lower edge so the glows stay the only bright areas.
    Rectangle {
        anchors.fill: parent
        radius: root.cornerRadius
        gradient: Gradient {
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 0.66; color: "transparent" }
            GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0.50) }
        }
    }
}
