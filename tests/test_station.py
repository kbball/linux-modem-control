import json
import signal

import pytest

from linux_modem_control import levels, station as st
from linux_modem_control.launch import LaunchError, LaunchSpec
from linux_modem_control.settings import Data2gPTT, MercuryPTT, Service, Settings
from linux_modem_control.station import RunState, Station
from linux_modem_control.tnc import TNCError


class Sched:
    """Everything runs at once, except `after`, which waits until the test calls `run_timers`."""
    def __init__(self):
        self.timers = []

    class H:
        def __init__(self, fn): self.fn, self.cancelled = fn, False
        def cancel(self): self.cancelled = True

    def post(self, fn): fn()

    def after(self, seconds, fn):
        h = self.H(fn)
        self.timers.append((seconds, h))
        return h

    def background(self, work, done): done(work())

    def step(self, n):
        """Run the next `n` timers, whether or not more are waiting."""
        for _ in range(n):
            if self.timers:
                _, h = self.timers.pop(0)
                if not h.cancelled:
                    h.fn()

    def run_timers(self, limit=500):
        for _ in range(limit):
            if not self.timers:
                return
            _, h = self.timers.pop(0)
            if not h.cancelled:
                h.fn()
        raise AssertionError("timers never settled")


class FakeProc:
    instances = []

    def __init__(self):
        self.started = None
        self.stops = self.interrupts = 0
        FakeProc.instances.append(self)

    def start(self, spec, on_line, on_exit):
        self.spec, self.on_line, self.on_exit = spec, on_line, on_exit

    def stop(self): self.stops += 1
    def interrupt(self): self.interrupts += 1


class FakeTNC:
    def __init__(self, fail=False):
        self.sent, self.fail, self.closed = [], fail, False

    def open(self, port, on_line, on_close):
        if self.fail:
            raise TNCError("no modem")
        self.port, self.on_line, self.on_close = port, on_line, on_close

    def send(self, c): self.sent.append(c)
    def close(self): self.closed = True


@pytest.fixture(autouse=True)
def reset():
    FakeProc.instances.clear()


def make(store, settings=None, **kw):
    s = settings or Settings(callsign="W1AW", audio_input="Device", audio_output="Device")
    store.save(s)
    sched = Sched()
    wrote = []
    opts = dict(
        write_configs=lambda se, m: wrote.append(m),
        make_spec=lambda svc, se: LaunchSpec(f"/bin/{svc.value}", ["--x"]),
        new_process=FakeProc,
        present_cards=lambda: [],
        present_ports=lambda: [],
        rig_listening=lambda p: True,
        rig_responds=lambda p: True,
        rigctl_path=lambda: "/usr/bin/rigctl",
        get_volume=lambda c, i: 0.5, set_volume=lambda c, v, i: True,
    )
    opts.update(kw)
    stn = Station(store, sched, **opts)
    stn.wrote = wrote
    stn.sched_ = sched
    return stn


def last(stn):
    return FakeProc.instances[-1]


def test_start_runs_the_process_and_exit_updates_state(store):
    stn = make(store)
    seen = []
    stn.subscribe(lambda: seen.append(1))
    stn.start(Service.DIREWOLF)
    assert stn.is_running(Service.DIREWOLF) and stn.wrote == [Service.DIREWOLF]
    assert stn.logs[Service.DIREWOLF][0] == "$ /bin/direwolf --x" and seen
    last(stn).on_line("hello")
    assert stn.logs[Service.DIREWOLF][-1] == "hello"
    last(stn).on_exit(-signal.SIGTERM)
    assert stn.state(Service.DIREWOLF) == RunState.stopped()
    assert stn.logs[Service.DIREWOLF][-1] == f"-- exited ({-signal.SIGTERM})"


def test_a_crash_is_a_failure(store):
    stn = make(store)
    stn.start(Service.PAT)
    last(stn).on_exit(2)
    assert stn.state(Service.PAT) == RunState.failed("exited with status 2")


def test_stale_exit_is_ignored(store):
    stn = make(store)
    stn.start(Service.PAT)
    first = last(stn)
    stn._procs.pop(Service.PAT)
    stn.start(Service.PAT)
    first.on_exit(1)
    assert stn.is_running(Service.PAT)


