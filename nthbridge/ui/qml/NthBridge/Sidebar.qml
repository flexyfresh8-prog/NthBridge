import QtQuick
import NthBridge

/* Navigation rail. Collapses away in minimal and overlay modes. */
Item {
    id: root

    property string current: "dashboard"
    property bool forwarding: false

    signal navigate(string target)

    Column {
        anchors.fill: parent
        anchors.margins: Theme.space3
        spacing: Theme.space1

        Item { width: 1; height: Theme.space2 }

        Repeater {
            model: [
                { key: "dashboard", label: "Dashboard", glyph: "◉" },
                { key: "settings",  label: "Settings",  glyph: "◈" },
                { key: "diagnostics", label: "Diagnostics", glyph: "◇" }
            ]
            delegate: Item {
                width: parent.width
                height: 36

                readonly property bool selected: root.current === modelData.key

                Rectangle {
                    anchors.fill: parent
                    radius: Theme.radiusS
                    color: parent.selected ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.12) : (navMouse.containsMouse ? Qt.rgba(1, 1, 1, 0.04) : "transparent")
                    Behavior on color { ColorAnimation { duration: Theme.durFast } }

                    Rectangle {
                        anchors.left: parent.left
                        anchors.verticalCenter: parent.verticalCenter
                        width: 2
                        height: 16
                        radius: 1
                        color: Theme.accent
                        opacity: parent.parent.selected ? 1 : 0
                        Behavior on opacity { NumberAnimation { duration: Theme.durFast } }
                    }
                }

                Row {
                    anchors.left: parent.left
                    anchors.leftMargin: Theme.space3
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.space3

                    Text {
                        text: modelData.glyph
                        color: parent.parent.selected ? Theme.accent : Theme.textFaint
                        font.pixelSize: 13
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Text {
                        text: modelData.label
                        color: parent.parent.selected ? Theme.text : Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsBody
                        font.weight: parent.parent.selected ? Font.Medium : Font.Normal
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }

                MouseArea {
                    id: navMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.navigate(modelData.key)
                }
            }
        }

        Item { width: 1; height: Theme.space4 }

        Rectangle {
            width: parent.width
            height: 1
            color: Theme.stroke
        }

        Item { width: 1; height: Theme.space3 }

        // Forwarding summary, always visible so the rail carries state.
        Column {
            width: parent.width
            spacing: 4
            Text {
                text: root.forwarding ? "FORWARDING" : "NOT FORWARDING"
                color: root.forwarding ? Theme.accent : Theme.textFaint
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fsMicro
                font.letterSpacing: 1.0
            }
            Text {
                width: parent.width
                text: root.forwarding
                      ? "Laptop input is being sent to the paired iPad."
                      : "Local input is untouched."
                color: Theme.textFaint
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fsMicro
                wrapMode: Text.WordWrap
                lineHeight: 1.3
            }
        }
    }
}
