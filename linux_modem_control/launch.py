"""What to run for each service: executable lookup, trust checks and command lines."""
from __future__ import annotations

import enum
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from collections.abc import Callable

from . import audio, hid, paths
from .settings import (Data2gPTT, MercuryPTT, Service, Settings)


class LaunchError(Exception):
    pass


@dataclass
class LaunchSpec:
    executable: str
    arguments: list[str]
    environment: dict[str, str] | None = field(default=None)


def search_dirs() -> list[str]:
    home = str(Path.home())
    return [f"{home}/.local/bin", f"{home}/go/bin", f"{home}/bin", "/usr/local/bin", "/usr/bin", "/usr/sbin", "/bin"]


def is_executable(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def _ancestors(path: str) -> list[str]:
    out, d = [], os.path.dirname(path)
    while True:
        out.append(d)
        parent = os.path.dirname(d)
        if parent == d:
            return out
        d = parent


def _is_safe_dir(d: str) -> bool:
    """Owned by you or root, and not writable by group or others unless the sticky bit stops them renaming or
    replacing what they do not own (as on /tmp)."""
    try:
        st = os.stat(d)
    except OSError:
        return False
    if st.st_uid not in (os.getuid(), 0):
        return False
    return not (st.st_mode & 0o022 and not st.st_mode & stat.S_ISVTX)


def is_trusted_program(path: str) -> bool:
    """A program path from the settings is only used when other accounts cannot have swapped it: the program must
    be owned by you or root and not writable by group or others, and every folder on the way to it must be safe
    (see `_is_safe_dir`), both along the path as written and along the path its symlinks resolve to. Checking only
    the target would let whoever controls the folder holding a symlink repoint it after the check.
    A path that does not exist passes here (the caller reports it as missing)."""
    given = os.path.abspath(path)
    real = os.path.realpath(path)
    try:
        st = os.stat(real)
    except OSError:
        return True
    if st.st_uid not in (os.getuid(), 0) or st.st_mode & 0o022:
        return False
    return all(_is_safe_dir(d) for d in {*_ancestors(given), *_ancestors(real)})


def untrusted_message(name: str, path: str) -> str:
    return (f"The {name} path in Settings ({path}) is not trusted: it must be owned by you, not writable by other "
            "users, and every folder on the way to it (and to where a symlink points) must be owned by you or root and "
            "not writable by other users. Fix the permissions (chmod go-w) or clear the path.")


def require_trusted(name: str, override: str, file_exists: Callable[[str], bool] = is_executable,
                    trusted: Callable[[str], bool] = is_trusted_program) -> None:
    if not override:
        return
    o = os.path.expanduser(override)
    if file_exists(o) and not trusted(o):
        raise LaunchError(untrusted_message(name, override))


def find(name: str, override: str, file_exists: Callable[[str], bool] = is_executable,
         trusted: Callable[[str], bool] = is_trusted_program, dirs: list[str] | None = None) -> str | None:
    """Desktop launchers do not give apps the shell's PATH, so look in the usual places first, then PATH."""
    if override:
        o = os.path.expanduser(override)
        return o if file_exists(o) and trusted(o) else None
    # Relative PATH entries ("." or "bin") would resolve against whatever folder the app was started from.
    path_dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(d)] if dirs is None else []
    for d in [*(dirs if dirs is not None else search_dirs()), *path_dirs]:
        p = os.path.join(d, name)
        if file_exists(p):
            return p
    return None


def num(d: float) -> str:
    """Like C's %g: 1.0 -> "1", 0.15 -> "0.15", -10.0 -> "-10"."""
    return f"{d:g}"


class DirewolfTone(str, enum.Enum):
    """What a Direwolf calibration tone sends: alternating mark/space, mark only, space only, or silence with PTT."""
    ALTERNATING = "a"
    MARK = "m"
    SPACE = "s"
    PTT_ONLY = "p"


