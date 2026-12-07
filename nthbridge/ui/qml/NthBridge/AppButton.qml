import QtQuick
import NthBridge

/* Flat button with three intents and a honest disabled state. */
Item {
    id: root

    property string text: ""
    property string variant: "secondary"   // primary | secondary | danger | ghost
    property bool enabled: true
    property bool busy: false
    property int horizontalPadding: 18

    signal clicked()

    implicitWidth: Math.max(label.implicitWidth + horizontalPadding * 2, 84)
    implicitHeight: 36
    opacity: enabled ? 1.0 : 0.45

    readonly property color accentColor: {
        if (variant === "primary") return Theme.accent
        if (variant === "danger") return Theme.bad
        return Theme.strokeBright
    }
    readonly property bool filled: variant === "primary" || variant === "danger"

    Rectangle {
        id: face
        anchors.fill: parent
        radius: Theme.radiusS
        color: {
            if (root.filled) {
                if (!root.enabled) return Theme.sunken
                return mouse.pressed ? Qt.darker(root.accentColor, 1.18) : root.accentColor
            }
            if (root.variant === "ghost") {
                return mouse.containsMouse ? Qt.rgba(1, 1, 1, 0.04) : "transparent"
            }
            return mouse.containsMouse ? Theme.raised : Theme.surface
        }
        border.width: root.filled || root.variant === "ghost" ? 0 : 1
        border.color: root.variant === "danger" ? Qt.rgba(Theme.bad.r, Theme.bad.g, Theme.bad.b, 0.5) : Theme.strokeBright

        Behavior on color { ColorAnimation { duration: Theme.durFast } }

        Row {
            anchors.centerIn: parent
            spacing: 7

            Item {
                width: 12
                height: 12
                visible: root.busy
                anchors.verticalCenter: parent.verticalCenter
                Rectangle {
                    anchors.fill: parent
                    radius: 6
                    color: "transparent"
                    border.width: 1.5
                    border.color: root.filled ? "#FFFFFF" : Theme.accent
                    // A full ring rotating at 12 px reads as a spinner; anything
                    // fancier is invisible at this size.
                    RotationAnimation on rotation {
                        running: root.busy
                        loops: Animation.Infinite
                        from: 0
                        to: 360
                        duration: 700
                    }
                }
            }

            Text {
                id: label
                text: root.text
                color: root.filled ? "#FFFFFF" : (root.variant === "danger" ? Theme.bad : Theme.text)
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fsBody
                font.weight: Font.Medium
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: root.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        enabled: root.enabled && !root.busy
        onClicked: root.clicked()
    }
}