def test_launch_errors_become_a_failed_state(store):
    def boom(svc, s): raise LaunchError("direwolf not found")
    stn = make(store, make_spec=boom)
    stn.start(Service.DIREWOLF)
    assert stn.state(Service.DIREWOLF) == RunState.failed("direwolf not found")
    assert "error: direwolf not found" in stn.logs[Service.DIREWOLF]


def test_only_one_modem_at_a_time(store):
    stn = make(store)
    stn.start(Service.DIREWOLF)
    stn.start(Service.VARDEFM)
    assert not stn.is_running(Service.VARDEFM) and "Direwolf (packet) is running" in stn.notice
    stn.start(Service.PAT)           # not a modem: fine
    assert stn.is_running(Service.PAT) and stn.active_modem is Service.DIREWOLF
    assert stn.running_modem_besides(Service.VARDEFM) is Service.DIREWOLF
    assert stn.running_modem_besides(Service.PAT) is None


def test_pat_config_follows_the_running_modem(store):
    stn = make(store)
    stn.start(Service.VARDEFM)
    stn.start(Service.PAT)
    assert stn.wrote == [Service.VARDEFM, Service.VARDEFM]
    assert stn.pat_restart_needed is False
    last_vardefm = FakeProc.instances[0]
    last_vardefm.on_exit(0)
    assert stn.pat_restart_needed is True    # Pat still has the old modem's config


def test_starting_a_modem_while_pat_runs_flags_a_restart(store):
    stn = make(store)
    stn.start(Service.PAT)
    stn.start(Service.DIREWOLF)
    assert stn.pat_restart_needed


def test_restart_pat_and_direwolf(store):
    stn = make(store)
    stn.restart_pat()                         # not running: just starts
    assert stn.is_running(Service.PAT)
    first = last(stn)
    stn.restart_pat()
    assert first.stops == 1
    first.on_exit(-signal.SIGTERM)
    assert stn.is_running(Service.PAT) and last(stn) is not first
    stn.start(Service.DIREWOLF)
    d = last(stn)
    stn.restart_direwolf()
    d.on_exit(0)
    assert stn.is_running(Service.DIREWOLF) and last(stn) is not d


def test_placeholder_callsign_notice(store):
    stn = make(store, Settings())
    assert stn.callsign_is_placeholder
    stn.start(Service.PAT)
    assert "N0CALL" in stn.notice and stn.is_running(Service.PAT)   # a warning, not a block


def test_direwolf_level_and_v20_suggestion(store):
    stn = make(store)
    stn.start(Service.DIREWOLF)
    d = last(stn)
    d.on_line("receive audio level CH0 52")
    assert stn.direwolf_level.value == 52
    d.on_line("W4KIB-15 doesn't understand AX.25 v2.2")
    assert stn.v20_suggestion == "W4KIB-15"
    stn.add_v20_station("w4kib-15")
    assert stn.v20_suggestion is None and stn.settings.v20_addresses == ["W4KIB-15"]
    assert stn.direwolf_restart_needed
    stn.add_v20_station("w4kib-15")             # no duplicates
    stn.add_v20_station("not valid!")
    assert stn.settings.direwolf_v20_calls == "W4KIB-15"
    d.on_line("W4KIB-15 doesn't understand AX.25 v2.2")
    assert stn.v20_suggestion is None           # already listed
    d.on_exit(0)
    assert stn.direwolf_level is None and not stn.direwolf_restart_needed


def test_log_is_capped_and_clearable(store):
    stn = make(store)
    for i in range(st.MAX_LINES + 50):
        stn._append(Service.PAT, str(i))
    assert len(stn.logs[Service.PAT]) == st.MAX_LINES and stn.logs[Service.PAT][-1] == str(st.MAX_LINES + 49)
    stn.clear_log(Service.PAT)
    assert stn.logs[Service.PAT] == []


def test_settings_are_saved_at_start(store):
    stn = make(store)
    stn.settings.callsign = "K1ABC"
    stn.start(Service.PAT)
    assert json.loads(store.file.read_text())["callsign"] == "K1ABC"


# ---- rigctld -------------------------------------------------------------------------------------------

