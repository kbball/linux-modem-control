"""Hamlib model list, serial speeds and the serial ports a radio's CAT cable could be."""
from __future__ import annotations

import glob
import re
import subprocess
from dataclasses import dataclass

COMMON_BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]


@dataclass(frozen=True)
class RigModel:
    id: int
    name: str


def parse_speed_range(dump: str) -> tuple[int, int] | None:
    """"Serial speed: 4800..115200 baud, 8N1, ctrl=CTS/RTS" from `rigctl -u`: the speeds Hamlib allows."""
    for line in dump.splitlines():
        if "Serial speed:" in line:
            m = re.search(r"(\d+)\.\.(\d+)", line)
            if m and int(m.group(1)) <= int(m.group(2)):
                return int(m.group(1)), int(m.group(2))
    return None


def parse_models(output: str) -> list[RigModel]:
    """Parse `rigctld -l`: columns are separated by two or more spaces."""
    models = []
    for line in output.splitlines():
        cols = [c.strip() for c in re.split(r"\s{2,}", line.strip()) if c.strip()]
        if len(cols) >= 3 and cols[0].isdigit():
            models.append(RigModel(int(cols[0]), f"{cols[1]} {cols[2]}"))
    return models


def _capture(argv: list[str], timeout: float = 10) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False,
                              stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def models(rigctld: str) -> list[RigModel]:
    """Hamlib's model list, from the installed rigctld. Empty if it is not installed."""
    return parse_models(_capture([rigctld, "-l"]))


def speed_range(model: int, rigctl: str) -> tuple[int, int] | None:
    """Asks Hamlib about a model. This only prints its capability table; it never opens the radio."""
    return parse_speed_range(_capture([rigctl, "-m", str(model), "-u"]))


def serial_ports(patterns: tuple[str, ...] = ("/dev/ttyUSB*", "/dev/ttyACM*")) -> list[str]:
    """Serial ports a radio's CAT cable could appear as (USB serial adapters and CDC-ACM devices)."""
    return sorted(p for pat in patterns for p in glob.glob(pat))
