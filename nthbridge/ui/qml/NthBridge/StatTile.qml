import QtQuick
import NthBridge

/*
  One live measurement. Missing values render as an em dash, never as 0.

  Emphasis tiles carry the gradient face; plain tiles stay unboxed so a grid
  of them reads as one block. The value colour is animated, so a number that
  crosses a threshold (or starts arriving) warms up instead of snapping.
*/
Item {
    id: root

    property string label: ""
    property string value: "—"
    property string unit: ""
    property string hint: ""
    property color valueColor: Theme.text
    property bool emphasis: false

    implicitHeight: column.implicitHeight + (emphasis ? Theme.space4 * 2 : Theme.space4 * 2)

    readonly property bool hovered: hover.hovered

    HoverHandler { id: hover }

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusM
        visible: root.emphasis
        border.width: 1
        border.color: root.hovered ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.32) : Theme.strokeBright
        gradient: Gradient {
            GradientStop {
                position: 0.0
                color: root.hovered ? Theme.mix(Theme.raised, Theme.accent, 0.08) : Theme.cardTop
            }
            GradientStop { position: 1.0; color: Theme.mix(Theme.raised, Theme.sunken, 0.45) }
        }
        Behavior on border.color { ColorAnimation { duration: Theme.durBase } }
    }

    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusM
        visible: !root.emphasis
        border.width: 1
        border.color: root.hovered ? Theme.strokeBright : Theme.stroke
        color: root.hovered ? Qt.rgba(1, 1, 1, 0.02) : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.durBase } }
        Behavior on border.color { ColorAnimation { duration: Theme.durBase } }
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
                Behavior on color { ColorAnimation { duration: Theme.durSlow } }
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
