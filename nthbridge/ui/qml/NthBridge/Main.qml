import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import NthBridge

/*
  Application shell: custom chrome (no native title bar), sidebar navigation,
  page stack, toast layer, and the three presentation modes.

  Nothing here can block the engine: all state arrives as immutable snapshots
  through Bridge, and every engine call is asynchronous.
*/
Window {
    id: window

    property var bridge

    width: 1200
    height: 800
    minimumWidth: 480
    minimumHeight: 300
    visible: true
    color: "transparent"
    title: "NthBridge"
    flags: Qt.Window | Qt.FramelessWindowHint

    property string page: "dashboard"
    property string mode: "full"
    property var snap: ({})
    property var settings: ({})
    property bool busy: false

    readonly property bool connected: snap.link !== undefined && snap.link.connected === true
    readonly property bool forwarding: snap.forwarding === true
    readonly property string status: snap.status || "idle"

    function statusTone() {
        if (status === "error") return Theme.bad
        if (status === "forwarding") return Theme.accent
        if (status === "connected") return Theme.good
        if (status === "advertising") return Theme.warn
        return Theme.textFaint
    }

    function statusLabel() {
        switch (status) {
        case "advertising": return "Advertising"
        case "connected": return "Connected"
        case "forwarding": return "Forwarding"
        case "error": return "Error"
        default: return "Idle"
        }
    }

    Component.onCompleted: {
        if (bridge) {
            snap = bridge.snapshot
            settings = bridge.settings
            mode = bridge.mode
        }
    }

    Connections {
        // Guards the one-frame window where the C++ side has not attached the
        // bridge yet; a null target simply means "nothing to listen to".
        target: window.bridge ? window.bridge : null
        ignoreUnknownSignals: true

        function onSnapshotChanged() { window.snap = window.bridge.snapshot }
        function onSettingsChanged() { window.settings = window.bridge.settings }
        function onModeChanged() { window.mode = window.bridge.mode }
        function onToast(message, severity) { toast.show(message, severity) }
        function onForwardingChanged() { window.busy = false }
        function onEngineStateChanged(state) {
            if (state === "failed")
                toast.show("Engine failed to start — see Diagnostics", "error")
        }
    }

    // -- frame -------------------------------------------------------------

    Rectangle {
        id: frame
        anchors.fill: parent
        radius: window.mode === "overlay" ? Theme.radiusM : Theme.radiusL
        color: Theme.bg
        border.width: 1
        border.color: window.mode === "overlay" ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.35) : Theme.stroke

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            // ---- title bar ----
            Item {
                id: titleBar
                Layout.fillWidth: true
                Layout.preferredHeight: window.mode === "overlay" ? 30 : 46

                MouseArea {
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton
                    onPressed: window.startSystemMove()
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: Theme.space4
                    anchors.rightMargin: Theme.space3
                    spacing: Theme.space3

                    Text {
                        text: "NthBridge"
                        color: Theme.text
                        font.family: Theme.displayFamily
                        font.pixelSize: window.mode === "overlay" ? Theme.fsLabel : Theme.fsTitle
                        font.weight: Font.DemiBold
                        font.letterSpacing: 0.2
                    }

                    Rectangle {
                        Layout.preferredWidth: 1
                        Layout.preferredHeight: 14
                        color: Theme.stroke
                        visible: window.mode !== "overlay"
                    }

                    Pill {
                        visible: window.mode !== "overlay"
                        compact: true
                        label: window.statusLabel()
                        tone: window.statusTone()
                        pulsing: window.status === "advertising" || window.status === "forwarding"
                    }

                    Item { Layout.fillWidth: true }

                    Text {
                        visible: window.mode === "overlay"
                        text: window.forwarding
                              ? (window.snap.processing && window.snap.processing.median !== null
                                 ? (window.snap.processing.median).toFixed(2) + " ms · "
                                   + (window.snap.reportRate || 0).toFixed(0) + " Hz"
                                 : (window.snap.reportRate || 0).toFixed(0) + " Hz")
                              : "stopped"
                        color: window.forwarding ? Theme.accent : Theme.textFaint
                        font.family: Theme.monoFamily
                        font.pixelSize: Theme.fsCaption
                    }

                    AppButton {
                        visible: window.mode !== "overlay"
                        text: window.mode === "minimal" ? "Expand" : "Overlay"
                        variant: "ghost"
                        implicitHeight: 26
                        horizontalPadding: 10
                        onClicked: {
                            var next = window.mode === "minimal" ? "full" : (window.mode === "full" ? "minimal" : "full")
                            window.bridge.setMode(next)
                        }
                    }

                    AppButton {
                        text: window.mode === "overlay" ? "Full" : "—"
                        variant: "ghost"
                        implicitHeight: 26
                        implicitWidth: 34
                        horizontalPadding: 6
                        onClicked: {
                            if (window.mode === "overlay")
                                window.bridge.setMode("full")
                            else
                                window.showMinimized()
                        }
                    }

                    AppButton {
                        text: "✕"
                        variant: "ghost"
                        implicitHeight: 26
                        implicitWidth: 34
                        horizontalPadding: 6
                        onClicked: window.close()
                    }
                }

                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: 1
                    color: Theme.stroke
                    visible: window.mode !== "overlay"
                }
            }

            // ---- body ----
            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 0
                visible: window.mode !== "overlay"

                Sidebar {
                    Layout.preferredWidth: 218
                    Layout.fillHeight: true
                    visible: window.mode === "full"
                    current: window.page
                    forwarding: window.forwarding
                    onNavigate: function (target) { window.page = target }
                }

                Rectangle {
                    Layout.preferredWidth: 1
                    Layout.fillHeight: true
                    color: Theme.stroke
                    visible: window.mode === "full"
                }

                StackLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    currentIndex: window.page === "dashboard" ? 0 : (window.page === "settings" ? 1 : 2)

                    Dashboard {
                        bridge: window.bridge
                        snap: window.snap
                        minimal: window.mode === "minimal"
                        onOpenSettings: window.page = "settings"
                        onToggleForwarding: window.toggleForwarding()
                    }

                    SettingsPage {
                        bridge: window.bridge
                        settings: window.settings
                        snap: window.snap
                        compact: window.mode === "minimal"
                    }

                    DiagnosticsPage {
                        bridge: window.bridge
                        snap: window.snap
                    }
                }
            }

            // ---- overlay body ----
            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: window.mode === "overlay"

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Theme.space3
                    spacing: 6

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme.space3

                        StatTile {
                            Layout.fillWidth: true
                            label: "P95"
                            value: window.snap.processing && window.snap.processing.p95 !== null ? (window.snap.processing.p95).toFixed(2) : "—"
                            unit: "ms"
                            valueColor: Theme.accent
                            emphasis: true
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "Reports"
                            value: (window.snap.reportRate || 0).toFixed(0)
                            unit: "Hz"
                            emphasis: true
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "Interval"
                            value: window.snap.link && window.snap.link.intervalMs !== null ? (window.snap.link.intervalMs).toFixed(1) : "—"
                            unit: "ms"
                            emphasis: true
                        }
                    }

                    Item { Layout.fillHeight: true }
                }
            }
        }

        // Resize handles: 6 px, only in windowed modes.
        Repeater {
            model: [
                { e: Qt.LeftEdge,  c: Qt.SizeHorCursor, x: 0, y: 0, w: 6, h: window.height },
                { e: Qt.RightEdge, c: Qt.SizeHorCursor, x: window.width - 6, y: 0, w: 6, h: window.height },
                { e: Qt.TopEdge,   c: Qt.SizeVerCursor, x: 0, y: 0, w: window.width, h: 6 },
                { e: Qt.BottomEdge, c: Qt.SizeVerCursor, x: 0, y: window.height - 6, w: window.width, h: 6 }
            ]
            delegate: MouseArea {
                x: modelData.x
                y: modelData.y
                width: modelData.w
                height: modelData.h
                cursorShape: modelData.c
                onPressed: window.startSystemResize(modelData.e)
            }
        }
    }

    Toast {
        id: toast
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.space5
        z: 100
    }

    function toggleForwarding() {
        if (!bridge)
            return
        if (window.forwarding) {
            bridge.stopForwarding()
        } else {
            busy = true
            bridge.startForwarding()
            busyTimer.restart()
        }
    }

    Timer {
        id: busyTimer
        interval: 4000
        onTriggered: window.busy = false
    }

    // Remember the windowed size so leaving the overlay restores it.
    property int _fullWidth: 1200
    property int _fullHeight: 800

    onModeChanged: {
        if (mode === "overlay") {
            if (width > 420) _fullWidth = width
            if (height > 200) _fullHeight = height
            // Floors first: assigning a size below the current minimum would be
            // clamped and the window would never shrink back.
            minimumWidth = 340
            minimumHeight = 150
            width = 380
            height = 150
        } else if (mode === "minimal") {
            minimumWidth = 480
            minimumHeight = 520
            width = Math.max(760, _fullWidth)
            height = Math.max(620, _fullHeight)
        } else {
            minimumWidth = 480
            minimumHeight = 300
            width = Math.max(1080, _fullWidth)
            height = Math.max(720, _fullHeight)
        }
    }

    Shortcut {
        sequence: "Ctrl+Alt+Q"
        context: Qt.ApplicationShortcut
        onActivated: if (window.bridge) window.bridge.panic()
    }
}
