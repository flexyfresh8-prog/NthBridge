import QtQuick
import NthBridge

/*
  Flat button with four intents and an honest disabled state.

  Motion is limited to three things a person can actually read: the face
  warms on hover, it compresses a few percent on press, and a soft glow fades
  in behind filled buttons. All of it is transform-and-opacity work, so a
  button never costs a layout pass on the forwarding hot path.
*/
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
    readonly property bool lifted: mouse.containsMouse && root.enabled && !root.busy

    // -- glow behind filled buttons ---------------------------------------
    Rectangle {
        anchors.fill: face
        anchors.margins: -3
        radius: Theme.radiusS + 3
        visible: root.filled
        color: "transparent"
        border.width: 1
        border.color: Qt.rgba(root.accentColor.r, root.accentColor.g, root.accentColor.b, 0.5)
        opacity: root.lifted ? 0.9 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
    }

    Rectangle {
        id: face
        anchors.fill: parent
        radius: Theme.radiusS
        scale: mouse.pressed && root.enabled ? 0.97 : 1.0
        border.width: root.filled || root.variant === "ghost" ? 0 : 1
        border.color: root.variant === "danger" ? Qt.rgba(Theme.bad.r, Theme.bad.g, Theme.bad.b, 0.5) : Theme.strokeBright

        gradient: root.filled
                  ? filledGradient
                  : null
        color: root.filled ? "transparent" : (root.variant === "ghost"
                                               ? (mouse.containsMouse ? Qt.rgba(1, 1, 1, 0.05) : "transparent")
                                               : (mouse.containsMouse ? Theme.raised : Theme.surface))

        Gradient {
            id: filledGradient
            GradientStop {
                position: 0.0
                color: root.enabled ? (root.lifted ? Qt.lighter(root.accentColor, 1.12) : root.accentColor)
                                    : Theme.sunken
            }
            GradientStop {
                position: 1.0
                color: root.enabled ? Theme.mix(root.accentColor, Theme.accentDeep, 0.45) : Theme.sunken
            }
        }

        Behavior on color { ColorAnimation { duration: Theme.durFast } }
        Behavior on scale { NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic } }

        // Press flash: a brief wash of light so a click feels acknowledged
        // even when the action behind it is asynchronous.
        Rectangle {
            id: flash
            anchors.fill: parent
            radius: face.radius
            color: "#FFFFFF"
            opacity: 0
            Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutQuad } }

            Connections {
                target: mouse
                function onPressed() { if (root.enabled) flash.opacity = 0.16 }
                function onReleased() { flash.opacity = 0 }
                function onCanceled() { flash.opacity = 0 }
            }
        }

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
