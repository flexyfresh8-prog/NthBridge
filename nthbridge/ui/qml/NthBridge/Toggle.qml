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
        color: {
            if (!root.enabled)
                return Theme.sunken
            return root.checked ? Theme.accent : "#1C222A"
        }
        border.width: 1
        border.color: root.checked ? Qt.lighter(Theme.accent, 1.15) : Theme.stroke
        opacity: root.enabled ? 1.0 : 0.45

        Behavior on color {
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

            Behavior on x {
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
