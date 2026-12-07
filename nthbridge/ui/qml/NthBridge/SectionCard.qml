import QtQuick
import NthBridge

/*
  A titled panel. Content goes into the default property.

  The face is a vertical gradient rather than a flat fill, with a one-pixel
  accent hairline along the top edge. Hover lifts the border and the hairline
  together, which is enough to read as interactive without a shadow: shadows
  are the one thing that would cost a real repaint on every frame.
*/
Item {
    id: root

    property string title: ""
    property string subtitle: ""
    property string trailing: ""
    // Set while the panel is doing something continuous (forwarding): the
    // outline breathes so the page has one live element instead of many.
    property bool live: false
    default property alias content: body.data

    implicitHeight: column.implicitHeight + Theme.space4 * 2

    readonly property bool hovered: hover.hovered

    HoverHandler { id: hover }

    Rectangle {
        id: face
        anchors.fill: parent
        radius: Theme.radiusL
        border.width: 1
        border.color: root.hovered ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.34)
                                   : Theme.stroke
        gradient: Gradient {
            GradientStop {
                position: 0.0
                color: root.hovered ? Theme.mix(Theme.cardTop, Theme.accent, 0.06) : Theme.cardTop
            }
            GradientStop { position: 0.55; color: Theme.card }
            GradientStop { position: 1.0; color: Theme.mix(Theme.card, Theme.sunken, 0.35) }
        }

        Behavior on border.color { ColorAnimation { duration: Theme.durBase } }
    }

    // Live outline: a second 1 px ring that pulses only when the card's work
    // is actually running. Opacity only, so it costs nothing to keep alive.
    Rectangle {
        anchors.fill: parent
        radius: Theme.radiusL
        color: "transparent"
        border.width: 1
        border.color: Theme.accent
        visible: root.live
        opacity: 0
        SequentialAnimation on opacity {
            running: root.live
            loops: Animation.Infinite
            NumberAnimation { from: 0.55; to: 0.18; duration: 1500; easing.type: Easing.InOutSine }
            NumberAnimation { from: 0.18; to: 0.55; duration: 1500; easing.type: Easing.InOutSine }
        }
    }

    // Top hairline: reads as light catching the edge of the panel.
    Rectangle {
        anchors.top: parent.top
        anchors.topMargin: 1
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: Theme.radiusL
        anchors.rightMargin: Theme.radiusL
        height: 1
        opacity: root.hovered ? 0.9 : 0.45
        Behavior on opacity { NumberAnimation { duration: Theme.durBase } }
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 0.3; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.45) }
            GradientStop { position: 0.7; color: Qt.rgba(1, 1, 1, 0.10) }
            GradientStop { position: 1.0; color: "transparent" }
        }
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
