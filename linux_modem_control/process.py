"""Runs one child process, streaming its output lines and reporting its exit."""
from __future__ import annotations

import os
import signal
import subprocess
import threading
from collections.abc import Callable

from .launch import LaunchSpec


class ManagedProcess:
    def __init__(self) -> None:
        self._p: subprocess.Popen | None = None

    @property
    def pid(self) -> int:
        return self._p.pid if self._p else -1

    @property
    def is_running(self) -> bool:
        return self._p is not None and self._p.poll() is None

    def start(self, spec: LaunchSpec, on_line: Callable[[str], None], on_exit: Callable[[int], None]) -> None:
        """`on_line` and `on_exit` are called from worker threads. `on_exit` gets the exit status, or the negative
        signal number when the process was killed by one. The child leads its own process group, so stopping an
        installer script also stops what it launched."""
        env = {**os.environ, **spec.environment} if spec.environment else None
        self._p = subprocess.Popen([spec.executable, *spec.arguments], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                                   start_new_session=True, bufsize=0)
        threading.Thread(target=self._pump, args=(self._p, on_line, on_exit), daemon=True).start()

    @staticmethod
    def _pump(p: subprocess.Popen, on_line: Callable[[str], None], on_exit: Callable[[int], None]) -> None:
        assert p.stdout is not None
        buf = b""
        while True:
            chunk = p.stdout.read1(4096) if hasattr(p.stdout, "read1") else p.stdout.read(4096)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                on_line(line.rstrip(b"\r").decode("utf-8", "replace"))
        if buf:
            on_line(buf.decode("utf-8", "replace"))
        on_exit(p.wait())

    def _signal(self, sig: int) -> None:
        p = self._p
        if p is None or p.poll() is not None:
            return
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def _escalate(self, sigs: list[int], grace: float) -> None:
        def run(rest: list[int]) -> None:
            if not rest or not self.is_running:
                return
            self._signal(rest[0])
            t = threading.Timer(grace, run, args=(rest[1:],))
            t.daemon = True
            t.start()
        run(sigs)

    def interrupt(self, grace: float = 4) -> None:
        """SIGINT (Ctrl-C), as the tone commands expect so they release PTT, then SIGTERM, then SIGKILL."""
        self._escalate([signal.SIGINT, signal.SIGTERM, signal.SIGKILL], grace)

    def stop(self, grace: float = 3) -> None:
        """SIGTERM, then SIGKILL if it has not exited after `grace` seconds."""
        self._escalate([signal.SIGTERM, signal.SIGKILL], grace)
