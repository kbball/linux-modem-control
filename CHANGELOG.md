# Changelog

All notable changes are listed here, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- First version: a Linux port of Mac Modem Control. A GTK 4 / libadwaita app with the same panels (Pat, Direwolf, VardeFM, Mercury, Data2G, Rig Control, Sound card, Levels and tests), a command line (`install`, `configure`, `set`, `run`, `doctor`, `devices`) and the same generated configs, safety checks and update behaviour.
- Linux specifics: ALSA sound cards (listed from `/proc/asound`, resolved per program), card volumes through `amixer`, CM108 `hidraw` detection and a udev rule for PTT access, serial ports from `/dev/ttyUSB*` and `/dev/ttyACM*`, per-user installs under `~/.local` (distribution packages through `pkexec`/`sudo`), XDG paths.
- CI: Python tests with an 80% coverage gate, shellcheck, and the real GTK window under Xvfb.

[Unreleased]: https://github.com/w4kib/linux-modem-control/commits/main
