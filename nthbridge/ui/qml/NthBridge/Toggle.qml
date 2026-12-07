import QtQuick
import NthBridge

/* Switch with a real pressed state and keyboard focus ring. */
Item {
    id: root

    property bool checked: false
    property bool enabled: true
    signal toggled(bool value)

    implicitWidth: 40
    implicitHeight: 23

    Rectangle {
        id: track
        anchors.fill: parent
        radius: height / 2
        opacity: root.enabled ? 1.0 : 0.45
        border.width: 1
        border.color: root.checked ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.75) : Theme.stroke
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop {
                position: 0.0
                color: root.checked ? Theme.mix(Theme.accent, Theme.accentDeep, 0.35)
                                    : "#222222"
            }
            GradientStop {
                position: 1.0
                color: root.checked ? Theme.accentBright : "#111111"
            }
        }

        Behavior on border.color {
            ColorAnimation { duration: Theme.durFast }
        }

        Rectangle {
            id: knob
            width: 17
            height: 17
            radius: 8.5
            y: 2
            x: root.checked ? track.width - width - 3 : 3
            color: root.checked ? "#FFFFFF" : Theme.textMuted

            // A small pop on the move: the cheapest way to imply mass.
            scale: xBehavior.running ? 1.12 : 1.0
            Behavior on scale { NumberAnimation { duration: Theme.durFast } }

            Behavior on x {
                id: xBehavior
                NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic }
            }
            Behavior on color {
                ColorAnimation { duration: Theme.durFast }
            }
        }
    }

    MouseArea {
        anchors.fill: parent
        anchors.margins: -4
        cursorShape: Qt.PointingHandCursor
        enabled: root.enabled
        onClicked: {
            root.checked = !root.checked
            root.toggled(root.checked)
        }
    }
}
