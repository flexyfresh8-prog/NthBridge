import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import NthBridge

/* Primary screen: link, controls, and the measurements that matter. */
Item {
    id: root

    property var bridge
    property var snap: ({})
    property bool minimal: false

    signal openSettings()
    signal toggleForwarding()

    readonly property var link: snap.link || ({})
    readonly property var ctrl: snap.controller || ({})
    readonly property var proc: snap.processing || ({})
    readonly property var cap: snap.capture || ({})
    readonly property var hci: snap.hci || ({})
    readonly property var driver: snap.driver || ({})
    readonly property var stages: snap.stages || ({})
    readonly property var trace: snap.trace || ({})
    property bool showDiag: false
    property var backendList: bridge ? bridge.backends : []

    function fmt(value, digits, suffix) {
        if (typeof value !== "number" || !isFinite(value))
            return "N/A"
        return value.toFixed(digits) + (suffix || "")
    }

    ScrollView {
        id: scroller
        anchors.fill: parent
        anchors.margins: Theme.space5
        clip: true
        ScrollBar.vertical.policy: ScrollBar.AsNeeded
        // Keep the content exactly as wide as the viewport: a horizontal
        // scrollbar would let cards be pushed off-screen instead of wrapping.
        contentWidth: availableWidth

        GridLayout {
            width: scroller.availableWidth
            columns: scroller.availableWidth < 900 ? 1 : 2
            columnSpacing: Theme.space4
            rowSpacing: Theme.space4

            // ---- left column: link + input ----
            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: root.minimal ? 290 : Math.min(400, scroller.availableWidth * 0.36)
                Layout.minimumWidth: 260
                Layout.maximumWidth: Math.max(420, scroller.availableWidth)
                // Top-aligned: cards must not drift to the middle of the column
                // when the other column is taller.
                Layout.alignment: Qt.AlignTop
                spacing: Theme.space3

                SectionCard {
                    Layout.fillWidth: true
                    title: "Connection Method"
                    subtitle: root.snap.backendLabel || "Select a Bluetooth backend"
                    trailing: root.snap.backendSupport === "supported" ? "verified"
                              : (root.snap.backendSupport === "experimental" ? "experimental" : "")

                    ColumnLayout {
                        width: parent.width
                        spacing: Theme.space2

                        ComboBox {
                            id: backendBox
                            Layout.fillWidth: true
                            model: root.backendList
                            textRole: "label"
                            enabled: root.snap.forwarding !== true
                            currentIndex: {
                                var k = root.snap.backendKey || "bumble_ble";
                                for (var i = 0; i < root.backendList.length; ++i)
                                    if (root.backendList[i].key === k) return i;
                                return 0;
                            }
                            onActivated: function(index) {
                                var item = root.backendList[index];
                                if (item && item.support !== "unsupported")
                                    root.bridge.switchBackend(item.key);
                                else if (item)
                                    root.bridge.toast(item.label + " is unsupported: " + item.reason, "warn");
                            }
                        }

                        Text {
                            width: parent.width
                            text: "Driver: " + (root.driver.service ? root.driver.service : "unknown")
                                  + (root.driver.present ? "" : " (not detected)")
                            color: Theme.textMuted
                            font.family: Theme.monoFamily
                            font.pixelSize: Theme.fsMicro
                            wrapMode: Text.WordWrap
                        }
                        Text {
                            width: parent.width
                            text: root.driver.detail || ""
                            visible: (root.driver.detail || "") !== ""
                            color: Theme.textFaint
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsMicro
                            wrapMode: Text.WordWrap
                        }

                        RowLayout {
                            width: parent.width
                            spacing: Theme.space2
                            AppButton { text: "Connect"; variant: "primary"; Layout.fillWidth: true; enabled: root.snap.forwarding !== true; onClicked: root.bridge.connectBackend() }
                            AppButton { text: "Disconnect"; variant: "secondary"; Layout.fillWidth: true; onClicked: root.bridge.disconnectBackend() }
                        }

                        Rectangle { width: parent.width; height: 1; color: Theme.stroke }

                        Text {
                            text: "Independent backend tests (bypass capture)"
                            color: Theme.textFaint
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsMicro
                        }
                        GridLayout {
                            width: parent.width
                            columns: 2
                            columnSpacing: Theme.space2
                            rowSpacing: Theme.space2
                            AppButton { text: "Test keyboard (A)"; variant: "secondary"; Layout.fillWidth: true; onClicked: root.bridge.testKeyboard() }
                            AppButton { text: "Test mouse (→30)"; variant: "secondary"; Layout.fillWidth: true; onClicked: root.bridge.testMouseMove() }
                            AppButton { text: "Test click"; variant: "secondary"; Layout.fillWidth: true; onClicked: root.bridge.testMouseClick() }
                            AppButton { text: "Release all"; variant: "secondary"; Layout.fillWidth: true; onClicked: root.bridge.releaseAllInputs() }
                        }

                        AppButton {
                            text: root.showDiag ? "Hide live diagnostics" : "Show live diagnostics"
                            variant: "secondary"
                            Layout.fillWidth: true
                            onClicked: root.showDiag = !root.showDiag
                        }

                        ColumnLayout {
                            width: parent.width
                            visible: root.showDiag
                            spacing: 1
                            Text {
                                text: "Protocol trace (host-side acceptance)"
                                color: Theme.textFaint
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsMicro
                            }
                            Text {
                                width: parent.width
                                text: "encrypted: " + (root.trace.encrypted === true ? "yes" : "no")
                                      + "  ·  Report Map reads: " + (root.trace.reportMapReads || 0)
                                      + "  ·  HID Info reads: " + (root.trace.hidInfoReads || 0)
                                color: root.trace.encrypted === true ? Theme.textMuted : Theme.warn
                                font.family: Theme.monoFamily
                                font.pixelSize: Theme.fsMicro
                                wrapMode: Text.WordWrap
                            }
                            Text {
                                width: parent.width
                                text: "CCCD writes: " + (root.trace.cccdWrites ? root.trace.cccdWrites.length : 0)
                                      + "  ·  notifications: " + (root.trace.notifications || 0)
                                      + "  ·  TX completions: " + (root.trace.txCompletions || 0)
                                color: Theme.textMuted
                                font.family: Theme.monoFamily
                                font.pixelSize: Theme.fsMicro
                                wrapMode: Text.WordWrap
                            }
                            Text {
                                width: parent.width
                                text: "Submitted != delivered. Report Map reads = 0: iPadOS never read the descriptor. CCCD writes = 0: never subscribed. encrypted = no: input is ignored."
                                color: Theme.textFaint
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsMicro
                                wrapMode: Text.WordWrap
                            }
                        }

                        ColumnLayout {
                            width: parent.width
                            visible: root.showDiag
                            spacing: 1
                            Repeater {
                                model: ["controller","advertising","discovered","connected","authenticated","encrypted","hid_discovered","subscribed","input_captured","report_built","report_submitted","hci_tx"]
                                delegate: RowLayout {
                                    required property string modelData
                                    width: parent.width
                                    spacing: Theme.space2
                                    property var st: root.stages[modelData] || ({state:"pending"})
                                    Rectangle {
                                        width: 8; height: 8; radius: 4
                                        color: st.state === "ok" ? Theme.good : (st.state === "fail" ? Theme.warn : (st.state === "na" ? Theme.stroke : Theme.textFaint))
                                    }
                                    Text {
                                        text: modelData
                                        color: Theme.textMuted
                                        font.family: Theme.monoFamily
                                        font.pixelSize: Theme.fsMicro
                                        Layout.preferredWidth: 120
                                    }
                                    Text {
                                        text: st.state + (st.detail ? " · " + st.detail : "")
                                        color: st.state === "fail" ? Theme.warn : Theme.textFaint
                                        font.family: Theme.fontFamily
                                        font.pixelSize: Theme.fsMicro
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                }
                            }
                        }
                    }
                }

                SectionCard {
                    Layout.fillWidth: true
                    live: root.snap.forwarding === true
                    title: "Link"
                    subtitle: root.link.peerName ? root.link.peerName + " · " + (root.link.peerAddress || "") : "No device connected"
                    trailing: root.link.rssi !== null && root.link.rssi !== undefined ? root.link.rssi + " dBm" : ""

                    LinkVisual {
                        width: parent.width
                        connected: root.link.connected === true
                        forwarding: root.snap.forwarding === true
                        encrypted: root.link.encrypted === true
                        intervalMs: root.link.intervalMs || 0
                        peerName: root.link.peerName || "iPad"
                    }

                    Text {
                        width: parent.width
                        text: root.snap.statusDetail || "Waiting for a paired iPad."
                        color: Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsCaption
                        wrapMode: Text.WordWrap
                    }

                    RowLayout {
                        width: parent.width
                        spacing: Theme.space2

                        AppButton {
                            text: root.snap.forwarding ? "Stop forwarding" : "Start forwarding"
                            variant: root.snap.forwarding ? "danger" : "primary"
                            Layout.fillWidth: true
                            enabled: root.link.connected === true
                            onClicked: root.toggleForwarding()
                        }
                        AppButton {
                            text: "Emergency stop"
                            variant: "secondary"
                            visible: root.snap.forwarding === true
                            onClicked: root.bridge.panic()
                        }
                    }

                    RowLayout {
                        width: parent.width
                        spacing: Theme.space2
                        visible: root.snap.forwarding !== true

                        Text {
                            text: root.link.connected === true
                                    ? "Forwarding needs an encrypted link and an active HID subscription."
                                    : "Pair from iPad Settings → Bluetooth once the device is advertised."
                            color: Theme.textFaint
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsMicro
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }
                }

                SectionCard {
                    Layout.fillWidth: true
                    title: "Input"
                    subtitle: root.snap.captureBackend === "native"
                              ? "Native capture · ring buffer"
                              : (root.snap.captureBackend === "fallback"
                                 ? "ctypes Raw Input (fallback)"
                                 : "Capture inactive")
                    trailing: root.snap.keysHeld > 0 ? root.snap.keysHeld + " held" : ""

                    ActivityRow {
                        width: parent.width
                        iconKind: "keyboard"
                        label: "Keyboard"
                        enabled: root.snap.captureHealthy !== false
                        active: root.snap.keyboardActive === true
                        detail: root.snap.lastKey ? root.snap.lastKey : "idle"
                    }

                    ActivityRow {
                        width: parent.width
                        iconKind: "mouse"
                        label: "Mouse"
                        active: root.snap.mouseActive === true
                        detail: root.fmt(root.snap.reportRate, 0) + " reports/s"
                    }

                    Rectangle {
                        width: parent.width
                        height: 1
                        color: Theme.stroke
                    }

                    RowLayout {
                        width: parent.width
                        spacing: Theme.space2
                        Text {
                            text: "Panic shortcut"
                            color: Theme.textFaint
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsCaption
                        }
                        Item { Layout.fillWidth: true }
                        Text {
                            text: root.snap.panicHotkeyLabel || "Ctrl + Alt + Q"
                            color: Theme.textMuted
                            font.family: Theme.monoFamily
                            font.pixelSize: Theme.fsCaption
                        }
                    }
                }

                SectionCard {
                    Layout.fillWidth: true
                    title: "Process"
                    trailing: root.snap.dropped > 0 ? root.snap.dropped + " dropped events" : "no dropped events"

                    GridLayout {
                        width: parent.width
                        columns: 3
                        columnSpacing: Theme.space3

                        StatTile {
                            Layout.fillWidth: true
                            label: "CPU"
                            value: root.fmt(root.snap.cpu, 1)
                            unit: typeof root.snap.cpu === "number" && isFinite(root.snap.cpu) ? "%" : ""
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "Memory"
                            value: root.fmt(root.snap.rss, 0)
                            unit: typeof root.snap.rss === "number" && isFinite(root.snap.rss) ? "MB" : ""
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "Capture"
                            value: root.snap.captureHealthy === false ? "degraded" : "ok"
                            valueColor: root.snap.captureHealthy === false ? Theme.warn : Theme.good
                        }
                    }
                }
            }

            // ---- right column: measurements ----
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 320
                Layout.alignment: Qt.AlignTop
                spacing: Theme.space3

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.space3

                    StatTile {
                        Layout.fillWidth: true
                        emphasis: true
                        label: root.minimal ? "Median" : "Processing median"
                        value: root.fmt(root.proc.median, 2)
                        unit: "ms"
                        valueColor: Theme.text
                        hint: root.proc.count ? root.proc.count + " samples" : "no samples yet"
                    }
                    StatTile {
                        Layout.fillWidth: true
                        emphasis: true
                        label: "p95"
                        value: root.fmt(root.proc.p95, 2)
                        unit: "ms"
                        valueColor: Theme.accent
                        hint: "target < 1 ms"
                    }
                    StatTile {
                        Layout.fillWidth: true
                        emphasis: true
                        label: "p99"
                        value: root.fmt(root.proc.p99, 2)
                        unit: "ms"
                        valueColor: Theme.accent
                        hint: "worst-case tail"
                    }
                }

                SectionCard {
                    Layout.fillWidth: true
                    title: "Latency"
                    subtitle: "Mean processing latency per second, last 3 minutes"
                    trailing: root.fmt(root.proc.p95, 2) + " ms p95"

                    Sparkline {
                        width: parent.width
                        height: root.minimal ? 84 : 112
                        values: root.snap.history || []
                        lineColor: Theme.accent
                    }

                    GridLayout {
                        width: parent.width
                        // Four across needs ~420 px of card width; below that the
                        // labels elide, so minimal mode uses two columns.
                        columns: root.minimal ? 2 : 4
                        columnSpacing: Theme.space3
                        rowSpacing: Theme.space2

                        StatTile {
                            Layout.fillWidth: true
                            label: "Capture"
                            value: root.fmt(root.cap.median, 3)
                            unit: "ms"
                            hint: "p95 " + root.fmt(root.cap.p95, 3)
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "HCI submit"
                            value: root.fmt(root.hci.median, 3)
                            unit: "ms"
                            hint: "p95 " + root.fmt(root.hci.p95, 3)
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "Transport"
                            value: root.fmt(root.snap.transportMs, 1)
                            unit: "ms"
                            hint: "queuing model"
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "End-to-end"
                            value: "—"
                            unit: ""
                            hint: "not measured"
                        }
                    }
                }

                SectionCard {
                    Layout.fillWidth: true
                    visible: !root.minimal
                    title: "Negotiated link"
                    subtitle: "Read back from the controller, never assumed"

                    GridLayout {
                        width: parent.width
                        // Three columns keep all six negotiated values inside the
                        // viewport at 1200x800 without scrolling.
                        columns: 3
                        columnSpacing: Theme.space2
                        rowSpacing: Theme.space2

                        StatTile {
                            Layout.fillWidth: true
                            label: "Interval"
                            value: root.fmt(root.link.intervalMs, 1)
                            unit: "ms"
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "Latency"
                            value: root.link.peripheralLatency !== null && root.link.peripheralLatency !== undefined ? String(root.link.peripheralLatency) : "—"
                            unit: "events"
                            hint: "skipped events"
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "PHY"
                            value: root.link.txPhy || "—"
                            unit: ""
                            hint: root.link.rxPhy ? "tx / rx · " + root.link.rxPhy : ""
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "Report rate"
                            value: root.fmt(root.snap.reportRate, 0)
                            unit: "/s"
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "MTU"
                            value: root.link.mtu !== null && root.link.mtu !== undefined ? String(root.link.mtu) : "—"
                            unit: "B"
                        }
                        StatTile {
                            Layout.fillWidth: true
                            label: "Encryption"
                            value: root.link.encrypted ? "on" : "—"
                            valueColor: root.link.encrypted ? Theme.good : Theme.textFaint
                        }
                    }
                }
            }
        }
    }
}
