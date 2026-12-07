import QtQuick
import NthBridge

/* Label + description on the left, one control on the right. */
Item {
    id: root

    property string label: ""
    property string description: ""
    default property alias control: slot.data

    implicitHeight: Math.max(info.implicitHeight, slot.childrenRect.height) + Theme.space2

    Column {
        id: info
        anchors.left: parent.left
        anchors.right: slot.left
        anchors.rightMargin: Theme.space4
        anchors.verticalCenter: parent.verticalCenter
        spacing: 2

        Text {
            text: root.label
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsBody
            width: parent.width
            elide: Text.ElideRight
        }
        Text {
            text: root.description
            visible: root.description.length > 0
            color: Theme.textFaint
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsCaption
            width: parent.width
            wrapMode: Text.WordWrap
            lineHeight: 1.2
        }
    }

    Row {
        id: slot
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.space2
    }
}
