import json
import os
import stat

from linux_modem_control.settings import (ChannelOut, MercuryPTT, Service, Settings, VardeMode,
                                          from_dict, is_valid_callsign, is_valid_device_name, is_valid_locator,
                                          to_dict, write_private)


def test_callsign_validation():
    for ok in ("W1AW", "W4KIB-15", "K1ABC/P", "N0CALL", "DL1ABC/MM-5"):
        assert is_valid_callsign(ok), ok
    for bad in ("", "W1", "W1AW\nMYCALL X", "W 1AW", 'W1"AW', "W1AW-123", "TOOLONGCALL1"):
        assert not is_valid_callsign(bad), bad


def test_locator_validation():
    for ok in ("FN31", "FN31pr", "fn31pr42", "AA00aa"):
        assert is_valid_locator(ok), ok
    for bad in ("", "FN3", "ZZ99", "FN31p", "FN31pr4"):
        assert not is_valid_locator(bad), bad


def test_device_name_validation():
    assert is_valid_device_name("plughw:2,0")
    assert not is_valid_device_name("")
    assert not is_valid_device_name('a"b')
    assert not is_valid_device_name("a\\b")
    assert not is_valid_device_name("a\nb")


def test_v20_addresses_drops_invalid():
    s = Settings(direwolf_v20_calls="w4kib-15, k1abc;rm W1AW-16 N0CALL")   # injection and SSID 16 are dropped
    assert s.v20_addresses == ["W4KIB-15", "N0CALL"]
    assert Settings(direwolf_v20_calls="w4kib-15 W1AW-16 K1ABC").v20_addresses == ["W4KIB-15", "K1ABC"]
    assert Settings(direwolf_v20_calls="K1ABC;rm $(x) w1aw").v20_addresses == ["W1AW"]


def test_service_model():
    assert Service.modems() == [Service.DIREWOLF, Service.VARDEFM, Service.MERCURY, Service.DATA2G]
    assert Service.DIREWOLF.pat_transport == "ax25"
    assert Service.DATA2G.pat_transport == Service.MERCURY.pat_transport == "varahf"
    assert Service.PAT.pat_transport is None
    assert Service.DATA2G.binary_name == "data2g"
    assert not Service.RIGCTLD.is_modem


def test_rigctld_wants_and_uses():
    s = Settings(mercury_ptt=MercuryPTT.RIGCTLD)
    assert s.wants_rigctld(Service.MERCURY) and s.uses_rigctld(Service.MERCURY)
    s.rig_control_enabled = False
    assert s.wants_rigctld(Service.MERCURY) and not s.uses_rigctld(Service.MERCURY)
    assert not s.wants_rigctld(Service.DIREWOLF)


def test_preset_leaves_ptt_alone():
    s = Settings(vardefm_ptt="none")
    s.apply_iphone_tested_preset()
    assert (s.vardefm_mode, s.vardefm_tx_delay, s.vardefm_tx_gain, s.direwolf_tx_delay) == (VardeMode.NARROW, 0.4, 0.75, 40)
    assert s.vardefm_ptt == "none"


def test_round_trip_and_unknown_keys(store):
    s = Settings(callsign="W1AW", audio_out_channel=ChannelOut.LEFT, input_volumes={"direwolf": 0.5})
    store.save(s)
    assert store.load() == s
    data = json.loads(store.file.read_text())
    data["future_key"] = 1
    data["agw_port"] = "not a number"
    data["rig_baud"] = True
    data["mercury_ptt"] = "bogus"
    store.file.write_text(json.dumps(data))
    loaded = store.load()
    assert loaded.agw_port == 8000 and loaded.rig_baud == 19200 and loaded.mercury_ptt is MercuryPTT.CM108
    assert loaded.callsign == "W1AW"


def test_load_missing_or_garbage(store):
    assert store.load() == Settings()
    store.file.write_text("not json")
    assert store.load() == Settings()
    store.file.write_text("[1, 2]")
    assert store.load() == Settings()


def test_float_fields_accept_ints():
    assert from_dict({"vardefm_tx_gain": 2}).vardefm_tx_gain == 2.0
    assert to_dict(Settings())["vardefm_mode"] == "wide"


def test_write_private_is_0600_and_replaces(tmp_path):
    p = tmp_path / "sub" / "secret.json"
    write_private(p, b"one")
    write_private(p, b"two")
    assert p.read_bytes() == b"two"
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    assert [x.name for x in p.parent.iterdir()] == ["secret.json"]  # no temp file left behind


def test_settings_file_is_private(store):
    store.save(Settings())
    assert stat.S_IMODE(os.stat(store.file).st_mode) == 0o600
