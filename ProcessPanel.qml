import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui as Ui

FocusScope {
    id: root
    property var service: null
    signal closeRequested()
    Translations { id: strings; directory: Qt.resolvedUrl("i18n") }
    function memory(bytes) {
        return bytes >= 1073741824 ? I18n.formatNumber(bytes / 1073741824, 2) + " GiB" : I18n.formatNumber(bytes / 1048576, 0) + " MiB"
    }
    Keys.onEscapePressed: closeRequested()
    ColumnLayout {
        anchors.fill: parent
        spacing: Style.space(12)
        RowLayout {
            Layout.fillWidth: true
            PlainText { text: strings.t("title"); font.pixelSize: Style.font.subtitle; font.bold: true; Layout.fillWidth: true }
            Ui.Button {
                text: root.service && root.service.busy ? strings.t("stopping") : strings.t("stopAll")
                foreground: Commons.Color.urgent
                bordered: true
                focusable: true
                enabled: !!root.service && root.service.ready && !root.service.busy && root.service.count > 0
                opacity: enabled ? 1 : 0.45
                onClicked: root.service.stopAll()
            }
        }
        PlainText {
            Layout.fillWidth: true
            text: strings.t("subtitle")
            wrapMode: Text.WordWrap
            font.pixelSize: Style.font.bodySmall
            opacity: 0.75
        }
        PlainText {
            Layout.fillWidth: true
            text: strings.t("summary").arg(I18n.formatNumber(root.service ? root.service.count : 0)).arg(root.memory(root.service ? root.service.memory : 0))
            color: Commons.Color.accent
        }
        PlainText {
            Layout.fillWidth: true
            text: strings.t("save")
            font.pixelSize: Style.font.bodySmall
            opacity: 0.75
            wrapMode: Text.WordWrap
        }
        Ui.PanelSeparator { Layout.fillWidth: true; foreground: Commons.Color.foreground }
        RowLayout {
            Layout.fillWidth: true
            PlainText { text: strings.t("app"); Layout.fillWidth: true; opacity: 0.6; font.pixelSize: Style.font.bodySmall }
            PlainText { text: "CPU"; Layout.preferredWidth: Style.space(65); horizontalAlignment: Text.AlignRight; opacity: 0.6; font.pixelSize: Style.font.bodySmall }
            PlainText { text: strings.t("memory"); Layout.preferredWidth: Style.space(90); horizontalAlignment: Text.AlignRight; opacity: 0.6; font.pixelSize: Style.font.bodySmall }
            Item { Layout.preferredWidth: Style.space(124) }
        }
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: Style.space(6)
            model: root.service ? root.service.rows : []
            Controls.ScrollBar.vertical: Controls.ScrollBar { policy: Controls.ScrollBar.AsNeeded }
            delegate: Rectangle {
                id: row
                required property var modelData
                width: list.width
                height: Style.space(60)
                radius: Style.space(5)
                color: Qt.rgba(Commons.Color.foreground.r, Commons.Color.foreground.g, Commons.Color.foreground.b, 0.045)
                RowLayout {
                    anchors.fill: parent
                    anchors.margins: Style.space(8)
                    spacing: Style.space(8)
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Style.space(3)
                        PlainText { text: row.modelData.name; Layout.fillWidth: true; elide: Text.ElideRight; font.bold: true }
                        PlainText {
                            text: strings.tn(row.modelData.kind === "docker" ? "containers" : "processes", row.modelData.count).arg(I18n.formatNumber(row.modelData.count))
                            font.pixelSize: Style.font.bodySmall
                            opacity: 0.55
                        }
                    }
                    PlainText { text: I18n.formatNumber(row.modelData.cpu, 1) + "%"; Layout.preferredWidth: Style.space(65); horizontalAlignment: Text.AlignRight; font.pixelSize: Style.font.bodySmall }
                    PlainText { text: root.memory(row.modelData.memory); Layout.preferredWidth: Style.space(82); horizontalAlignment: Text.AlignRight; font.pixelSize: Style.font.bodySmall }
                    Ui.Button {
                        text: strings.t("keep")
                        selected: row.modelData.keep
                        foreground: Commons.Color.foreground
                        focusable: true
                        enabled: !!root.service && !root.service.busy
                        onClicked: root.service.send({action: "keep", id: row.modelData.id, enabled: !row.modelData.keep})
                    }
                    Ui.Button {
                        text: strings.t("stop")
                        foreground: Commons.Color.urgent
                        focusable: true
                        enabled: !!root.service && !root.service.busy && !row.modelData.keep
                        opacity: enabled ? 1 : 0.35
                        onClicked: root.service.stopOne(row.modelData.id)
                    }
                }
            }
            PlainText {
                anchors.centerIn: parent
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                visible: list.count === 0
                text: root.service && root.service.ready ? strings.t("empty") : strings.t("loading")
                opacity: 0.65
            }
        }
        PlainText {
            Layout.fillWidth: true
            visible: !!root.service && (!!root.service.error || !!root.service.result)
            text: !root.service ? "" : root.service.error ? strings.t("error." + root.service.error) : strings.t("result." + root.service.result)
            wrapMode: Text.WordWrap
            font.pixelSize: Style.font.bodySmall
            color: root.service && root.service.error ? Commons.Color.urgent : Commons.Color.accent
        }
        PlainText {
            Layout.fillWidth: true
            text: strings.t("protected")
            font.pixelSize: Style.font.bodySmall
            opacity: 0.5
            wrapMode: Text.WordWrap
        }
    }
}
