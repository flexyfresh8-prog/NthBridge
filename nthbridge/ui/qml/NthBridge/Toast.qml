import QtQuick
import NthBridge

/* Transient message, bottom-centre, auto-dismissing. */
Item {
    id: root

    property string message: ""
    property string severity: "info"
    property bool shown: false

    readonly property color tone: severity === "error" ? Theme.bad
                            : severity === "warn" ? Theme.warn
                            : Theme.accent

    width: parent ? parent.width : 0
    height: 44
    visible: opacity > 0
    opacity: shown ? 1 : 0
    y: shown ? 0 : 8

    Behavior on opacity { NumberAnimation { duration: Theme.durBase } }
    Behavior on y { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }

    Rectangle {
        anchors.centerIn: parent
        width: Math.min(textItem.implicitWidth + 34, root.width - 48)
        height: 38
        radius: Theme.radiusS
        border.width: 1
        border.color: Qt.rgba(root.tone.r, root.tone.g, root.tone.b, 0.50)
        scale: root.shown ? 1.0 : 0.96
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(root.tone.r, root.tone.g, root.tone.b, 0.18) }
            GradientStop { position: 1.0; color: Theme.raised }
        }
        Behavior on scale { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutBack } }

        Row {
            anchors.centerIn: parent
            spacing: 8
            Rectangle {
                width: 6
                height: 6
                radius: 3
                color: root.tone
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                id: textItem
                text: root.message
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fsBody
                elide: Text.ElideRight
                width: Math.min(implicitWidth, root.width - 90)
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }

    Timer {
        id: dismiss
        interval: 3200
        onTriggered: root.shown = false
    }

    function show(text, level) {
        message = text
        severity = level || "info"
        shown = true
        dismiss.restart()
    }
}
