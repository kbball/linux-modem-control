import json
import re
from pathlib import Path

import pytest

from linux_modem_control import cli, hid, paths
from linux_modem_control.settings import SettingsStore

UEVENT = "DRIVER=hid-generic\nHID_ID=0003:00000D8C:0000013A\nHID_NAME=C-Media Electronics Inc.       USB PnP Sound Device\nHID_PHYS=usb-0000:00:14.0-2/input3\n"


def test_parse_uevent():
    assert hid.parse_uevent(UEVENT) == (0x0D8C, 0x013A, "C-Media Electronics Inc. USB PnP Sound Device")
    assert hid.parse_uevent("nothing") is None
    assert hid.parse_uevent("HID_ID=0003:0000046D:0000C52B\n") == (0x046D, 0xC52B, "")


def test_hidraw_devices(tmp_path):
    sysd, dev = tmp_path / "sys", tmp_path / "dev"
    dev.mkdir()
    for n, text in (("hidraw0", UEVENT), ("hidraw1", "HID_ID=0003:0000046D:0000C52B\nHID_NAME=Mouse\n"), ("hidraw2", "junk")):
        (sysd / n / "device").mkdir(parents=True)
        (sysd / n / "device" / "uevent").write_text(text)
        (dev / n).touch()
    (sysd / "hidraw3").mkdir()                     # no uevent at all
    devs = hid.hidraw_devices(str(sysd), str(dev))
    assert [(d.path.rsplit("/", 1)[1], d.is_cm108, d.writable) for d in devs] == [("hidraw0", True, True), ("hidraw1", False, True)]
    assert devs[0].label.endswith("0d8c:013a  C-Media Electronics Inc. USB PnP Sound Device")


def test_set_saves_typed_values(store):
    cli.cmd_set(store, ["callsign=W1AW", "audio_input=Device", "agw_port=9000", "rig_control_enabled=off", "vardefm_tx_gain=0.5",
                        "vardefm_mode=narrow"])
    data = json.loads(store.file.read_text())
    assert (data["callsign"], data["agw_port"], data["rig_control_enabled"], data["vardefm_tx_gain"], data["vardefm_mode"]) == (
        "W1AW", 9000, False, 0.5, "narrow")


@pytest.mark.parametrize("pair", ["nosuch=1", "agw_port=abc", "vardefm_mode=sideways", "rig_control_enabled=maybe",
                                  "callsign=bad call", "input_volumes=1", "justtext"])
def test_set_rejects_bad_input(store, pair):
    with pytest.raises((SystemExit, ValueError)):
        cli.cmd_set(store, [pair])
    assert not store.file.exists()


def test_configure_writes_the_three_configs(store, monkeypatch, cards):
    monkeypatch.setattr("linux_modem_control.audio.cards", lambda: cards)
    cli.cmd_set(SettingsStore(), ["callsign=W1AW", "audio_input=Device", "audio_output=Device"])
    assert cli.cmd_configure(SettingsStore()) == 0
    assert "ADEVICE plughw:2,0 plughw:2,0" in paths.direwolf_conf().read_text()
    assert json.loads(paths.pat_config().read_text())["mycall"] == "W1AW"
    assert paths.mercury_ini().exists()


def test_doctor_reports_missing(monkeypatch, capsys):
    monkeypatch.setattr("linux_modem_control.launch.find", lambda name, override, *a, **k: None)
    monkeypatch.setattr("linux_modem_control.hid.cm108_devices", lambda: [])
    assert cli.cmd_doctor(None) == 1
    out = capsys.readouterr().out
    assert "MISSING direwolf" in out and "MISSING pat" in out and "no CM108 hidraw device" in out and "pinned: pat v1.0.1" in out


def test_doctor_flags_an_unwritable_ptt_device(monkeypatch, capsys):
    monkeypatch.setattr("linux_modem_control.launch.find", lambda name, override, *a, **k: "/usr/bin/" + name)
    bad = hid.HidDevice("/dev/hidraw3", 0x0D8C, 0x13A, "USB PnP", False)
    monkeypatch.setattr("linux_modem_control.hid.cm108_devices", lambda: [bad])
    paths.direwolf_conf().parent.mkdir(parents=True)
    paths.direwolf_conf().touch()
    paths.pat_config().parent.mkdir(parents=True)
    paths.pat_config().touch()
    assert cli.cmd_doctor(None) == 1
    out = capsys.readouterr().out
    assert "BLOCKED PTT /dev/hidraw3" in out
    rule = re.search(r"install (\S+\.rules)", out).group(1)   # the file the message tells people to install must exist
    assert (Path(__file__).resolve().parent.parent / rule).is_file()


def test_devices_lists_everything(monkeypatch, capsys, cards):
    monkeypatch.setattr("linux_modem_control.audio.cards", lambda: cards)
    monkeypatch.setattr("linux_modem_control.hid.hidraw_devices", lambda: [hid.HidDevice("/dev/hidraw3", 0x0D8C, 0x13A, "x", True)])
    monkeypatch.setattr("linux_modem_control.rig.serial_ports", lambda *a: ["/dev/ttyUSB0"])
    assert cli.cmd_devices() == 0
    out = capsys.readouterr().out
    assert "Device" in out and "plughw:2,0" in out and "/dev/hidraw3" in out and "/dev/ttyUSB0" in out


def test_install_runs_each_script_and_stops_on_failure(monkeypatch):
    ran = []

    class R:
        def __init__(self, rc): self.returncode = rc

    def fake_run(argv, check):
        ran.append(argv[2])
        return R(1 if "rigctld" in argv[2] and "libhamlib" in argv[2] else 0)

    monkeypatch.setattr("subprocess.run", fake_run)
    monkeypatch.setattr(cli, "cmd_doctor", lambda store: 0)
    assert cli.cmd_install(["pat", "vardefm"]) == 0 and len(ran) == 2
    assert cli.cmd_install(["rigctld", "pat"]) == 1 and len(ran) == 3        # stopped at the failure
    ran.clear()
    cli.cmd_install([])
    assert len(ran) == 3                                                       # direwolf, pat, vardefm


def test_main_dispatch(monkeypatch, capsys):
    monkeypatch.setattr(cli, "cmd_devices", lambda: 7)
    assert cli.main(["devices"]) == 7
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert "0.1.0" in capsys.readouterr().out


def test_run_execs_the_program(monkeypatch, store):
    cli.cmd_set(SettingsStore(), ["callsign=W1AW", "audio_input=default", "audio_output=default"])
    monkeypatch.setattr("linux_modem_control.launch.find", lambda name, override, *a, **k: "/usr/bin/" + name)
    got = []
    monkeypatch.setattr("os.execv", lambda exe, argv: got.append((exe, argv)))
    cli.cmd_run(SettingsStore(), "pat", False, False)
    assert got[0][0] == "/usr/bin/pat" and got[0][1][1:3] == ["--config", str(paths.pat_config())]
    cli.cmd_run(SettingsStore(), "packet", True, True)
    assert got[1][1][-2:] == ["-x", "a"]
    with pytest.raises(SystemExit):
        cli.cmd_run(SettingsStore(), "mercury", True, True)
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    assert cli.cmd_run(SettingsStore(), "packet", True, False) == 1
