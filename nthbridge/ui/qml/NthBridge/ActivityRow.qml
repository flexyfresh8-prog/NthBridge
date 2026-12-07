import QtQuick
import NthBridge

/* Keyboard / mouse activity indicator with a decaying bar. */
Item {
    id: root

    property string iconKind: "keyboard"
    property string label: ""
    property bool active: false
    property bool enabled: true
    property string detail: ""

    implicitHeight: 44

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusS
        color: root.active ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.08) : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.durFast } }
    }

    Row {
        anchors.left: parent.left
        anchors.leftMargin: Theme.space3
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.space3

        // Vector glyphs rather than characters: no dependency on which symbol
        // font the machine happens to have installed.
        Item {
            width: 18
            height: 14
            anchors.verticalCenter: parent.verticalCenter

            Rectangle {
                visible: root.iconKind === "keyboard"
                anchors.fill: parent
                radius: 3
                color: "transparent"
                border.width: 1.2
                border.color: root.active ? Theme.accent : Theme.textFaint

                Row {
                    anchors.centerIn: parent
                    spacing: 1.5
                    Repeater {
                        model: 3
                        delegate: Rectangle {
                            width: 2.4
                            height: 2.4
                            radius: 0.6
                            color: root.active ? Theme.accent : Theme.textFaint
                        }
                    }
                }
            }

            Rectangle {
                visible: root.iconKind === "mouse"
                anchors.fill: parent
                radius: 7
                color: "transparent"
                border.width: 1.2
                border.color: root.active ? Theme.accent : Theme.textFaint

                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.top: parent.top
                    anchors.topMargin: 2
                    width: 1
                    height: 4
                    color: root.active ? Theme.accent : Theme.textFaint
                }
            }
        }

        Column {
            anchors.verticalCenter: parent.verticalCenter
            spacing: 1
            Text {
                text: root.label
                color: root.enabled ? Theme.text : Theme.textFaint
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fsBody
            }
            Text {
                text: root.detail
                color: Theme.textFaint
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fsMicro
                height: 12
            }
        }
    }

    // Activity bar on the right: three segments that light in sequence.
    Row {
        anchors.right: parent.right
        anchors.rightMargin: Theme.space3
        anchors.verticalCenter: parent.verticalCenter
        spacing: 3

        Repeater {
            model: 4
            delegate: Rectangle {
                width: 4
                height: 6 + index * 3
                radius: 1
                anchors.verticalCenter: parent.verticalCenter
                color: root.active ? Theme.accent : Theme.stroke
                opacity: root.active ? (0.45 + index * 0.18) : 0.7
                Behavior on color { ColorAnimation { duration: Theme.durFast } }
            }
        }
    }
}