def rig_settings(**kw):
    s = Settings(callsign="W1AW", audio_input="Device", audio_output="Device", mercury_ptt=MercuryPTT.RIGCTLD,
                 rig_device="/dev/ttyUSB0")
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_rigctld_modem_waits_for_the_radio_then_starts(store):
    stn = make(store, rig_settings())
    stn.start(Service.MERCURY)
    assert stn.is_running(Service.RIGCTLD) and not stn.is_running(Service.MERCURY)
    assert Service.MERCURY in stn.waiting_for_rig
    stn.sched_.run_timers()
    assert stn.is_running(Service.MERCURY) and not stn.waiting_for_rig
    assert "== rigctld is ready" in stn.logs[Service.MERCURY]
    stn.start(Service.MERCURY)                 # already running: ignored
    assert len(FakeProc.instances) == 2


def test_stop_cancels_a_pending_start(store):
    stn = make(store, rig_settings(), rig_listening=lambda p: False)
    stn.start(Service.MERCURY)
    stn.stop(Service.MERCURY)
    stn.sched_.run_timers()
    assert not stn.is_running(Service.MERCURY) and not stn.waiting_for_rig


def test_rigctld_that_listens_but_is_silent_is_restarted_once(store):
    answers = iter([False, True])
    stn = make(store, rig_settings(), rig_responds=lambda p: next(answers))
    stn.start(Service.MERCURY)
    first = last(stn)
    # the first check fails: the app stops rigctld and waits for it to go
    stn.sched_.step(3)
    assert first.stops == 1 and "restarting rigctld once" in "\n".join(stn.logs[Service.MERCURY])
    first.on_exit(-signal.SIGTERM)
    stn.sched_.run_timers()
    assert stn.is_running(Service.MERCURY) and stn.is_running(Service.RIGCTLD)


def test_silent_radio_gives_up_after_one_restart(store):
    stn = make(store, rig_settings(), rig_responds=lambda p: False)
    stn.start(Service.MERCURY)
    first = last(stn)
    stn.sched_.step(3)
    first.on_exit(-signal.SIGTERM)
    stn.sched_.run_timers()
    assert not stn.is_running(Service.MERCURY) and "does not answer" in stn.notice


def test_gives_up_when_rigctld_dies(store):
    stn = make(store, rig_settings(), rig_listening=lambda p: False)
    stn.start(Service.MERCURY)
    last(stn).on_exit(1)
    stn.sched_.run_timers()
    assert "rigctld stopped before it was ready" in stn.notice


def test_gives_up_after_twenty_seconds(store):
    stn = make(store, rig_settings(), rig_listening=lambda p: False)
    stn.start(Service.MERCURY)
    stn.sched_.run_timers()
    assert "within 20 seconds" in stn.notice


def test_rigctld_start_failure_is_reported(store):
    def spec(svc, s):
        if svc is Service.RIGCTLD:
            raise LaunchError("rigctld not found")
        return LaunchSpec("/bin/x", [])
    stn = make(store, rig_settings(), make_spec=spec)
    stn.start(Service.MERCURY)
    assert "which did not start: rigctld not found" in stn.notice and not stn.waiting_for_rig


def test_rig_off_blocks_rig_dependent_starts(store):
    stn = make(store, rig_settings(rig_control_enabled=False))
    stn.start(Service.MERCURY)
    assert "rig control is turned off" in stn.notice and not FakeProc.instances
    stn.start(Service.RIGCTLD)
    assert "Rig control is turned off" in stn.notice and not FakeProc.instances
    stn.settings.mercury_ptt = MercuryPTT.CM108
    stn.start(Service.MERCURY)
    assert stn.is_running(Service.MERCURY)


def test_data2g_with_rigctld_uses_the_same_path(store):
    stn = make(store, rig_settings(mercury_ptt=MercuryPTT.CM108, data2g_ptt=Data2gPTT.RIGCTLD))
    stn.start(Service.DATA2G)
    stn.sched_.run_timers()
    assert stn.is_running(Service.DATA2G)


def test_turning_rig_control_off_stops_it(store):
    stn = make(store, rig_settings())
    stn.start(Service.RIGCTLD)
    r = last(stn)
    stn.set_rig_control_enabled(False)
    assert r.stops == 1 and not stn.settings.rig_control_enabled
    assert json.loads(store.file.read_text())["rig_control_enabled"] is False


# ---- volumes -------------------------------------------------------------------------------------------

