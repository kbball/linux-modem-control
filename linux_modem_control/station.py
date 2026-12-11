"""The application model: settings plus the managed services. No GTK in here.

All state is touched on the main thread only. Work that blocks (rigctl calls, update checks) runs through
`Scheduler.background`, and callbacks from child-process threads come back through `Scheduler.post`.
"""
from __future__ import annotations

import signal
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from collections.abc import Callable

from . import audio, config_render, installer, launch, levels, rig, updates
from .launch import DirewolfTone, LaunchError, LaunchSpec
from .process import ManagedProcess
from .settings import Service, Settings, SettingsStore, is_valid_callsign
from .tnc import TNCError, TNCSession, is_listening


@dataclass(frozen=True)
class RunState:
    kind: str  # "stopped" | "running" | "failed"
    message: str = ""

    @classmethod
    def stopped(cls) -> "RunState": return cls("stopped")
    @classmethod
    def running(cls) -> "RunState": return cls("running")
    @classmethod
    def failed(cls, message: str) -> "RunState": return cls("failed", message)


class Handle(Protocol):
    def cancel(self) -> None: ...


class Scheduler(Protocol):
    def post(self, fn: Callable[[], None]) -> None:
        """Run `fn` on the main thread; callable from any thread."""
    def after(self, seconds: float, fn: Callable[[], None]) -> Handle:
        """Run `fn` on the main thread after a delay."""
    def background(self, work: Callable[[], Any], done: Callable[[Any], None]) -> None:
        """Run `work` off the main thread, then `done(result)` on it."""


class ThreadScheduler:
    """Scheduler for tests and the command line: runs everything on the calling thread or plain threads."""
    class _H:
        def __init__(self, t: threading.Timer) -> None: self.t = t
        def cancel(self) -> None: self.t.cancel()

    def post(self, fn): fn()

    def after(self, seconds, fn):
        t = threading.Timer(seconds, fn)
        t.daemon = True
        t.start()
        return self._H(t)

    def background(self, work, done):
        threading.Thread(target=lambda: done(work()), daemon=True).start()


MAX_LINES = 2000
RIG_POLL_SECONDS = 0.25
RIG_POLL_LIMIT = 80  # about 20 seconds


