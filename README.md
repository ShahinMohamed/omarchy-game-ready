# Game Ready

Omarchy plugin `shahin.game-ready`, with a gamepad readout in the top bar.
Click the gamepad icon to review apps and user-owned Docker Compose projects.

- Groups each application with its child processes, combining installed app helpers.
- Lists groups in descending memory order with live CPU and memory usage.
- **Stop** closes that app family or stops that Docker project's displayed containers.
- **Stop all** acts on the displayed groups, excluding anything marked **Keep**.
- **Keep** selections persist across desktop restarts.
- Apps receive SIGTERM, followed after six seconds by SIGKILL for survivors.
- Docker containers use `docker stop --time 15`; containers and data are retained.

Save work before stopping apps. ChatGPT/Codex is an ordinary app and can be
closed by Stop all. Mark it Keep if you want this chat to stay open.

## Protection boundaries

The plugin runs without sudo. It never stops system services, arbitrary user
services, the compositor, shell, plugins, their helper processes, audio, input,
portals, keyring, networking daemons, or the Docker daemon. Only identifiable
user app scopes are eligible. Unknown process contexts are excluded. Steam,
recognized game launchers, Wine, and detected Steam games are excluded too;
mark any other game or app you want running **Keep** before using Stop all.

Apps are closed by verified process-family membership, not a shared Unix PGID
or a global executable-name match. Linux pidfds and process start times prevent
a stale selection from signalling an unrelated reused PID. A fresh safety
check runs before each action. Newly launched independent apps are not added
to an in-progress Stop all action.

Docker includes only running Compose projects whose working directory exists,
is owned by the current user, and is beneath that user's home. Unmanaged or
unverifiable containers are excluded. Stopping a project also stops its own
downloaders, media servers and VPN containers. Desktop networking stays up;
project-specific services need to be started again through OmaDocker.

CPU 100% means one logical CPU core. App memory is summed RSS, which may count
shared pages more than once; container memory excludes inactive file cache.
The selected memory total is an estimate, not guaranteed reclaimed RAM.
Usage refreshes every two seconds while a panel is open, then monitoring sleeps.
Each monitor's widget starts its own monitor helper only on first opening.
It works independently of the bar's service facade, including custom bars;
Keep selections synchronize through a locked, atomic state file.
There are no network requests or automatic cleanup actions.

## Installation

~~~sh
omarchy plugin add https://github.com/ShahinMohamed/omarchy-game-ready.git --enable
~~~

Game Ready requires Python 3 and Linux pidfd support. The optional Docker view also requires the Docker CLI and access to the Docker daemon.

Copy this directory to `~/.config/omarchy/plugins/shahin.game-ready`, then:

```sh
omarchy plugin validate ~/.config/omarchy/plugins/shahin.game-ready
omarchy plugin enable shahin.game-ready --section right --index 99
```

Remove using `omarchy plugin remove shahin.game-ready --yes`.
Keep preferences are saved in `~/.local/state/omarchy-game-ready/keep.json`.

## Verification

```sh
python3 -B -m unittest discover -s tests -v
python3 -B backend.py --snapshot
```

The safety tests cover critical-service exclusions, app-family separation,
Steam and plugin protection, stale PIDs, Keep selections, exact Stop all
targets, memory sorting, and plain-text rendering of app names.
Live termination was tested on an isolated disposable parent/child app scope,
including the six-second force-close fallback. Existing user apps were not stopped.

## License

[MIT](LICENSE)
