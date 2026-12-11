"""Receive-level parsing (Direwolf), radio meter readings (ALC) and read-only radio probes through rigctl."""
from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime

_HEARD = re.compile(r"audio level\s*=\s*(\d+)", re.I)
_STATS = re.compile(r"receive audio levels? CH0 (\d+)", re.I)
_V20 = re.compile(r"([A-Za-z0-9]{1,6}(?:-\d{1,2})?) doesn't understand AX\.25 v2\.2")


@dataclass
class LevelReading:
    value: int
    at: datetime


def direwolf_level(line: str) -> int | None:
    """Direwolf prints its level on every decoded packet ("audio level = 76(...)") and, with -a, in its
    statistics line ("... receive audio level CH0 52"). Both use 0-200."""
    for rx in (_HEARD, _STATS):
        m = rx.search(line)
        if m:
            return int(m.group(1))
    return None


def v20_station(line: str) -> str | None:
    """Direwolf says "W4KIB-15 doesn't understand AX.25 v2.2" when a station answers its v2.2 attempt with FRMR."""
    m = _V20.search(line)
    return m.group(1).upper() if m else None


def dbfs(direwolf_level: int) -> float:
    """Direwolf's scale: 200 is a full-scale swing, so 100 is about -6 dBFS and 50 about -12 dBFS."""
    return -math.inf if direwolf_level <= 0 else 20 * math.log10(direwolf_level / 200)


def parse_alc(output: str) -> float | None:
    """Output of `rigctl get_level ALC`. Anything outside 0...1.5 is noise from a failed read."""
    try:
        v = float(output.strip())
    except ValueError:
        return None
    return v if 0 <= v <= 1.5 else None


KENWOOD_FULL_SCALE = 30
_RM = re.compile(r"RM([0-9])([0-9]{4});")


def parse_kenwood_meter(reply: str) -> tuple[int, int] | None:
    """Kenwood-type meter replies: `RM` + meter number (1 SWR, 2 COMP, 3 ALC) + four digits, 0 to 30."""
    m = _RM.search(reply)
    return (int(m.group(1)), int(m.group(2))) if m else None


@dataclass
class ALCReading:
    """The radio's ALC as Hamlib reports it: 0 to 1, the radio's own 0 to 120 scale divided by 120."""
    value: float = 0.0
    peak: float = 0.0
    valid: bool = False
    full_scale: int = 120

    @property
    def on_radio_scale(self) -> int:
        return round(self.value * self.full_scale)

    @property
    def peak_on_radio_scale(self) -> int:
        return round(self.peak * self.full_scale)


@dataclass
class ALCSample:
    value: float | None   # 0...1 of full_scale; None when there is no ALC reading
    full_scale: int
    source: str
    note: str | None = None
    #: Hamlib could not read ALC on this radio, so later polls should skip it and read the meter directly.
    hamlib_failed: bool = False


def _rigctl(port: int, *args: str, timeout: float) -> str:
    """One command through our rigctld, as `rigctl -m 2` (Hamlib NET rigctl). A hung rigctl is killed."""
    from .launch import find
    exe = find("rigctl", "")
    if not exe:
        return ""
    try:
        r = subprocess.run([exe, "-m", "2", "-r", f"localhost:{port}", *args], capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout


def read_alc_hamlib(port: int, timeout: float = 2) -> float | None:
    return parse_alc(_rigctl(port, "get_level", "ALC", timeout=timeout))


def alc_sample(port: int, try_hamlib: bool, rigctl=_rigctl) -> ALCSample:
    """Hamlib first. Some radios (the FX-4CR answers only the selected meter, not the three Hamlib's TS-590 code
    wants) make that time out, so fall back to asking the radio for its meter with a plain `RM;`. Read-only:
    nothing is selected or set. The FX-4CR keeps reporting meter 1 even while transmitting, so on it ALC is not
    available over CAT."""
    if try_hamlib:
        v = parse_alc(rigctl(port, "get_level", "ALC", timeout=2))
        if v is not None:
            return ALCSample(v, 120, "Hamlib")
    meter = parse_kenwood_meter(rigctl(port, "w", "RM;", timeout=3))
    src = "radio meter (RM;)"
    if meter is None:
        return ALCSample(None, KENWOOD_FULL_SCALE, src, "No meter reply from the radio.", True)
    if meter[0] != 3:
        return ALCSample(None, KENWOOD_FULL_SCALE, src,
                         f"The radio reports meter {meter[0]} (1 SWR, 2 COMP), not ALC. If it stays on that meter "
                         "while transmitting, this radio does not send ALC over CAT: read it on the radio's own "
                         "display.", True)
    return ALCSample(min(1.0, meter[1] / KENWOOD_FULL_SCALE), KENWOOD_FULL_SCALE, src, None, True)


def rig_summary(frequency: str, mode: str) -> str | None:
    """`14078000` and `USB` become "14.078000 MHz USB"."""
    try:
        hz = float(frequency.strip())
    except ValueError:
        return None
    first = (mode.splitlines() or [""])[0].strip()
    return f"{hz / 1_000_000:.6f} MHz" + (f" {first}" if first else "")


def read_rig(port: int, rigctl=_rigctl) -> str:
    return (rig_summary(rigctl(port, "f", timeout=6), rigctl(port, "m", timeout=6))
            or "No answer from the radio. Check the model, serial port, baud rate and flow control.")


def radio_answers(port: int, rigctl=_rigctl) -> bool:
    """Whether rigctld can really talk to the radio: a listening port is not enough, since a rigctld that has
    lost the radio still accepts connections."""
    try:
        float(rigctl(port, "f", timeout=4).strip())
    except ValueError:
        return False
    return True

