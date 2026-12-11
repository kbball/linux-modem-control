# Linux Modem Control for Winlink

Install and run Pat, Direwolf, VardeFM, Mercury, Data2G and rigctld on Linux. A Python 3 + GTK 4/libadwaita app (`linux_modem_control/`), a CLI in the same package, and pytest. This is the Linux port of `~/code/mac-modem-control` (SwiftUI); behaviour, settings names (snake_case here) and safety rules are meant to match it. Not a Go/React service, so the global architecture rules (hexagonal, Postgres, 80% Go/frontend coverage) do not apply; the git, CHANGELOG, VERSION and plan.md rules do.

## Layout
- Everything except `ui/` is plain Python with no GTK import, so it is tested without a display: `settings`, `config_render`, `launch`, `process`, `station` (the app model), `installer`, `updates`, `levels`, `audio`, `hid`, `rig`, `tnc`, `cli`.
- `station.py` is the model. It touches state on the main thread only and takes a `Scheduler` (`post`, `after`, `background`); the GTK app passes `GLibScheduler`, tests pass a fake. Keep blocking work in `background`.
- `ui/specs.py` is the settings panels as data (checked against `Settings` by a test); `ui/widgets.py` builds rows from it. Use only libadwaita 1.2 APIs (ActionRow + widgets, ComboRow, EntryRow, PasswordEntryRow, MessageDialog); no NavigationSplitView, SpinRow or SwitchRow.
- `tests/test_ui_smoke.py` builds the real window; it skips without GTK and a display. CI runs it under `xvfb-run`.
- `installer.py` pins must match `versions.env` (a test checks it). The Mac repo's pins were reused where Linux archives exist; the Linux SHA-256 values come from the upstream release assets (checked 2026-12-11).

## Hardware and field facts carried over from the Mac project (verified there, on macOS)
- Masters DRA-50 and Digirig Lite are CM108-style USB interfaces: audio plus PTT on a GPIO pin. The Digirig Lite also keys from the audio alone (PTT none, radio VOX off, about 0.7 level). Prefer CM108 PTT.
- One of Direwolf, VardeFM, Mercury or Data2G owns the sound card at a time.
- HF: FX-4CR over CAT works as Hamlib model TS-590S (2031), 115200 baud, flow control None (Hamlib's default RTS/CTS leaves a CH340 cable silent). ALC is not available over CAT on it. A rigctld that listens but no longer answers the radio must be restarted (the app does this once).
- VardeFM only talks to VardeFM; Mercury and Data2G only to their own kind. Receive level matters: VardeFM bursts near -6 dBFS, Direwolf level near 50.
- Calibration tones and transmit tests key the transmitter. Never run them without a dummy load or a quiet frequency.

## Linux-specific, UNVERIFIED on air (do not promote to fact without testing; see docs/app-guide.md)
- How VardeFM and Data2G name ALSA cards in `--audio-in` / `--input-device`: the app passes the card's long name (the bracketed text in `aplay -l`), the way the linux-gateway repo points VardeFM at a unique part of a listed name. Check with `vardefm devices` and `data2g host --list-audio-devices`.
- Direwolf `PTT CM108` finds the hidraw only from a plain `plughw:N,0` ADEVICE, so the app writes the numeric form (looked up at each start). The explicit `ptt_device` setting is the escape hatch.
- amixer control selection for card volumes (Speaker/PCM/Master for output, Mic/Capture for input).
- dnf and pacman package names for Direwolf and Hamlib, and Mercury builds off Debian.
- The linux-gateway repo (`~/code/linux-gateway`) is the reference for what works on a Linux box (udev names, dsnoop/dmix sharing, Data2G loopback bridge). It pins Mercury 1.9.28; this app pins 1.9.27 like the Mac app.

## Conventions
- Python 3.10+ (no 3.11-only features), `ruff` clean, tests with pytest, coverage over 80% on everything except `ui/`.
- Values written into config files or sent to a modem (call sign, locator, device names) are validated first (`settings.is_valid_*`, `config_render.validate`). Pat's `config.json` and our `settings.json` are written 0600 through `write_private`. Never log or store the Winlink password outside Pat's config.
- Programs launched from a settings path must pass `launch.is_trusted_program`.
- Every user-visible change gets a CHANGELOG entry under Unreleased; remaining work only in plan.md.
