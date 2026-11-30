#!/usr/bin/env python3
"""Local, unprivileged app-family cleanup. Never signal a whole Unix PGID.

Only user app scopes are eligible. All service/session scopes and all processes
of other users are excluded. Signals use pidfds and revalidated start times.
Docker workloads are stopped using Docker's API through its CLI, not signals.
"""
import concurrent.futures
import dataclasses
import fcntl
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import time

UID = os.getuid()
HZ = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")
CORE = {"systemd", "hyprland", "hyprland-session", "quickshell", "qs", "xwayland",
        "uwsm", "dbus-broker", "dbus-daemon", "pipewire", "pipewire-pulse",
        "wireplumber", "fcitx5", "ibus-daemon", "udiskie", "polkit-gnome-authentication-agent-1",
        "gnome-keyring-daemon", "ssh-agent", "gpg-agent", "swayidle", "hypridle",
        "hyprlock", "swaylock", "waybar", "dunst", "mako", "nm-applet",
        "blueman-applet", "kded6", "kglobalacceld", "at-spi-bus-launcher",
        "at-spi2-registryd", "gamemoded", "gamescope", "owed", "wbg", "swww-daemon"}
GAMING = re.compile(r"^(steam(?:webhelper|service)?|lutris|heroic|bottles|wine(?:64)?(?:-preloader)?|wineserver|proton|gamescope|mangohud|pressure-vessel.*)$", re.I)


def clean(value):
    return "".join(c for c in str(value) if c.isprintable())[:120]


def command(args, timeout=5):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=True)
    if len(result.stdout) > 2_000_000:
        raise ValueError("Output too large")
    return result.stdout


@dataclasses.dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    uid: int
    start: int
    cpu: float
    rss: int
    exe: str
    comm: str
    cgroup: str


def read_proc(pid):
    try:
        folder = Path("/proc") / str(int(pid))
        uid = folder.stat().st_uid
        stat = (folder / "stat").read_text()
        end = stat.rfind(")")
        fields = stat[end + 2:].split()
        if fields[0] == "Z":
            return None
        cgroup = next((line[3:] for line in (folder / "cgroup").read_text().splitlines() if line.startswith("0::")), "")
        exe = os.readlink(folder / "exe").removesuffix(" (deleted)")
        return Proc(int(pid), int(fields[1]), uid, int(fields[19]),
                    (int(fields[11]) + int(fields[12])) / HZ,
                    max(0, int(fields[21])) * PAGE, exe, stat[stat.find("(")+1:end], cgroup)
    except (OSError, ValueError, IndexError, StopIteration):
        return None


def processes():
    found = {}
    for folder in Path("/proc").iterdir():
        if folder.name.isdigit():
            p = read_proc(int(folder.name))
            if p and p.uid == UID:
                found[p.pid] = p
    return found


def core(p):
    name = Path(p.exe).name.lower()
    return name in CORE or name.startswith(("omarchy-", "hypr", "xdg-", "gvfs", "polkit", "at-spi"))


def app_scope(p):
    # Explicit allow boundary: never treat arbitrary user daemons as apps.
    return p.uid == UID and f"/user-{UID}.slice/user@{UID}.service/app.slice/" in p.cgroup and any(
        part.startswith("app-") and part.endswith(".scope") for part in p.cgroup.split("/"))


def gaming(p):
    if GAMING.fullmatch(Path(p.exe).name):
        return True
    try:
        values = (Path("/proc") / str(p.pid) / "environ").read_bytes().split(b"\0")
        return any(v.startswith((b"SteamAppId=", b"SteamGameId=")) and v.split(b"=", 1)[1] not in (b"", b"0") for v in values)
    except OSError:
        return False


def app_groups(procs, own_pid=None):
    own_pid = os.getpid() if own_pid is None else own_pid
    protected = set()
    cursor = own_pid
    while cursor in procs and cursor not in protected:
        protected.add(cursor)
        cursor = procs[cursor].ppid
    # Protect entire core and gaming trees, even if a child escaped its scope.
    for p in procs.values():
        if core(p) or gaming(p):
            protected.add(p.pid)
    children = {}
    for p in procs.values():
        children.setdefault(p.ppid, []).append(p.pid)
    todo = list(protected)
    # Own ancestors must not protect every sibling app under user systemd.
    todo = [pid for pid in todo if core(procs[pid]) and Path(procs[pid].exe).name.lower() != "systemd" or gaming(procs[pid]) or pid == own_pid]
    while todo:
        for pid in children.get(todo.pop(), []):
            if pid not in protected:
                protected.add(pid)
                todo.append(pid)
    eligible = {pid: p for pid, p in procs.items() if app_scope(p) and pid not in protected}
    families = {}
    for p in eligible.values():
        root = p
        seen = {p.pid}
        while root.ppid in eligible and root.ppid not in seen:
            root = eligible[root.ppid]
            seen.add(root.pid)
        families.setdefault(root.exe, []).append(p)
    # Reparented browser/Electron helpers can outlive their original parent.
    # Associate them with a running app in its private installation directory,
    # never by a shared name such as node/python or a common /usr/bin folder.
    owners = sorted(families, key=lambda exe: len(Path(exe).parts))
    merged = {}
    for exe, members in families.items():
        owner = next((candidate for candidate in owners
                      if ((Path(candidate).parent.is_relative_to("/usr/lib") and len(Path(candidate).parent.parts) >= 4)
                          or (Path(candidate).parent.is_relative_to("/opt") and len(Path(candidate).parent.parts) >= 3))
                      and Path(exe).is_relative_to(Path(candidate).parent)), exe)
        merged.setdefault(owner, []).extend(members)
    families = merged
    groups = {}
    for exe, members in families.items():
        # Skip a family if it would include even one known protected descendant.
        ids = {p.pid for p in members}
        if any(p.ppid in ids and p.pid in protected for p in procs.values()):
            continue
        groups["app:" + exe] = {"id": "app:" + exe, "name": clean(Path(exe).name),
            "kind": "app", "members": members, "memory": sum(p.rss for p in members),
            "cpu_total": sum(p.cpu for p in members), "count": len(members),
            "token": tuple(sorted((p.pid, p.start) for p in members))}
    return groups


