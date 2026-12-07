import QtQuick
import NthBridge

/* Status chip: a coloured dot and a short label on a tinted capsule. */
Item {
    id: root

    property string label: ""
    property color tone: Theme.textMuted
    property bool pulsing: false
    property bool compact: false

    implicitWidth: row.implicitWidth + (compact ? 14 : 20)
    implicitHeight: compact ? 20 : 24

    Rectangle {
        anchors.fill: parent
        radius: height / 2
        border.width: 1
        border.color: Qt.rgba(root.tone.r, root.tone.g, root.tone.b, 0.32)
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Qt.rgba(root.tone.r, root.tone.g, root.tone.b, 0.20) }
            GradientStop { position: 1.0; color: Qt.rgba(root.tone.r, root.tone.g, root.tone.b, 0.06) }
        }
        Behavior on border.color { ColorAnimation { duration: Theme.durBase } }
    }

    Row {
        id: row
        anchors.centerIn: parent
        spacing: 6

        Item {
            width: 7
            height: 7
            anchors.verticalCenter: parent.verticalCenter

            Rectangle {
                id: dot
                anchors.centerIn: parent
                width: 7
                height: 7
                radius: 3.5
                color: root.tone
            }

            Rectangle {
                anchors.centerIn: parent
                width: 7
                height: 7
                radius: 3.5
                color: "transparent"
                border.width: 1
                border.color: root.tone
                visible: root.pulsing
                SequentialAnimation on scale {
                    running: root.pulsing
                    loops: Animation.Infinite
                    NumberAnimation { from: 1.0; to: 2.6; duration: 1400; easing.type: Easing.OutQuad }
                }
                SequentialAnimation on opacity {
                    running: root.pulsing
                    loops: Animation.Infinite
                    NumberAnimation { from: 0.7; to: 0.0; duration: 1400; easing.type: Easing.OutQuad }
                }
            }
        }

        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: root.label
            color: root.tone
            font.family: Theme.fontFamily
            font.pixelSize: root.compact ? Theme.fsMicro : Theme.fsCaption
            font.weight: Font.Medium
            font.letterSpacing: 0.4
        }
    }
}
