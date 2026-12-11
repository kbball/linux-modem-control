# Plan: remaining work

Only what is left. Delete items when done; record decisions with their reasons at the bottom.

## Before calling 0.1.0 released
- [ ] Run the app on a real Linux desktop (GNOME and KDE) with a CM108 interface and a radio on a dummy load: start/stop every modem, install buttons, pickers, tone and transmit tests. The GTK window has only been built under Xvfb in CI.
- [ ] Verify the device names the modems accept on Linux: `vardefm devices` vs the card's long name, `data2g host --list-audio-devices` vs the same, Mercury `-x alsa -i plughw:N,0`. Fix `audio.listed_name_for` if they differ.
- [ ] Verify Direwolf `PTT CM108` with the numeric `plughw:N,0` ADEVICE and with `ptt_device` set; verify `uaccess` in `packaging/99-linux-modem-control.rules` on a desktop and note a headless alternative.
- [ ] Verify the amixer control choice on a DRA-50 (`Speaker`, `Mic`) and a Digirig Lite.
- [ ] Verify Mercury builds and Data2G runs on Fedora and Arch (the dnf/pacman package names in `installer.py` are unchecked); note the glibc requirement of the Data2G bundle.
- [ ] Take screenshots for the README (the Mac repo renders them in CI; do the same under Xvfb).

## Later
- [ ] Packaging: a `.deb` and a Flatpak or AppImage. A Flatpak sandbox would need device and host-spawn permissions, which is why it is not first.
- [ ] ARDOP: `ardopcf` has a Linux audio backend (the Mac port skipped it). Add it as a modem once the rest is verified.
- [ ] Pin the GitHub Actions by commit SHA and add Dependabot, as the Mac repo does (setup-python is on a tag for now).
- [ ] Optional dsnoop/dmix sharing so two programs can hear one card at once, as the linux-gateway does.

## Decisions
- **Python + GTK4/libadwaita, not a web UI or a Swift port (2026-12-11).** The owner wanted a native Linux GUI. Swift would need the toolchain on every box; Python and PyGObject come from the distribution.
- **Per-user installs where no root is needed (2026-12-11).** Pat, VardeFM, Data2G and Mercury go under `~/.local`; only distribution packages use `pkexec`/`sudo`. Pat uses the release tarball (distribution-neutral, pinned SHA-256) instead of `go install`.
- **Mercury pinned at 1.9.27 like the Mac app (2026-12-11),** although the linux-gateway runs 1.9.28. Revisit when both are retested together; Mercury versions do not always interoperate.
