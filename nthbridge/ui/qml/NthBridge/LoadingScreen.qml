import QtQuick
import QtQuick.Layouts
import NthBridge

Item {
    id: root

    property string engineState: "idle"
    property bool controllerReady: false
    property bool startupFailed: false
    property int elapsedMs: 0
    property bool leaving: false

    visible: true
    opacity: leaving ? 0 : 1

    readonly property real progress: controllerReady || startupFailed
                                    ? 1
                                    : Math.min(0.94, elapsedMs / 6200)

    function stateLabel() {
        if (startupFailed)
            return "RADIO INITIALIZATION NEEDS ATTENTION"
        if (controllerReady)
            return "RADIO ONLINE  /  WAITING FOR IPAD"
        if (engineState === "starting")
            return "STARTING INPUT ENGINE"
        return "OPENING HCI TRANSPORT"
    }

    function dismiss() {
        if (leaving)
            return
        leaving = true
        startupTimer.stop()
        fadeTimer.start()
    }

    Behavior on opacity {
        NumberAnimation {
            duration: 680
            easing.type: Easing.InOutCubic
        }
    }

    Timer {
        id: startupTimer
        interval: 100
        repeat: true
        running: root.visible
        onTriggered: {
            root.elapsedMs += interval
            if (root.elapsedMs >= 1700 && (root.controllerReady || root.startupFailed))
                root.dismiss()
            else if (root.elapsedMs >= 6500)
                root.dismiss()
        }
    }

    Timer {
        id: fadeTimer
        interval: 700
        onTriggered: root.visible = false
    }

    Rectangle {
        anchors.fill: parent
        color: Theme.bgTop
        border.width: 1
        border.color: Theme.strokeBright
    }

    Repeater {
        model: 18
        delegate: Rectangle {
            x: (index + 1) * root.width / 19
            width: 1
            height: root.height
            color: Theme.alpha(Theme.text, 0.035)
        }
    }

    Repeater {
        model: 10
        delegate: Rectangle {
            x: 0
            y: (index + 1) * root.height / 11
            width: root.width
            height: 1
            color: Theme.alpha(Theme.text, 0.035)
        }
    }

    Rectangle {
        id: scanline
        x: 0
        y: -2
        width: root.width
        height: 1
        color: Theme.alpha(Theme.text, 0.42)
        SequentialAnimation on y {
            running: root.visible
            loops: Animation.Infinite
            NumberAnimation {
                from: -2
                to: root.height + 2
                duration: 2600
                easing.type: Easing.Linear
            }
        }
    }

    Text {
        x: 28
        y: 22
        text: "NTHBRIDGE  /  INPUT RELAY"
        color: Theme.text
        font.family: Theme.monoFamily
        font.pixelSize: Theme.fsCaption
        font.letterSpacing: 2.2
    }

    Text {
        anchors.right: parent.right
        anchors.rightMargin: 28
        y: 22
        text: "BOOT SEQUENCE 01"
        color: Theme.textFaint
        font.family: Theme.monoFamily
        font.pixelSize: Theme.fsMicro
        font.letterSpacing: 1
    }

    Item {
        id: emblem
        width: 174
        height: 174
        anchors.horizontalCenter: parent.horizontalCenter
        y: 76

        Repeater {
            model: 3
            delegate: Rectangle {
                id: ring
                width: 78 + index * 22
                height: width
                anchors.centerIn: parent
                radius: width / 2
                color: "transparent"
                border.width: 1
                border.color: Theme.alpha(Theme.text, 0.5 - index * 0.1)
                opacity: 0
                scale: 0.72

                SequentialAnimation {
                    running: root.visible
                    loops: Animation.Infinite
                    PauseAnimation { duration: index * 360 }
                    ParallelAnimation {
                        NumberAnimation {
                            target: ring
                            property: "scale"
                            from: 0.72
                            to: 1.5
                            duration: 1500
                            easing.type: Easing.OutCubic
                        }
                        NumberAnimation {
                            target: ring
                            property: "opacity"
                            from: 0.58
                            to: 0
                            duration: 1500
                            easing.type: Easing.OutCubic
                        }
                    }
                    ScriptAction {
                        script: {
                            ring.scale = 0.72
                            ring.opacity = 0
                        }
                    }
                }
            }
        }

        Rectangle {
            width: 70
            height: 70
            anchors.centerIn: parent
            radius: 14
            color: Theme.surface
            border.width: 1
            border.color: Theme.text
            scale: pulse.pulseScale
            Behavior on scale {
                NumberAnimation { duration: 180; easing.type: Easing.OutCubic }
            }

            Text {
                anchors.centerIn: parent
                text: "N"
                color: Theme.text
                font.family: Theme.displayFamily
                font.pixelSize: 42
                font.weight: Font.Bold
            }
        }

        QtObject {
            id: pulse
            property real pulseScale: 1
            SequentialAnimation on pulseScale {
                running: root.visible
                loops: Animation.Infinite
                NumberAnimation { from: 0.96; to: 1.05; duration: 540; easing.type: Easing.InOutSine }
                NumberAnimation { from: 1.05; to: 0.96; duration: 540; easing.type: Easing.InOutSine }
            }
        }
    }

    Column {
        width: Math.min(parent.width - 60, 520)
        anchors.horizontalCenter: parent.horizontalCenter
        y: 270
        spacing: 8

        Text {
            width: parent.width
            text: "INPUT // RELAY"
            color: Theme.text
            font.family: Theme.displayFamily
            font.pixelSize: 25
            font.weight: Font.DemiBold
            font.letterSpacing: 4
            horizontalAlignment: Text.AlignHCenter
        }

        Text {
            width: parent.width
            text: root.stateLabel()
            color: Theme.textMuted
            font.family: Theme.monoFamily
            font.pixelSize: Theme.fsCaption
            font.letterSpacing: 1.3
            horizontalAlignment: Text.AlignHCenter
        }
    }

    Row {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 374
        spacing: 4

        Repeater {
            model: 28
            delegate: Rectangle {
                width: 4
                height: 4
                radius: 2
                color: Theme.text
                opacity: 0.35
                SequentialAnimation on height {
                    running: root.visible
                    loops: Animation.Infinite
                    PauseAnimation { duration: index * 24 }
                    NumberAnimation { from: 4; to: 15; duration: 230; easing.type: Easing.InOutSine }
                    NumberAnimation { from: 15; to: 4; duration: 230; easing.type: Easing.InOutSine }
                }
                SequentialAnimation on opacity {
                    running: root.visible
                    loops: Animation.Infinite
                    PauseAnimation { duration: index * 24 }
                    NumberAnimation { from: 0.3; to: 0.95; duration: 230; easing.type: Easing.InOutSine }
                    NumberAnimation { from: 0.95; to: 0.3; duration: 230; easing.type: Easing.InOutSine }
                }
            }
        }
    }

    Column {
        width: Math.min(parent.width - 96, 420)
        anchors.horizontalCenter: parent.horizontalCenter
        y: 420
        spacing: 10

        Row {
            width: parent.width

            Text {
                text: "BOOT PROGRESS"
                color: Theme.textFaint
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fsMicro
                font.letterSpacing: 1.1
            }
            Item { width: parent.width - 160; height: 1 }
            Text {
                text: ("00" + Math.round(root.progress * 100)).slice(-3) + "%"
                color: Theme.text
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fsMicro
            }
        }

        Rectangle {
            width: parent.width
            height: 3
            color: Theme.stroke

            Rectangle {
                width: parent.width * root.progress
                height: parent.height
                color: Theme.text
                Behavior on width {
                    NumberAnimation { duration: 220; easing.type: Easing.OutCubic }
                }
            }
        }
    }

    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 22
        text: "HOGP  /  LOW-LATENCY LINK  /  MONOCHROME MODE"
        color: Theme.textFaint
        font.family: Theme.monoFamily
        font.pixelSize: Theme.fsMicro
        font.letterSpacing: 0.8
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
        hoverEnabled: true
    }
}