def mercury_ptt_method(p: MercuryPTT) -> str:
    """Mercury's -P takes none, hamlib, serial, cm108 or hermes_shm. Our "rigctld" is Hamlib talking to a rigctld."""
    return "hamlib" if p is MercuryPTT.RIGCTLD else p.value


def mercury_args(s: Settings, ini: str, cards: list[audio.Card]) -> list[str]:
    a = ["-C", ini, "-x", "alsa", "-i", audio.pcm_for(s.audio_input, cards), "-o", audio.pcm_for(s.audio_output, cards),
         "-p", str(s.mercury_port), "-k", s.audio_in_channel.value, "-P", mercury_ptt_method(s.mercury_ptt)]
    if s.mercury_ptt is MercuryPTT.RIGCTLD:
        a += ["-R", "2", "-A", f"localhost:{s.rig_port}"]  # -R 2 is Hamlib's NET rigctl model; -A is its address
    elif s.mercury_ptt is not MercuryPTT.NONE and s.mercury_ptt_device:
        a += ["-A", s.mercury_ptt_device]
    return a


def data2g_args(s: Settings, cards: list[audio.Card]) -> list[str]:
    """Flags as verified on the Linux gateway (`data2g host --help`); `--no-rig` keeps Data2G's own rig control and
    PTT off."""
    if s.data2g_ptt is Data2gPTT.CM108:
        ptt = ["--ptt-method", "cm108", "--rig-model", "0"]
    elif s.data2g_ptt is Data2gPTT.RIGCTLD:
        ptt = ["--rig-model", "2", "--rig-device", f"localhost:{s.rig_port}", "--ptt-method", "cat"]
    else:
        ptt = ["--no-rig"]
    debug = ["--rig-debug"] if s.data2g_rig_debug and s.data2g_ptt is not Data2gPTT.NONE else []
    return ["host", "--input-device", audio.listed_name_for(s.audio_input, cards),
            "--output-device", audio.listed_name_for(s.audio_output, cards),
            "--command-port", str(s.data2g_port), "--kiss-port", str(s.data2g_kiss_port),
            "--output-volume", num(s.data2g_output_volume), *ptt, *debug]


def rigctld_args(s: Settings) -> list[str]:
    """Bound to localhost: rigctld has no login and accepts commands that key the radio."""
    conf = [f"serial_handshake={s.rig_handshake.value}"] + ([s.rig_conf] if s.rig_conf else [])
    a = ["-m", str(s.rig_model), "-r", s.rig_device, "-s", str(s.rig_baud), "-t", str(s.rig_port), "-T", "127.0.0.1",
         f"--set-conf={','.join(conf)}"]
    if s.rig_verbose:
        a.append("-vvvv")
    return a


def _exe(service: Service, s: Settings, file_exists, trusted) -> str:
    name, override = service.binary_name, s.program_path(service)
    require_trusted(name, override, file_exists, trusted)
    exe = find(name, override, file_exists, trusted)
    if not exe:
        raise LaunchError(f"{name} not found. Press Install, or set its path in Settings.")
    return exe


def _check_serial_access(device: str, groups: Callable[[], set[str]]) -> None:
    """A port that exists but cannot be opened read-write makes rigctld fail with a wall of Hamlib log. Say why
    and how to fix it instead. A missing port is left to rigctld (and the app's own "not connected" check)."""
    if not os.path.exists(device) or os.access(device, os.R_OK | os.W_OK):
        return
    if "dialout" in groups():
        fix = "Another program may have it open, or the udev rules block it."
    else:
        fix = ("Your account is not in the dialout group. Run: sudo usermod -aG dialout $USER, then log out and "
               "back in (a new terminal is not enough).")
    raise LaunchError(f"Permission denied opening {device}. {fix}")


