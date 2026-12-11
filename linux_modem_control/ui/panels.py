"""The panels in the main window. Each one builds its widgets once and `refresh()`es them when the Station changes."""
from __future__ import annotations

from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from .. import hid, launch, levels, rig
from ..launch import DirewolfTone
from ..settings import Service
from . import specs
from .widgets import (Form, LogView, action_row, button, combo_row, esc, label, set_combo_items, vbox)


class Panel:
    key = ""
    title = ""
    widget: Gtk.Widget

    def refresh(self) -> None: ...
    def on_show(self) -> None: ...


def state_text(station: Any, s: Service) -> str:
    st = station.state(s)
    s_ = station.settings
    if s in station.waiting_for_rig:
        return "Waiting for rigctld to talk to the radio…"
    if st.kind == "failed":
        return f"Failed: {st.message}"
    if st.kind == "running":
        if s is Service.PAT:
            return f"Running: web UI at http://{s_.pat_http}/"
        if s is Service.RIGCTLD:
            return f"Running on localhost:{s_.rig_port}"
        return "Running (holds the sound card)"
    return "Stopped" if station.is_installed(s) else "Not installed"


class ServicePanel(Panel):
    """A header with Start/Stop and Install/Update, banners for things to act on, and Log and Settings tabs."""

    def __init__(self, station: Any, service: Service, groups: tuple[specs.Group, ...] | None = None,
                 extra: list[Gtk.Widget] | None = None) -> None:
        self.station, self.service = station, service
        self.key = service.value
        self.title = service.title
        root = vbox(12, 18)
        self.widget = root

        self.title_label = label(service.title, "title-2")
        self.state_label = label("", "dim-label")
        root.append(self.title_label)
        root.append(self.state_label)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.run_button = button("Start", self._toggle, "suggested-action")
        self.install_button = button("Install", self._install)
        bar.append(self.run_button)
        bar.append(self.install_button)
        root.append(bar)

        self.banners = vbox(6)
        root.append(self.banners)
        self._banner_rows: dict[str, Gtk.Widget] = {}
        self._banner_text: dict[str, str | None] = {}

        stack = Gtk.Stack()
        stack.set_vexpand(True)
        switcher = Gtk.StackSwitcher()
        switcher.set_stack(stack)
        switcher.set_halign(Gtk.Align.START)
        self.log = LogView()
        log_page = vbox(6)
        log_page.append(self.log)
        clear = button("Clear log", lambda: station.clear_log(service))
        clear.set_halign(Gtk.Align.START)
        log_page.append(clear)
        stack.add_titled(log_page, "log", "Log")

        self.form = Form(station, (*(groups if groups is not None else specs.GROUPS[service]), self._program_group()))
        settings_page = vbox(18, 6)
        for w in extra or []:
            settings_page.append(w)
        settings_page.append(self.form.box)
        scroll = Gtk.ScrolledWindow()
        scroll.set_child(settings_page)
        scroll.set_vexpand(True)
        stack.add_titled(scroll, "settings", "Settings")
        root.append(switcher)
        root.append(stack)

    def _program_group(self) -> specs.Group:
        name = self.service.binary_name
        return specs.Group("Program", (specs.Field(f"{self.service.value}_path", f"{name} path", "text",
                                                   "Blank = look in ~/.local/bin, /usr/local/bin, /usr/bin and PATH. The file must be "
                                                   "owned by you or root and not writable by others."),))

    # -- actions ------------------------------------------------------------------------------------

    def _toggle(self) -> None:
        s, svc = self.station, self.service
        if s.is_running(svc) or svc in s.waiting_for_rig:
            s.stop(svc)
        else:
            self.form.flush()
            s.start(svc)

    def _install(self) -> None:
        self.station.install(self.service, self.station.update_for(self.service))

    # -- banners ------------------------------------------------------------------------------------

    def _show_banner(self, key: str, text: str | None, action: str = "", on_action: Any = None) -> None:
        """Show, replace or remove one banner. Does nothing when the text is unchanged, so a refresh on every log
        line does not rebuild widgets."""
        if self._banner_text.get(key) == text:
            return
        old = self._banner_rows.pop(key, None)
        if old is not None:
            self.banners.remove(old)
        self._banner_text[key] = text
        if not text:
            return
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.add_css_class("card")
        lb = label(text)
        lb.set_hexpand(True)
        for side in ("start", "top", "bottom"):
            getattr(lb, f"set_margin_{side}")(8)
        box.append(lb)
        if action:
            b = button(action, on_action)
            b.set_margin_end(8)
            box.append(b)
        self.banners.append(box)
        self._banner_rows[key] = box

    def refresh(self) -> None:
        s, svc = self.station, self.service
        running = s.is_running(svc) or svc in s.waiting_for_rig
        self.state_label.set_text(state_text(s, svc))
        self.run_button.set_label("Stop" if running else "Start")
        for c in ("suggested-action", "destructive-action"):
            self.run_button.remove_css_class(c)
        self.run_button.add_css_class("destructive-action" if running else "suggested-action")
        self.run_button.set_sensitive(s.installing is None or running)
        installed = s.is_installed(svc)
        upd = s.update_for(svc)
        self.install_button.set_visible(not installed or upd is not None or s.installing is svc)
        self.install_button.set_label(f"Update to {upd.latest}" if upd and installed else "Install")
        self.install_button.set_sensitive(s.installing is None and not (upd and running))
        if s.installing is svc:
            self.install_button.set_label("Installing…")
        self.log.sync(s.logs[svc], s.log_total[svc])
        self._refresh_banners()

    def _refresh_banners(self) -> None:
        s, svc = self.station, self.service
        restart = None
        if svc is Service.PAT and s.pat_restart_needed:
            restart = ("Pat reads its config only at start, and the modem has changed.", "Restart Pat", s.restart_pat)
        if svc is Service.DIREWOLF and s.direwolf_restart_needed:
            restart = ("The AX.25 v2.0 list changed. Direwolf reads its config only at start.", "Restart Direwolf", s.restart_direwolf)
        self._show_banner("restart", *(restart or (None,)))
        c = s.v20_suggestion if svc is Service.DIREWOLF else None
        self._show_banner("v20", *((f"{c} does not speak AX.25 v2.2. Add it to the v2.0 list to skip the failed attempt on every "
                                    "connect?", f"Add {c}", lambda c=c: s.add_v20_station(c)) if c else (None,)))


