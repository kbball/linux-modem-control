# Linux Modem Control for Winlink

[![CI](https://github.com/w4kib/linux-modem-control/actions/workflows/ci.yml/badge.svg)](https://github.com/w4kib/linux-modem-control/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A GTK 4 / libadwaita desktop app, and a matching command line, to install, configure and run the software for sending Winlink email over amateur radio from a Linux machine:
[Pat](https://github.com/la5nta/pat) (the Winlink client), [Direwolf](https://github.com/wb2osz/direwolf) (1200/9600 baud packet TNC),
[VardeFM](https://github.com/notepid/vardeFM) (a VARA FM-compatible modem), the open HF modems [Mercury](https://github.com/Rhizomatica/mercury) and [Data2G](https://github.com/arodland/Data2G), and Hamlib's `rigctld` for radio control.

This is the Linux sibling of [Mac Modem Control](https://github.com/w4kib/mac-modem-control) and shares its behaviour: same settings, same configs, same safety rules. It is an independent project, not affiliated with or endorsed by the Winlink organization, Pat, Direwolf or any modem's authors.

> **You need an amateur radio license to transmit.** Several features key your transmitter (test tones, transmit tests, every connection). Use a dummy load or a quiet frequency when testing, and follow your country's rules. The software is provided as is, with no warranty (see [LICENSE](LICENSE)).

**Status: first version, 0.1.0.** The settings, config generation, launching, install scripts and logic are covered by tests that run in CI. The GTK window is built and exercised under a virtual display in CI, but it has not yet been used on a real desktop with a radio attached; the Linux-specific audio and PTT paths are marked as unverified in [docs/app-guide.md](docs/app-guide.md).

## What you need

- A Linux desktop (Debian 12+, Ubuntu 22.04+, Fedora, Arch; built for any distribution with GTK 4 and libadwaita 1.2 or newer) on x86-64 or arm64.
- Python 3.10+, PyGObject, GTK 4 and libadwaita from your distribution:

  ```
  sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 alsa-utils     # Debian, Ubuntu
  sudo dnf install python3-gobject gtk4 libadwaita alsa-utils              # Fedora
  sudo pacman -S python-gobject gtk4 libadwaita alsa-utils                 # Arch
  ```
- A radio and a USB sound-card interface (CM108-style: Masters DRA-50, Digirig, AIOC; for HF, a radio with a USB CAT cable).
- A Winlink account and password.

The sound card is shared: only one modem runs at a time.

## Install and run

```
git clone https://github.com/w4kib/linux-modem-control && cd linux-modem-control
make app-install          # pipx (or pip --user), plus a launcher and icon under ~/.local   (or just: make run)
linux-modem-control       # opens the app (open a new terminal first if the command is not found: ~/.local/bin must be on your PATH)
```

In the app, set your call sign and locator (Pat > Settings), pick your sound card (Audio), press **Install** on each program you want, then **Start**.
Installs need no root except the distribution packages (Direwolf, Hamlib, and Mercury's build libraries), which ask for your password through `pkexec` (or `sudo` in a terminal). Pat, VardeFM, Data2G and Mercury go under `~/.local`.

**PTT permission.** CM108-style interfaces key the radio through a `hidraw` device that only root may open by default. Run `make udev` once, replug the interface, and restart the modem ([docs/permissions.md](docs/permissions.md)). `make doctor` tells you if it is still blocked.

## Command line (no GUI)

```
linux-modem-control set callsign=W1AW locator=FN31pr audio_input=Device audio_output=Device
linux-modem-control devices        # sound cards (use the id in the first column), hidraw PTT devices, serial ports
linux-modem-control install        # direwolf, pat, vardefm   (or: install mercury data2g rigctld)
linux-modem-control configure      # writes direwolf.conf, mercury.ini and merges Pat's config.json
pat configure                      # set your Winlink password

linux-modem-control run packet     # terminal 1: Direwolf (AGW on 8000)   -- or --  run vara   (VardeFM, port 8300)
linux-modem-control run pat        # terminal 2: Pat web UI at http://localhost:8080
linux-modem-control doctor
```

## Documentation

- [App guide](docs/app-guide.md): panels, modems, rig control, levels and test tones, what is verified and what is not.
- [Permissions](docs/permissions.md): audio, hidraw PTT and serial access.
- [Third-party software and licenses](docs/third-party.md).
- [Changelog](CHANGELOG.md), [Contributing](CONTRIBUTING.md), [Security](SECURITY.md), [Plan](plan.md).

## Good to know

- Configuration is regenerated on every start and never overwrites what is yours: Direwolf's and Mercury's files are app-owned; Pat's `config.json` is merged in place (your password, rigs and forms are kept) after a one-time backup.
- VardeFM only connects to other VardeFM stations. It cannot reach real VARA FM gateways. Mercury and Data2G only talk to their own kind too.
- Calibration tones and transmit tests key the transmitter; the app keeps them off until you enable them and confirms each one.
- Versions of the installed programs are pinned in `versions.env`. The app can check GitHub at launch for newer releases and offer an Update button. This is off by default; it is the only network call the app makes by itself.
- Settings live in `~/.config/linux-modem-control/`. Your Winlink password stays in Pat's own config (mode 0600) and is never written anywhere else by this project.

## Development

```
make test       # pytest (the GTK smoke test runs only where GTK 4 and a display exist; CI uses xvfb-run)
make cover      # fails under 80% coverage
make lint       # shellcheck, ruff, compile check
```

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). The programs this app installs (Pat, Direwolf, VardeFM, Mercury, Data2G, Hamlib) are not part of this repository; each is fetched from its own project or your distribution and keeps its own license. See [third-party software](docs/third-party.md).