def spec_for(service: Service, s: Settings, *, direwolf_conf: str | None = None, pat_config: str | None = None,
             mercury_ini: str | None = None, cards: list[audio.Card] | None = None,
             file_exists: Callable[[str], bool] = is_executable,
             trusted: Callable[[str], bool] = is_trusted_program,
             groups: Callable[[], set[str]] = hid.user_groups) -> LaunchSpec:
    direwolf_conf = direwolf_conf or str(paths.direwolf_conf())
    pat_config = pat_config or str(paths.pat_config())
    mercury_ini = mercury_ini or str(paths.mercury_ini())
    if service is Service.RIGCTLD and not s.rig_device:
        raise LaunchError("Choose the radio's serial port in Rig Control settings first.")
    if service is Service.RIGCTLD:
        _check_serial_access(s.rig_device, groups)
    exe = _exe(service, s, file_exists, trusted)
    cards = audio.cards() if cards is None else cards
    if service is Service.DIREWOLF:
        args = ["-t", "0", "-a", str(s.direwolf_stats_seconds), "-c", direwolf_conf]
    elif service is Service.VARDEFM:
        args = ["modem", "--mode", s.vardefm_mode.value,
                "--audio-in", audio.listed_name_for(s.audio_input, cards),
                "--audio-out", audio.listed_name_for(s.audio_output, cards),
                "--in-channel", s.audio_in_channel.value, "--out-channel", s.audio_out_channel.value,
                "--ptt", s.vardefm_ptt, "--tx-gain", num(s.vardefm_tx_gain),
                "--txdelay", num(s.vardefm_tx_delay), "--txtail", num(s.vardefm_tx_tail),
                "--port", str(s.vardefm_port)]
    elif service is Service.MERCURY:
        args = mercury_args(s, mercury_ini, cards)
    elif service is Service.DATA2G:
        args = data2g_args(s, cards)
    elif service is Service.PAT:
        args = ["--config", pat_config, "http"]
    else:
        args = rigctld_args(s)
    return LaunchSpec(exe, args)


def tone_spec(service: Service, s: Settings, tone: DirewolfTone = DirewolfTone.ALTERNATING, seconds: int = 10,
              freq_hz: int = 1000, level: float = 1.0, *, direwolf_conf: str | None = None,
              cards: list[audio.Card] | None = None, file_exists: Callable[[str], bool] = is_executable,
              trusted: Callable[[str], bool] = is_trusted_program) -> LaunchSpec:
    """The command that keys the radio and plays a test tone, run under coreutils `timeout` so it ends on time
    even if the app is gone: Direwolf's -x runs until interrupted, and VardeFM's ends by itself (the limit is a
    backstop). `timeout` sends SIGINT first, as Ctrl-C, so the program releases PTT, then SIGKILL."""
    direwolf_conf = direwolf_conf or str(paths.direwolf_conf())
    if service is Service.DIREWOLF:
        exe, args, limit = _exe(service, s, file_exists, trusted), ["-t", "0", "-c", direwolf_conf, "-x", tone.value], seconds
    elif service is Service.VARDEFM:
        cards = audio.cards() if cards is None else cards
        exe = _exe(service, s, file_exists, trusted)
        args = ["tone", "--audio-out", audio.listed_name_for(s.audio_output, cards),
                "--out-channel", s.audio_out_channel.value, "--ptt", s.vardefm_ptt,
                "--freq", str(freq_hz), "--level", num(level), "--seconds", str(seconds)]
        limit = seconds + TONE_BACKSTOP_SECONDS
    else:
        raise LaunchError(f"{service.title} has no tone command. Use the transmit test.")
    t = next((p for p in TIMEOUT_PATHS if file_exists(p)), None)
    if t is None:
        raise LaunchError("coreutils `timeout` was not found, so the tone was not started (it would have no time limit).")
    return LaunchSpec(t, ["--signal=INT", f"--kill-after={TONE_KILL_AFTER_SECONDS}", str(limit), exe, *args])


#: System locations only: a `timeout` earlier in the user's PATH must not decide when the transmitter stops.
TIMEOUT_PATHS = ("/usr/bin/timeout", "/bin/timeout")
TONE_BACKSTOP_SECONDS = 3
TONE_KILL_AFTER_SECONDS = 3