def docker_groups():
    groups = {}
    try:
        ids = command(["/usr/bin/docker", "ps", "-q", "--filter", "label=com.docker.compose.project"]).split()
        if not ids:
            return groups, ""
        if len(ids) > 200 or any(not re.fullmatch(r"[0-9a-f]{12,64}", item) for item in ids):
            return {}, "docker"
        fmt = '{"id":{{json .Id}},"name":{{json .Name}},"labels":{{json .Config.Labels}},"pid":{{.State.Pid}}}'
        data = command(["/usr/bin/docker", "inspect", "--format", fmt, *ids])
        for line in data.splitlines():
            item = json.loads(line)
            labels = item.get("labels") or {}
            project = labels.get("com.docker.compose.project", "")
            folder = Path(labels.get("com.docker.compose.project.working_dir", "/"))
            # Exclude infrastructure/unknown containers; require a user-owned
            # Compose project beneath this user's home directory.
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", project):
                continue
            try:
                if not folder.resolve().is_relative_to(Path.home()) or folder.stat().st_uid != UID:
                    continue
            except OSError:
                continue
            try:
                cgpath = next(line[3:] for line in (Path("/proc") / str(int(item["pid"])) / "cgroup").read_text().splitlines() if line.startswith("0::"))
            except (OSError, ValueError, StopIteration):
                continue
            if not re.fullmatch(r"/system.slice/docker-[0-9a-f]{64}\.scope", cgpath):
                continue
            cg = Path("/sys/fs/cgroup") / cgpath.lstrip("/")
            try:
                memstat = dict(row.split() for row in (cg / "memory.stat").read_text().splitlines())
                mem = max(0, int((cg / "memory.current").read_text()) - int(memstat.get("inactive_file", 0)))
                cpustat = dict(row.split() for row in (cg / "cpu.stat").read_text().splitlines())
                cpu = int(cpustat["usage_usec"]) / 1e6
            except (OSError, ValueError, KeyError):
                mem, cpu = 0, 0
            key = "docker:" + project
            group = groups.setdefault(key, {"id": key, "name": clean(project), "kind": "docker",
                "members": [], "memory": 0, "cpu_total": 0, "count": 0, "token": ()})
            group["members"].append(item["id"])
            group["memory"] += mem
            group["cpu_total"] += cpu
            group["count"] += 1
        for g in groups.values():
            g["token"] = tuple(sorted(g["members"]))
        return groups, ""
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return {}, "docker"


def open_target(p, reader=read_proc, opener=os.pidfd_open):
    """Open a stable handle, THEN verify identity, ownership and app boundary."""
    fd = opener(p.pid)
    fresh = reader(p.pid)
    if not fresh or fresh.uid != UID or fresh.start != p.start or fresh.exe != p.exe or fresh.cgroup != p.cgroup or not app_scope(fresh) or core(fresh) or gaming(fresh):
        os.close(fd)
        return None
    return fd


def stop_app(group):
    live = app_groups(processes())
    current = live.get(group["id"])
    if not current:
        return "changed"
    allowed = {(p.pid, p.start): p for p in current["members"]}
    captured = {(p.pid, p.start) for p in group["members"]}
    by_pid = {p.pid: p for p in current["members"]}
    targets = []
    for p in current["members"]:
        cursor = p
        seen = set()
        while cursor.pid not in seen:
            seen.add(cursor.pid)
            if (cursor.pid, cursor.start) in captured:
                targets.append(p)
                break
            if cursor.ppid not in by_pid:
                break
            cursor = by_pid[cursor.ppid]
    handles = []
    try:
        for p in reversed(targets):
            if (p.pid, p.start) not in allowed:
                continue
            try:
                fd = open_target(p)
                if fd is not None:
                    handles.append(fd)
            except (OSError, ProcessLookupError):
                pass
        if not handles:
            return "changed"
        poll = select.poll()
        for fd in handles:
            poll.register(fd, select.POLLIN)
            try:
                signal.pidfd_send_signal(fd, signal.SIGTERM)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + 6
        alive = set(handles)
        while alive and time.monotonic() < deadline:
            for fd, events in poll.poll(100):
                alive.discard(fd)
                poll.unregister(fd)
        for fd in alive:
            try:
                signal.pidfd_send_signal(fd, signal.SIGKILL)
            except ProcessLookupError:
                pass
        return "stopped"
    except OSError:
        return "failed"
    finally:
        for fd in handles:
            os.close(fd)


