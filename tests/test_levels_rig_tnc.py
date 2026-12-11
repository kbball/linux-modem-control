import math
import socket
import threading

from linux_modem_control import levels, rig, tnc


def test_direwolf_level_lines():
    assert levels.direwolf_level("[0.4] W4KIB-15>APDW16: audio level = 76(35/21)   [NONE]") == 76
    assert levels.direwolf_level("Digipeater audio level = 12") == 12
    assert levels.direwolf_level("ADEVICE0: Sample rate ... receive audio level CH0 52") == 52
    assert levels.direwolf_level("nothing here") is None


def test_dbfs():
    assert levels.dbfs(100) == -6.020599913279624 or abs(levels.dbfs(100) + 6.02) < 0.01
    assert abs(levels.dbfs(50) + 12.04) < 0.01
    assert levels.dbfs(0) == -math.inf


def test_v20_station():
    assert levels.v20_station("W4kib-15 doesn't understand AX.25 v2.2, trying v2.0") == "W4KIB-15"
    assert levels.v20_station("other") is None


def test_parse_alc():
    assert levels.parse_alc("0.25\n") == 0.25
    assert levels.parse_alc("1.5") == 1.5
    for bad in ("", "x", "-0.1", "9", "RPRT -5"):
        assert levels.parse_alc(bad) is None


def test_kenwood_meter():
    assert levels.parse_kenwood_meter("RM30015;") == (3, 15)
    assert levels.parse_kenwood_meter("RM10010;") == (1, 10)
    assert levels.parse_kenwood_meter("garbage") is None


def test_alc_reading_scale():
    r = levels.ALCReading(value=0.5, peak=0.75)
    assert (r.on_radio_scale, r.peak_on_radio_scale) == (60, 90)
    r.full_scale = 30
    assert r.on_radio_scale == 15


def fake(replies):
    def run(port, *args, timeout):
        return replies.get(args, "")
    return run


def test_alc_sample_via_hamlib():
    s = levels.alc_sample(4532, True, fake({("get_level", "ALC"): "0.5\n"}))
    assert (s.value, s.full_scale, s.source, s.hamlib_failed) == (0.5, 120, "Hamlib", False)


def test_alc_sample_falls_back_to_the_radio_meter():
    s = levels.alc_sample(4532, True, fake({("w", "RM;"): "RM30015;"}))
    assert s.value == 0.5 and s.full_scale == 30 and s.hamlib_failed
    s = levels.alc_sample(4532, False, fake({("get_level", "ALC"): "0.9", ("w", "RM;"): "RM30030;"}))
    assert s.value == 1.0 and s.source.startswith("radio meter")   # hamlib is skipped once it has failed


def test_alc_sample_wrong_meter_and_silence():
    s = levels.alc_sample(1, False, fake({("w", "RM;"): "RM10010;"}))
    assert s.value is None and "meter 1" in s.note and s.hamlib_failed
    s = levels.alc_sample(1, False, fake({}))
    assert s.value is None and s.note == "No meter reply from the radio."


def test_rig_summary_and_probe():
    assert levels.rig_summary("14078000\n", "USB\n2400\n") == "14.078000 MHz USB"
    assert levels.rig_summary("7074000", "") == "7.074000 MHz"
    assert levels.rig_summary("RPRT -1", "") is None
    assert levels.read_rig(1, fake({("f",): "14078000", ("m",): "USB\n"})) == "14.078000 MHz USB"
    assert "No answer" in levels.read_rig(1, fake({}))
    assert levels.radio_answers(1, fake({("f",): "14078000\n"}))
    assert not levels.radio_answers(1, fake({("f",): "RPRT -5"}))


def test_rig_model_and_speed_parsing():
    out = """ Rig #  Mfg                    Model                   Version         Status      Macro
  2     Hamlib                 NET rigctl              20240104.0      Stable      RIG_MODEL_NETRIGCTL
 3073   Icom                   IC-7300                 20240219.0      Stable      RIG_MODEL_IC7300
 2031   Kenwood                TS-590S                 20230411.0      Stable      RIG_MODEL_TS590S
"""
    ms = rig.parse_models(out)
    assert [(m.id, m.name) for m in ms] == [(2, "Hamlib NET rigctl"), (3073, "Icom IC-7300"), (2031, "Kenwood TS-590S")]
    assert rig.parse_speed_range("x\nSerial speed: 4800..115200 baud, 8N1, ctrl=CTS/RTS\n") == (4800, 115200)
    assert rig.parse_speed_range("Serial speed: 9600..4800") is None and rig.parse_speed_range("") is None


def test_serial_ports(tmp_path):
    for n in ("ttyUSB1", "ttyUSB0", "ttyACM0", "ttyS0"):
        (tmp_path / n).touch()
    got = rig.serial_ports((str(tmp_path / "ttyUSB*"), str(tmp_path / "ttyACM*")))
    assert [p.rsplit("/", 1)[1] for p in got] == ["ttyACM0", "ttyUSB0", "ttyUSB1"]


def serve():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    got = []

    def handle(c):
        c.sendall(b"HELLO\rWORLD\r\n\r\npartial")
        while True:
            d = c.recv(100)
            if not d:
                break
            got.append(d)

    def run():
        while True:   # the first connection is is_listening()'s probe, which closes at once
            try:
                c, _ = srv.accept()
            except OSError:
                return
            try:
                handle(c)
            except OSError:
                pass
            finally:
                c.close()
    threading.Thread(target=run, daemon=True).start()
    return srv, got


def test_tnc_session_round_trip():
    srv, got = serve()
    port = srv.getsockname()[1]
    assert tnc.is_listening(port)
    lines, closed = [], threading.Event()
    s = tnc.TNCSession()
    s.open(port, lines.append, closed.set)
    s.send("MYCALL W1AW")
    s.send("DISCONNECT")
    for _ in range(100):
        if b"DISCONNECT\r" in b"".join(got):
            break
        threading.Event().wait(0.02)
    s.close()
    assert closed.wait(2)
    assert lines == ["HELLO", "WORLD"]
    assert b"".join(got) == b"MYCALL W1AW\rDISCONNECT\r"
    srv.close()


def test_is_listening_is_false_for_a_closed_port():
    # No accept thread here: on Linux, close() does not stop a socket another thread is blocked in accept() on.
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert not tnc.is_listening(port)


def test_tnc_connect_error_is_explained():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    import pytest
    with pytest.raises(tnc.TNCError, match="command port"):
        tnc.TNCSession().open(port, print, print)
