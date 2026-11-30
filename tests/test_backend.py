import dataclasses
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("game_ready", Path(__file__).parents[1] / "backend.py")
m = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = m
SPEC.loader.exec_module(m)
APP = f"/user.slice/user-{m.UID}.slice/user@{m.UID}.service/app.slice/app-graphical.slice/app-firefox.scope"
SESSION = f"/user.slice/user-{m.UID}.slice/user@{m.UID}.service/session.slice/wayland-wm@hyprland.desktop.service"


def p(pid, parent=1, exe="/usr/bin/firefox", cg=APP, uid=m.UID, mem=1000, start=123):
    return m.Proc(pid, parent, uid, start, 1.0, mem, exe, Path(exe).name, cg)


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.game = patch.object(m, "gaming", side_effect=lambda proc: bool(m.GAMING.fullmatch(Path(proc.exe).name)))
        self.game.start()
        self.addCleanup(self.game.stop)

    def test_app_children_grouped_but_unrelated_sibling_in_same_scope_separate(self):
        procs = {10: p(10), 11: p(11, 10, "/usr/bin/web-helper"), 20: p(20, exe="/usr/bin/qbittorrent")}
        groups = m.app_groups(procs, own_pid=999)
        self.assertEqual({p.pid for p in groups["app:/usr/bin/firefox"]["members"]}, {10, 11})
        self.assertEqual(groups["app:/usr/bin/qbittorrent"]["count"], 1)

    def test_system_services_session_other_users_and_plugin_tree_excluded(self):
        procs = {10: p(10), 20: p(20, exe="/usr/bin/quickshell"),
                 21: p(21,20,"/usr/bin/python3"), 22: p(22,21,"/usr/bin/bash"),
                 30: p(30,cg=SESSION), 40:p(40,uid=m.UID+1),
                 50: p(50,exe="/usr/bin/udiskie"),
                 60: p(60,cg=f"/user.slice/user-{m.UID}.slice/user@{m.UID}.service/app.slice/omarchy-test.service")}
        groups = m.app_groups(procs, own_pid=999)
        self.assertEqual(set(groups), {"app:/usr/bin/firefox"})

    def test_steam_tree_and_own_process_excluded(self):
        procs = {10:p(10,exe="/usr/bin/steam"), 11:p(11,10,"/games/game"),
                 20:p(20,exe="/usr/bin/python3"), 21:p(21,20,"/usr/bin/child")}
        self.assertEqual(m.app_groups(procs, own_pid=20), {})

    def test_app_with_protected_child_not_offered(self):
        procs = {10:p(10), 11:p(11,10,"/usr/bin/quickshell")}
        self.assertEqual(m.app_groups(procs, own_pid=999), {})

    def test_pid_reuse_or_scope_change_rejected_after_pidfd_open(self):
        original=p(10)
        for changed in (dataclasses.replace(original,start=456), dataclasses.replace(original,uid=m.UID+1),
                        dataclasses.replace(original,cgroup=SESSION), dataclasses.replace(original,exe="/usr/bin/quickshell")):
            with patch.object(m.os,"close") as close:
                self.assertIsNone(m.open_target(original,reader=lambda _:changed,opener=lambda _:99))
                close.assert_called_once_with(99)

    def test_stable_target_accepted(self):
        original=p(10)
        self.assertEqual(m.open_target(original,reader=lambda _:original,opener=lambda _:99),99)

    def test_snapshot_sorted_memory_and_keep_survives_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            backend=m.Backend(Path(folder)/"keep.json")
            procs={10:p(10,mem=9000),20:p(20,exe="/usr/bin/editor",mem=1000)}
            with patch.object(m,"processes",return_value=procs), patch.object(m,"docker_groups",return_value=({},"")):
                state=backend.snapshot()
                self.assertEqual([r["memory"] for r in state["rows"]],[9000,1000])
                backend.handle({"action":"keep","id":"app:/usr/bin/firefox","enabled":True})
                self.assertIn("app:/usr/bin/firefox",m.Backend(backend.path).keep)

    def test_stop_all_exact_selection_keep_and_unknown_never_called(self):
        with tempfile.TemporaryDirectory() as folder:
            backend=m.Backend(Path(folder)/"keep.json")
            backend.groups={key:{"id":key,"kind":"app"} for key in ("a","b","new")}
            backend.keep={"b"}
            backend.path.write_text('["b"]')
            with patch.object(m,"emit"), patch.object(backend,"snapshot",return_value={}), patch.object(m,"stop_app",return_value="stopped") as stop:
                backend.handle({"action":"stop","ids":["a","b","a","unknown"]})
                self.assertEqual(stop.call_count,1)
                self.assertEqual(stop.call_args.args[0]["id"],"a")

    def test_markup_name_uses_only_plain_text_no_dynamic_tooltip(self):
        malicious='<img src="https://example.invalid/tracker">'
        self.assertEqual(m.clean(malicious),malicious)
        base=Path(__file__).parents[1]
        self.assertIn("textFormat: Text.PlainText",(base/"PlainText.qml").read_text())
        for path in base.glob("*.qml"):
            for line in path.read_text().splitlines():
                if "tooltipText:" in line:
                    self.assertNotIn("modelData",line)
                    self.assertNotIn("name",line)

    def test_unknown_and_infra_scopes_fail_closed(self):
        for cg in ("", "/", "/system.slice/docker-123.scope", APP.replace("app-firefox.scope","dbus.service")):
            self.assertFalse(m.app_scope(p(10,cg=cg)))

    def test_separate_user_scripts_are_not_merged_by_directory(self):
        procs={10:p(10,exe="/home/example/.local/bin/one"),20:p(20,exe="/home/example/.local/bin/two")}
        self.assertEqual(len(m.app_groups(procs,own_pid=999)),2)

    def test_docker_stop_uses_only_captured_ids_still_in_project(self):
        group={"id":"docker:media","members":["a"*64,"b"*64]}
        fresh={"docker:media":{"members":["a"*64,"c"*64]}}
        with patch.object(m,"docker_groups",return_value=(fresh,"")),patch.object(m,"command") as run:
            self.assertEqual(m.stop_docker(group),"stopped")
            self.assertEqual(run.call_args.args[0],["/usr/bin/docker","stop","--time","15","a"*64])

    def test_docker_lost_ownership_or_access_never_stopped(self):
        with patch.object(m,"docker_groups",return_value=({},"docker")),patch.object(m,"command") as run:
            self.assertEqual(m.stop_docker({"id":"docker:media","members":["a"*64]}),"changed")
            run.assert_not_called()

    def test_keep_changes_sync_between_monitor_instances(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"keep.json"
            first,second=m.Backend(path),m.Backend(path)
            first.groups={"a":{"id":"a","kind":"app"}}
            second.groups={"b":{"id":"b","kind":"app"}}
            with patch.object(m,"processes",return_value={}),patch.object(m,"docker_groups",return_value=({},"")):
                first.handle({"action":"keep","id":"a","enabled":True})
                second.handle({"action":"keep","id":"b","enabled":True})
                first.snapshot()
                self.assertEqual(first.keep,{"a","b"})

    def test_widget_has_local_monitor_no_bar_service_dependency(self):
        widget=(Path(__file__).parents[1]/"Widget.qml").read_text()
        self.assertIn('Service { id: localMonitor }',widget)
        self.assertNotIn('shell.serviceFor(',widget)


if __name__ == "__main__":
    unittest.main()
