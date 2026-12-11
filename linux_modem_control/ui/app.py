"""GTK 4 / libadwaita application shell and the scheduler that ties the Station to the GLib main loop."""
from __future__ import annotations

import sys
import threading
from typing import Any
from collections.abc import Callable

APP_ID = "net.kevinball.LinuxModemControl"


def _import_gtk():
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, GLib, Gtk
    except (ImportError, ValueError) as e:
        sys.stderr.write(
            "The app needs GTK 4, libadwaita and PyGObject from your distribution:\n"
            "  Debian/Ubuntu:  sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1\n"
            "  Fedora:         sudo dnf install python3-gobject gtk4 libadwaita\n"
            "  Arch:           sudo pacman -S python-gobject gtk4 libadwaita\n"
            f"({e})\nThe command line works without them: linux-modem-control --help\n")
        return None
    return Adw, GLib, Gtk


class GLibScheduler:
    """Runs everything on the GLib main loop; blocking work goes to a thread and comes back through idle_add."""

    def __init__(self, glib: Any) -> None:
        self.glib = glib

    def post(self, fn: Callable[[], None]) -> None:
        def run() -> bool:
            fn()
            return False
        self.glib.idle_add(run)

    class _Timer:
        def __init__(self, glib: Any, seconds: float, fn: Callable[[], None]) -> None:
            self.glib, self.fn, self.live = glib, fn, True
            self.id = glib.timeout_add(max(1, int(seconds * 1000)), self._fire)

        def _fire(self) -> bool:
            self.live = False
            self.fn()
            return False

        def cancel(self) -> None:
            if self.live:
                self.live = False
                self.glib.source_remove(self.id)

    def after(self, seconds: float, fn: Callable[[], None]) -> "GLibScheduler._Timer":
        return self._Timer(self.glib, seconds, fn)

    def background(self, work: Callable[[], Any], done: Callable[[Any], None]) -> None:
        def run() -> None:
            result = work()
            self.post(lambda: done(result))
        threading.Thread(target=run, daemon=True).start()


def run() -> int:
    mods = _import_gtk()
    if mods is None:
        return 1
    Adw, GLib, Gtk = mods
    from ..station import Station
    from .window import MainWindow

    class App(Adw.Application):
        def __init__(self) -> None:
            super().__init__(application_id=APP_ID)
            self.station = Station(sched=GLibScheduler(GLib))
            self.win: Any = None

        def do_activate(self) -> None:  # noqa: N802 (GObject virtual method)
            if self.win is None:
                self.win = MainWindow(self, self.station)
            self.win.present()

        def do_shutdown(self) -> None:  # noqa: N802
            self.station.shutdown()   # a modem must never be left running with PTT keyed
            Adw.Application.do_shutdown(self)

    return App().run(sys.argv[:1])
