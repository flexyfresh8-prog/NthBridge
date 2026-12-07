import QtQuick
import NthBridge

/*
  Navigation rail. Collapses away in minimal and overlay modes.

  The selection indicator is a single element that slides between rows rather
  than one rectangle per row fading in and out: one animated property, and the
  eye can follow where the selection went.
*/
Item {
    id: root

    property string current: "dashboard"
    property bool forwarding: false

    signal navigate(string target)

    readonly property var items: [
        { key: "dashboard", label: "Dashboard", glyph: "◉" },
        { key: "settings",  label: "Settings",  glyph: "◈" },
        { key: "diagnostics", label: "Diagnostics", glyph: "◇" }
    ]

    function itemHeight() { return 38 }

    // Scrim: the rail sits over the brightest part of the backdrop, so it
    // gets its own darkening layer. A gradient rather than a flat panel keeps
    // the sidebar reading as part of the window, not a box in it.
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, 0.34) }
            GradientStop { position: 0.72; color: Qt.rgba(0, 0, 0, 0.18) }
            GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0.06) }
        }
    }

    function offsetFor(key) {
        for (var i = 0; i < items.length; i++)
            if (items[i].key === key)
                return i * itemHeight()
        return 0
    }

    Column {
        anchors.fill: parent
        anchors.margins: Theme.space3
        spacing: Theme.space1

        Item { width: 1; height: Theme.space2 }

        // Sliding selection pill + its left glow bar.
        Item {
            width: parent.width
            height: root.items.length * root.itemHeight()

            Rectangle {
                id: selection
                width: parent.width
                height: root.itemHeight() - 2
                y: root.offsetFor(root.current)
                radius: Theme.radiusS
                opacity: 0.9
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.26) }
                    GradientStop { position: 0.65; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.10) }
                    GradientStop { position: 1.0; color: "transparent" }
                }
                Behavior on y {
                    NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic }
                }
            }

            Repeater {
                model: root.items
                delegate: Item {
                    width: parent.width
                    height: root.itemHeight()
                    y: index * root.itemHeight()

                    readonly property bool selected: root.current === modelData.key

                    Rectangle {
                        id: rowBg
                        anchors.fill: parent
                        anchors.topMargin: 1
                        anchors.bottomMargin: 1
                        radius: Theme.radiusS
                        color: navMouse.containsMouse && !parent.selected ? Qt.rgba(1, 1, 1, 0.045) : "transparent"
                        Behavior on color { ColorAnimation { duration: Theme.durFast } }

                        Rectangle {
                            // Vertical accent bar: only the selected row shows it.
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            width: 2
                            height: 18
                            radius: 1
                            color: Theme.accent
                            opacity: parent.parent.selected ? 1 : 0
                            scale: parent.parent.selected ? 1 : 0.4
                            Behavior on opacity { NumberAnimation { duration: Theme.durFast } }
                            Behavior on scale {
                                NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutBack }
                            }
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
                            scale: navMouse.containsMouse ? 1.15 : 1.0
                            Behavior on scale {
                                NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic }
                            }
                            Behavior on color { ColorAnimation { duration: Theme.durFast } }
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
        }

        Item { width: 1; height: Theme.space4 }

        Rectangle {
            width: parent.width
            height: 1
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.35) }
                GradientStop { position: 1.0; color: "transparent" }
            }
        }

        Item { width: 1; height: Theme.space3 }

        // Forwarding summary, always visible so the rail carries state.
        Column {
            width: parent.width
            spacing: 6

            Row {
                spacing: 6
                Rectangle {
                    width: 6
                    height: 6
                    radius: 3
                    anchors.verticalCenter: parent.verticalCenter
                    color: root.forwarding ? Theme.accent : Theme.textFaint
                }
                Text {
                    text: root.forwarding ? "FORWARDING" : "NOT FORWARDING"
                    color: root.forwarding ? Theme.accent : Theme.textFaint
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsMicro
                    font.letterSpacing: 1.0
                }
            }

            // Flow meter: bars rise and fall while reports are moving. Purely
            // decorative, so it is driven by one looping timer-free animation
            // per bar and stops the instant forwarding does.
            Row {
                spacing: 3
                height: 14
                visible: root.forwarding
                Repeater {
                    model: 7
                    delegate: Rectangle {
                        width: 3
                        radius: 1.5
                        anchors.bottom: parent.bottom
                        color: Theme.accent
                        opacity: 0.55 + index * 0.05
                        height: 4
                        SequentialAnimation on height {
                            running: root.forwarding
                            loops: Animation.Infinite
                            PauseAnimation { duration: index * 110 }
                            NumberAnimation { from: 3; to: 13; duration: 420; easing.type: Easing.InOutSine }
                            NumberAnimation { from: 13; to: 3; duration: 420; easing.type: Easing.InOutSine }
                            PauseAnimation { duration: (6 - index) * 110 }
                        }
                    }
                }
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
