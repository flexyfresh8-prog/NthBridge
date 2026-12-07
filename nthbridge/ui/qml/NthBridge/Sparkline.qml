import QtQuick
import NthBridge

/*
  Live series drawn on a Canvas. Repainting is throttled to the 10 Hz engine
  publish rate, and the canvas is small, so this never competes with input
  handling (which lives on another thread entirely).
*/
Item {
    id: root

    property var values: []
    property color lineColor: Theme.accent
    property color fillColor: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.16)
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
            // Baseline band: a faint horizontal rule makes the trace readable
            // even when it sits flat against the bottom.
            ctx.strokeStyle = Qt.rgba(1, 1, 1, 0.045)
            ctx.lineWidth = 1
            ctx.beginPath()
            for (var g = 1; g <= 3; g++) {
                var y = h * g / 4
                ctx.moveTo(0, y)
                ctx.lineTo(w, y)
            }
            ctx.stroke()

            ctx.beginPath()
            ctx.moveTo(0, h)
            for (var j = 0; j < data.length; j++) {
                var x = j * stepX
                var yv = h - Math.min(data[j] / peak, 1) * h * 0.94
                if (j === 0)
                    ctx.lineTo(x, yv)
                else if (root.smooth) {
                    var px = (j - 1) * stepX
                    var py = h - Math.min(data[j - 1] / peak, 1) * h * 0.94
                    var cx = (px + x) / 2
                    ctx.bezierCurveTo(cx, py, cx, yv, x, yv)
                } else {
                    ctx.lineTo(x, yv)
                }
            }
            ctx.lineTo(w, h)
            ctx.closePath()
            var gradient = ctx.createLinearGradient(0, 0, 0, h)
            gradient.addColorStop(0, root.fillColor)
            gradient.addColorStop(1, "transparent")
            ctx.fillStyle = gradient
            ctx.fill()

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
            ctx.strokeStyle = root.lineColor
            ctx.lineWidth = 1.75
            ctx.lineJoin = "round"
            ctx.stroke()

            // Leading point: marks "now" without a moving cursor line.
            var lastX = (data.length - 1) * stepX
            var lastY = h - Math.min(data[data.length - 1] / peak, 1) * h * 0.94
            ctx.beginPath()
            ctx.arc(lastX, lastY, 2.4, 0, Math.PI * 2)
            ctx.fillStyle = root.lineColor
            ctx.fill()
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
