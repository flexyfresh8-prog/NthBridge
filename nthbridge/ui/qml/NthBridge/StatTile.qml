import QtQuick
import NthBridge

/* One live measurement. Missing values render as an em dash, never as 0. */
Item {
    id: root

    property string label: ""
    property string value: "—"
    property string unit: ""
    property string hint: ""
    property color valueColor: Theme.text
    property bool emphasis: false

    implicitHeight: column.implicitHeight + (emphasis ? Theme.space4 * 2 : Theme.space4 * 2)

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusM
        color: root.emphasis ? Theme.raised : "transparent"
        border.width: 1
        border.color: root.emphasis ? Theme.strokeBright : Theme.stroke
    }

    Column {
        id: column
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.margins: Theme.space4
        spacing: 6

        Text {
            text: root.label
            color: Theme.textFaint
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsCaption
            font.letterSpacing: 0.4
            font.capitalization: Font.AllUppercase
            width: parent.width
            elide: Text.ElideRight
            maximumLineCount: 1
        }

        Row {
            spacing: 4
            Text {
                text: root.value
                color: root.valueColor
                font.family: Theme.monoFamily
                font.pixelSize: root.emphasis ? Theme.fsHero : Theme.fsHeading
                font.weight: Font.Medium
            }
            Text {
                text: root.unit
                visible: root.unit.length > 0
                color: Theme.textMuted
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fsCaption
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 5
            }
        }

        Text {
            text: root.hint
            visible: root.hint.length > 0
            color: Theme.textFaint
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsMicro
            width: parent.width
            elide: Text.ElideRight
        }
    }
}
