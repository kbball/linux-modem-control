"""Reusable GTK pieces: the settings form built from `specs.Field`, a log view, and small helpers."""
from __future__ import annotations

from typing import Any
from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from .specs import Field, Group  # noqa: E402


def esc(text: str) -> str:
    """Adwaita row titles and subtitles are Pango markup: escape anything that is data."""
    return GLib.markup_escape_text(text)


def button(label: str, on_click: Callable[[], None], css: str | None = None) -> Gtk.Button:
    b = Gtk.Button.new_with_label(label)
    b.set_valign(Gtk.Align.CENTER)
    if css:
        b.add_css_class(css)
    b.connect("clicked", lambda _b: on_click())
    return b


def label(text: str = "", css: str | None = None, wrap: bool = True, selectable: bool = False) -> Gtk.Label:
    lb = Gtk.Label(label=text)
    lb.set_xalign(0)
    lb.set_wrap(wrap)
    lb.set_selectable(selectable)
    if css:
        for c in css.split():
            lb.add_css_class(c)
    return lb


def vbox(spacing: int = 12, margin: int = 0) -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    for side in ("top", "bottom", "start", "end"):
        getattr(b, f"set_margin_{side}")(margin)
    return b


def action_row(title: str, subtitle: str = "", suffix: Gtk.Widget | None = None) -> Adw.ActionRow:
    row = Adw.ActionRow()
    row.set_title(esc(title))
    if subtitle:
        row.set_subtitle(esc(subtitle))
    if suffix is not None:
        row.add_suffix(suffix)
    return row


def combo_row(title: str, subtitle: str, labels: list[str], selected: int, on_select: Callable[[int], None]) -> Adw.ComboRow:
    row = Adw.ComboRow()
    row.set_title(esc(title))
    if subtitle:
        row.set_subtitle(esc(subtitle))
    row.set_model(Gtk.StringList.new(labels))
    row.set_selected(max(0, selected))
    row.connect("notify::selected", lambda r, _p: on_select(r.get_selected()))
    return row


def set_combo_items(row: Adw.ComboRow, labels: list[str], selected: int) -> None:
    row.set_model(Gtk.StringList.new(labels))
    row.set_selected(max(0, selected))


class Debounce:
    """Calls `fn` once, `seconds` after the last poke: settings are saved after typing stops, not on every key."""

    def __init__(self, sched: Any, seconds: float, fn: Callable[[], None]) -> None:
        self.sched, self.seconds, self.fn, self._h = sched, seconds, fn, None

    def poke(self) -> None:
        if self._h:
            self._h.cancel()
        self._h = self.sched.after(self.seconds, self._fire)

    def _fire(self) -> None:
        self._h = None
        self.fn()

    def flush(self) -> None:
        if self._h:
            self._h.cancel()
            self._fire()


