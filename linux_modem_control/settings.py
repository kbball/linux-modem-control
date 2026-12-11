"""Settings and the service model. Pure data: no GTK, no I/O beyond the settings file."""
from __future__ import annotations

import dataclasses
import enum
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class Service(str, enum.Enum):
    DIREWOLF = "direwolf"
    VARDEFM = "vardefm"
    MERCURY = "mercury"
    DATA2G = "data2g"
    PAT = "pat"
    RIGCTLD = "rigctld"

    @property
    def title(self) -> str:
        return {
            Service.DIREWOLF: "Direwolf (packet)",
            Service.VARDEFM: "VardeFM",
            Service.MERCURY: "Mercury (HF)",
            Service.DATA2G: "Data2G (HF)",
            Service.PAT: "Pat",
            Service.RIGCTLD: "Rig Control (rigctld)",
        }[self]

    @property
    def pat_transport(self) -> str | None:
        """The Pat transport name (as in Pat's `listen` list) that reaches this modem."""
        return {
            Service.DIREWOLF: "ax25",
            Service.VARDEFM: "varafm",
            Service.MERCURY: "varahf",
            Service.DATA2G: "varahf",
        }.get(self)

    @property
    def binary_name(self) -> str:
        return "data2g" if self is Service.DATA2G else self.value

    @property
    def is_modem(self) -> bool:
        """Modems own the sound card, so only one may run at a time."""
        return self not in (Service.PAT, Service.RIGCTLD)

    @classmethod
    def modems(cls) -> list["Service"]:
        return [s for s in cls if s.is_modem]


class VardeMode(str, enum.Enum):
    WIDE = "wide"
    NARROW = "narrow"


class ChannelIn(str, enum.Enum):
    LEFT = "left"
    RIGHT = "right"


class ChannelOut(str, enum.Enum):
    LEFT = "left"
    RIGHT = "right"
    BOTH = "both"


class PTTMethod(str, enum.Enum):
    CM108 = "cm108"
    NONE = "none"


class MercuryPTT(str, enum.Enum):
    CM108 = "cm108"
    SERIAL = "serial"
    RIGCTLD = "rigctld"
    NONE = "none"


class Data2gPTT(str, enum.Enum):
    CM108 = "cm108"
    RIGCTLD = "rigctld"
    NONE = "none"


class RigHandshake(str, enum.Enum):
    """Hamlib's serial_handshake. Most USB CAT cables do not wire RTS/CTS."""
    NONE = "None"
    HARDWARE = "Hardware"
    SOFTWARE = "XONXOFF"


_ENUM_FIELDS: dict[str, type[enum.Enum]] = {}  # filled in after the class, from the annotations


@dataclass
class Settings:
    # Station (shared)
    callsign: str = "N0CALL"
    locator: str = "AA00aa"

    # Audio (shared by every modem). An ALSA card id ("Device", from `aplay -l`) or a full PCM name
    # ("plughw:CARD=Device,DEV=0", "default"). Cards are resolved to the right name per program at start.
    audio_input: str = "default"
    audio_output: str = "default"
    audio_in_channel: ChannelIn = ChannelIn.LEFT
    audio_out_channel: ChannelOut = ChannelOut.BOTH

    # Direwolf
    direwolf_baud: int = 1200
    direwolf_ptt: PTTMethod = PTTMethod.CM108
    #: hidraw device for CM108 PTT (/dev/hidraw3). Blank = let Direwolf find it from the sound card.
    ptt_device: str = ""
    #: Leader before each packet and PTT hold after it, in 10 ms units (TXDELAY / TXTAIL).
    direwolf_tx_delay: int = 25
    direwolf_tx_tail: int = 30
    #: Seconds between Direwolf's audio statistics lines (-a), which carry the receive level. 0 = off.
    direwolf_stats_seconds: int = 10
    #: Stations that only speak AX.25 v2.0 (LinBPQ), space or comma separated.
    direwolf_v20_calls: str = ""
    agw_port: int = 8000
    kiss_port: int = 8001

    # VardeFM
    vardefm_mode: VardeMode = VardeMode.WIDE
    vardefm_port: int = 8300
    #: VardeFM's own --ptt spec: none, vox, cm108[:gpio][@path], rts:<port>, ...
    vardefm_ptt: str = "cm108"
    vardefm_tx_gain: float = 1.0
    vardefm_tx_delay: float = 0.15
    vardefm_tx_tail: float = 0.05

    # Mercury (open HF modem, VARA-style TCP)
    mercury_port: int = 8300
    mercury_tx_gain_db: float = 0.0
    mercury_ptt: MercuryPTT = MercuryPTT.CM108
    mercury_ptt_device: str = ""

    # Data2G (open HF data modem, pre-release)
    data2g_port: int = 8380
    data2g_kiss_port: int = 8390
    data2g_output_volume: float = -10.0
    data2g_ptt: Data2gPTT = Data2gPTT.CM108
    data2g_rig_debug: bool = False

    # Rig control: Hamlib's rigctld
    rig_control_enabled: bool = True
    rig_model: int = 3073
    rig_device: str = ""
    rig_baud: int = 19200
    rig_handshake: RigHandshake = RigHandshake.NONE
    rig_port: int = 4532
    rig_conf: str = ""
    rig_verbose: bool = False

    #: Card volumes (0 to 1) to apply when each modem starts, keyed by service name.
    input_volumes: dict[str, float] = field(default_factory=dict)
    output_volumes: dict[str, float] = field(default_factory=dict)

    #: Look up newer releases on GitHub at launch. Off = fully offline.
    check_for_updates: bool = False

    # Pat
    pat_http: str = "localhost:8080"

    #: Optional absolute program paths; empty means search the usual install locations.
    direwolf_path: str = ""
    vardefm_path: str = ""
    pat_path: str = ""
    mercury_path: str = ""
    data2g_path: str = ""
    rigctld_path: str = ""

    # ---- derived -----------------------------------------------------------------------------------

    def program_path(self, service: Service) -> str:
        return getattr(self, f"{service.value}_path")

    def apply_iphone_tested_preset(self) -> None:
        """Values proven on air with a handheld on a Digirig Lite (narrow, long leader). PTT is left alone."""
        self.direwolf_tx_delay = 40
        self.direwolf_tx_tail = 30
        self.vardefm_mode = VardeMode.NARROW
        self.vardefm_tx_delay = 0.4
        self.vardefm_tx_tail = 0.1
        self.vardefm_tx_gain = 0.75

    @property
    def v20_addresses(self) -> list[str]:
        """`direwolf_v20_calls` as valid upper-case call signs (optional -SSID 0 to 15); the rest is dropped."""
        parts = re.split(r"[ ,\n\t]+", self.direwolf_v20_calls)
        return [p.upper() for p in parts if re.fullmatch(r"[A-Za-z0-9]{1,6}(-([0-9]|1[0-5]))?", p)]

    def wants_rigctld(self, service: Service) -> bool:
        if service is Service.MERCURY:
            return self.mercury_ptt is MercuryPTT.RIGCTLD
        if service is Service.DATA2G:
            return self.data2g_ptt is Data2gPTT.RIGCTLD
        return False

    def uses_rigctld(self, service: Service) -> bool:
        return self.rig_control_enabled and self.wants_rigctld(service)


