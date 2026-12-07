import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import NthBridge

/*
  Diagnostics.

  This page exists to keep the rest of the interface honest: every number is
  labelled with what it actually measures, unavailable values are named as
  unavailable, and nothing here is estimated without saying so.
*/
Item {
    id: root

    property var bridge
    property var snap: ({})

    readonly property var ctrl: snap.controller || ({})
    readonly property var link: snap.link || ({})
    readonly property var cap: snap.capture || ({})
    readonly property var proc: snap.processing || ({})
    readonly property var hci: snap.hci || ({})
    readonly property var tx: snap.tx || ({})

    function fmt(value, digits) {
        if (value === null || value === undefined)
            return "unavailable"
        return Number(value).toFixed(digits) + " ms"
    }

    ScrollView {
        anchors.fill: parent
        anchors.margins: Theme.space5
        clip: true

        ColumnLayout {
            width: Math.max(root.width - Theme.space5 * 2, 420)
            spacing: Theme.space4

            SectionCard {
                Layout.fillWidth: true
                title: "Measurement definitions"
                subtitle: "What each figure means, so nothing is read as more than it is"

                Repeater {
                    model: [
                        { name: "Capture → consume", text: "From the kernel timestamp on the HID packet to the moment the engine thread reads it. Measured on one clock (QPC)." },
                        { name: "Processing", text: "Decode, key lookup, HID report construction and the hand-off to the Bluetooth stack, measured from consume to HCI submission." },
                        { name: "HCI submission", text: "Consume to the moment the ACL packet is handed to the controller. This is not transport latency and is never labelled as such." },
                        { name: "Controller TX", text: "Number-of-Completed-Packets events reported by the controller. Confirms delivery to the radio, not arrival at the iPad." },
                        { name: "Transport (model)", text: "interval × (0.5 + peripheral latency). A model of queueing delay only; radio airtime and iPad processing are excluded." },
                        { name: "End-to-end", text: "Unavailable. Measuring it needs an external sensor on the iPad; the application refuses to fabricate it." }
                    ]
                    delegate: RowLayout {
                        width: parent.width
                        spacing: Theme.space3
                        Text {
                            text: modelData.name
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsCaption
                            Layout.preferredWidth: 150
                            wrapMode: Text.WordWrap
                        }
                        Text {
                            text: modelData.text
                            color: Theme.textFaint
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsCaption
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            lineHeight: 1.25
                        }
                    }
                }
            }

            SectionCard {
                Layout.fillWidth: true
                title: "Live distributions"
                trailing: (root.proc.count || 0) + " samples"

                GridLayout {
                    width: parent.width
                    columns: 4
                    columnSpacing: Theme.space3
                    rowSpacing: Theme.space2

                    Text { text: ""; Layout.preferredWidth: 120 }
                    Text { text: "median"; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsMicro }
                    Text { text: "p95"; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsMicro }
                    Text { text: "p99"; color: Theme.textFaint; font.family: Theme.fontFamily; font.pixelSize: Theme.fsMicro }

                    Text { text: "Capture → consume"; color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.cap.median, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.cap.p95, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.cap.p99, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }

                    Text { text: "Processing"; color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.proc.median, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.proc.p95, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.proc.p99, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }

                    Text { text: "HCI submission"; color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.hci.median, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.hci.p95, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.hci.p99, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }

                    Text { text: "Controller TX"; color: Theme.textMuted; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.tx.median, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.tx.p95, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }
                    Text { text: root.fmt(root.tx.p99, 3); color: Theme.text; font.family: Theme.monoFamily; font.pixelSize: Theme.fsCaption }
                }
            }

            SectionCard {
                Layout.fillWidth: true
                title: "Controller"
                subtitle: root.ctrl.transport ? root.ctrl.transport : "No controller open"

                GridLayout {
                    width: parent.width
                    columns: 2
                    columnSpacing: Theme.space4
                    rowSpacing: 6

                    Repeater {
                        model: [
                            { k: "HCI version", v: root.ctrl.hciVersion || "—" },
                            { k: "Manufacturer", v: root.ctrl.manufacturer || "—" },
                            { k: "Address", v: root.ctrl.address || "—" },
                            { k: "LE 2M PHY", v: root.ctrl.le2mPhy ? "supported" : "no" },
                            { k: "Extended advertising", v: root.ctrl.extendedAdvertising ? "supported" : "no" },
                            { k: "Data length extension", v: root.ctrl.dataLengthExtension ? "supported" : "no" },
                            { k: "Connection parameters", v: root.ctrl.connectionParametersRequest ? "supported" : "no" },
                            { k: "LE encryption", v: root.ctrl.encryption ? "supported" : "no" }
                        ]
                        delegate: RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            Text {
                                text: modelData.k
                                color: Theme.textFaint
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsCaption
                                Layout.fillWidth: true
                            }
                            Text {
                                text: modelData.v
                                color: Theme.textMuted
                                font.family: Theme.monoFamily
                                font.pixelSize: Theme.fsCaption
                            }
                        }
                    }
                }

                Text {
                    width: parent.width
                    visible: (root.ctrl.error || "").length > 0
                    text: root.ctrl.error || ""
                    color: Theme.bad
                    font.family: Theme.monoFamily
                    font.pixelSize: Theme.fsCaption
                    wrapMode: Text.WordWrap
                }
            }

            SectionCard {
                Layout.fillWidth: true
                title: "Link"
                subtitle: root.link.connected ? (root.link.peerName + " · " + root.link.peerAddress) : "disconnected"

                GridLayout {
                    width: parent.width
                    columns: 2
                    columnSpacing: Theme.space4
                    rowSpacing: 6

                    Repeater {
                        model: [
                            { k: "Requested", v: root.link.granted ? (root.link.granted[0] + "–" + root.link.granted[1] + " ms") : "—" },
                            { k: "Granted interval", v: root.link.intervalMs !== null && root.link.intervalMs !== undefined ? root.link.intervalMs + " ms" : "—" },
                            { k: "Peripheral latency", v: root.link.peripheralLatency !== null && root.link.peripheralLatency !== undefined ? root.link.peripheralLatency : "—" },
                            { k: "Supervision timeout", v: root.link.supervisionTimeoutMs ? root.link.supervisionTimeoutMs + " ms" : "—" },
                            { k: "TX / RX PHY", v: (root.link.txPhy || "—") + " / " + (root.link.rxPhy || "—") },
                            { k: "MTU", v: root.link.mtu !== null && root.link.mtu !== undefined ? root.link.mtu : "—" },
                            { k: "Encrypted", v: root.link.encrypted ? "yes" : "no" },
                            { k: "HID subscribed", v: root.link.subscribed ? "yes" : "no" },
                            { k: "Bonded", v: root.link.peerBonded ? "yes" : "no" },
                            { k: "RSSI", v: root.link.rssi !== null && root.link.rssi !== undefined ? root.link.rssi + " dBm" : "—" }
                        ]
                        delegate: RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.space2
                            Text {
                                text: modelData.k
                                color: Theme.textFaint
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsCaption
                                Layout.fillWidth: true
                            }
                            Text {
                                text: String(modelData.v)
                                color: Theme.textMuted
                                font.family: Theme.monoFamily
                                font.pixelSize: Theme.fsCaption
                            }
                        }
                    }
                }
            }

            SectionCard {
                Layout.fillWidth: true
                title: "Runtime"
                subtitle: "Privacy: no telemetry, no keystroke log, no network traffic"

                RowLayout {
                    width: parent.width
                    spacing: Theme.space2
                    Text {
                        text: (root.snap.lastError || "").length > 0 ? root.snap.lastError : "No errors recorded"
                        color: (root.snap.lastError || "").length > 0 ? Theme.warn : Theme.textFaint
                        font.family: Theme.monoFamily
                        font.pixelSize: Theme.fsCaption
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                    }
                }

                RowLayout {
                    width: parent.width
                    spacing: Theme.space2
                    Text {
                        text: "Capture backend: " + (root.snap.captureBackend || "none")
                        color: Theme.textFaint
                        font.family: Theme.monoFamily
                        font.pixelSize: Theme.fsCaption
                        Layout.fillWidth: true
                    }
                    AppButton {
                        text: "Open data folder"
                        variant: "secondary"
                        implicitHeight: 28
                        onClicked: root.bridge.openDataFolder()
                    }
                }
            }

            Item { Layout.preferredHeight: Theme.space4 }
        }
    }
}
