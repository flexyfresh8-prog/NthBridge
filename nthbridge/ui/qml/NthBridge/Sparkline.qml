import QtQuick
import NthBridge

/*
  Live series drawn on a Canvas. Repainting is throttled to the 10 Hz engine
  publish rate, and the canvas is small, so this never competes with input
  handling (which lives on another thread entirely).

  The trace is drawn twice -- a wide, faint pass underneath and a crisp pass on
  top -- which fakes a glow on a painter that has no shadow support, and costs
  two strokes of the same path per sample publish.
*/
Item {
    id: root

    property var values: []
    property color lineColor: Theme.accent
    property color fillColor: Theme.alpha(Theme.accent, 0.26)
    property real maxValue: 0
    property bool smooth: true

    onValuesChanged: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors.fill: parent
        renderStrategy: Canvas.Cooperative
        antialiasing: true

        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            var data = root.values || []
            var w = width
            var h = height
            if (data.length < 2)
                return

            var peak = root.maxValue
            if (peak <= 0) {
                for (var i = 0; i < data.length; i++)
                    peak = Math.max(peak, data[i])
                peak = peak > 0 ? peak * 1.25 : 1
            }

            var stepX = w / Math.max(data.length - 1, 1)
            // Baseline band: faint rules make the trace readable even when it
            // sits flat against the bottom.
            ctx.strokeStyle = Qt.rgba(1, 1, 1, 0.035)
            ctx.lineWidth = 1
            ctx.beginPath()
            for (var g = 1; g <= 3; g++) {
                var y = h * g / 4
                ctx.moveTo(0, y)
                ctx.lineTo(w, y)
            }
            ctx.stroke()

            function trace() {
                ctx.beginPath()
                for (var k = 0; k < data.length; k++) {
                    var kx = k * stepX
                    var ky = h - Math.min(data[k] / peak, 1) * h * 0.94
                    if (k === 0)
                        ctx.moveTo(kx, ky)
                    else if (root.smooth) {
                        var qx = (k - 1) * stepX
                        var qy = h - Math.min(data[k - 1] / peak, 1) * h * 0.94
                        var mx = (qx + kx) / 2
                        ctx.bezierCurveTo(mx, qy, mx, ky, kx, ky)
                    } else {
                        ctx.lineTo(kx, ky)
                    }
                }
            }

            // Area under the trace.
            trace()
            ctx.lineTo(w, h)
            ctx.lineTo(0, h)
            ctx.closePath()
            var areaGradient = ctx.createLinearGradient(0, 0, 0, h)
            areaGradient.addColorStop(0, root.fillColor)
            areaGradient.addColorStop(0.55, Qt.rgba(root.lineColor.r, root.lineColor.g, root.lineColor.b, 0.10))
            areaGradient.addColorStop(1, "transparent")
            ctx.fillStyle = areaGradient
            ctx.fill()

            // Glow pass, then the crisp line.
            trace()
            ctx.strokeStyle = Qt.rgba(root.lineColor.r, root.lineColor.g, root.lineColor.b, 0.18)
            ctx.lineWidth = 6
            ctx.lineJoin = "round"
            ctx.stroke()

            trace()
            ctx.strokeStyle = root.lineColor
            ctx.lineWidth = 1.75
            ctx.stroke()

            // Leading point: marks "now" without a moving cursor line.
            var lastX = (data.length - 1) * stepX
            var lastY = h - Math.min(data[data.length - 1] / peak, 1) * h * 0.94
            ctx.beginPath()
            ctx.arc(lastX, lastY, 5.5, 0, Math.PI * 2)
            ctx.fillStyle = Qt.rgba(root.lineColor.r, root.lineColor.g, root.lineColor.b, 0.18)
            ctx.fill()
            ctx.beginPath()
            ctx.arc(lastX, lastY, 2.6, 0, Math.PI * 2)
            ctx.fillStyle = root.lineColor
            ctx.fill()
        }
    }

    // Breathing halo on the newest sample, in QML rather than on the canvas so
    // it animates between publishes instead of forcing repaints.
    Item {
        id: cursor
        visible: root.values && root.values.length >= 2
        width: 14
        height: 14
        x: canvas.width - 7
        y: {
            var data = root.values || []
            if (data.length < 2)
                return 0
            var peak = root.maxValue
            if (peak <= 0) {
                for (var i = 0; i < data.length; i++)
                    peak = Math.max(peak, data[i])
                peak = peak > 0 ? peak * 1.25 : 1
            }
            return canvas.height - Math.min(data[data.length - 1] / peak, 1) * canvas.height * 0.94 - 7
        }
        Behavior on y { NumberAnimation { duration: 320; easing.type: Easing.OutCubic } }

        Rectangle {
            anchors.centerIn: parent
            width: 14
            height: 14
            radius: 7
            color: Qt.rgba(root.lineColor.r, root.lineColor.g, root.lineColor.b, 0.5)
            opacity: 0
            SequentialAnimation on opacity {
                running: cursor.visible
                loops: Animation.Infinite
                NumberAnimation { from: 0.45; to: 0.0; duration: 1500; easing.type: Easing.OutQuad }
            }
            SequentialAnimation on scale {
                running: cursor.visible
                loops: Animation.Infinite
                NumberAnimation { from: 0.4; to: 1.6; duration: 1500; easing.type: Easing.OutQuad }
            }
        }
    }

    Text {
        anchors.centerIn: parent
        visible: !root.values || root.values.length < 2
        text: "collecting samples"
        color: Theme.textFaint
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fsCaption
    }
}
