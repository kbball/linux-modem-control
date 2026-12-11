import pytest

from linux_modem_control import audio
from linux_modem_control.settings import Settings, SettingsStore

CARDS = [
    audio.Card(0, "PCH", "HDA Intel PCH", True, True),
    audio.Card(2, "Device", "USB PnP Sound Device", True, True),
    audio.Card(3, "Speaker", "Speaker only", True, False),
]


@pytest.fixture
def cards():
    return list(CARDS)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Never touch the real ~/.config in a test."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    return tmp_path


@pytest.fixture
def settings():
    s = Settings()
    s.callsign = "W1AW"
    s.audio_input = s.audio_output = "Device"
    return s


@pytest.fixture
def store(tmp_path):
    return SettingsStore(tmp_path / "settings.json")