# ---- validation (values are written into config files and sent on a modem's command port) ----------

_CALL_RE = re.compile(r"[A-Za-z0-9]{3,8}(/[A-Za-z0-9]{1,3})?(-[0-9]{1,2})?")
_LOC_RE = re.compile(r"[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2}([0-9]{2})?)?")


def is_valid_callsign(s: str) -> bool:
    return _CALL_RE.fullmatch(s) is not None


def is_valid_locator(s: str) -> bool:
    return _LOC_RE.fullmatch(s) is not None


def is_valid_device_name(s: str) -> bool:
    """A sound device name that is safe inside a quoted config line: no control characters, quotes or backslashes."""
    return bool(s) and not any(ord(c) < 32 or ord(c) == 127 or c in '"\\' for c in s)


# ---- persistence ------------------------------------------------------------------------------------

def _enum_types() -> dict[str, type[enum.Enum]]:
    if not _ENUM_FIELDS:
        hints = {f.name: f.type for f in dataclasses.fields(Settings)}
        for name, t in hints.items():
            cls = globals().get(t) if isinstance(t, str) else t
            if isinstance(cls, type) and issubclass(cls, enum.Enum):
                _ENUM_FIELDS[name] = cls
    return _ENUM_FIELDS


def to_dict(s: Settings) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for f in dataclasses.fields(s):
        v = getattr(s, f.name)
        out[f.name] = v.value if isinstance(v, enum.Enum) else v
    return out


def from_dict(data: dict[str, Any]) -> Settings:
    """Missing keys fall back to defaults and unknown or badly typed ones are ignored, so a file saved by an
    older or newer version still loads."""
    s = Settings()
    enums = _enum_types()
    for f in dataclasses.fields(s):
        if f.name not in data:
            continue
        raw, default = data[f.name], getattr(s, f.name)
        try:
            if f.name in enums:
                value: Any = enums[f.name](raw)
            elif isinstance(default, bool):
                if not isinstance(raw, bool):
                    continue
                value = raw
            elif isinstance(default, int):
                if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                    continue
                value = int(raw)
            elif isinstance(default, float):
                if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                    continue
                value = float(raw)
            elif isinstance(default, str):
                if not isinstance(raw, str):
                    continue
                value = raw
            elif isinstance(default, dict):
                if not isinstance(raw, dict):
                    continue
                value = {str(k): float(v) for k, v in raw.items() if isinstance(v, (int, float))}
            else:
                continue
        except ValueError:
            continue
        setattr(s, f.name, value)
    return s


def write_private(path: Path, data: bytes) -> None:
    """Write `data` to `path` readable only by this user, never even briefly world-readable: a 0600 temporary
    file beside the target, renamed over it. Pat's config (which holds the Winlink password) goes through this."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


class SettingsStore:
    def __init__(self, file: Path | None = None):
        from .paths import settings_file
        self.file = file or settings_file()

    def load(self) -> Settings:
        try:
            data = json.loads(self.file.read_text())
        except (OSError, ValueError):
            return Settings()
        return from_dict(data) if isinstance(data, dict) else Settings()

    def save(self, s: Settings) -> None:
        # Program paths in here are launched by the app, so other accounts must not be able to edit the file.
        write_private(self.file, (json.dumps(to_dict(s), indent=2, sort_keys=True) + "\n").encode())