def test_volumes_are_saved_and_applied(store, cards):
    applied = []
    stn = make(store, present_cards=lambda: cards, get_volume=lambda c, i: 0.25 if i else 0.75,
               set_volume=lambda c, v, i: applied.append((c.id, v, i)) or True)
    stn.save_volumes(Service.VARDEFM)
    assert stn.settings.input_volumes == {"vardefm": 0.25} and stn.settings.output_volumes == {"vardefm": 0.75}
    stn.start(Service.VARDEFM)
    assert applied == [("Device", 0.25, True), ("Device", 0.75, False)]
    assert "== input volume set to 25% for VardeFM" in stn.logs[Service.VARDEFM]
    stn.clear_volumes(Service.VARDEFM)
    assert stn.settings.input_volumes == {}
    stn.save_volumes(Service.PAT)               # not a modem: ignored
    assert "pat" not in stn.settings.input_volumes


def test_unreadable_volumes_say_so(store, cards):
    stn = make(store, present_cards=lambda: cards, get_volume=lambda c, i: None)
    stn.save_volumes(Service.DIREWOLF)
    assert "could not be read" in stn.notice and stn.settings.input_volumes == {}


def test_unsettable_volume_is_logged_not_fatal(store, cards):
    stn = make(store, present_cards=lambda: cards, set_volume=lambda c, v, i: False)
    stn.settings.input_volumes = {"direwolf": 0.5}
    stn.start(Service.DIREWOLF)
    assert stn.is_running(Service.DIREWOLF)
    assert any("could not set the input volume" in line for line in stn.logs[Service.DIREWOLF])


def test_card_volume_accessors(store, cards):
    stn = make(store, present_cards=lambda: cards)
    assert stn.card_volume(True) == 0.5 and stn.set_card_volume(0.4, False)
    stn.settings.audio_input = "default"          # no such card to adjust
    assert stn.card_volume(True) is None and not stn.set_card_volume(0.4, True)


# ---- presence ------------------------------------------------------------------------------------------

def test_presence_flags(store, cards):
    stn = make(store, present_cards=lambda: cards[:1], present_ports=lambda: ["/dev/ttyUSB0"])
    stn.settings.rig_device = "/dev/ttyUSB9"
    stn.refresh_presence()
    assert stn.missing_audio == ["Device (input)", "Device (output)"] and stn.missing_rig_port == "/dev/ttyUSB9"
    stn.settings.rig_control_enabled = False
    stn.refresh_presence()
    assert stn.missing_rig_port is None
    ins, outs = stn.sound_cards()
    assert [c.id for c in ins] == ["PCH"] and stn.serial_ports() == ["/dev/ttyUSB0"]


# ---- tests (transmit) ------------------------------------------------------------------------------------

def test_transmit_tests_are_off_until_enabled(store, monkeypatch):
    # Not the real tone_spec: that needs Direwolf and `timeout` installed on the machine running the tests.
    monkeypatch.setattr("linux_modem_control.launch.tone_spec", lambda *a, **k: LaunchSpec("/bin/direwolf", ["-x", "a"]))
    stn = make(store)
    stn.start_tone(Service.DIREWOLF, seconds=5)
    assert "Allow transmitting tests" in stn.notice and not FakeProc.instances
    stn.transmit_tests_enabled = True
    stn.start_tone(Service.DIREWOLF, seconds=5)
    assert stn.test == "Direwolf (packet) tone"
    stn.start_tone(Service.DIREWOLF, seconds=5)
    assert "already running" in stn.notice


def test_tone_blocks_modems_and_ends(store, monkeypatch):
    monkeypatch.setattr("linux_modem_control.launch.tone_spec", lambda *a, **k: LaunchSpec("/bin/direwolf", ["-x", "a"]))
    stn = make(store)
    stn.transmit_tests_enabled = True
    stn.start_tone(Service.DIREWOLF, seconds=5)
    tone = last(stn)
    stn.start(Service.VARDEFM)
    assert "tone test is using the sound card" in stn.notice
    stn.sched_.run_timers()                   # the backstop timer fires stop_test
    assert tone.interrupts == 1
    tone.on_exit(0)
    assert stn.test is None and stn.test_log[-1] == "-- tone ended (0)"
    stn.start(Service.VARDEFM)
    assert stn.is_running(Service.VARDEFM)


