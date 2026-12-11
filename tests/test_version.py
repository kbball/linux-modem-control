import importlib.metadata
from pathlib import Path

import linux_modem_control as pkg


def test_version_matches_version_file():
    assert pkg.__version__ == (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()


def test_installed_copy_falls_back_to_package_metadata(monkeypatch):
    def no_file(self, *a, **k):
        raise OSError

    monkeypatch.setattr(Path, "read_text", no_file)
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "9.9.9")
    assert pkg._version() == "9.9.9"


def test_version_defaults_when_nothing_is_found(monkeypatch):
    def no_file(self, *a, **k):
        raise OSError

    def no_meta(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(Path, "read_text", no_file)
    monkeypatch.setattr(importlib.metadata, "version", no_meta)
    assert pkg._version() == "0.0.0"
