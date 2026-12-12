# Changelog

All notable changes are listed here, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- First version: a Linux port of Mac Modem Control. A GTK 4 / libadwaita app with the same panels (Pat, Direwolf, VardeFM, Mercury, Data2G, Rig Control, Sound card, Levels and tests), a command line (`install`, `configure`, `set`, `run`, `doctor`, `devices`) and the same generated configs, safety checks and update behaviour.
- Linux specifics: ALSA sound cards (listed from `/proc/asound`, resolved per program), card volumes through `amixer`, CM108 `hidraw` detection and a udev rule for PTT access, serial ports from `/dev/ttyUSB*` and `/dev/ttyACM*`, per-user installs under `~/.local` (distribution packages through `pkexec`/`sudo`), XDG paths.
- CI: Python tests with an 80% coverage gate, shellcheck, and the real GTK window under Xvfb.

### Fixed
- Starting Rig Control on a serial port the account cannot open (usually not in the `dialout` group) now stops with a clear message and the fix, instead of Hamlib's "Permission denied" log.
- An installed copy (pipx or pip) showed version 0.0.0 because the `VERSION` file is not shipped inside the package. It now reads the package metadata, which is built from `VERSION`.
- The app-menu launcher written by `make app-install` now uses the absolute path of `linux-modem-control`, so it starts from the menu even when the desktop session does not have `~/.local/bin` on its PATH. The icon cache is refreshed too.
- `make app-install` failed with "No module named pip" on systems without pip. It now uses pipx (with system site packages, so the distribution's GTK bindings are visible) when present, falls back to `pip --user`, and otherwise says which package to install. It runs `pipx ensurepath` and warns when `~/.local/bin` is not on your PATH.
- `doctor` named the udev rule as `packaging/udev/99-linux-modem-control.rules`; the file is `packaging/99-linux-modem-control.rules`.

### Security
- A tone test can no longer keep the transmitter keyed after the app is gone: tones run under `timeout` (SIGINT at the end of the test, SIGKILL 3 s later), every program the app starts gets SIGTERM if the app dies (Linux `PR_SET_PDEATHSIG`), and quitting kills anything still running after the grace period.
- The root steps of an install run the package manager, `pkexec` and `sudo` from the system folders only, never from `~/.local/bin` or `~/go/bin`.
- Install and update downloads refuse any redirect away from HTTPS.
- A program path in Settings must also have every folder on the way to it (as written and after symlinks) safe from other users, and the automatic lookup skips relative `PATH` entries.

[Unreleased]: https://github.com/w4kib/linux-modem-control/commits/main