def test_tone_refused_while_a_modem_runs(store):
    stn = make(store)
    stn.start(Service.VARDEFM)
    stn.transmit_tests_enabled = True
    stn.start_tone(Service.DIREWOLF, seconds=5)
    assert "Stop it before a tone test" in stn.notice and stn.test is None


def test_tone_start_failure(store, monkeypatch):
    def boom(*a, **k): raise LaunchError("no tone")
    monkeypatch.setattr("linux_modem_control.launch.tone_spec", boom)
    stn = make(store)
    stn.transmit_tests_enabled = True
    stn.start_tone(Service.MERCURY, seconds=5)
    assert "Could not start the tone: no tone" in stn.last_error and stn.test is None


def test_connect_test_sends_connect_frames(store):
    tnc = FakeTNC()
    stn = make(store, new_tnc=lambda: tnc)
    stn.transmit_tests_enabled = True
    stn.start_connect_test(Service.VARDEFM, 10)
    assert "must be running" in stn.notice
    stn.start(Service.VARDEFM)
    stn.start_connect_test(Service.VARDEFM, 10)
    assert tnc.port == 8300 and tnc.sent == ["MYCALL W1AW", "CONNECT W1AW NOCALL"]
    tnc.on_line("CONNECTED")
    assert "CONNECTED" in stn.test_log
    stn.sched_.step(2)                  # test timer -> stop_test -> DISCONNECT, then close after 2 s
    assert tnc.sent[-1] == "DISCONNECT" and tnc.closed
    tnc.on_close()
    assert stn.test is None and stn.test_log[-1] == "-- test ended"


def test_connect_test_checks_call_and_connection(store):
    stn = make(store)
    stn.transmit_tests_enabled = True
    stn.start(Service.VARDEFM)
    stn.settings.callsign = "bad call"
    stn.start_connect_test(Service.VARDEFM, 5)
    assert "not valid" in stn.last_error and stn.test is None
    stn.settings.callsign = "W1AW"
    stn._new_tnc = lambda: FakeTNC(fail=True)
    stn.start_connect_test(Service.VARDEFM, 5)
    assert stn.last_error == "no modem" and stn.test is None
    stn.start_connect_test(Service.DIREWOLF, 5)
    assert "must be running" in stn.notice


# ---- ALC and radio -------------------------------------------------------------------------------------

def sample(v, failed=False, scale=120):
    return levels.ALCSample(v, scale, "Hamlib" if not failed else "radio meter (RM;)", None, failed)


def test_alc_polling_tracks_the_peak(store):
    values = iter([sample(0.2), sample(0.6), sample(0.4)])
    stn = make(store, rig_settings(), alc_sampler=lambda port, h: next(values))
    stn.start_alc()
    assert stn.alc_watching and stn.is_running(Service.RIGCTLD)
    assert stn.alc.value == 0.2 and stn.alc.valid and stn.alc_source == "Hamlib"   # the first poll is at once
    stn.sched_.step(1)
    assert stn.alc.value == 0.6 and stn.alc.peak == 0.6
    stn.sched_.step(1)
    assert stn.alc.value == 0.4 and stn.alc.peak == 0.6
    stn.stop_alc()
    assert not stn.alc_watching and not stn.alc.valid


def test_alc_stops_when_the_radio_has_none(store):
    stn = make(store, rig_settings(), alc_sampler=lambda p, h: sample(None, failed=True, scale=30))
    stn.start_alc()
    stn.sched_.run_timers()
    assert not stn.alc_watching and "does not report it over CAT" in stn.alc_note


def test_alc_needs_rig_setup(store):
    stn = make(store, rig_settings(rig_device=""))
    stn.start_alc()
    assert "needs Rig Control set up" in stn.notice and not stn.alc_watching
    stn = make(store, rig_settings(rig_control_enabled=False))
    stn.start_alc()
    assert "turned off" in stn.notice


def test_read_rig(store):
    stn = make(store, rig_settings(), rig_reader=lambda port: "14.078000 MHz USB")
    stn.read_rig()
    assert stn.rig_reading and stn.rig_status == "Reading…"
    stn.sched_.run_timers()
    assert stn.rig_status == "14.078000 MHz USB" and not stn.rig_reading
    stn = make(store, rig_settings(rig_device=""))
    stn.read_rig()
    assert "Choose the radio's serial port" in stn.rig_status


