import QtQuick
import QtQuick.Controls
import NthBridge

/* Slider styled for the dark surface: visible track, high-contrast handle. */
Slider {
    id: control

    from: 0.2
    to: 3.0
    stepSize: 0.05
    implicitWidth: 200
    implicitHeight: 24

    background: Rectangle {
        x: control.leftPadding
        y: control.topPadding + control.availableHeight / 2 - height / 2
        width: control.availableWidth
        height: 4
        radius: 2
        color: Theme.stroke

        Rectangle {
            width: Math.max(0, control.visualPosition * parent.width)
            height: parent.height
            radius: 2
            color: Theme.accent
        }
    }

    handle: Rectangle {
        x: control.leftPadding + control.visualPosition * (control.availableWidth - width)
        y: control.topPadding + control.availableHeight / 2 - height / 2
        width: 14
        height: 14
        radius: 7
        color: "#FFFFFF"
        border.width: 3
        border.color: Theme.accent

        scale: control.pressed ? 1.15 : 1.0
        Behavior on scale { NumberAnimation { duration: Theme.durFast } }
    }
}
