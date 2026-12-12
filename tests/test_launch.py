import os
import stat

import pytest

from linux_modem_control import launch
from linux_modem_control.launch import DirewolfTone, LaunchError
from linux_modem_control.settings import (ChannelIn, Data2gPTT, MercuryPTT, RigHandshake, Service, VardeMode)

ALWAYS = lambda p: True  # noqa: E731


def spec(service, s, cards, **kw):
    return launch.spec_for(service, s, cards=cards, file_exists=ALWAYS, trusted=ALWAYS,
                           direwolf_conf="/c/dw.conf", pat_config="/c/pat.json", mercury_ini="/c/m.ini", **kw)


def test_direwolf(settings, cards):
    sp = spec(Service.DIREWOLF, settings, cards)
    assert sp.arguments == ["-t", "0", "-a", "10", "-c", "/c/dw.conf"]
    assert sp.executable.endswith("/direwolf")


def test_vardefm_uses_the_listed_card_name(settings, cards):
    settings.vardefm_mode = VardeMode.NARROW
    settings.vardefm_tx_gain = 0.75
    a = spec(Service.VARDEFM, settings, cards).arguments
    assert a[:2] == ["modem", "--mode"] and "narrow" in a
    assert a[a.index("--audio-in") + 1] == "USB PnP Sound Device"
    assert a[a.index("--tx-gain") + 1] == "0.75" and a[a.index("--txdelay") + 1] == "0.15"
    assert a[a.index("--ptt") + 1] == "cm108" and a[a.index("--port") + 1] == "8300"


def test_mercury(settings, cards):
    a = spec(Service.MERCURY, settings, cards).arguments
    assert a[:8] == ["-C", "/c/m.ini", "-x", "alsa", "-i", "plughw:2,0", "-o", "plughw:2,0"]
    assert a[a.index("-P") + 1] == "cm108" and "-R" not in a
    settings.mercury_ptt = MercuryPTT.RIGCTLD
    a = spec(Service.MERCURY, settings, cards).arguments
    assert a[a.index("-P") + 1] == "hamlib" and a[-4:] == ["-R", "2", "-A", "localhost:4532"]
    settings.mercury_ptt = MercuryPTT.SERIAL
    settings.mercury_ptt_device = "/dev/ttyUSB1"
    settings.audio_in_channel = ChannelIn.RIGHT
    a = spec(Service.MERCURY, settings, cards).arguments
    assert a[-2:] == ["-A", "/dev/ttyUSB1"] and a[a.index("-k") + 1] == "right"


def test_data2g(settings, cards):
    a = spec(Service.DATA2G, settings, cards).arguments
    assert a[0] == "host" and a[a.index("--input-device") + 1] == "USB PnP Sound Device"
    assert a[a.index("--output-volume") + 1] == "-10"
    assert a[-4:] == ["--ptt-method", "cm108", "--rig-model", "0"]
    settings.data2g_ptt = Data2gPTT.RIGCTLD
    settings.data2g_rig_debug = True
    a = spec(Service.DATA2G, settings, cards).arguments
    assert "--rig-device" in a and "localhost:4532" in a and a[-1] == "--rig-debug"
    settings.data2g_ptt = Data2gPTT.NONE
    a = spec(Service.DATA2G, settings, cards).arguments
    assert "--no-rig" in a and "--rig-debug" not in a


def test_pat_and_rigctld(settings, cards):
    assert spec(Service.PAT, settings, cards).arguments == ["--config", "/c/pat.json", "http"]
    with pytest.raises(LaunchError, match="serial port"):
        spec(Service.RIGCTLD, settings, cards)
    settings.rig_device = "/dev/ttyUSB0"
    settings.rig_conf = "civaddr=0xB6"
    settings.rig_verbose = True
    a = spec(Service.RIGCTLD, settings, cards).arguments
    assert a[:4] == ["-m", "3073", "-r", "/dev/ttyUSB0"] and "127.0.0.1" in a
    assert "--set-conf=serial_handshake=None,civaddr=0xB6" in a and a[-1] == "-vvvv"
    settings.rig_handshake = RigHandshake.HARDWARE
    settings.rig_conf = ""
    assert "--set-conf=serial_handshake=Hardware" in spec(Service.RIGCTLD, settings, cards).arguments


def test_missing_program(settings, cards):
    with pytest.raises(LaunchError, match="direwolf not found"):
        launch.spec_for(Service.DIREWOLF, settings, cards=cards, file_exists=lambda p: False, trusted=ALWAYS)


def test_find_search_order_and_override():
    present = {"/usr/bin/pat", "/home/u/.local/bin/pat"}
    dirs = ["/home/u/.local/bin", "/usr/bin"]
    assert launch.find("pat", "", present.__contains__, ALWAYS, dirs) == "/home/u/.local/bin/pat"
    assert launch.find("pat", "/usr/bin/pat", present.__contains__, ALWAYS, dirs) == "/usr/bin/pat"
    assert launch.find("pat", "/opt/pat", present.__contains__, ALWAYS, dirs) is None   # an override never falls back
    assert launch.find("pat", "/usr/bin/pat", present.__contains__, lambda p: False, dirs) is None
    assert launch.find("nope", "", present.__contains__, ALWAYS, dirs) is None


def test_untrusted_override_is_refused(settings, cards):
    settings.direwolf_path = "/opt/evil/direwolf"
    with pytest.raises(LaunchError, match="not trusted"):
        launch.spec_for(Service.DIREWOLF, settings, cards=cards, file_exists=ALWAYS, trusted=lambda p: False)


