"""The main window: a sidebar of services, modems, rig control and audio, and the panel for the selected row."""
from __future__ import annotations

from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from .. import __version__
from ..settings import Service
from . import specs
from .panels import AudioPanel, DirewolfPanel, LevelsPanel, Panel, PatPanel, RigPanel, ServicePanel, VardeFMPanel
from .widgets import button, label


class SidebarRow(Gtk.ListBoxRow):
    def __init__(self, key: str, title: str) -> None:
        super().__init__()
        self.key = key
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        for side in ("top", "bottom"):
            getattr(box, f"set_margin_{side}")(8)
        box.set_margin_start(10)
        box.set_margin_end(10)
        self.dot = Gtk.Label(label="●")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.title = label(title, wrap=False)
        self.subtitle = label("", "caption dim-label", wrap=False)
        text.append(self.title)
        text.append(self.subtitle)
        self.warn = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
        self.warn.set_visible(False)
        self.warn.set_hexpand(True)
        self.warn.set_halign(Gtk.Align.END)
        box.append(self.dot)
        box.append(text)
        box.append(self.warn)
        self.set_child(box)

    def update(self, state: str, subtitle: str, warn: str = "") -> None:
        for c in ("success", "error", "dim-label"):
            self.dot.remove_css_class(c)
        self.dot.add_css_class({"running": "success", "failed": "error"}.get(state, "dim-label"))
        self.subtitle.set_text(subtitle)
        self.warn.set_visible(bool(warn))
        self.warn.set_tooltip_text(warn or None)


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: Any, station: Any) -> None:
        super().__init__(application=app)
        self.station = station
        self.set_title("Linux Modem Control")
        self.set_default_size(1100, 760)
        self._dirty = False
        self.panels: dict[str, Panel] = {}
        self._build_panels()

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle.new("Linux Modem Control", f"v{__version__}"))
        header.pack_end(button("Stop all", station.stop_all))
        outer.append(header)
        outer.append(self._build_notice_bar())

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        body.set_vexpand(True)
        self.sidebar = Gtk.ListBox()
        self.sidebar.add_css_class("navigation-sidebar")
        self.sidebar.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.sidebar.connect("row-selected", self._selected)
        self.rows: dict[str, SidebarRow] = {}
        self._fill_sidebar()
        side_scroll = Gtk.ScrolledWindow()
        side_scroll.set_child(self.sidebar)
        side_scroll.set_size_request(250, -1)
        side_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)  # GTK 4 has no set_hscrollbar_policy
        body.append(side_scroll)
        body.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        self.stack = Gtk.Stack()
        self.stack.set_hexpand(True)
        for key, panel in self.panels.items():
            self.stack.add_named(panel.widget, key)
        body.append(self.stack)
        outer.append(body)
        self.set_content(outer)

        station.subscribe(self._mark_dirty)
        self.connect("close-request", self._on_close)
        self.sidebar.select_row(self.rows["pat"])
        station.refresh_presence()
        station.check_for_updates()
        GLib.timeout_add_seconds(3, self._poll_presence)
        self._refresh()

    # -- construction -------------------------------------------------------------------------------

    def _build_panels(self) -> None:
        s = self.station
        self.panels = {
            "pat": PatPanel(s),
            "direwolf": DirewolfPanel(s),
            "vardefm": VardeFMPanel(s),
            "mercury": ServicePanel(s, Service.MERCURY),
            "data2g": ServicePanel(s, Service.DATA2G),
            "rigctld": RigPanel(s),
            "audio": AudioPanel(s),
            "levels": LevelsPanel(s),
        }

    def _fill_sidebar(self) -> None:
        for section, keys in specs.SIDEBAR:
            head = Gtk.ListBoxRow()
            head.set_selectable(False)
            head.set_activatable(False)
            lb = label(section, "caption-heading dim-label", wrap=False)
            lb.set_margin_top(10)
            lb.set_margin_start(10)
            lb.set_margin_bottom(2)
            head.set_child(lb)
            self.sidebar.append(head)
            for key in keys:
                title = specs.PANEL_TITLES.get(key) or Service(key).title
                row = SidebarRow(key, title)
                self.rows[key] = row
                self.sidebar.append(row)

    def _build_notice_bar(self) -> Gtk.Revealer:
        self.notice_revealer = Gtk.Revealer()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.add_css_class("toolbar")
        box.add_css_class("card")
        self.notice_label = label("", selectable=True)
        self.notice_label.set_hexpand(True)
        self.notice_label.set_margin_start(10)
        self.notice_label.set_margin_top(6)
        self.notice_label.set_margin_bottom(6)
        box.append(self.notice_label)
        box.append(button("Dismiss", self._dismiss_notice))
        self.notice_revealer.set_child(box)
        return self.notice_revealer

    # -- behaviour ----------------------------------------------------------------------------------

    def _selected(self, _lb: Any, row: Any) -> None:
        if isinstance(row, SidebarRow):
            self.stack.set_visible_child_name(row.key)
            self.panels[row.key].on_show()
            self.panels[row.key].refresh()

    def _dismiss_notice(self) -> None:
        self.station.notice = None
        self.station.last_error = None
        self._refresh()

    def _mark_dirty(self) -> None:
        """Station changes can arrive in bursts (a log line each); redraw once per main-loop turn."""
        if not self._dirty:
            self._dirty = True
            GLib.idle_add(self._refresh)

    def _poll_presence(self) -> bool:
        self.station.refresh_presence()
        return True

    def _refresh(self) -> bool:
        self._dirty = False
        st = self.station
        for key, row in self.rows.items():
            if key in {s.value for s in Service}:
                svc = Service(key)
                state = st.state(svc)
                text = ("waiting for rigctld" if svc in st.waiting_for_rig else
                        {"running": "Running", "failed": "Failed", "stopped": ""}[state.kind])
                if state.kind == "stopped" and not st.is_installed(svc):
                    text = "Not installed"
                warn = f"The radio's serial port {st.missing_rig_port} is not connected." if svc is Service.RIGCTLD and st.missing_rig_port else ""
                row.update("running" if svc in st.waiting_for_rig else state.kind, text, warn)
            elif key == "audio":
                row.update("stopped", "Not connected" if st.missing_audio else "", ", ".join(st.missing_audio) + " not connected" if st.missing_audio else "")
            else:
                row.update("stopped", "")
        msg = st.last_error or st.notice
        self.notice_label.set_text(msg or "")
        self.notice_revealer.set_reveal_child(bool(msg))
        current = self.stack.get_visible_child_name()
        if current in self.panels:
            self.panels[current].refresh()
        return False

    def _on_close(self, _w: Any) -> bool:
        for p in self.panels.values():
            form = getattr(p, "form", None)
            if form is not None:
                form.flush()
        self.station.save_settings()
        return False  # the application's shutdown stops every program it started
