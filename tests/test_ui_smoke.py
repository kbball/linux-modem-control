"""Builds the real GTK window against a fake Station. Skipped unless PyGObject, GTK 4, libadwaita and a display
(Xvfb is fine: `xvfb-run -a pytest`) are available; CI runs it that way."""
import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, GLib, Gtk
except ValueError:
    pytest.skip("GTK 4 / libadwaita typelibs not installed", allow_module_level=True)

if not Gtk.init_check():
    pytest.skip("no display", allow_module_level=True)
Adw.init()

from linux_modem_control import audio, levels  # noqa: E402
from linux_modem_control.launch import LaunchSpec  # noqa: E402
from linux_modem_control.settings import Service, Settings  # noqa: E402
from linux_modem_control.station import Station  # noqa: E402
from linux_modem_control.ui import specs  # noqa: E402
from linux_modem_control.ui.app import GLibScheduler  # noqa: E402
from linux_modem_control.ui.widgets import Form, LogView  # noqa: E402
from linux_modem_control.ui.window import MainWindow  # noqa: E402


class FakeProc:
    def __init__(self): self.on_exit = None
    def start(self, spec, on_line, on_exit):
        self.on_exit = on_exit
        on_line("started")
    def stop(self): self.on_exit(-15)
    def interrupt(self): self.on_exit(-2)
    is_running = False


def pump():
    ctx = GLib.MainContext.default()
    for _ in range(50):
        if not ctx.iteration(False):
            break


@pytest.fixture
def station(store):
    s = Settings(callsign="W1AW", audio_input="Device", audio_output="Device", rig_device="/dev/ttyUSB0")
    store.save(s)
    cards = [audio.Card(2, "Device", "USB PnP Sound Device", True, True)]
    return Station(store, GLibScheduler(GLib), new_process=FakeProc, present_cards=lambda: cards,
                   present_ports=lambda: ["/dev/ttyUSB0"], write_configs=lambda s, m: None,
                   make_spec=lambda svc, s: LaunchSpec("/bin/true", []), get_volume=lambda c, i: 0.5,
                   set_volume=lambda c, v, i: True, rigctl_path=lambda: None,
                   alc_sampler=lambda p, h: levels.ALCSample(0.5, 120, "Hamlib"))


def test_every_panel_builds_and_refreshes(station):
    win = MainWindow(None, station)
    pump()
    assert set(win.panels) == {k for _, ks in specs.SIDEBAR for k in ks} and len(win.rows) == 8
    for key, row in win.rows.items():
        win.sidebar.select_row(row)
        pump()
        assert win.stack.get_visible_child_name() == key
    win.destroy()


def test_start_and_stop_reach_the_widgets(station):
    win = MainWindow(None, station)
    panel = win.panels["direwolf"]
    win.sidebar.select_row(win.rows["direwolf"])
    station.start(Service.DIREWOLF)
    pump()
    assert panel.run_button.get_label() == "Stop" and "Running" in panel.state_label.get_text()
    assert win.rows["direwolf"].subtitle.get_text() == "Running"
    station.stop(Service.DIREWOLF)
    pump()
    assert panel.run_button.get_label() == "Start"
    station.notice = "hello"
    station._changed()
    pump()
    assert win.notice_revealer.get_reveal_child() and win.notice_label.get_text() == "hello"
    win.destroy()


def test_every_field_builds_and_writes_through(station):
    form = Form(station, tuple(g for g in specs.ALL_GROUPS))
    assert len(form._setters) == len({f.attr for g in specs.ALL_GROUPS for f in g.fields})
    station.settings.agw_port = 9001
    station.settings.vardefm_ptt = "rts:/dev/ttyUSB1"     # not one of the listed choices: must stay selectable
    form.reload()
    form._write("agw_port", 9002)
    assert station.settings.agw_port == 9002
    form.flush()
    assert station.store.load().agw_port == 9002


def test_log_view_appends_and_resets():
    v = LogView()
    v.sync(["a", "b"], 2)
    v.sync(["a", "b", "c"], 3)
    buf = v.view.get_buffer()
    assert buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False) == "a\nb\nc"
    v.sync([], 0)
    assert buf.get_char_count() == 0
    v.replace(["x", "y"])
    assert buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False) == "x\ny"
