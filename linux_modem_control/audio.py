"""Sound cards (ALSA): listing, name resolution per program, and card volume through amixer."""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Card:
    index: int
    id: str          # ALSA card id: stable name such as "Device" (aplay -l shows it before the brackets)
    name: str        # long name: "USB PnP Sound Device"
    playback: bool
    capture: bool

    @property
    def label(self) -> str:
        return f"{self.name} ({self.id})" if self.name != self.id else self.id


_CARD_LINE = re.compile(r"^\s*(\d+)\s+\[(\S+?)\s*\]:\s+(.*?)\s+-\s+(.*)$")


def parse_cards(proc_cards: str, playback_cards: set[int], capture_cards: set[int]) -> list[Card]:
    """`/proc/asound/cards` lines look like ` 1 [Device        ]: USB-Audio - USB PnP Sound Device`."""
    cards = []
    for line in proc_cards.splitlines():
        m = _CARD_LINE.match(line)
        if not m:
            continue
        idx = int(m.group(1))
        cards.append(Card(idx, m.group(2), m.group(4).strip(), idx in playback_cards, idx in capture_cards))
    return cards


def _cards_with_devices(listing: str) -> set[int]:
    """Card numbers in `aplay -l` / `arecord -l` output ("card 1: Device [...], device 0: ...")."""
    return {int(m.group(1)) for m in re.finditer(r"^card (\d+):", listing, re.M)}


def _run(argv: list[str], timeout: float = 5) -> str:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout


def cards() -> list[Card]:
    try:
        proc = Path("/proc/asound/cards").read_text()
    except OSError:
        return []
    play = _cards_with_devices(_run(["aplay", "-l"])) if shutil.which("aplay") else None
    cap = _cards_with_devices(_run(["arecord", "-l"])) if shutil.which("arecord") else None
    every = {int(m.group(1)) for m in re.finditer(r"^\s*(\d+)\s+\[", proc, re.M)}
    # Without alsa-utils there is no way to tell direction: offer every card for both.
    return parse_cards(proc, play if play is not None else every, cap if cap is not None else every)


def inputs() -> list[Card]:
    return [c for c in cards() if c.capture]


def outputs() -> list[Card]:
    return [c for c in cards() if c.playback]


def is_pcm_name(value: str) -> bool:
    """A full ALSA PCM name ("plughw:1,0", "default", "sysdefault:CARD=x"), as opposed to a bare card id."""
    return value == "default" or ":" in value


def find_card(value: str, all_cards: list[Card]) -> Card | None:
    for c in all_cards:
        if value in (c.id, c.name):
            return c
    return None


def pcm_for(value: str, all_cards: list[Card]) -> str:
    """The ALSA device a program should open. A card id becomes `plughw:<index>,0`: the numeric form is what
    Direwolf needs to find the sound card's hidraw for CM108 PTT, and plughw converts rate and format so the
    modems get what they ask for. The index is looked up now, so a card that moved is still found."""
    if is_pcm_name(value):
        return value
    c = find_card(value, all_cards)
    return f"plughw:{c.index},0" if c else f"plughw:CARD={value},DEV=0"


def listed_name_for(value: str, all_cards: list[Card]) -> str:
    """What to give VardeFM and Data2G, which pick a device by (a unique part of) the name they list."""
    c = None if is_pcm_name(value) else find_card(value, all_cards)
    return c.name if c else value


def is_present(value: str, all_cards: list[Card], input_: bool) -> bool:
    if is_pcm_name(value):
        return True  # cannot be checked; "default" always exists
    c = find_card(value, all_cards)
    return c is not None and (c.capture if input_ else c.playback)


# ---- volume (amixer) --------------------------------------------------------------------------------

_PERCENT = re.compile(r"\[(\d+)%\]")
_OUT_CONTROLS = ["Speaker", "PCM", "Master", "Headphone", "Line Out"]
_IN_CONTROLS = ["Mic", "Capture", "Line", "Front Mic"]


def parse_controls(scontrols: str) -> list[str]:
    """`amixer scontrols` lines: `Simple mixer control 'Speaker',0`."""
    return re.findall(r"Simple mixer control '([^']+)',\d+", scontrols)


def parse_percent(sget: str, input_: bool) -> float | None:
    """The average of the channels' levels for the playback (or capture) side, 0 to 1.
    Channel lines look like `Front Left: Playback 134 [89%] [-3.25dB] [on]`."""
    side = "Capture" if input_ else "Playback"
    vals = [int(x) for x in re.findall(rf"{side} \d+ \[(\d+)%\]", sget)]
    return sum(vals) / len(vals) / 100 if vals else None


def _has_volume(sget: str, input_: bool) -> bool:
    caps = next((ln for ln in sget.splitlines() if "Capabilities:" in ln), "")
    return ("cvolume" if input_ else "pvolume") in caps.split()


def volume_control(card_index: int, input_: bool, run=_run) -> tuple[str, str] | None:
    """The mixer control that sets this card's input or output level, with its `sget` output."""
    names = parse_controls(run(["amixer", "-c", str(card_index), "scontrols"]))
    prefer = _IN_CONTROLS if input_ else _OUT_CONTROLS
    ordered = [n for n in prefer if n in names] + [n for n in names if n not in prefer]
    for n in ordered:
        out = run(["amixer", "-c", str(card_index), "sget", n])
        if _has_volume(out, input_):
            return n, out
    return None


def get_volume(card: Card, input_: bool, run=_run) -> float | None:
    found = volume_control(card.index, input_, run)
    return parse_percent(found[1], input_) if found else None


def _run_ok(argv: list[str], timeout: float = 5) -> bool:
    try:
        return subprocess.run(argv, capture_output=True, timeout=timeout, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def set_volume(card: Card, value: float, input_: bool, run=_run, run_ok=_run_ok) -> bool:
    """False when the card has no adjustable volume (many USB codecs only expose a fixed level)."""
    found = volume_control(card.index, input_, run)
    if not found:
        return False
    pct = round(min(1.0, max(0.0, value)) * 100)
    side = "cap" if input_ else "playback"
    return run_ok(["amixer", "-c", str(card.index), "-q", "sset", found[0], f"{pct}%", side])
