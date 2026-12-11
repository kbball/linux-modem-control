"""Command line: the same install / configure / run steps as the app, for a terminal or an SSH session."""
from __future__ import annotations

import argparse
import dataclasses
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence

from . import __version__, audio, config_render, hid, installer, launch, paths, rig
from .settings import Service, Settings, SettingsStore, from_dict, to_dict

RUN_ALIASES = {"packet": Service.DIREWOLF, "vara": Service.VARDEFM, "pat": Service.PAT, "rigctld": Service.RIGCTLD,
               "direwolf": Service.DIREWOLF, "vardefm": Service.VARDEFM, "mercury": Service.MERCURY,
               "data2g": Service.DATA2G}
DEFAULT_INSTALL = [Service.DIREWOLF, Service.PAT, Service.VARDEFM]
GROUP_HINTS = {"audio": "sound cards (usually already granted at login on a desktop)",
               "dialout": "the radio's serial CAT cable (/dev/ttyUSB*, /dev/ttyACM*)"}


def _coerce(settings: Settings, key: str, raw: str) -> Settings:
    """Set one field from text, using the same typing rules as a saved settings file."""
    names = {f.name for f in dataclasses.fields(settings)}
    if key not in names:
        raise SystemExit(f"unknown setting: {key}  (see: {', '.join(sorted(n for n in names if 'volumes' not in n))})")
    data = to_dict(settings)
    cur = data[key]
    if isinstance(cur, bool):
        if raw.lower() not in ("true", "false", "1", "0", "yes", "no", "on", "off"):
            raise SystemExit(f"{key} takes true or false")
        data[key] = raw.lower() in ("true", "1", "yes", "on")
    elif isinstance(cur, int):
        data[key] = int(raw)
    elif isinstance(cur, float):
        data[key] = float(raw)
    elif isinstance(cur, dict):
        raise SystemExit(f"{key} cannot be set here")
    else:
        data[key] = raw
    new = from_dict(data)
    if to_dict(new)[key] != data[key]:
        raise SystemExit(f"{raw!r} is not a valid value for {key}")
    return new


def cmd_set(store: SettingsStore, pairs: list[str]) -> int:
    s = store.load()
    for p in pairs:
        if "=" not in p:
            raise SystemExit(f"expected key=value, got {p!r}")
        k, v = p.split("=", 1)
        s = _coerce(s, k.strip(), v.strip())
    try:
        config_render.validate(s)
    except config_render.ConfigError as e:
        raise SystemExit(str(e)) from None
    store.save(s)
    print(f"saved {store.file}")
    return 0


def cmd_configure(store: SettingsStore) -> int:
    s = store.load()
    config_render.write_all(s, None)
    print(f"wrote {paths.direwolf_conf()}\nwrote {paths.mercury_ini()}\nmerged {paths.pat_config()}")
    print("Set your Winlink password in the app (Pat > Station) or with: pat configure")
    return 0


def cmd_install(names: list[str]) -> int:
    services = [RUN_ALIASES[n] for n in names] if names else DEFAULT_INSTALL
    for svc in services:
        print(f"== {svc.title}")
        rc = subprocess.run(["bash", "-c", installer.script_for(svc)], check=False).returncode
        if rc != 0:
            print(f"{svc.title}: install failed (exit {rc})", file=sys.stderr)
            return rc
    return cmd_doctor(store=None)


def cmd_devices() -> int:
    print("Sound cards (ALSA):")
    for c in audio.cards():
        d = ("in " if c.capture else "") + ("out" if c.playback else "")
        print(f"  {c.id:<14} {c.name}  [{d.strip()}]  -> plughw:{c.index},0")
    if not audio.cards():
        print("  none found (is alsa-utils installed?)")
    print("CM108 / hidraw PTT devices:")
    for h in hid.hidraw_devices():
        print(f"  {h.label}  {'ok' if h.writable else 'NOT WRITABLE: see docs/permissions.md'}")
    print("Serial ports:")
    for p in rig.serial_ports():
        print(f"  {p}")
    return 0