class Form:
    """Settings rows for a list of Groups, bound to attributes of `station.settings`."""

    def __init__(self, station: Any, groups: tuple[Group, ...], extra_notify: Callable[[], None] | None = None) -> None:
        self.station = station
        self.box = vbox(18)
        self._setters: dict[str, Callable[[Any], None]] = {}
        self._loading = False
        self._extra = extra_notify
        self._save = Debounce(station.sched, 0.6, station.save_settings)
        for g in groups:
            self.box.append(self._group(g))

    def _group(self, g: Group) -> Adw.PreferencesGroup:
        grp = Adw.PreferencesGroup()
        grp.set_title(esc(g.title))
        if g.note:
            grp.set_description(esc(g.note))
        for f in g.fields:
            grp.add(self._row(f))
        return grp

    # -- value plumbing -----------------------------------------------------------------------------

    def _write(self, attr: str, value: Any) -> None:
        if self._loading:
            return
        setattr(self.station.settings, attr, value)
        self._save.poke()
        if self._extra:
            self._extra()

    def reload(self) -> None:
        """Show the current settings again (after something else changed them, such as a preset button)."""
        self._loading = True
        try:
            for attr, setter in self._setters.items():
                setter(getattr(self.station.settings, attr))
        finally:
            self._loading = False

    def flush(self) -> None:
        self._save.flush()

    # -- rows ---------------------------------------------------------------------------------------

    def _row(self, f: Field) -> Gtk.Widget:
        cur = getattr(self.station.settings, f.attr)
        if f.kind == "switch":
            sw = Gtk.Switch()
            sw.set_valign(Gtk.Align.CENTER)
            sw.set_active(bool(cur))
            sw.connect("notify::active", lambda s, _p: self._write(f.attr, s.get_active()))
            self._setters[f.attr] = lambda v, s=sw: s.set_active(bool(v))
            row = action_row(f.title, f.subtitle, sw)
            row.set_activatable_widget(sw)
            return row
        if f.kind in ("int", "float"):
            spin = Gtk.SpinButton.new_with_range(f.lo, f.hi, f.step)
            spin.set_digits(f.digits)
            spin.set_valign(Gtk.Align.CENTER)
            spin.set_value(float(cur))
            conv = int if f.kind == "int" else float
            spin.connect("value-changed", lambda s: self._write(f.attr, conv(round(s.get_value()) if f.kind == "int" else s.get_value())))
            self._setters[f.attr] = lambda v, s=spin: s.set_value(float(v))
            return action_row(f.title, f.subtitle, spin)
        if f.kind == "choice":
            return self._choice(f, cur)
        entry = Gtk.Entry()
        entry.set_valign(Gtk.Align.CENTER)
        entry.set_width_chars(24)
        entry.set_text(str(cur))

        def changed(e: Gtk.Entry) -> None:
            text = e.get_text()
            ok = f.validate is None or f.validate(text)
            (e.remove_css_class if ok else e.add_css_class)("error")
            self._write(f.attr, text)

        entry.connect("changed", changed)
        self._setters[f.attr] = lambda v, e=entry: e.set_text(str(v))
        return action_row(f.title, f.subtitle, entry)

    def _choice(self, f: Field, cur: Any) -> Adw.ComboRow:
        values = [v for _, v in f.choices]
        labels = [lb for lb, _ in f.choices]
        if cur not in values:  # a value from an older or hand-edited settings file: keep it selectable
            values.append(cur)
            labels.append(str(getattr(cur, "value", cur)))
        row = combo_row(f.title, f.subtitle, labels, values.index(cur),
                        lambda i: self._write(f.attr, values[i]))

        def setter(v: Any) -> None:
            if v not in values:
                values.append(v)
                labels.append(str(getattr(v, "value", v)))
                set_combo_items(row, labels, len(values) - 1)
            else:
                row.set_selected(values.index(v))

        self._setters[f.attr] = setter
        return row


class LogView(Gtk.ScrolledWindow):
    """A read-only monospace log that appends only what is new and follows the end unless scrolled up."""

    def __init__(self) -> None:
        super().__init__()
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_min_content_height(240)
        self.view = Gtk.TextView()
        self.view.set_editable(False)
        self.view.set_cursor_visible(False)
        self.view.set_monospace(True)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.view.set_top_margin(6)
        self.view.set_left_margin(8)
        self.set_child(self.view)
        self._seen = 0

    def replace(self, lines: list[str]) -> None:
        """For a short log that is replaced as a whole: rewrite the text only when it changed."""
        if getattr(self, "_last", None) == lines:
            return
        self._last = list(lines)
        self.view.get_buffer().set_text("\n".join(lines))
        adj = self.get_vadjustment()
        GLib.idle_add(lambda: (adj.set_value(adj.get_upper() - adj.get_page_size()), False)[1])

    def sync(self, lines: list[str], total: int) -> None:
        """`total` counts every line ever logged; `lines` is the retained tail of them."""
        if total == self._seen:
            return
        buf = self.view.get_buffer()
        adj = self.get_vadjustment()
        at_end = adj.get_upper() - adj.get_page_size() - adj.get_value() < 40
        new = total - self._seen
        if new < 0 or new > len(lines):       # cleared, or more arrived than we kept: start over
            buf.set_text("\n".join(lines))
        else:
            fresh = lines[len(lines) - new:]
            end = buf.get_end_iter()
            buf.insert(end, ("\n" if buf.get_char_count() else "") + "\n".join(fresh))
        self._seen = total
        if at_end:
            GLib.idle_add(lambda: (adj.set_value(adj.get_upper() - adj.get_page_size()), False)[1])