class PatPanel(ServicePanel):
    def __init__(self, station: Any) -> None:
        self.station = station
        pw = Adw.PasswordEntryRow()
        pw.set_title("Winlink password")
        pw.connect("apply", self._save_password)
        pw.set_show_apply_button(True)
        grp = Adw.PreferencesGroup()
        grp.set_title("Winlink account")
        grp.set_description("Stored in Pat's own config (mode 0600), never in this app's settings. Press Enter or the check mark to save.")
        grp.add(pw)
        self.pw = pw

        self.update_label = label("", "dim-label")
        upd = Adw.PreferencesGroup()
        upd.set_title("Updates")
        upd.set_description("Off by default: the app makes no network call unless you switch this on or press Check now.")
        sw = Gtk.Switch()
        sw.set_valign(Gtk.Align.CENTER)
        sw.set_active(station.settings.check_for_updates)
        sw.connect("notify::active", lambda s, _p: self._set_check(s.get_active()))
        upd.add(action_row("Check for newer releases at launch", "Asks GitHub about Pat, VardeFM, Mercury, Data2G, Hamlib and Direwolf.", sw))
        self.check_button = button("Check now", lambda: station.check_for_updates(force=True))
        upd.add(action_row("Check now", "", self.check_button))
        extra = vbox(12)
        extra.append(grp)
        extra.append(upd)
        extra.append(self.update_label)
        super().__init__(station, Service.PAT, extra=[extra])
        self.title_label.set_text("Pat (Winlink client)")
        station.load_pat_password()
        pw.set_text(station.winlink_password)

    def _set_check(self, on: bool) -> None:
        self.station.settings.check_for_updates = on
        self.station.save_settings()

    def _save_password(self, row: Any) -> None:
        self.station.winlink_password = row.get_text()
        self.station.save_pat_password()

    def refresh(self) -> None:
        super().refresh()
        s = self.station
        self.check_button.set_sensitive(not s.update_checking)
        if s.update_checking:
            self.update_label.set_text("Checking…")
        elif s.update_checked_at is None:
            self.update_label.set_text("")
        elif s.updates:
            self.update_label.set_text("\n".join(u.message for u in s.updates))
        else:
            self.update_label.set_text(f"Everything installed is up to date (checked {s.update_checked_at:%H:%M}).")


