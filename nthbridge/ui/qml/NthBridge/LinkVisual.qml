import QtQuick
import NthBridge

/*
  Laptop -> iPad link diagram.

  The animation is decorative and driven by a Timer, so it costs nothing when
  the window is hidden and it stops the moment forwarding stops. It reflects
  real state: the dots only travel when a link is actually up, and their speed
  tracks the negotiated connection interval.
*/
Item {
    id: root

    property bool connected: false
    property bool forwarding: false
    property string peerName: "iPad"
    property real intervalMs: 0
    property bool encrypted: false

    implicitHeight: 158
    implicitWidth: 340

    // The diagram is drawn at a fixed design width and scaled down as a whole,
    // so a narrow card shrinks it proportionally instead of clipping a device.
    readonly property real stageWidth: 300
    // Scale up a little in wide cards, down in narrow ones.
    readonly property real scaleFactor: Math.min(1.2, width / stageWidth)

    readonly property color activeColor: forwarding ? Theme.accent : Theme.good
    readonly property real flowDuration: {
        if (!connected)
            return 2600
        // Shorter interval -> visibly faster flow. Clamped so the animation
        // stays readable instead of turning into a blur.
        var base = Math.max(400, Math.min(2400, (intervalMs > 0 ? intervalMs : 15) * 90))
        return forwarding ? base : base * 1.8
    }

    Item {
        id: stage
        width: root.stageWidth
        height: root.height
        anchors.horizontalCenter: parent.horizontalCenter
        transform: Scale {
            origin.x: stage.width / 2
            origin.y: stage.height / 2
            xScale: root.scaleFactor
            yScale: root.scaleFactor
        }

    // Laptop
    Item {
        id: laptop
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        width: 120
        height: 92

        Rectangle {
            id: screen
            width: 92
            height: 60
            radius: 7
            anchors.horizontalCenter: parent.horizontalCenter
            color: Theme.raised
            border.width: 1
            border.color: root.connected ? Theme.strokeBright : Theme.stroke

            Rectangle {
                anchors.fill: parent
                anchors.margins: 6
                radius: 4
                color: Theme.sunken

                Rectangle {
                    anchors.centerIn: parent
                    width: parent.width * 0.62
                    height: 3
                    radius: 1.5
                    color: Theme.strokeBright
                }
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.top: parent.top
                    anchors.topMargin: parent.height * 0.24
                    width: parent.width * 0.4
                    height: 3
                    radius: 1.5
                    color: Theme.stroke
                }
            }

            // Keyboard glow when forwarding
            Rectangle {
                anchors.fill: parent
                radius: 7
                color: Theme.accentGlow
                opacity: root.forwarding ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.durSlow } }
            }
        }

        Rectangle {
            anchors.top: screen.bottom
            anchors.topMargin: 2
            anchors.horizontalCenter: parent.horizontalCenter
            width: 114
            height: 7
            radius: 4
            color: Theme.strokeBright
        }

        Text {
            anchors.top: screen.bottom
            anchors.topMargin: 14
            anchors.horizontalCenter: parent.horizontalCenter
            text: "THIS LAPTOP"
            color: Theme.textFaint
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsMicro
            font.letterSpacing: 1.1
        }
    }

    // Link
    Item {
        id: link
        anchors.left: laptop.right
        anchors.right: tablet.left
        anchors.verticalCenter: parent.verticalCenter
        height: 40

        // Glow under the track: a wide, low-alpha rule instead of a blur
        // effect, so an idle link still reads as warm.
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            anchors.horizontalCenter: parent.horizontalCenter
            width: parent.width
            height: 10
            radius: 5
            opacity: root.connected ? 0.5 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.durSlow } }
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: "transparent" }
                GradientStop { position: 0.5; color: Qt.rgba(root.activeColor.r, root.activeColor.g, root.activeColor.b, 0.22) }
                GradientStop { position: 1.0; color: "transparent" }
            }
        }

        // Track
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width
            height: root.connected ? 1.5 : 1
            color: root.connected ? Qt.rgba(root.activeColor.r, root.activeColor.g, root.activeColor.b, 0.5) : Theme.stroke
            Behavior on color { ColorAnimation { duration: Theme.durBase } }
        }

        Repeater {
            model: 3
            delegate: Item {
                id: packet
                width: 15
                height: 15
                y: link.height / 2 - 7.5
                opacity: 0

                Rectangle {
                    anchors.centerIn: parent
                    width: 15
                    height: 15
                    radius: 7.5
                    color: Qt.rgba(root.activeColor.r, root.activeColor.g, root.activeColor.b, 0.20)
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: 6
                    height: 6
                    radius: 3
                    color: root.activeColor
                    border.width: 1
                    border.color: Qt.rgba(1, 1, 1, 0.5)
                }

                // Staggered so three packets are always in flight instead of
                // overlapping into a single dot.
                SequentialAnimation on x {
                    running: root.connected
                    loops: Animation.Infinite
                    PauseAnimation { duration: index * (root.flowDuration / 3) }
                    NumberAnimation {
                        from: -14
                        to: link.width + 14
                        duration: root.flowDuration
                        easing.type: Easing.InOutSine
                    }
                }

                SequentialAnimation on opacity {
                    running: root.connected
                    loops: Animation.Infinite
                    PauseAnimation { duration: index * (root.flowDuration / 3) }
                    NumberAnimation { from: 0; to: 1.0; duration: 220 }
                    PauseAnimation { duration: root.flowDuration * 0.45 }
                    NumberAnimation { from: 1.0; to: 0; duration: 260 }
                    PauseAnimation { duration: root.flowDuration * 0.35 }
                }
            }
        }

        // Encryption lock sits on the midpoint when the link is secured.
        Rectangle {
            anchors.centerIn: parent
            width: 26
            height: 18
            radius: 6
            visible: root.connected
            color: Theme.surface
            border.width: 1
            border.color: root.encrypted ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.55) : Theme.strokeBright
            Behavior on border.color { ColorAnimation { duration: Theme.durBase } }

            Text {
                anchors.centerIn: parent
                text: root.encrypted ? "AES" : "—"
                color: root.encrypted ? Theme.good : Theme.textFaint
                font.family: Theme.monoFamily
                font.pixelSize: 9
                font.weight: Font.DemiBold
            }
        }
    }

    // iPad
    Item {
        id: tablet
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: 96
        height: 132

        Rectangle {
            id: body
            anchors.fill: parent
            radius: 12
            color: Theme.raised
            border.width: 1
            border.color: root.forwarding
                          ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.65)
                          : (root.connected ? Theme.strokeBright : Theme.stroke)
            Behavior on border.color { ColorAnimation { duration: Theme.durBase } }

            Rectangle {
                anchors.fill: parent
                anchors.margins: 7
                radius: 6
                color: Theme.sunken

                Column {
                    anchors.centerIn: parent
                    spacing: 3
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: root.connected ? root.peerName : "no device"
                        color: root.connected ? Theme.text : Theme.textFaint
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsCaption
                        elide: Text.ElideRight
                        width: body.width - 26
                        horizontalAlignment: Text.AlignHCenter
                    }
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: root.connected ? (root.forwarding ? "receiving" : "paired") : "waiting"
                        color: root.forwarding ? Theme.accent : Theme.textFaint
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsMicro
                    }
                }
            }

            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 3
                width: 26
                height: 2
                radius: 1
                color: Theme.strokeBright
            }
        }

    }
    }
}
