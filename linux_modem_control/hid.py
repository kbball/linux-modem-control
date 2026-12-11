"""CM108-style USB interfaces expose a hidraw device whose GPIO pin keys the radio."""
from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass
from pathlib import Path

#: C-Media, the maker of the CM108/CM119 chips in the DRA-50, Digirig and similar interfaces.
CMEDIA_VENDOR = 0x0D8C


@dataclass(frozen=True)
class HidDevice:
    path: str
    vendor: int
    product: int
    name: str
    writable: bool

    @property
    def is_cm108(self) -> bool:
        return self.vendor == CMEDIA_VENDOR

    @property
    def label(self) -> str:
        return f"{self.path}  {self.vendor:04x}:{self.product:04x}  {self.name}".rstrip()


def parse_uevent(text: str) -> tuple[int, int, str] | None:
    """`HID_ID=0003:00000D8C:0000013A` and `HID_NAME=C-Media Electronics Inc.       USB PnP Sound Device`."""
    m = re.search(r"^HID_ID=[0-9A-Fa-f]+:([0-9A-Fa-f]+):([0-9A-Fa-f]+)", text, re.M)
    if not m:
        return None
    name = re.search(r"^HID_NAME=(.*)$", text, re.M)
    return int(m.group(1), 16), int(m.group(2), 16), re.sub(r"\s+", " ", name.group(1)).strip() if name else ""


def hidraw_devices(sys_root: str = "/sys/class/hidraw", dev_root: str = "/dev") -> list[HidDevice]:
    out = []
    for entry in sorted(glob.glob(os.path.join(sys_root, "hidraw*"))):
        base = os.path.basename(entry)
        try:
            parsed = parse_uevent(Path(entry, "device", "uevent").read_text())
        except OSError:
            continue
        if parsed is None:
            continue
        path = os.path.join(dev_root, base)
        out.append(HidDevice(path, parsed[0], parsed[1], parsed[2], os.access(path, os.R_OK | os.W_OK)))
    return out


def cm108_devices() -> list[HidDevice]:
    return [d for d in hidraw_devices() if d.is_cm108]


def user_groups() -> set[str]:
    import grp
    try:
        gid_list = os.getgroups()
        return {grp.getgrgid(g).gr_name for g in gid_list}
    except (KeyError, OSError):
        return set()