class DirewolfPanel(ServicePanel):
    def __init__(self, station: Any) -> None:
        self.hint = label("", "dim-label")
        super().__init__(station, Service.DIREWOLF, extra=[self.hint])

    def on_show(self) -> None:
        devs = hid.cm108_devices()
        self.hint.set_text("Detected CM108 PTT devices: " + ", ".join(d.label + ("" if d.writable else " (not writable)") for d in devs)
                           if devs else "No CM108 hidraw device detected (fine for audio-keyed interfaces).")


class VardeFMPanel(ServicePanel):
    def __init__(self, station: Any) -> None:
        grp = Adw.PreferencesGroup()
        grp.set_title("Tested values (Digirig Lite + handheld)")
        grp.set_description("Narrow mode, 0.4 s leader, 0.1 s tail, 0.75 gain, Direwolf TXDELAY 40 / TXTAIL 30, from on-air tests with an "
                            "Icom ID-51A handheld. The long leader probably covers the handheld's key-up time, so other radios may not "
                            "need it. PTT is left as you set it. Keep the radio squelch fully open.")
        self._apply = button("Apply the tested values", self._preset)
        grp.add(action_row("Apply the tested values", "", self._apply))
        super().__init__(station, Service.VARDEFM, extra=[grp])

    def _preset(self) -> None:
        self.station.settings.apply_iphone_tested_preset()
        self.station.save_settings()
        self.form.reload()


