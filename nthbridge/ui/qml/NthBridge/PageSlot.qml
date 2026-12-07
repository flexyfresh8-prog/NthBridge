import QtQuick
import NthBridge

/*
  Fade-and-rise wrapper for a page.

  StackLayout hides a page the instant the index changes, so a cross-fade
  would never be seen; what matters is the entrance. Each time the slot
  becomes visible its content fades in and lifts 10 px, which makes navigation
  feel continuous without keeping two pages alive at once.

  Only opacity and a transform are animated, so switching pages never
  allocates a layer or forces a repaint of the offscreen scene.
*/
Item {
    id: root

    default property alias content: holder.data

    Item {
        id: holder
        anchors.fill: parent
        clip: true
        opacity: 0
        transform: Translate { id: shift }

        function reveal() {
            opacity = 0
            shift.y = 10
            fade.restart()
            rise.restart()
        }

        NumberAnimation {
            id: fade
            target: holder
            property: "opacity"
            from: 0
            to: 1
            duration: Theme.durBase
            easing.type: Easing.OutCubic
        }

        NumberAnimation {
            id: rise
            target: shift
            property: "y"
            from: 10
            to: 0
            duration: Theme.durSlow
            easing.type: Easing.OutCubic
        }

        Component.onCompleted: reveal()
    }

    onVisibleChanged: {
        if (visible)
            holder.reveal()
    }
}
