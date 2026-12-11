import json
import os
import stat

import pytest

from linux_modem_control import config_render as cr, paths
from linux_modem_control.settings import (Data2gPTT, MercuryPTT, PTTMethod, Service, Settings)


def test_direwolf_config(settings, cards):
    text = cr.direwolf(settings, cards)
    assert "ADEVICE plughw:2,0 plughw:2,0\n" in text
    assert "MYCALL W1AW\n" in text and "MODEM 1200\n" in text
    assert "TXDELAY 25\n" in text and "TXTAIL 30\n" in text
    assert "\nPTT CM108\n" in text
    assert "V20" not in text and "AGWPORT 8000\n" in text and "KISSPORT 8001\n" in text


def test_direwolf_ptt_variants(settings, cards):
    settings.ptt_device = "/dev/hidraw3"
    assert "\nPTT CM108 /dev/hidraw3\n" in cr.direwolf(settings, cards)
    settings.direwolf_ptt = PTTMethod.NONE
    text = cr.direwolf(settings, cards)
    assert "PTT CM108" not in text and "# PTT: none" in text


def test_direwolf_v20(settings, cards):
    settings.direwolf_v20_calls = "w4kib-15 K1ABC"
    assert "V20 W4KIB-15 K1ABC\n" in cr.direwolf(settings, cards)


def test_validate_refuses_injection(settings):
    cr.validate(settings)
    for field, value in (("callsign", "W1AW\nPTT GPIO 5"), ("locator", "ZZ"), ("audio_input", "a b"),
                         ("audio_output", 'x"y'), ("audio_input", ""), ("ptt_device", "hidraw3"),
                         ("ptt_device", "/dev/hid raw")):
        s = Settings(**{**settings.__dict__, field: value})
        with pytest.raises(cr.ConfigError):
            cr.validate(s)


def test_mercury_ini_clamps(settings):
    settings.mercury_tx_gain_db = 99
    assert "tx_gain_db = 20.0" in cr.mercury_ini(settings)
    settings.mercury_tx_gain_db = -3.25
    assert "tx_gain_db = -3.2" in cr.mercury_ini(settings) or "tx_gain_db = -3.3" in cr.mercury_ini(settings)


def test_pat_fresh(settings):
    root = json.loads(cr.pat(settings, None, Service.DIREWOLF))
    assert root["mycall"] == "W1AW" and root["ax25"]["engine"] == "agwpe"
    assert root["ax25_agwpe"] == {"addr": "localhost:8000", "radio_port": 0}
    assert root["varafm"]["addr"] == "localhost:8300" and root["listen"] == ["ax25"]
    assert root["secure_login_password"] == ""


def test_pat_keeps_the_users_data(settings):
    existing = json.dumps({"secure_login_password": "hunter2", "listen": ["telnet", "varafm", "ax25"],
                           "forms": {"x": 1}, "ax25": {"beacon": {"interval": 600}}}).encode()
    root = json.loads(cr.pat(settings, existing, Service.VARDEFM))
    assert root["secure_login_password"] == "hunter2" and root["forms"] == {"x": 1}
    assert root["ax25"]["beacon"] == {"interval": 600}
    assert root["listen"] == ["telnet", "varafm"]   # modem transports replaced, telnet kept


def test_pat_modem_addresses_and_rig(settings):
    settings.mercury_ptt = MercuryPTT.RIGCTLD
    root = json.loads(cr.pat(settings, None, Service.MERCURY))
    assert root["varahf"]["addr"] == "localhost:8300" and root["varahf"]["rig"] == cr.RIG_KEY
    assert root["hamlib_rigs"][cr.RIG_KEY] == {"address": "localhost:4532", "network": "tcp"}
    root = json.loads(cr.pat(settings, json.dumps(root).encode(), Service.DIREWOLF))
    assert "rig" not in root["varahf"]                       # our rig link is removed again
    assert cr.RIG_KEY in root["hamlib_rigs"]                  # the entry itself is left in place
    settings.data2g_ptt = Data2gPTT.CM108
    assert json.loads(cr.pat(settings, None, Service.DATA2G))["varahf"]["addr"] == "localhost:8380"


def test_pat_leaves_a_users_own_rig_alone(settings):
    existing = json.dumps({"varahf": {"rig": "icom"}, "hamlib_rigs": {"icom": {"address": "x"}}}).encode()
    root = json.loads(cr.pat(settings, existing, Service.DIREWOLF))
    assert root["varahf"]["rig"] == "icom"


@pytest.mark.parametrize("bad", [b"{not json", b"[1]"])
def test_pat_refuses_an_unreadable_config(settings, bad):
    with pytest.raises(cr.PatConfigUnreadable):
        cr.pat(settings, bad)


def test_write_all_end_to_end(settings, cards, tmp_path):
    pat = tmp_path / "pat" / "config.json"
    pat.parent.mkdir()
    pat.write_text(json.dumps({"secure_login_password": "pw"}))
    pat.chmod(0o644)
    cr.write_all(settings, Service.DIREWOLF, direwolf_conf=tmp_path / "dw.conf", pat_config=pat,
                 mercury_ini_path=tmp_path / "m.ini", cards=cards)
    assert (tmp_path / "dw.conf").read_text().startswith("# Generated")
    assert json.loads(pat.read_text())["secure_login_password"] == "pw"
    assert stat.S_IMODE(os.stat(pat).st_mode) == 0o600
    backup = paths.pat_backup(pat)
    assert json.loads(backup.read_text()) == {"secure_login_password": "pw"}
    assert stat.S_IMODE(os.stat(backup).st_mode) == 0o600
    # the backup is the user's own original, written once
    settings.callsign = "K1ABC"
    cr.write_all(settings, None, direwolf_conf=tmp_path / "dw.conf", pat_config=pat,
                 mercury_ini_path=tmp_path / "m.ini", cards=cards)
    assert json.loads(backup.read_text()) == {"secure_login_password": "pw"}
    assert json.loads(pat.read_text())["mycall"] == "K1ABC"


def test_write_all_leaves_unreadable_pat_config_alone(settings, cards, tmp_path):
    pat = tmp_path / "config.json"
    pat.write_text("{broken")
    with pytest.raises(cr.PatConfigUnreadable):
        cr.write_all(settings, None, direwolf_conf=tmp_path / "d", pat_config=pat, mercury_ini_path=tmp_path / "m",
                     cards=cards)
    assert pat.read_text() == "{broken"


def test_write_all_validates_first(settings, cards, tmp_path):
    settings.callsign = "bad call"
    with pytest.raises(cr.ConfigError):
        cr.write_all(settings, None, direwolf_conf=tmp_path / "d", pat_config=tmp_path / "p", mercury_ini_path=tmp_path / "m",
                     cards=cards)
    assert not (tmp_path / "d").exists()


def test_password_round_trip(tmp_path):
    p = tmp_path / "pat" / "config.json"
    assert cr.pat_password(p) == ""
    cr.set_pat_password("s3cret", p)
    assert cr.pat_password(p) == "s3cret"
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    p.write_text("{broken")
    with pytest.raises(cr.PatConfigUnreadable):
        cr.set_pat_password("x", p)