class RigPanel(ServicePanel):
    def __init__(self, station: Any) -> None:
        self.station = station
        s = station.settings
        self._models: list[rig.RigModel] = []
        self._ports: list[str] = []

        enable = Adw.PreferencesGroup()
        enable.set_title("Rig control")
        enable.set_description("Off: rigctld will not start. Turn it on to use a radio's CAT for PTT, frequency control and the ALC meter.")
        self.enabled = Gtk.Switch()
        self.enabled.set_valign(Gtk.Align.CENTER)
        self.enabled.set_active(s.rig_control_enabled)
        self.enabled.connect("notify::active", lambda sw, _p: station.set_rig_control_enabled(sw.get_active()))
        enable.add(action_row("Use a radio's CAT", "", self.enabled))

        radio = Adw.PreferencesGroup()
        radio.set_title("Radio")
        self.model_row = Adw.ComboRow()
        self.model_row.set_title("Radio model")
        self.model_row.set_subtitle("Hamlib's list. Needs hamlib installed.")
        self.model_row.set_enable_search(True)
        self.model_row.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        self.model_row.connect("notify::selected", self._model_selected)
        radio.add(self.model_row)
        self.port_row = Adw.ComboRow()
        self.port_row.set_title("Serial port")
        self.port_row.connect("notify::selected", self._port_selected)
        self.port_row.add_suffix(button("Refresh", self._load_ports))
        radio.add(self.port_row)

        check = Adw.PreferencesGroup()
        check.set_title("Check the radio (read only)")
        check.set_description("Starts rigctld if needed, then asks the radio for its dial frequency and mode. It changes nothing and never "
                              "keys the radio. No answer usually means the wrong model, baud rate or flow control.")
        self.read_button = button("Read frequency and mode", station.read_rig)
        check.add(action_row("Read frequency and mode", "", self.read_button))
        self.status = label("", "dim-label")
        extra = vbox(12)
        for w in (enable, radio, check, self.status):
            extra.append(w)
        super().__init__(station, Service.RIGCTLD, extra=[extra])
        self._loading_models = False
        self._load_ports()
        self.title_label.set_text("Rig Control (rigctld)")

    # -- model and port lists -----------------------------------------------------------------------

    def on_show(self) -> None:
        if not self._models and not self._loading_models:
            self._load_models()
        self._load_ports()

    def _load_models(self) -> None:
        exe = launch.find("rigctld", self.station.settings.rigctld_path)
        if not exe:
            self.model_row.set_subtitle("Install hamlib to see the model list (press Install above).")
            return
        self._loading_models = True
        self.model_row.set_subtitle("Loading Hamlib's model list…")
        self.station.sched.background(lambda: rig.models(exe), self._models_loaded)

    def _models_loaded(self, models: list[rig.RigModel]) -> None:
        self._loading_models = False
        self._models = models
        cur = self.station.settings.rig_model
        labels = [f"{m.name} ({m.id})" for m in models]
        idx = next((i for i, m in enumerate(models) if m.id == cur), -1)
        if idx < 0:
            labels.append(f"Model {cur}")
            idx = len(labels) - 1
        self._suppress = True
        set_combo_items(self.model_row, labels, idx)
        self._suppress = False
        self.model_row.set_subtitle(f"{len(models)} models. Hamlib's list.")

    _suppress = False

    def _model_selected(self, row: Any, _p: Any) -> None:
        i = row.get_selected()
        if self._suppress or not (0 <= i < len(self._models)):
            return
        m = self._models[i]
        self.station.settings.rig_model = m.id
        self.station.save_settings()
        rigctl = launch.find("rigctl", "")
        if rigctl:
            self.station.sched.background(lambda: rig.speed_range(m.id, rigctl), self._speed_known)

    def _speed_known(self, rng: tuple[int, int] | None) -> None:
        self.status.set_text(f"Hamlib allows {rng[0]} to {rng[1]} baud for this model." if rng else "")

    def _load_ports(self) -> None:
        self._ports = self.station.serial_ports()
        cur = self.station.settings.rig_device
        labels = ["Choose…", *self._ports]
        idx = 0
        if cur in self._ports:
            idx = self._ports.index(cur) + 1
        elif cur:
            labels.append(f"{cur} (not connected)")
            idx = len(labels) - 1
        self._suppress_port = True
        set_combo_items(self.port_row, labels, idx)
        self._suppress_port = False

    _suppress_port = False

    def _port_selected(self, row: Any, _p: Any) -> None:
        i = row.get_selected()
        if self._suppress_port or i == 0:
            return
        if i - 1 < len(self._ports):
            self.station.settings.rig_device = self._ports[i - 1]
            self.station.save_settings()
            self.station.refresh_presence()

    def refresh(self) -> None:
        super().refresh()
        s = self.station
        if self.enabled.get_active() != s.settings.rig_control_enabled:
            self.enabled.set_active(s.settings.rig_control_enabled)
        self.read_button.set_sensitive(not s.rig_reading)
        if s.rig_status:
            self.status.set_text(s.rig_status)