def cmd_doctor(store: SettingsStore | None) -> int:
    s = (store or SettingsStore()).load()
    bad = 0
    for svc in Service:
        exe = launch.find(svc.binary_name, s.program_path(svc))
        print(f"{'ok     ' if exe else 'MISSING'} {svc.binary_name:<9} {exe or ''}")
        bad += exe is None
    rigctl = launch.find("rigctl", "")
    print(f"{'ok     ' if rigctl else 'MISSING'} rigctl    {rigctl or '(comes with hamlib)'}")
    print(f"pinned: pat {installer.PAT_VERSION}, vardefm {installer.VARDEFM_VERSION}, "
          f"mercury {installer.MERCURY_VERSION}, data2g {installer.DATA2G_VERSION}")
    for label, p in (("direwolf.conf", paths.direwolf_conf()), ("pat config.json", paths.pat_config())):
        ok = p.exists()
        print(f"{'ok     ' if ok else 'MISSING'} {label}" + ("" if ok else "  (run: linux-modem-control configure)"))
        bad += not ok
    groups = hid.user_groups()
    for g, why in GROUP_HINTS.items():
        print(f"{'ok     ' if g in groups else 'note   '} group {g}: {why}" + ("" if g in groups else
              f"  (not a member; if something cannot be opened: sudo usermod -aG {g} $USER, then log in again)"))
    cm = hid.cm108_devices()
    if not cm:
        print("note    no CM108 hidraw device found (fine for audio-keyed interfaces or CAT PTT)")
    for h in cm:
        print(f"{'ok     ' if h.writable else 'BLOCKED'} PTT {h.label}" + ("" if h.writable else
              "  (not writable: install packaging/udev/99-linux-modem-control.rules, see docs/permissions.md)"))
        bad += not h.writable
    if not shutil.which("amixer"):
        print("note    amixer not found: card volumes cannot be read or set (install alsa-utils)")
    return 1 if bad else 0


def cmd_run(store: SettingsStore, what: str, tone: bool, yes: bool) -> int:
    svc = RUN_ALIASES[what]
    s = store.load()
    config_render.write_all(s, svc if svc.is_modem else None)
    if tone:
        if svc not in (Service.DIREWOLF, Service.VARDEFM):
            raise SystemExit("tone works with packet (direwolf) and vara (vardefm)")
        print("KEYS THE TRANSMITTER. Use a dummy load or a quiet frequency. Ctrl-C to stop.")
        if not yes and input("Type YES to continue: ").strip() != "YES":
            return 1
        spec = launch.tone_spec(svc, s)
    else:
        spec = launch.spec_for(svc, s)
    print("$", spec.executable, *spec.arguments, file=sys.stderr)
    os.execv(spec.executable, [spec.executable, *spec.arguments])


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="linux-modem-control",
                                 description="Install and run Pat, Direwolf, VardeFM, Mercury and Data2G.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="open the app (the default)")
    i = sub.add_parser("install", help="install programs (default: direwolf pat vardefm)")
    i.add_argument("names", nargs="*", choices=sorted(RUN_ALIASES), metavar="NAME")
    sub.add_parser("configure", help="write Direwolf, Mercury and Pat configs from the saved settings")
    st = sub.add_parser("set", help="change settings: callsign=W1AW locator=FN31 audio_input=Device")
    st.add_argument("pairs", nargs="+", metavar="key=value")
    sub.add_parser("doctor", help="report what is installed and what is missing")
    sub.add_parser("devices", help="list sound cards, PTT devices and serial ports")
    r = sub.add_parser("run", help="run one program in the foreground")
    r.add_argument("what", choices=sorted(RUN_ALIASES))
    r.add_argument("--tone", action="store_true", help="key the transmitter with a test tone (packet or vara)")
    r.add_argument("--yes", action="store_true", help="skip the transmit confirmation")
    a = ap.parse_args(argv)
    store = SettingsStore()
    if a.cmd in (None, "gui"):
        from .ui.app import run as run_gui
        return run_gui()
    if a.cmd == "install":
        return cmd_install(a.names)
    if a.cmd == "configure":
        return cmd_configure(store)
    if a.cmd == "set":
        return cmd_set(store, a.pairs)
    if a.cmd == "doctor":
        return cmd_doctor(store)
    if a.cmd == "devices":
        return cmd_devices()
    return cmd_run(store, a.what, a.tone, a.yes)
