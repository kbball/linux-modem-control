"""Linux Modem Control for Winlink: install and run Pat, Direwolf, VardeFM, Mercury, Data2G and rigctld."""
from __future__ import annotations

from pathlib import Path


def _version() -> str:
    for p in (Path(__file__).resolve().parent.parent / "VERSION", Path(__file__).resolve().parent / "VERSION"):
        try:
            return p.read_text().strip()
        except OSError:
            continue
    try:  # an installed copy (pipx, pip) has no VERSION file beside it; the package metadata carries it
        from importlib.metadata import version

        return version("linux-modem-control")
    except Exception:
        return "0.0.0"


__version__ = _version()
