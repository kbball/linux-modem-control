"""Where things live. XDG directories, with the environment honoured so tests can redirect them."""
from __future__ import annotations

import os
from pathlib import Path

APP_DIR = "linux-modem-control"


def _xdg(var: str, fallback: str) -> Path:
    v = os.environ.get(var, "")
    return Path(v) if v and os.path.isabs(v) else Path.home() / fallback


def config_home() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config")


def data_home() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share")


def support_dir() -> Path:
    return config_home() / APP_DIR


def settings_file() -> Path:
    return support_dir() / "settings.json"


def direwolf_conf() -> Path:
    return support_dir() / "direwolf.conf"


def mercury_ini() -> Path:
    return support_dir() / "mercury.ini"


def pat_config_dir() -> Path:
    return config_home() / "pat"


def pat_config() -> Path:
    return pat_config_dir() / "config.json"


def pat_backup(pat_config_file: Path | None = None) -> Path:
    p = pat_config_file or pat_config()
    return p.with_name(p.name + ".linux-modem-control.bak")


def bin_dir() -> Path:
    """Where the installer puts programs that do not need root (Pat, VardeFM, Data2G, Mercury)."""
    return Path.home() / ".local" / "bin"


def tools_dir() -> Path:
    return data_home() / APP_DIR