class Station:
    TONE_MODEMS = [Service.DIREWOLF, Service.VARDEFM]
    CONNECT_TEST_MODEMS = [Service.VARDEFM, Service.MERCURY, Service.DATA2G]

    def __init__(self, store: SettingsStore | None = None, sched: Scheduler | None = None, *,
                 write_configs: Callable[[Settings, Service | None], None] | None = None,
                 make_spec: Callable[[Service, Settings], LaunchSpec] | None = None,
                 new_process: Callable[[], Any] = ManagedProcess,
                 new_tnc: Callable[[], Any] = TNCSession,
                 present_cards: Callable[[], list[audio.Card]] = audio.cards,
                 present_ports: Callable[[], list[str]] = rig.serial_ports,
                 get_volume: Callable[[audio.Card, bool], float | None] = audio.get_volume,
                 set_volume: Callable[[audio.Card, float, bool], bool] = audio.set_volume,
                 rig_listening: Callable[[int], bool] = is_listening,
                 rig_responds: Callable[[int], bool] = levels.radio_answers,
                 rigctl_path: Callable[[], str | None] = lambda: launch.find("rigctl", ""),
                 alc_sampler: Callable[[int, bool], levels.ALCSample] = levels.alc_sample,
                 rig_reader: Callable[[int], str] = levels.read_rig,
                 update_lookup: Callable[[dict[Service, str]], list[updates.UpdateInfo]] = updates.live,
                 install_spec: Callable[[Service, updates.UpdateInfo | None], LaunchSpec] = installer.spec_for) -> None:
        self.store = store or SettingsStore()
        self.sched: Scheduler = sched or ThreadScheduler()
        self.settings = self.store.load()
        self._write_configs = write_configs or (lambda s, m: config_render.write_all(s, m))
        self._make_spec = make_spec or (lambda svc, s: launch.spec_for(svc, s))
        self._new_process, self._new_tnc = new_process, new_tnc
        self._present_cards, self._present_ports = present_cards, present_ports
        self._get_volume, self._set_volume = get_volume, set_volume
        self._rig_listening, self._rig_responds = rig_listening, rig_responds
        self._rigctl_path, self._alc_sampler, self._rig_reader = rigctl_path, alc_sampler, rig_reader
        self._update_lookup, self._install_spec = update_lookup, install_spec

        self.states: dict[Service, RunState] = {s: RunState.stopped() for s in Service}
        self.logs: dict[Service, list[str]] = {s: [] for s in Service}
        #: Lines ever appended per service (reset by clear_log): lets a view add only what is new.
        self.log_total: dict[Service, int] = {s: 0 for s in Service}
        self.last_error: str | None = None
        #: A warning the user must act on (not a failure), e.g. another modem is running.
        self.notice: str | None = None
        self.pat_restart_needed = False
        self.v20_suggestion: str | None = None
        self.direwolf_restart_needed = False
        self.direwolf_level: levels.LevelReading | None = None
        #: Transmitting tests key the radio, so they stay off until switched on, and are off again at every launch.
        self.transmit_tests_enabled = False
        self.test: str | None = None   # None = idle, else what is running
        self.test_log: list[str] = []
        self.alc = levels.ALCReading()
        self.alc_watching = False
        self.alc_source = ""
        self.alc_note: str | None = None
        self.missing_audio: list[str] = []
        self.missing_rig_port: str | None = None
        self.waiting_for_rig: set[Service] = set()
        self.rig_status = ""
        self.rig_reading = False
        self.installing: Service | None = None
        self.updates: list[updates.UpdateInfo] = []
        self.update_checking = False
        self.update_checked_at: datetime | None = None
        self.install_tick = 0
        self.winlink_password = ""

        self._procs: dict[Service, Any] = {}
        self._restart_pat = False
        self._restart_direwolf = False
        self._tone_proc: Any = None
        self._tnc: Any = None
        self._test_stop: Handle | None = None
        self._alc_handle: Handle | None = None
        self._observers: list[Callable[[], None]] = []

    # ---- observation ----------------------------------------------------------------------------

    def subscribe(self, fn: Callable[[], None]) -> None:
        self._observers.append(fn)

    def _changed(self) -> None:
        for fn in list(self._observers):
            fn()

    def state(self, s: Service) -> RunState: return self.states[s]
    def is_running(self, s: Service) -> bool: return self.states[s].kind == "running"

    @property
    def active_modem(self) -> Service | None:
        return next((m for m in Service.modems() if self.is_running(m)), None)

    def running_modem_besides(self, service: Service) -> Service | None:
        if not service.is_modem:
            return None
        return next((m for m in Service.modems() if m is not service and self.is_running(m)), None)

    @property
    def callsign_is_placeholder(self) -> bool:
        c = self.settings.callsign.strip().upper()
        return c in ("", "N0CALL")

    # ---- settings -------------------------------------------------------------------------------

    def save_settings(self) -> None:
        try:
            self.store.save(self.settings)
            self.last_error = None
        except OSError as e:
            self.last_error = f"Could not save settings: {e}"
        self._changed()

    def load_pat_password(self) -> None:
        config_render.restrict_pat_files()
        self.winlink_password = config_render.pat_password()
        self._changed()

    def save_pat_password(self) -> None:
        try:
            config_render.set_pat_password(self.winlink_password)
            self.last_error = None
        except (OSError, config_render.ConfigError) as e:
            self.last_error = f"Could not save the Winlink password: {e}"
        self._changed()

    # ---- start and stop -------------------------------------------------------------------------

    def start(self, service: Service) -> None:
        if self.is_running(service) or service in self.waiting_for_rig:
            return
        s = self.settings
        if self.callsign_is_placeholder and (service is Service.PAT or service.is_modem):
            self.notice = "Your call sign is still N0CALL. Set it under Pat > Station."
        if service is Service.RIGCTLD and not s.rig_control_enabled:
            self.notice = "Rig control is turned off. Turn it on in the Rig Control panel to use a radio's CAT."
            return self._changed()
        if s.wants_rigctld(service) and not s.rig_control_enabled:
            self.notice = (f"{service.title} is set to key the radio through rigctld, but rig control is turned "
                           "off. Turn it on, or choose another PTT.")
            return self._changed()
        if service.is_modem and self._tone_proc is not None:
            self.notice = f"A tone test is using the sound card. Stop it before starting {service.title}."
            return self._changed()
        other = self.running_modem_besides(service)
        if other:
            self.notice = f"{other.title} is running and holds the sound card. Stop it before starting {service.title}."
            return self._changed()
        # A modem keyed through rigctld needs it running: start it first.
        if s.uses_rigctld(service) and not self.is_running(Service.RIGCTLD):
            self.start(Service.RIGCTLD)
            st = self.state(Service.RIGCTLD)
            if st.kind == "failed":
                self.notice = f"{service.title} keys the radio through rigctld, which did not start: {st.message}"
                return self._changed()
        # rigctld opens the radio before it listens, and one that is already up can have lost the radio while still
        # listening. So always check that it answers before launching the modem.
        if s.uses_rigctld(service):
            return self._wait_for_rigctld(service)
        self._launch(service)

    def _wait_for_rigctld(self, service: Service) -> None:
        """Wait for rigctld to listen and to read the radio, restarting it once if it listens but the radio does not
        answer, then launch the modem. Gives up with a notice after about 20 seconds."""
        self.waiting_for_rig.add(service)
        port = self.settings.rig_port
        self._append(service, f"== checking that rigctld can talk to the radio (port {port})")
        self._changed()
        st = {"ticks": 0, "restarted": False}

        def schedule() -> None:
            self.sched.after(RIG_POLL_SECONDS, tick)

        def tick() -> None:
            if service not in self.waiting_for_rig:
                return  # cancelled with Stop
            if not self.is_running(Service.RIGCTLD):
                return self._give_up(service, f"rigctld stopped before it was ready, so {service.title} was not "
                                              "started. See the Rig Control log.")
            st["ticks"] += 1
            if st["ticks"] > RIG_POLL_LIMIT:
                return self._give_up(service, f"rigctld did not become ready within 20 seconds, so {service.title} "
                                              "was not started. See the Rig Control log.")
            if not self._rig_listening(port):
                return schedule()
            self.sched.background(lambda: self._rig_responds(port), answered)

        def answered(ok: bool) -> None:
            if service not in self.waiting_for_rig:
                return
            if ok:
                self.waiting_for_rig.discard(service)
                self._append(service, "== rigctld is ready")
                self._launch(service)
                return self._changed()
            if st["restarted"]:
                return self._give_up(service, f"rigctld is running but the radio does not answer, so {service.title} "
                                              "was not started. Check the radio is on, and the model, baud rate and "
                                              "flow control in Rig Control.")
            # Listening but silent: the state a rigctld gets into after serial timeouts. Start it afresh, once.
            st["restarted"] = True
            self._append(service, "== rigctld is listening but the radio does not answer: restarting rigctld once")
            self.stop(Service.RIGCTLD)
            self._after_rigctld_stopped(service, 20, restart)

        def restart() -> None:
            if service not in self.waiting_for_rig:
                return
            self.start(Service.RIGCTLD)
            f = self.state(Service.RIGCTLD)
            if f.kind == "failed":
                return self._give_up(service, f"rigctld did not restart: {f.message}")
            st["ticks"] = 0
            schedule()

        schedule()

    def _after_rigctld_stopped(self, service: Service, tries: int, then: Callable[[], None]) -> None:
        if service not in self.waiting_for_rig:
            return
        if self.is_running(Service.RIGCTLD) and tries > 0:
            self.sched.after(RIG_POLL_SECONDS, lambda: self._after_rigctld_stopped(service, tries - 1, then))
        else:
            then()

    def _give_up(self, service: Service, message: str) -> None:
        self.waiting_for_rig.discard(service)
        self.notice = message
        self._append(service, f"== {message}")
        self._changed()

    def _launch(self, service: Service) -> None:
        """Everything after the checks: save, apply volumes, write configs and spawn the process."""
        self.save_settings()
        self._apply_saved_volumes(service)
        try:
            # Pat's config follows the modem: the one starting now, or else the one already running.
            self._write_configs(self.settings, service if service.is_modem else self.active_modem)
            spec = self._make_spec(service, self.settings)
            p = self._new_process()
            self._append(service, f"$ {spec.executable} {' '.join(spec.arguments)}")
            p.start(spec, lambda line: self.sched.post(lambda: self._on_line(service, line)),
                    lambda code: self.sched.post(lambda: self._exited(service, p, code)))
            self._procs[service] = p
            self.states[service] = RunState.running()
            if service is Service.DIREWOLF:
                self.direwolf_restart_needed = False
            if service is Service.PAT:
                self.pat_restart_needed = False
            elif self.is_running(Service.PAT):
                self.pat_restart_needed = True
        except (LaunchError, config_render.ConfigError, OSError) as e:
            self.states[service] = RunState.failed(str(e))
            self._append(service, f"error: {e}")
        self._changed()

    def stop(self, service: Service) -> None:
        self.waiting_for_rig.discard(service)  # cancels a start that is waiting for rigctld
        p = self._procs.get(service)
        if p:
            p.stop()
        self._changed()

    def stop_all(self) -> None:
        self.stop_test()
        self.stop_alc()
        for s in Service:
            self.stop(s)

    def shutdown(self, timeout: float = 4.0) -> None:
        """Stop everything and wait (briefly) for the programs to exit: a modem must never be left running with PTT
        keyed. The SIGTERM/SIGKILL escalation in `ManagedProcess` runs on timer threads that die with the app, so
        anything still running at the deadline is killed here."""
        self.stop_all()
        deadline = time.monotonic() + timeout
        procs = [*self._procs.values(), *([self._tone_proc] if self._tone_proc is not None else [])]
        while time.monotonic() < deadline and any(getattr(p, "is_running", False) for p in procs):
            time.sleep(0.05)
        for p in procs:
            if getattr(p, "is_running", False) and hasattr(p, "kill"):
                p.kill()

    def clear_log(self, service: Service) -> None:
        self.logs[service] = []
        self.log_total[service] = 0
        self._changed()

    def restart_direwolf(self) -> None:
        if not self.is_running(Service.DIREWOLF):
            return self.start(Service.DIREWOLF)
        self._restart_direwolf = True
        self.stop(Service.DIREWOLF)

    def restart_pat(self) -> None:
        if not self.is_running(Service.PAT):
            return self.start(Service.PAT)
        self._restart_pat = True
        self.stop(Service.PAT)

    def _exited(self, service: Service, process: Any, code: int) -> None:
        if self._procs.get(service) is not process:
            return  # a stale exit from a previous run of the same service
        del self._procs[service]
        requested = code == 0 or code in (-signal.SIGTERM, -signal.SIGKILL, -signal.SIGINT)
        self.states[service] = RunState.stopped() if requested else RunState.failed(f"exited with status {code}")
        self._append(service, f"-- exited ({code})")
        if service is Service.DIREWOLF:
            self.direwolf_level = None
            self.direwolf_restart_needed = False
            if self._restart_direwolf:
                self._restart_direwolf = False
                self.start(Service.DIREWOLF)
        if service.is_modem and self.is_running(Service.PAT):
            self.pat_restart_needed = True
        if service is Service.PAT:
            self.pat_restart_needed = False
            if self._restart_pat:
                self._restart_pat = False
                self.start(Service.PAT)
        self._changed()

    def _on_line(self, service: Service, line: str) -> None:
        self._append(service, line)
        self._changed()

    def _append(self, service: Service, line: str) -> None:
        log = self.logs[service]
        log.append(line)
        self.log_total[service] += 1
        if len(log) > MAX_LINES:
            del log[: len(log) - MAX_LINES]
        if service is Service.DIREWOLF:
            v = levels.direwolf_level(line)
            if v is not None:
                self.direwolf_level = levels.LevelReading(v, datetime.now())
            c = levels.v20_station(line)
            if c and c not in self.settings.v20_addresses:
                self.v20_suggestion = c

    # ---- V20 list --------------------------------------------------------------------------------

    def add_v20_station(self, call: str) -> None:
        """Add a station to Direwolf's V20 list (valid call signs only, no duplicates). Read at its next start."""
        c = call.strip().upper()
        probe = Settings(direwolf_v20_calls=c)
        if probe.v20_addresses != [c]:
            return
        if c not in self.settings.v20_addresses:
            self.settings.direwolf_v20_calls = " ".join([*self.settings.v20_addresses, c])
            self.save_settings()
            if self.is_running(Service.DIREWOLF):
                self.direwolf_restart_needed = True
        if self.v20_suggestion == c:
            self.v20_suggestion = None
        self._changed()

    # ---- volumes ---------------------------------------------------------------------------------

    def _card(self, value: str, input_: bool) -> audio.Card | None:
        return audio.find_card(value, self._present_cards())

    def save_volumes(self, modem: Service) -> None:
        """Remember the card's current input (receive) and output (transmit) volumes for `modem`."""
        if not modem.is_modem:
            return
        s = self.settings
        ic, oc = self._card(s.audio_input, True), self._card(s.audio_output, False)
        iv = self._get_volume(ic, True) if ic else None
        ov = self._get_volume(oc, False) if oc else None
        if iv is None and ov is None:
            self.notice = f"The volumes of {s.audio_input} could not be read, so nothing was saved."
            return self._changed()
        for store, v in ((s.input_volumes, iv), (s.output_volumes, ov)):
            if v is None:
                store.pop(modem.value, None)
            else:
                store[modem.value] = v
        self.save_settings()

    def clear_volumes(self, modem: Service) -> None:
        self.settings.input_volumes.pop(modem.value, None)
        self.settings.output_volumes.pop(modem.value, None)
        self.save_settings()

    def card_volume(self, input_: bool) -> float | None:
        name = self.settings.audio_input if input_ else self.settings.audio_output
        c = self._card(name, input_)
        return self._get_volume(c, input_) if c else None

    def set_card_volume(self, value: float, input_: bool) -> bool:
        name = self.settings.audio_input if input_ else self.settings.audio_output
        c = self._card(name, input_)
        return bool(c) and self._set_volume(c, value, input_)

    def _apply_saved_volumes(self, service: Service) -> None:
        if not service.is_modem:
            return
        s = self.settings
        for value, name, input_ in ((s.input_volumes.get(service.value), s.audio_input, True),
                                    (s.output_volumes.get(service.value), s.audio_output, False)):
            if value is None:
                continue
            what = "input" if input_ else "output"
            c = self._card(name, input_)
            ok = bool(c) and self._set_volume(c, value, input_)
            self._append(service, f"== {what} volume set to {round(value * 100)}% for {service.title}" if ok else
                         f"== could not set the {what} volume of {name} (the card does not allow it)")

    # ---- install and updates -----------------------------------------------------------------------

    def is_installed(self, service: Service) -> bool:
        return launch.find(service.binary_name, self.settings.program_path(service)) is not None

    def check_for_updates(self, force: bool = False) -> None:
        """Compare the installed tools with their newest upstream releases. Offline or rate limited, it finds nothing."""
        if self.update_checking or not (force or (self.settings.check_for_updates and self.update_checked_at is None)):
            return
        self.update_checking = True
        overrides = {s: self.settings.program_path(s) for s in Service}

        def done(found: list[updates.UpdateInfo]) -> None:
            self.updates = found
            self.update_checked_at = datetime.now()
            self.update_checking = False
            self._changed()

        self.sched.background(lambda: self._update_lookup(overrides), done)
        self._changed()

    def update_for(self, service: Service) -> updates.UpdateInfo | None:
        return next((u for u in self.updates if u.source.service is service), None)

    def install(self, service: Service, update: updates.UpdateInfo | None = None) -> None:
        """Install a program. One install at a time; output goes to that service's log. With `update`, installs that
        newer release over the current one (the program must be stopped first)."""
        if self.installing is not None:
            return
        if update is not None and self.is_running(service):
            self.notice = f"Stop {service.title} before updating it."
            return self._changed()
        self.installing = service
        self._append(service, f"== Updating {service.title} to {update.latest}" if update else
                     f"== Installing {service.title}")
        p = self._new_process()

        def exited(code: int) -> None:
            self.installing = None
            self.install_tick += 1
            ok = code == 0 and self.is_installed(service)
            self._append(service, "== Installed" if ok else f"== Install failed (exit {code})")
            if ok and update is not None:
                self.check_for_updates(force=True)  # look again rather than assume it worked
            if not ok:
                self.last_error = f"Installing {service.title} failed. See its log."
            self._changed()

        try:
            p.start(self._install_spec(service, update), lambda line: self.sched.post(lambda: self._on_line(service, line)),
                    lambda code: self.sched.post(lambda: exited(code)))
        except OSError as e:
            self.installing = None
            self.last_error = f"Could not start installer: {e}"
        self._changed()

    # ---- test transmissions and ALC ------------------------------------------------------------------

    def _command_port(self, modem: Service) -> int:
        s = self.settings
        return {Service.VARDEFM: s.vardefm_port, Service.MERCURY: s.mercury_port}.get(modem, s.data2g_port)

    def _can_start_test(self) -> bool:
        if not self.transmit_tests_enabled:
            self.notice = 'Turn on "Allow transmitting tests" first. Tests key the radio: use a dummy load.'
        elif self.test is not None:
            self.notice = "A test is already running. Stop it first."
        else:
            return True
        self._changed()
        return False

    def start_tone(self, modem: Service, tone: DirewolfTone = DirewolfTone.ALTERNATING, seconds: int = 10,
                   freq_hz: int = 1000, level: float = 1.0) -> None:
        """Key the radio with a test tone. The tone needs the sound card, so no modem may be running."""
        if not self._can_start_test():
            return
        m = self.active_modem
        if m:
            self.notice = f"{m.title} is running and holds the sound card. Stop it before a tone test."
            return self._changed()
        try:
            self._write_configs(self.settings, None)
            spec = launch.tone_spec(modem, self.settings, tone, seconds, freq_hz, level)
            self.test_log = [f"$ {spec.executable} {' '.join(spec.arguments)}"]
            p = self._new_process()
            p.start(spec, lambda line: self.sched.post(lambda: self._test_line(line)),
                    lambda code: self.sched.post(lambda: self._tone_ended(p, code)))
            self._tone_proc = p
            self.test = f"{modem.title} tone"
            # Direwolf's -x runs until interrupted; VardeFM's ends itself, so this is only a backstop for it.
            self._schedule_test_stop(seconds + (0 if modem is Service.DIREWOLF else 3))
        except (LaunchError, config_render.ConfigError, OSError) as e:
            self.last_error = f"Could not start the tone: {e}"
        self._changed()

    def start_connect_test(self, modem: Service, seconds: int) -> None:
        """Make a running modem transmit its real connect frames: connect to its command port and CONNECT to NOCALL.
        Nothing answers, so only the modem's own transmission goes out."""
        if not self._can_start_test():
            return
        if modem not in self.CONNECT_TEST_MODEMS or not self.is_running(modem):
            self.notice = f"{modem.title} must be running for the transmit test."
            return self._changed()
        call = self.settings.callsign
        if not is_valid_callsign(call):
            self.last_error = f'The call sign "{call[:20]}" is not valid, so the transmit test was not started.'
            return self._changed()
        session = self._new_tnc()
        self.test_log = [f"Connecting to {modem.title} on port {self._command_port(modem)}"]
        try:
            session.open(self._command_port(modem), lambda line: self.sched.post(lambda: self._test_line(line)),
                         lambda: self.sched.post(lambda: self._tnc_ended(session)))
        except TNCError as e:
            self.last_error = str(e)
            return self._changed()
        self._tnc = session
        self.test = f"{modem.title} transmit test"
        for cmd in (f"MYCALL {call}", f"CONNECT {call} NOCALL"):
            self.test_log.append(f"> {cmd}")
            session.send(cmd)
        self._schedule_test_stop(seconds)
        self._changed()

    def stop_test(self) -> None:
        """Ends the test: interrupts a tone (Ctrl-C, so PTT is released), or disconnects a connect attempt."""
        if self._test_stop:
            self._test_stop.cancel()
            self._test_stop = None
        if self._tone_proc is not None:
            self._tone_proc.interrupt()
        t = self._tnc
        if t is not None:
            self.test_log.append("> DISCONNECT")
            t.send("DISCONNECT")
            self.sched.after(2, t.close)
        self._changed()

    def _schedule_test_stop(self, seconds: float) -> None:
        self._test_stop = self.sched.after(seconds, self.stop_test)

    def _test_line(self, line: str) -> None:
        self.test_log.append(line)
        self._changed()

    def _tone_ended(self, p: Any, code: int) -> None:
        if self._tone_proc is not p:
            return
        self._tone_proc = None
        if self._test_stop:
            self._test_stop.cancel()
        self.test = None
        self.test_log.append(f"-- tone ended ({code})")
        self._changed()

    def _tnc_ended(self, session: Any) -> None:
        if self._tnc is not session:
            return
        self._tnc = None
        if self._test_stop:
            self._test_stop.cancel()
        self.test = None
        self.test_log.append("-- test ended")
        self._changed()

    # ---- rig control -----------------------------------------------------------------------------------

    def set_rig_control_enabled(self, on: bool) -> None:
        """Turn rig control on or off. Off stops rigctld and the ALC reading, and the sidebar row greys out."""
        self.settings.rig_control_enabled = on
        if not on:
            self.stop_alc()
            self.stop(Service.RIGCTLD)
            self.rig_status = ""
        self.save_settings()
        self.refresh_presence()

    def sound_cards(self) -> tuple[list[audio.Card], list[audio.Card]]:
        """The sound cards present right now, as (inputs, outputs). The pickers use these, as the sidebar's flags
        do, so what a picker lists and what the sidebar flags can never disagree."""
        cards = self._present_cards()
        return [c for c in cards if c.capture], [c for c in cards if c.playback]

    def serial_ports(self) -> list[str]:
        return self._present_ports()

    def refresh_presence(self) -> None:
        """Re-check that the selected sound cards and the radio's serial port are connected."""
        cards = self._present_cards()
        s = self.settings
        missing = []
        if not audio.is_present(s.audio_input, cards, True):
            missing.append(f"{s.audio_input} (input)")
        if not audio.is_present(s.audio_output, cards, False):
            missing.append(f"{s.audio_output} (output)")
        port = (None if not s.rig_control_enabled or not s.rig_device or s.rig_device in self._present_ports()
                else s.rig_device)
        if missing != self.missing_audio or port != self.missing_rig_port:
            self.missing_audio, self.missing_rig_port = missing, port
            self._changed()

    def read_rig(self) -> None:
        """Ask the radio for its frequency and mode through rigctld (read-only), starting rigctld if needed."""
        if self.rig_reading:
            return
        s = self.settings
        if not s.rig_control_enabled:
            self.rig_status = "Rig control is turned off."
            return self._changed()
        if not self._rigctl_path() or not s.rig_device:
            self.rig_status = "Choose the radio's serial port first, and install hamlib (Rig Control > Install)."
            return self._changed()
        if not self.is_running(Service.RIGCTLD):
            self.start(Service.RIGCTLD)
            st = self.state(Service.RIGCTLD)
            if st.kind == "failed":
                self.rig_status = f"rigctld did not start: {st.message}"
                return self._changed()
        self.rig_reading = True
        self.rig_status = "Reading…"
        port = s.rig_port

        def done(text: str) -> None:
            self.rig_status, self.rig_reading = text, False
            self._changed()

        # rigctld needs a moment to open the serial port after it starts.
        self.sched.after(1.2, lambda: self.sched.background(lambda: self._rig_reader(port), done))
        self._changed()

    def start_alc(self) -> None:
        """Poll the radio's ALC meter through rigctld (twice a second), keeping the peak. Starts rigctld if needed."""
        if self._alc_handle is not None or self.alc_watching:
            return
        s = self.settings
        if not s.rig_control_enabled:
            self.notice = "Rig control is turned off, so the ALC cannot be read."
            return self._changed()
        if not self._rigctl_path() or not s.rig_device:
            self.notice = "The ALC reading needs Rig Control set up (the radio's serial port) and hamlib installed."
            return self._changed()
        if not self.is_running(Service.RIGCTLD):
            self.start(Service.RIGCTLD)
            st = self.state(Service.RIGCTLD)
            if st.kind == "failed":
                self.notice = f"rigctld did not start: {st.message}"
                return self._changed()
        self.alc = levels.ALCReading()
        self.alc_watching = True
        state = {"try_hamlib": True, "misses": 0}
        port = s.rig_port

        def poll() -> None:
            if not self.alc_watching:
                return
            use = state["try_hamlib"]
            self.sched.background(lambda: self._alc_sampler(port, use), got)

        def got(sample: levels.ALCSample) -> None:
            if not self.alc_watching:
                return
            if sample.hamlib_failed:
                state["try_hamlib"] = False  # dropped for good once Hamlib has failed on this radio
            self._record_alc(sample)
            state["misses"] = state["misses"] + 1 if sample.value is None and sample.hamlib_failed else 0
            if state["misses"] >= 3:
                # Every poll is a request to rigctld, which talks to the radio one request at a time: polling a meter
                # the radio does not have only delays the modem's PTT commands (Data2G timed out on them).
                self.stop_alc()
                self.alc_note = ("Stopped reading ALC: this radio does not report it over CAT. Polling was turned off "
                                 "so it does not tie up the rig link. Read ALC on the radio's own display.")
                return self._changed()
            self._alc_handle = self.sched.after(0.5, poll)
            self._changed()

        poll()
        self._changed()

    def stop_alc(self) -> None:
        if self._alc_handle:
            self._alc_handle.cancel()
        self._alc_handle = None
        self.alc_watching = False
        self.alc.valid = False
        self._changed()

    def _record_alc(self, s: levels.ALCSample) -> None:
        self.alc_source, self.alc_note = s.source, s.note
        self.alc.full_scale = s.full_scale
        if s.value is None:
            self.alc.valid = False
            return
        self.alc.value = s.value
        self.alc.peak = max(self.alc.peak, s.value)
        self.alc.valid = True