def test_is_trusted_program(tmp_path):
    prog = tmp_path / "prog"
    prog.write_text("#!/bin/sh\n")
    prog.chmod(0o755)
    assert launch.is_trusted_program(str(prog))
    prog.chmod(0o775)                       # group-writable
    assert not launch.is_trusted_program(str(prog))
    prog.chmod(0o755)
    tmp_path.chmod(0o777)                   # world-writable folder, no sticky bit
    assert not launch.is_trusted_program(str(prog))
    tmp_path.chmod(0o777 | stat.S_ISVTX)
    assert launch.is_trusted_program(str(prog))
    assert launch.is_trusted_program(str(tmp_path / "missing"))   # reported as missing by the caller
    tmp_path.chmod(0o755)


def test_tones(settings, cards):
    d = launch.tone_spec(Service.DIREWOLF, settings, DirewolfTone.MARK, seconds=5, direwolf_conf="/c/dw", cards=cards,
                         file_exists=ALWAYS, trusted=ALWAYS)
    # Under timeout, so the transmitter is released on time even if the app is gone.
    assert d.executable == "/usr/bin/timeout"
    assert d.arguments[:3] == ["--signal=INT", "--kill-after=3", "5"] and d.arguments[3].endswith("/direwolf")
    assert d.arguments[4:] == ["-t", "0", "-c", "/c/dw", "-x", "m"]
    v = launch.tone_spec(Service.VARDEFM, settings, seconds=7, freq_hz=1500, level=0.5, cards=cards,
                         file_exists=ALWAYS, trusted=ALWAYS)
    assert v.arguments[2] == "10"   # VardeFM ends itself after 7 s; the limit is a backstop
    assert v.arguments[4] == "tone" and v.arguments[-8:] == ["--ptt", "cm108", "--freq", "1500", "--level", "0.5", "--seconds", "7"]
    with pytest.raises(LaunchError, match="no tone command"):
        launch.tone_spec(Service.MERCURY, settings, cards=cards)


def test_tone_uses_only_the_system_timeout_and_refuses_without_one(settings, cards):
    present = {"/bin/timeout", "/home/u/.local/bin/direwolf"}
    d = launch.tone_spec(Service.DIREWOLF, settings, cards=cards, file_exists=lambda p: p in present or p.endswith("direwolf"),
                         trusted=ALWAYS)
    assert d.executable == "/bin/timeout"
    with pytest.raises(LaunchError, match="timeout"):
        launch.tone_spec(Service.DIREWOLF, settings, cards=cards, file_exists=lambda p: "timeout" not in p, trusted=ALWAYS)


def test_symlink_in_an_unsafe_folder_is_not_trusted(tmp_path):
    good, evil = tmp_path / "good", tmp_path / "evil"
    good.mkdir()
    evil.mkdir()
    prog = good / "prog"
    prog.write_text("#!/bin/sh\n")
    prog.chmod(0o755)
    link = evil / "prog"
    link.symlink_to(prog)
    assert launch.is_trusted_program(str(link))
    evil.chmod(0o777)            # others could repoint the link after the check, though the target is fine
    assert not launch.is_trusted_program(str(link))
    evil.chmod(0o755)
    good.chmod(0o775)            # a group-writable folder on the way to the target
    assert not launch.is_trusted_program(str(link))
    good.chmod(0o755)


def test_an_unsafe_folder_higher_up_is_not_trusted(tmp_path):
    sub = tmp_path / "a" / "b"
    sub.mkdir(parents=True)
    prog = sub / "prog"
    prog.write_text("#!/bin/sh\n")
    prog.chmod(0o755)
    assert launch.is_trusted_program(str(prog))
    (tmp_path / "a").chmod(0o777)   # whoever can write here can rename b and put their own in its place
    assert not launch.is_trusted_program(str(prog))
    (tmp_path / "a").chmod(0o755)


def test_find_ignores_relative_path_entries(monkeypatch):
    monkeypatch.setenv("PATH", ".:bin::/opt/tools")
    monkeypatch.setattr(launch, "search_dirs", lambda: [])
    seen = []
    launch.find("pat", "", lambda p: seen.append(p) or False, ALWAYS)
    assert seen == ["/opt/tools/pat"]


def test_num_formatting():
    assert [launch.num(x) for x in (1.0, 0.15, -10.0, 0.4)] == ["1", "0.15", "-10", "0.4"]


def test_rigctld_refuses_a_port_it_cannot_open(settings, cards, tmp_path):
    port = tmp_path / "ttyUSB0"
    port.write_text("")
    port.chmod(0)
    if os.access(port, os.R_OK | os.W_OK):
        pytest.skip("running as root: permissions are not enforced")
    settings.rig_device = str(port)
    with pytest.raises(LaunchError, match="dialout group.*usermod -aG dialout"):
        spec(Service.RIGCTLD, settings, cards, groups=lambda: {"audio"})
    with pytest.raises(LaunchError, match="Another program"):
        spec(Service.RIGCTLD, settings, cards, groups=lambda: {"dialout"})
    port.chmod(0o600)
    assert spec(Service.RIGCTLD, settings, cards, groups=lambda: set()).arguments[:2] == ["-m", str(settings.rig_model)]


def test_rigctld_leaves_a_missing_port_to_rigctld(settings, cards):
    settings.rig_device = "/dev/ttyUSB-not-there"
    assert spec(Service.RIGCTLD, settings, cards).arguments
