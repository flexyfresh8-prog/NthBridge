import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import NthBridge

/*
  Settings. Every change is validated and persisted by Bridge.setSetting();
  the engine hot-applies it, so nothing here requires a restart.
*/
Item {
    id: root

    property var bridge
    property var settings: ({})
    property var snap: ({})
    property bool compact: false

    // Local mirror so sliders stay smooth while dragging; committed on release.
    property real sensitivity: settings.mouseSensitivity !== undefined ? settings.mouseSensitivity : 1.0
    property real scrollStep: settings.scrollStep !== undefined ? settings.scrollStep : 1.0
    property string hotkeyDraft: settings.panicHotkey !== undefined ? settings.panicHotkey : "ctrl+alt+q"

    onSettingsChanged: {
        sensitivity = settings.mouseSensitivity !== undefined ? settings.mouseSensitivity : 1.0
        scrollStep = settings.scrollStep !== undefined ? settings.scrollStep : 1.0
        hotkeyDraft = settings.panicHotkey !== undefined ? settings.panicHotkey : "ctrl+alt+q"
    }

    component Segment: Row {
        id: seg
        property var model: []
        property var current
        property var onSelected: function (value) {}

        spacing: 4

        Repeater {
            model: seg.model
            delegate: Item {
                width: Math.max(52, segLabel.implicitWidth + 20)
                height: 30

                readonly property bool selected: seg.current === modelData.value

                Rectangle {
                    anchors.fill: parent
                    radius: Theme.radiusS
                    color: parent.selected ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.18) : (segMouse.containsMouse ? Theme.raised : "transparent")
                    border.width: 1
                    border.color: parent.selected ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.5) : Theme.stroke
                    Behavior on color { ColorAnimation { duration: Theme.durFast } }
                }

                Text {
                    id: segLabel
                    anchors.centerIn: parent
                    text: modelData.label
                    color: parent.selected ? Theme.text : Theme.textMuted
                    font.family: Theme.monoFamily
                    font.pixelSize: Theme.fsCaption
                }

                MouseArea {
                    id: segMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: seg.onSelected(modelData.value)
                }
            }
        }
    }

    ScrollView {
        id: scroller
        anchors.fill: parent
        anchors.margins: Theme.space5
        clip: true
        contentWidth: availableWidth

        ColumnLayout {
            width: Math.max(scroller.availableWidth, 380)
            spacing: Theme.space4

            SectionCard {
                Layout.fillWidth: true
                title: "Pointer"
                subtitle: "Applied to the iPad through the HID mouse report"

                SettingRow {
                    width: parent.width
                    label: "Sensitivity"
                    description: "Multiplier on raw relative deltas. 1.00 forwards movement unchanged."

                    Row {
                        spacing: Theme.space3
                        anchors.verticalCenter: parent.verticalCenter

                        ValueSlider {
                            width: 190
                            anchors.verticalCenter: parent.verticalCenter
                            value: root.sensitivity
                            onMoved: root.sensitivity = value
                            onPressedChanged: if (!pressed) root.bridge.setSetting("mouseSensitivity", root.sensitivity)
                        }
                        Text {
                            text: root.sensitivity.toFixed(2) + "×"
                            color: Theme.text
                            font.family: Theme.monoFamily
                            font.pixelSize: Theme.fsBody
                            anchors.verticalCenter: parent.verticalCenter
                            width: 48
                            horizontalAlignment: Text.AlignRight
                        }
                    }
                }

                SettingRow {
                    width: parent.width
                    label: "Report rate limit"
                    description: "Caps how often mouse movement is coalesced into a report. Unlimited preserves every delta."

                    Segment {
                        current: root.settings.mouseRateHz !== undefined ? root.settings.mouseRateHz : 0
                        model: [
                            { label: "off", value: 0 },
                            { label: "125", value: 125 },
                            { label: "250", value: 250 },
                            { label: "500", value: 500 },
                            { label: "1k", value: 1000 }
                        ]
                        onSelected: function (value) { root.bridge.setSetting("mouseRateHz", value) }
                    }
                }

                SettingRow {
                    width: parent.width
                    label: "Invert scroll"
                    description: "Reverse the wheel direction sent to the iPad."

                    Toggle {
                        checked: root.settings.invertScroll === true
                        anchors.verticalCenter: parent.verticalCenter
                        onToggled: function (value) { root.bridge.setSetting("invertScroll", value) }
                    }
                }

                SettingRow {
                    width: parent.width
                    label: "Scroll step"
                    description: "Notches per wheel detent."

                    Row {
                        spacing: Theme.space3
                        anchors.verticalCenter: parent.verticalCenter

                        ValueSlider {
                            width: 160
                            from: 0.1
                            to: 5.0
                            stepSize: 0.1
                            anchors.verticalCenter: parent.verticalCenter
                            value: root.scrollStep
                            onMoved: root.scrollStep = value
                            onPressedChanged: if (!pressed) root.bridge.setSetting("scrollStep", root.scrollStep)
                        }
                        Text {
                            text: root.scrollStep.toFixed(1) + "×"
                            color: Theme.text
                            font.family: Theme.monoFamily
                            font.pixelSize: Theme.fsBody
                            anchors.verticalCenter: parent.verticalCenter
                            width: 42
                            horizontalAlignment: Text.AlignRight
                        }
                    }
                }
            }

            SectionCard {
                Layout.fillWidth: true
                title: "Keyboard"
                subtitle: "Scan-code based, so the iPad sees the key you pressed regardless of layout"

                SettingRow {
                    width: parent.width
                    label: "Emergency shortcut"
                    description: "Restores local input instantly and stops forwarding. Detected in the capture layer, not the UI."

                    Field {
                        id: hotkeyField
                        text: root.hotkeyDraft
                        implicitWidth: 168
                        horizontalAlignment: Text.AlignHCenter
                        onEditingFinished: root.bridge.setSetting("panicHotkey", text.toLowerCase().trim())
                    }
                }

                RowLayout {
                    width: parent.width
                    spacing: Theme.space2
                    Text {
                        text: "Remapped keys"
                        color: Theme.textMuted
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsBody
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: Object.keys(root.settings.keyRemap || {}).length + " entries"
                        color: Theme.textFaint
                        font.family: Theme.monoFamily
                        font.pixelSize: Theme.fsCaption
                    }
                }

                Repeater {
                    model: Object.keys(root.settings.keyRemap || {})
                    delegate: RowLayout {
                        width: parent.width
                        spacing: Theme.space2
                        Text {
                            text: modelData
                            color: Theme.text
                            font.family: Theme.monoFamily
                            font.pixelSize: Theme.fsCaption
                        }
                        Text {
                            text: "→"
                            color: Theme.textFaint
                            font.pixelSize: Theme.fsCaption
                        }
                        Text {
                            text: (root.settings.keyRemap || {})[modelData]
                            color: Theme.textMuted
                            font.family: Theme.monoFamily
                            font.pixelSize: Theme.fsCaption
                        }
                        Item { Layout.fillWidth: true }
                        AppButton {
                            text: "Remove"
                            variant: "ghost"
                            implicitHeight: 24
                            horizontalPadding: 8
                            onClicked: root.bridge.setKeyRemap(modelData, "")
                        }
                    }
                }

                RowLayout {
                    width: parent.width
                    spacing: Theme.space2
                    Field {
                        id: remapSource
                        placeholderText: "from (e.g. capslock)"
                        implicitWidth: 160
                    }
                    Field {
                        id: remapTarget
                        placeholderText: "to (e.g. esc)"
                        implicitWidth: 150
                    }
                    AppButton {
                        text: "Add"
                        implicitHeight: 28
                        onClicked: {
                            if (remapSource.text.trim() && remapTarget.text.trim()) {
                                root.bridge.setKeyRemap(remapSource.text, remapTarget.text)
                                remapSource.text = ""
                                remapTarget.text = ""
                            }
                        }
                    }
                    Item { Layout.fillWidth: true }
                }
            }

            SectionCard {
                Layout.fillWidth: true
                title: "Connection"
                subtitle: "Requests, not guarantees — the iPad decides what it grants"

                SettingRow {
                    width: parent.width
                    label: "Optimise for latency"
                    description: "Ask for the 7.5 ms interval ladder and 2M PHY on connect."

                    Toggle {
                        checked: root.settings.requestLowInterval === true
                        anchors.verticalCenter: parent.verticalCenter
                        onToggled: function (value) { root.bridge.setSetting("requestLowInterval", value) }
                    }
                }

                SettingRow {
                    width: parent.width
                    label: "Prefer 2M PHY"
                    description: "Faster packets when the controller and iPad both support it."

                    Toggle {
                        checked: root.settings.prefer2mPhy === true
                        anchors.verticalCenter: parent.verticalCenter
                        onToggled: function (value) { root.bridge.setSetting("prefer2mPhy", value) }
                    }
                }

                SettingRow {
                    width: parent.width
                    label: "Automatic reconnection"
                    description: "Advertise again when the link drops, and re-arm on iPad wake."

                    Toggle {
                        checked: root.settings.autoReconnect === true
                        anchors.verticalCenter: parent.verticalCenter
                        onToggled: function (value) { root.bridge.setSetting("autoReconnect", value) }
                    }
                }

                SettingRow {
                    width: parent.width
                    label: "Exclusive capture"
                    description: "Suppress local keyboard input while forwarding. Off keeps this laptop usable."

                    Toggle {
                        checked: root.settings.captureMode === "exclusive"
                        anchors.verticalCenter: parent.verticalCenter
                        onToggled: function (value) { root.bridge.setSetting("captureMode", value ? "exclusive" : "observe") }
                    }
                }
            }

            SectionCard {
                Layout.fillWidth: true
                title: "Bonding"
                subtitle: "Keys are stored locally; forgetting removes them from this machine only"

                RowLayout {
                    width: parent.width
                    spacing: Theme.space2
                    Text {
                        text: {
                            var peers = root.snap.bondedPeers || []
                            return peers.length === 0 ? "No bonded devices" : peers.join(", ")
                        }
                        color: Theme.textMuted
                        font.family: Theme.monoFamily
                        font.pixelSize: Theme.fsCaption
                        Layout.fillWidth: true
                        elide: Text.ElideMiddle
                    }
                    AppButton {
                        text: "Forget all"
                        variant: "danger"
                        implicitHeight: 30
                        onClicked: confirmDialog.open()
                    }
                }
            }

            SectionCard {
                Layout.fillWidth: true
                title: "Interface"
                subtitle: "The overlay never takes focus from the game"

                SettingRow {
                    width: parent.width
                    label: "Performance overlay"
                    description: "Compact strip with latency, report rate and interval."

                    Toggle {
                        checked: root.settings.overlayEnabled === true || root.snap.overlayActive === true
                        anchors.verticalCenter: parent.verticalCenter
                        onToggled: function (value) {
                            root.bridge.setSetting("overlayEnabled", value)
                            if (value) root.bridge.setMode("overlay")
                        }
                    }
                }

                SettingRow {
                    width: parent.width
                    label: "Minimal dashboard"
                    description: "Hide the navigation rail and secondary panels."

                    Toggle {
                        checked: root.settings.minimalMode === true
                        anchors.verticalCenter: parent.verticalCenter
                        onToggled: function (value) {
                            root.bridge.setSetting("minimalMode", value)
                            root.bridge.setMode(value ? "minimal" : "full")
                        }
                    }
                }
            }

            Item { Layout.preferredHeight: Theme.space4 }
        }
    }

    Dialog {
        id: confirmDialog
        title: "Forget bonded devices"
        modal: true
        anchors.centerIn: parent
        width: 360
        background: Rectangle {
            radius: Theme.radiusM
            color: Theme.card
            border.width: 1
            border.color: Theme.strokeBright
        }
        contentItem: Text {
            text: "This removes pairing keys stored by NthBridge. The iPad will show the device as unpaired and must be paired again."
            color: Theme.textMuted
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsBody
            wrapMode: Text.WordWrap
        }
        standardButtons: Dialog.Cancel | Dialog.Ok
        onAccepted: root.bridge.forgetBonds()
    }
}
