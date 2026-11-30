import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui as Ui

Ui.BarWidget {
    id: root
    moduleName: "shahin.game-ready"
    // Replacement bars deliberately do not expose hosted service objects.
    // Own the monitor locally so this widget works with any bar facade.
    readonly property var service: localMonitor
    Service { id: localMonitor }
    property bool opened: false
    property bool popoutSwitchClosing: false
    readonly property real openPanelIndicatorWidth: button.labelWidth
    implicitWidth: button.implicitWidth
    implicitHeight: button.implicitHeight
    Translations { id: strings; directory: Qt.resolvedUrl("i18n") }
    function open() { opened = true }
    function close() { opened = false }
    function toggle() { opened = !opened }
    function closeForPopoutSwitch() {
        popoutSwitchClosing = true
        close()
        Qt.callLater(() => { root.popoutSwitchClosing = false })
    }
    onOpenedChanged: if (service) service.watch(opened)
    Component.onDestruction: if (opened && service) service.watch(false)

    Ui.WidgetButton {
        id: button
        anchors.fill: parent
        bar: root.bar
        text: "󰊖"
        active: root.opened
        activeColor: Commons.Color.accent
        tooltipText: strings.t("title")
        onPressed: root.toggle()
    }
    Ui.KeyboardPanel {
        id: popup
        anchorItem: button
        bar: root.bar
        owner: root
        open: root.opened
        popoutSwitchClosing: root.popoutSwitchClosing
        padding: Style.space(18)
        contentWidth: Math.min(Style.space(660), Math.max(300, screen ? screen.width - Style.space(70) : 660))
        contentHeight: Math.min(Style.space(620), Math.max(280, screen ? screen.height - Style.space(100) : 620))
        focusTarget: content
        ProcessPanel {
            id: content
            anchors.fill: parent
            service: root.service
            onCloseRequested: root.close()
        }
    }
    IpcHandler {
        target: "shahin.game-ready"
        function show(): void { root.open() }
        function hide(): void { root.close() }
        function toggle(): void { root.toggle() }
        function status(): string { return JSON.stringify(root.service.diagnostics()) }
    }
}