def stop_docker(group):
    current, error = docker_groups()
    fresh = current.get(group["id"])
    if error or not fresh:
        return "changed"
    # Only IDs actually shown to the user and still in this owned project.
    ids = sorted(set(group["members"]) & set(fresh["members"]))
    if not ids:
        return "changed"
    try:
        command(["/usr/bin/docker", "stop", "--time", "15", *ids], timeout=45)
        return "stopped"
    except (OSError, ValueError, subprocess.SubprocessError):
        return "failed"


class Backend:
    def __init__(self, state_file=None):
        self.path = state_file or Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "omarchy-game-ready/keep.json"
        self.keep = set()
        self.load_keep()
        self.groups = {}
        self.previous = {}
        self.process_previous = {}
        self.watching = False
        self.result = ""
        self.errors = ""

    def load_keep(self):
        try:
            data = json.loads(self.path.read_text())
            self.keep = {s for s in data if isinstance(s, str) and len(s) < 1024} if isinstance(data, list) else set()
        except (OSError, ValueError):
            self.keep = set()

    def snapshot(self):
        self.load_keep()
        now = time.monotonic()
        apps = app_groups(processes())
        containers, error = docker_groups()
        self.groups = {**apps, **containers}
        rows = []
        samples = {}
        process_samples = {}
        for key, group in self.groups.items():
            previous = self.previous.get(key)
            cpu = 0.0
            if group["kind"] == "app":
                for p in group["members"]:
                    identity = (p.pid, p.start)
                    old = self.process_previous.get(identity)
                    if old and now > old[0]:
                        cpu += max(0, (p.cpu - old[1]) / (now - old[0]) * 100)
                    process_samples[identity] = (now, p.cpu)
            elif previous and previous[2] == group["token"] and now > previous[0]:
                cpu = max(0, (group["cpu_total"] - previous[1]) / (now - previous[0]) * 100)
            samples[key] = now, group["cpu_total"], group["token"]
            rows.append({k: group[k] for k in ("id", "name", "kind", "memory", "count")} | {
                "cpu": round(min(cpu, (os.cpu_count() or 1) * 100), 1), "keep": key in self.keep})
        self.previous = samples
        self.process_previous = process_samples
        rows.sort(key=lambda row: (-row["memory"], row["name"].lower()))
        self.errors = error
        return {"rows": rows, "error": error, "result": self.result,
                "memory": sum(r["memory"] for r in rows if not r["keep"]),
                "count": sum(not r["keep"] for r in rows)}

    def handle(self, request):
        action = request.get("action")
        if action == "watch":
            self.watching = request.get("enabled") is True
        elif action == "keep":
            key = request.get("id")
            if key not in self.groups:
                return self.snapshot()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.with_suffix(".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.load_keep()
                if request.get("enabled") is True:
                    self.keep.add(key)
                else:
                    self.keep.discard(key)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(sorted(self.keep)))
                tmp.replace(self.path)
        elif action == "stop":
            self.load_keep()
            # Stop exactly the displayed selection, never discover new targets
            # while executing Stop all. Keep always wins, including single-stop.
            ids = request.get("ids", [])
            if not isinstance(ids, list) or len(ids) > 300 or any(not isinstance(k, str) for k in ids):
                raise ValueError("Invalid selection")
            targets = [self.groups[k] for k in dict.fromkeys(ids) if k in self.groups and k not in self.keep]
            emit({"busy": True})
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda g: stop_docker(g) if g["kind"] == "docker" else stop_app(g), targets))
            self.result = "failed" if "failed" in results else ("changed" if "changed" in results else "stopped")
        elif action != "refresh":
            raise ValueError("Unknown action")
        return self.snapshot()


def emit(state):
    print(json.dumps(state, ensure_ascii=True), flush=True)


def serve():
    backend = Backend()
    emit(backend.snapshot())
    pending = b""
    while True:
        readable, _, _ = select.select([sys.stdin], [], [], 2 if backend.watching else None)
        if readable:
            chunk = os.read(sys.stdin.fileno(), 65536)
            if not chunk:
                return
            pending += chunk
            if len(pending) > 131072:
                pending = b""
                emit({"busy": False, "error": "request"})
                continue
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                try:
                    if len(line) > 65536:
                        raise ValueError("Request too long")
                    request = json.loads(line)
                    if not isinstance(request, dict):
                        raise ValueError("Invalid request")
                    emit(backend.handle(request) | {"busy": False})
                except (OSError, ValueError, TypeError):
                    emit({"busy": False, "error": "request"})
        else:
            emit(backend.snapshot())


if __name__ == "__main__":
    if "--snapshot" in sys.argv:
        emit(Backend().snapshot())
    else:
        serve()
