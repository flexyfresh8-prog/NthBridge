import QtQuick
import NthBridge

/* A titled panel. Content goes into the default property. */
Item {
    id: root

    property string title: ""
    property string subtitle: ""
    property string trailing: ""
    default property alias content: body.data

    implicitHeight: column.implicitHeight + Theme.space4 * 2

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusL
        color: Theme.card
        border.width: 1
        border.color: Theme.stroke
    }

    Column {
        id: column
        anchors.fill: parent
        anchors.margins: Theme.space4
        spacing: Theme.space3

        Item {
            width: parent.width
            height: Math.max(heading.implicitHeight, trailingLabel.implicitHeight)
            visible: root.title.length > 0

            Column {
                id: heading
                spacing: 2
                Text {
                    text: root.title
                    color: Theme.text
                    font.family: Theme.displayFamily
                    font.pixelSize: Theme.fsTitle
                    font.weight: Font.DemiBold
                }
                Text {
                    text: root.subtitle
                    visible: root.subtitle.length > 0
                    color: Theme.textFaint
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsCaption
                }
            }

            Text {
                id: trailingLabel
                anchors.right: parent.right
                anchors.top: parent.top
                text: root.trailing
                color: Theme.textFaint
                font.family: Theme.monoFamily
                font.pixelSize: Theme.fsCaption
            }
        }

        Column {
            id: body
            width: parent.width
            spacing: Theme.space3
        }
    }
}