class AudioPanel(Panel):
    key, title = "audio", "Sound card"

    def __init__(self, station: Any) -> None:
        self.station = station
        root = vbox(12, 18)
        self.widget = root
        root.append(label("Sound card", "title-2"))
        self.warning = label("", "error")
        root.append(self.warning)
        grp = Adw.PreferencesGroup()
        grp.set_title("Sound card")
        grp.set_description("Shared by every modem; only one modem runs at a time. Cards are listed from ALSA (the same names as "
                            "aplay -l). The card is resolved to the right device name for each program when it starts.")
        self._values: dict[bool, list[str]] = {True: [], False: []}
        self.in_row = combo_row("Input (receive)", "", [], 0, lambda i: self._pick(True, i))
        self.out_row = combo_row("Output (transmit)", "", [], 0, lambda i: self._pick(False, i))
        grp.add(self.in_row)
        grp.add(self.out_row)
        grp.add(action_row("Look for cards again", "After plugging one in", button("Refresh", self.reload_cards)))
        root.append(grp)
        self.form = Form(station, (specs.AUDIO_CHANNEL_GROUP,))
        root.append(self.form.box)
        root.append(label("Changes apply the next time a modem starts. Set the card's input and output level on the Levels and tests page.",
                          "dim-label"))
        self._suppress = False
        self.reload_cards()

    def reload_cards(self) -> None:
        ins, outs = self.station.sound_cards()
        s = self.station.settings
        self._suppress = True
        for input_, cards, cur, row in ((True, ins, s.audio_input, self.in_row), (False, outs, s.audio_output, self.out_row)):
            values = [c.id for c in cards] + ["default"]
            labels = [c.label for c in cards] + ["System default (default)"]
            if cur not in values:
                values.append(cur)
                labels.append(f"{cur} (not connected)")
            self._values[input_] = values
            set_combo_items(row, labels, values.index(cur))
        self._suppress = False
        self.station.refresh_presence()

    def _pick(self, input_: bool, i: int) -> None:
        if self._suppress or not (0 <= i < len(self._values[input_])):
            return
        v = self._values[input_][i]
        if input_:
            self.station.settings.audio_input = v
        else:
            self.station.settings.audio_output = v
        self.station.save_settings()
        self.station.refresh_presence()

    def on_show(self) -> None:
        self.reload_cards()

    def refresh(self) -> None:
        m = self.station.missing_audio
        self.warning.set_text(("Not connected: " + ", ".join(m) + ". Plug it in and press Refresh.") if m else "")


