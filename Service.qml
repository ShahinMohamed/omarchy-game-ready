import QtQuick
import Quickshell
import Quickshell.Io

Item {
    id: root
    property var shell: null
    property var manifest: null
    property string omarchyPath: ""
    property var rows: []
    property real memory: 0
    property int count: 0
    property int viewers: 0
    property bool busy: false
    property bool ready: false
    property bool started: false
    property string error: ""
    property string result: ""
    readonly property string helper: decodeURIComponent(Qt.resolvedUrl("backend.py").toString().replace(/^file:\/\//, ""))

    function send(request) {
        if (!backend.running || !ready || busy) return
        if (request.action === "stop") busy = true
        backend.write(JSON.stringify(request) + "\n")
    }
    function watch(opened) {
        viewers = Math.max(0, viewers + (opened ? 1 : -1))
        if (viewers > 0) started = true
        if (ready && !busy) send({action: "watch", enabled: viewers > 0})
    }
    function stopOne(key) { send({action: "stop", ids: [key]}) }
    function stopAll() {
        send({action: "stop", ids: rows.filter(row => !row.keep).map(row => row.id)})
    }
    Process {
        id: backend
        command: ["/usr/bin/python3", "-B", "-u", root.helper]
        stdinEnabled: true
        running: root.started
        stdout: SplitParser {
            onRead: data => {
                try {
                    const message = JSON.parse(data)
                    const wasReady = root.ready
                    const wasBusy = root.busy
                    if (Array.isArray(message.rows)) {
                        root.rows = message.rows.slice(0, 300)
                        root.memory = Number(message.memory) || 0
                        root.count = Number(message.count) || 0
                        root.ready = true
                    }
                    if (typeof message.busy === "boolean") root.busy = message.busy
                    if (typeof message.error === "string") root.error = message.error
                    if (typeof message.result === "string") root.result = message.result
                    if (!wasReady && root.ready && root.viewers > 0) root.send({action: "watch", enabled: true})
                    else if (wasBusy && !root.busy) root.send({action: "watch", enabled: root.viewers > 0})
                } catch (e) { root.error = "request" }
            }
        }
        onExited: {
            root.busy = false
            root.ready = false
            root.error = "backend"
            if (root.started) retry.restart()
        }
    }
    Timer { id: retry; interval: 5000; onTriggered: backend.running = true }
    function diagnostics() {
        return {ready: root.ready, busy: root.busy, error: root.error, rows: root.rows, viewers: root.viewers}
    }
    Component.onDestruction: { retry.stop(); backend.running = false }
}
