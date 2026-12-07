import QtQuick
import QtQuick.Controls
import NthBridge

/* Text input with a border that reads against the card surface. */
TextField {
    id: control

    implicitHeight: 30
    color: Theme.text
    placeholderTextColor: Theme.textFaint
    font.family: Theme.monoFamily
    font.pixelSize: Theme.fsCaption
    leftPadding: 10
    rightPadding: 10
    selectByMouse: true

    background: Rectangle {
        radius: Theme.radiusS
        color: Theme.sunken
        border.width: 1
        border.color: control.activeFocus ? Theme.accent : Theme.strokeBright
        Behavior on border.color { ColorAnimation { duration: Theme.durFast } }
    }
}