class LevelsPanel(Panel):
    key, title = "levels", "Levels and tests"
    TEST_KINDS = (("Test tone", "tone"), ("Transmit test (connect frames to NOCALL)", "connect"))

    def __init__(self, station: Any) -> None:
        self.station = station
        root = vbox(12, 18)
        scroll = Gtk.ScrolledWindow()
        scroll.set_child(root)
        self.widget = scroll
        root.append(label("Levels and tests", "title-2"))
        root.append(label(specs.LEVEL_HINT, "dim-label"))

        vol = Adw.PreferencesGroup()
        vol.set_title("Card volume")
        vol.set_description("The ALSA volume of the cards chosen under Sound card. Many USB codecs expose no adjustable volume; then use "
                            "the radio's own controls. With PTT None a Digirig Lite keys from the audio and needs about 70%; CM108 PTT "
                            "does not depend on the level.")
        self._scales: dict[bool, Gtk.Scale] = {}
        self._scale_loading = False
        for input_, name in ((True, "Input (receive)"), (False, "Output (transmit)")):
            sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
            sc.set_size_request(260, -1)
            sc.set_draw_value(True)
            sc.set_valign(Gtk.Align.CENTER)
            sc.connect("value-changed", lambda w, i=input_: self._volume_moved(i, w.get_value()))
            self._scales[input_] = sc
            vol.add(action_row(name, "", sc))
        self.volume_note = label("", "dim-label")
        vol.add(action_row("Read the volumes again", "", button("Refresh", self.read_volumes)))
        root.append(vol)
        root.append(self.volume_note)
        self._vol_timer: Any = None

        rx = Adw.PreferencesGroup()
        rx.set_title("Receive level (Direwolf)")
        self.level_bar = Gtk.LevelBar.new_for_interval(0, 200)
        self.level_bar.set_size_request(260, -1)
        self.level_bar.set_valign(Gtk.Align.CENTER)
        self.level_row = action_row("Last receive level", "", self.level_bar)
        rx.add(self.level_row)
        root.append(rx)

        self.per_modem = Adw.PreferencesGroup()
        self.per_modem.set_title("Volumes saved per modem")
        self._modem_rows: dict[Service, Adw.ActionRow] = {}
        for m in Service.modems():
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            box.append(button("Save current", lambda m=m: station.save_volumes(m)))
            box.append(button("Clear", lambda m=m: station.clear_volumes(m)))
            row = action_row(m.title, "", box)
            self._modem_rows[m] = row
            self.per_modem.add(row)
        root.append(self.per_modem)

        self._build_tests(root)
        self._build_alc(root)
        self.read_volumes()

    # -- volumes ------------------------------------------------------------------------------------

    def read_volumes(self) -> None:
        self._scale_loading = True
        notes = []
        for input_, sc in self._scales.items():
            v = self.station.card_volume(input_)
            sc.set_sensitive(v is not None)
            sc.set_value(0 if v is None else round(v * 100))
            if v is None:
                notes.append(("input" if input_ else "output") + " volume is not adjustable on this card")
        self._scale_loading = False
        self.volume_note.set_text("; ".join(notes).capitalize() + "." if notes else "")

    def _volume_moved(self, input_: bool, value: float) -> None:
        if self._scale_loading:
            return
        if self._vol_timer:
            self._vol_timer.cancel()
        self._vol_timer = self.station.sched.after(0.15, lambda: self.station.set_card_volume(value / 100, input_))

    # -- tests --------------------------------------------------------------------------------------

    def _build_tests(self, root: Gtk.Box) -> None:
        st = self.station
        grp = Adw.PreferencesGroup()
        grp.set_title("Transmit tests")
        grp.set_description("These key the radio. Use a dummy load, or a quiet frequency with the power turned down. They are off at "
                            "every launch until you switch this on, and each one asks for confirmation. Stop now always works.")
        self.allow = Gtk.Switch()
        self.allow.set_valign(Gtk.Align.CENTER)
        self.allow.connect("notify::active", lambda s, _p: setattr(st, "transmit_tests_enabled", s.get_active()))
        grp.add(action_row("Allow transmitting tests", "", self.allow))
        self.modem_choices = [Service.DIREWOLF, Service.VARDEFM, Service.MERCURY, Service.DATA2G]
        self.modem_row = combo_row("Modem", "", [m.title for m in self.modem_choices], 1, lambda i: self._test_changed())
        grp.add(self.modem_row)
        self.kind_row = combo_row("Test", "", [lb for lb, _ in self.TEST_KINDS], 0, lambda i: None)
        grp.add(self.kind_row)
        self.tone_choices = [("Alternating mark/space", DirewolfTone.ALTERNATING), ("Mark only (1200 Hz)", DirewolfTone.MARK),
                             ("Space only (2200 Hz)", DirewolfTone.SPACE), ("Silence with PTT keyed", DirewolfTone.PTT_ONLY)]
        self.tone_row = combo_row("Direwolf tone", "", [lb for lb, _ in self.tone_choices], 0, lambda i: None)
        grp.add(self.tone_row)
        self.seconds = Gtk.SpinButton.new_with_range(1, 60, 1)
        self.seconds.set_value(10)
        self.seconds.set_valign(Gtk.Align.CENTER)
        grp.add(action_row("Seconds", "", self.seconds))
        self.freq = Gtk.SpinButton.new_with_range(300, 3000, 50)
        self.freq.set_value(1000)
        self.freq.set_valign(Gtk.Align.CENTER)
        grp.add(action_row("VardeFM tone frequency (Hz)", "", self.freq))
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.start_test_button = button("Start test…", self._ask_test, "destructive-action")
        self.stop_test_button = button("Stop now", st.stop_test)
        box.append(self.start_test_button)
        box.append(self.stop_test_button)
        grp.add(action_row("", "", box))
        root.append(grp)
        self.test_status = label("", "dim-label")
        root.append(self.test_status)
        self.test_log = LogView()
        self.test_log.set_min_content_height(140)
        root.append(self.test_log)

    def _test_changed(self) -> None:
        m = self.modem_choices[self.modem_row.get_selected()]
        kinds = [("tone", m in self.station.TONE_MODEMS), ("connect", m in self.station.CONNECT_TEST_MODEMS)]
        avail = [k for k, ok in kinds if ok]
        self.kind_row.set_sensitive(len(avail) > 1)
        self.tone_row.set_sensitive(m is Service.DIREWOLF)
        self.freq.set_sensitive(m is Service.VARDEFM)

    def _selected_test(self) -> tuple[Service, str]:
        m = self.modem_choices[self.modem_row.get_selected()]
        if m is Service.DIREWOLF:
            return m, "tone"
        if m in self.station.TONE_MODEMS and m in self.station.CONNECT_TEST_MODEMS:
            return m, self.TEST_KINDS[self.kind_row.get_selected()][1]
        return m, "connect"

    def _ask_test(self) -> None:
        st = self.station
        if not st.transmit_tests_enabled:
            st.notice = 'Turn on "Allow transmitting tests" first. Tests key the radio: use a dummy load.'
            st._changed()
            return
        modem, kind = self._selected_test()
        secs = int(self.seconds.get_value())
        win = self.widget.get_root()
        dlg = Adw.MessageDialog.new(win, "Key the transmitter?",
                                    f"{modem.title} {'tone' if kind == 'tone' else 'transmit test'} will transmit for up to {secs} seconds.\n\n"
                                    "Use a dummy load, or a quiet frequency with the power turned down.")
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("go", "Transmit")
        dlg.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("cancel")
        dlg.set_close_response("cancel")

        def answered(_d: Any, response: str) -> None:
            if response != "go":
                return
            if kind == "tone":
                tone = self.tone_choices[self.tone_row.get_selected()][1]
                st.start_tone(modem, tone, secs, int(self.freq.get_value()))
            else:
                st.start_connect_test(modem, secs)

        dlg.connect("response", answered)
        dlg.present()

    # -- ALC ----------------------------------------------------------------------------------------

    def _build_alc(self, root: Gtk.Box) -> None:
        grp = Adw.PreferencesGroup()
        grp.set_title("Radio ALC (HF)")
        grp.set_description("Read through rigctld twice a second, keeping the peak. Needs Rig Control set up. Aim for little or no ALC "
                            "movement while transmitting.")
        self.alc_button = button("Start watching", self._toggle_alc)
        grp.add(action_row("ALC meter", "", self.alc_button))
        self.alc_bar = Gtk.LevelBar.new_for_interval(0, 1)
        self.alc_bar.set_size_request(260, -1)
        self.alc_bar.set_valign(Gtk.Align.CENTER)
        grp.add(action_row("Level", "", self.alc_bar))
        root.append(grp)
        self.alc_label = label("", "dim-label")
        root.append(self.alc_label)

    def _toggle_alc(self) -> None:
        st = self.station
        st.stop_alc() if st.alc_watching else st.start_alc()

    # -- refresh ------------------------------------------------------------------------------------

    def on_show(self) -> None:
        self.read_volumes()
        self._test_changed()

    def refresh(self) -> None:
        st = self.station
        d = st.direwolf_level
        if d is None:
            self.level_bar.set_value(0)
            self.level_row.set_subtitle("Start Direwolf to see its receive level. 0 means no audio: raise the input volume.")
        else:
            db = levels.dbfs(d.value)
            self.level_bar.set_value(min(200, d.value))
            self.level_row.set_subtitle(f"Level {d.value} of 200 (about {db:.0f} dBFS). Aim for about 50.")
        for m, row in self._modem_rows.items():
            i, o = st.settings.input_volumes.get(m.value), st.settings.output_volumes.get(m.value)
            row.set_subtitle(esc(f"in {round(i * 100)}%  out {round(o * 100)}%" if i is not None or o is not None else "not set"))
        if self.allow.get_active() != st.transmit_tests_enabled:
            self.allow.set_active(st.transmit_tests_enabled)
        self.test_status.set_text(f"Running: {st.test}" if st.test else "")
        self.start_test_button.set_sensitive(st.test is None)
        self.stop_test_button.set_sensitive(st.test is not None)
        self.test_log.replace(st.test_log)
        self.alc_button.set_label("Stop watching" if st.alc_watching else "Start watching")
        a = st.alc
        self.alc_bar.set_value(min(1.0, a.value) if a.valid else 0)
        if a.valid:
            self.alc_label.set_text(f"ALC {a.on_radio_scale} of {a.full_scale}, peak {a.peak_on_radio_scale} ({st.alc_source})")
        else:
            self.alc_label.set_text(st.alc_note or ("Reading…" if st.alc_watching else ""))