# ---- install and updates -------------------------------------------------------------------------------

def test_install_runs_the_installer_and_checks_the_result(store):
    stn = make(store, install_spec=lambda svc, u: LaunchSpec("/bin/bash", ["-c", "true"]))
    stn.install(Service.PAT)
    assert stn.installing is Service.PAT and "== Installing Pat" in stn.logs[Service.PAT]
    stn.install(Service.DIREWOLF)               # one at a time
    assert len(FakeProc.instances) == 1
    last(stn).on_line("downloading")
    last(stn).on_exit(1)
    assert stn.installing is None and "== Install failed (exit 1)" in stn.logs[Service.PAT]
    assert "Installing Pat failed" in stn.last_error and stn.install_tick == 1


def test_install_success_and_update_recheck(store, monkeypatch):
    from linux_modem_control import updates as u
    stn = make(store, install_spec=lambda svc, upd: LaunchSpec("/bin/bash", []), update_lookup=lambda ov: [])
    monkeypatch.setattr(stn, "is_installed", lambda s: True)
    info = u.UpdateInfo(u.SOURCES[0], u.Version.parse("1.0"), u.Version.parse("1.1"), "v1.1")
    stn.updates = [info]
    stn.install(Service.PAT, info)
    assert "== Updating Pat (Winlink client)".split(" (")[0] in stn.logs[Service.PAT][0] and "1.1" in stn.logs[Service.PAT][0]
    last(stn).on_exit(0)
    assert "== Installed" in stn.logs[Service.PAT] and stn.updates == []   # re-checked: nothing newer now


def test_update_refused_while_running(store):
    from linux_modem_control import updates as u
    stn = make(store)
    stn.start(Service.PAT)
    info = u.UpdateInfo(u.SOURCES[0], u.Version.parse("1.0"), u.Version.parse("1.1"), "v1.1")
    stn.install(Service.PAT, info)
    assert "Stop Pat" in stn.notice and stn.installing is None


def test_update_check_is_off_unless_asked(store):
    from linux_modem_control import updates as u
    calls = []
    info = u.UpdateInfo(u.SOURCES[0], u.Version.parse("1.0"), u.Version.parse("1.1"), "v1.1")
    stn = make(store, update_lookup=lambda ov: calls.append(ov) or [info])
    stn.check_for_updates()
    assert calls == []                           # the default is fully offline
    stn.settings.check_for_updates = True
    stn.check_for_updates()
    assert len(calls) == 1 and stn.update_for(Service.PAT) is info and stn.update_checked_at
    stn.check_for_updates()                      # only once at launch
    assert len(calls) == 1
    stn.check_for_updates(force=True)
    assert len(calls) == 2 and stn.update_for(Service.VARDEFM) is None


def test_pat_password_round_trip(store, tmp_path):
    stn = make(store)
    stn.load_pat_password()
    assert stn.winlink_password == ""
    stn.winlink_password = "pw"
    stn.save_pat_password()
    stn2 = make(store)
    stn2.load_pat_password()
    assert stn2.winlink_password == "pw" and stn.last_error is None


def test_stop_all(store):
    stn = make(store)
    stn.start(Service.PAT)
    stn.start(Service.DIREWOLF)
    stn.stop_all()
    assert all(p.stops == 1 for p in FakeProc.instances)


def test_shutdown_waits_for_programs_to_exit(store):
    stn = make(store)
    stn.start(Service.PAT)

    class Slow(FakeProc):
        polls = 0

        @property
        def is_running(self):
            Slow.polls += 1
            return Slow.polls < 3

    p = Slow()
    stn._procs[Service.DIREWOLF] = p
    stn.shutdown(timeout=2)
    assert Slow.polls >= 3 and FakeProc.instances[0].stops == 1
    stn.shutdown(timeout=0)    # nothing waited on: returns at once


def test_shutdown_kills_what_outlives_the_deadline(store):
    stn = make(store)

    class Stuck(FakeProc):
        is_running = True
        kills = 0

        def kill(self): Stuck.kills += 1

    stuck = Stuck()
    stn._procs[Service.DIREWOLF] = stuck
    stn._tone_proc = Stuck()
    stn.shutdown(timeout=0.1)
    assert Stuck.kills == 2   # its stop() escalation would never fire: those timers die with the app
