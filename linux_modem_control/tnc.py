"""A plain TCP connection to a modem's VARA-style command port on this machine, used for the transmit test."""
from __future__ import annotations

import socket
import threading
from collections.abc import Callable


class TNCError(Exception):
    pass


def is_listening(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    """Whether something accepts connections on this port right now (loopback answers at once)."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class TNCSession:
    def __init__(self) -> None:
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()

    def open(self, port: int, on_line: Callable[[str], None], on_close: Callable[[], None],
             host: str = "127.0.0.1") -> None:
        """`on_line` and `on_close` are called from the reader thread."""
        try:
            sock = socket.create_connection((host, port), timeout=3)
        except OSError:
            raise TNCError(f"Could not connect to the modem's command port {port}. Is it running? If the app shows "
                           "it as running, open its Log tab: the modem may have hit a startup error and stopped "
                           "listening.") from None
        sock.settimeout(None)
        with self._lock:
            self._sock = sock
        threading.Thread(target=self._read, args=(sock, on_line, on_close), daemon=True).start()

    @staticmethod
    def _read(sock: socket.socket, on_line: Callable[[str], None], on_close: Callable[[], None]) -> None:
        pending = b""
        try:
            while True:
                data = sock.recv(2048)
                if not data:
                    break
                pending += data
                while True:
                    i = next((k for k, b in enumerate(pending) if b in (0x0D, 0x0A)), -1)
                    if i < 0:
                        break
                    line, pending = pending[:i], pending[i + 1:]
                    if line:
                        on_line(line.decode("utf-8", "replace"))
        except OSError:
            pass
        finally:
            try:
                sock.close()
            except OSError:
                pass
            on_close()

    def send(self, command: str) -> None:
        with self._lock:
            sock = self._sock
        if sock is not None:
            try:
                sock.sendall((command + "\r").encode())
            except OSError:
                pass

    def close(self) -> None:
        """Ends the session; the reader then closes the socket and calls `on_close`."""
        with self._lock:
            sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
