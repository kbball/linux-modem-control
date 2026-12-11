"""What the settings panels show, as data: no GTK here, so tests can check every field against `Settings`."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..settings import (ChannelIn, ChannelOut, Data2gPTT, MercuryPTT, PTTMethod, RigHandshake, Service, VardeMode,
                        is_valid_callsign, is_valid_locator)


@dataclass(frozen=True)
class Field:
    attr: str
    title: str
    kind: str                                   # text | int | float | switch | choice
    subtitle: str = ""
    choices: tuple[tuple[str, Any], ...] = ()   # (label, value) for kind == "choice"
    lo: float = 0
    hi: float = 0
    step: float = 1
    digits: int = 0
    validate: Any = None                        # callable(str) -> bool, text fields only


@dataclass(frozen=True)
class Group:
    title: str
    fields: tuple[Field, ...]
    note: str = ""


def enum_choices(enum_cls, labels: dict) -> tuple[tuple[str, Any], ...]:
    return tuple((labels[m], m) for m in enum_cls)


PTT_NONE_LABEL = "None: audio-keyed or external (radio VOX off)"
PTT_CM108_LABEL = "CM108 GPIO pin (DRA-50, Digirig, AIOC)"

VARDEFM_PTT_CHOICES = (("CM108 GPIO pin (DRA-50, Digirig, AIOC)", "cm108"), (PTT_NONE_LABEL, "none"))

PAT_GROUPS = (
    Group("Station", (
        Field("callsign", "Call sign", "text", "Written to Pat and Direwolf every time they start.", validate=is_valid_callsign),
        Field("locator", "Grid locator", "text", "For example FN31pr.", validate=is_valid_locator),
        Field("pat_http", "Pat web interface", "text", "Address Pat serves its web UI on."),
    ), "Call sign and locator are written to Pat each time you start it. The password is stored in Pat's own config "
       "(not in these settings)."),
)

DIREWOLF_GROUPS = (
    Group("Direwolf", (
        Field("direwolf_baud", "Modem", "choice", choices=(("1200 baud AFSK (VHF packet)", 1200), ("9600 baud G3RUH", 9600))),
        Field("direwolf_ptt", "PTT", "choice", choices=enum_choices(PTTMethod, {PTTMethod.CM108: PTT_CM108_LABEL, PTTMethod.NONE: PTT_NONE_LABEL})),
        Field("ptt_device", "PTT device", "text", "Blank = Direwolf finds the CM108's hidraw from the sound card. "
              "Set /dev/hidrawN if it cannot."),
        Field("direwolf_tx_delay", "TXDELAY (10 ms units)", "int", "Leader before each packet.", lo=0, hi=255),
        Field("direwolf_tx_tail", "TXTAIL (10 ms units)", "int", "PTT hold after a packet.", lo=0, hi=255),
        Field("direwolf_stats_seconds", "Level report every (s)", "int", "Seconds between audio statistics lines; 0 = off.", lo=0, hi=3600),
        Field("direwolf_v20_calls", "AX.25 v2.0 only stations", "text", "LinBPQ gateways do not speak AX.25 v2.2. Listing one "
              "skips Direwolf's failed v2.2 attempt, which costs an extra exchange on every connect."),
        Field("agw_port", "AGW port", "int", "Pat connects here.", lo=1, hi=65535),
        Field("kiss_port", "KISS port", "int", lo=1, hi=65535),
    ), "Changes apply the next time it starts."),
)

VARDEFM_GROUPS = (
    Group("VardeFM", (
        Field("vardefm_mode", "Mode", "choice", choices=enum_choices(VardeMode, {VardeMode.WIDE: "Wide (9600 data port)", VardeMode.NARROW: "Narrow (mic/speaker)"})),
        Field("vardefm_ptt", "PTT", "choice", "none, vox, cm108[:gpio][@path], rts:<port>, dtr:<port>, rigctld[:host:port]. "
              "With none the modem hears calls and never answers.", choices=VARDEFM_PTT_CHOICES),
        Field("vardefm_port", "Command port", "int", "The data port is this + 1. Pat connects to it.", lo=1, hi=65534),
    ), "Changes apply the next time it starts. VardeFM only talks to other VardeFM stations."),
    Group("Transmit", (
        Field("vardefm_tx_gain", "TX gain", "float", "Trim level here rather than lowering the card volume, which Direwolf shares.", lo=0, hi=4, step=0.05, digits=2),
        Field("vardefm_tx_delay", "TX delay (s)", "float", "Leader before each burst: longer than the radio's key-up time.", lo=0, hi=2, step=0.05, digits=2),
        Field("vardefm_tx_tail", "TX tail (s)", "float", "Seconds PTT stays down after the audio.", lo=0, hi=2, step=0.05, digits=2),
    )),
)

MERCURY_GROUPS = (
    Group("Mercury", (
        Field("mercury_port", "Command port", "int", "The data port is this + 1. Pat reaches it through its VARA HF transport.", lo=1, hi=65534),
        Field("mercury_ptt", "PTT", "choice", "CAT via rigctld starts rigctld for you. Set the radio under Rig Control.",
              choices=enum_choices(MercuryPTT, {MercuryPTT.CM108: PTT_CM108_LABEL, MercuryPTT.SERIAL: "Serial (RTS)",
                                                MercuryPTT.RIGCTLD: "CAT via rigctld (Hamlib)", MercuryPTT.NONE: PTT_NONE_LABEL})),
        Field("mercury_ptt_device", "PTT device", "text", "Serial port for serial PTT, or a CM108 device if auto-detection fails. Blank = default."),
    ), "Mercury only talks to other Mercury stations."),
    Group("Transmit", (
        Field("mercury_tx_gain_db", "TX gain (dB)", "float", "-20 to 20. Tune with the radio's ALC, not by ear. Read once at start.", lo=-20, hi=20, step=0.5, digits=1),
    )),
)

DATA2G_GROUPS = (
    Group("Data2G", (
        Field("data2g_port", "Command port", "int", "The data port is this + 1.", lo=1, hi=65534),
        Field("data2g_kiss_port", "KISS port", "int", lo=1, hi=65535),
        Field("data2g_ptt", "PTT", "choice", "CAT via rigctld starts rigctld for you. Set the radio under Rig Control.",
              choices=enum_choices(Data2gPTT, {Data2gPTT.CM108: PTT_CM108_LABEL, Data2gPTT.RIGCTLD: "CAT via rigctld (Hamlib)",
                                               Data2gPTT.NONE: PTT_NONE_LABEL})),
    ), "Pre-release: 0.x and 1.x cannot talk to each other on the air."),
    Group("Transmit", (
        Field("data2g_output_volume", "Output volume (dB)", "float", "0 puts a burst's peak at full scale, which clipped one radio's ALC. "
              "Raise in small steps.", lo=-60, hi=6, step=1, digits=0),
    )),
    Group("Diagnostics", (
        Field("data2g_rig_debug", "Show Hamlib trace", "switch", "Adds hamlib: lines showing the PTT commands Data2G sends. Turn on when it "
              "transmits but the radio does not key. Takes effect at the next start."),
    )),
)

RIG_GROUPS = (
    Group("Radio", (
        Field("rig_baud", "Baud rate", "int", lo=300, hi=1_000_000),
        Field("rig_handshake", "Flow control", "choice", "Most USB CAT cables do not wire RTS/CTS; Hamlib's default then leaves the radio silent.",
              choices=enum_choices(RigHandshake, {RigHandshake.NONE: "None (most USB CAT cables)", RigHandshake.HARDWARE: "Hardware (RTS/CTS)",
                                                  RigHandshake.SOFTWARE: "Software (XON/XOFF)"})),
        Field("rig_port", "rigctld port", "int", "Listens on localhost only.", lo=1, hi=65535),
        Field("rig_conf", "Extra settings", "text", "A rigctld --set-conf value such as civaddr=0xB6. Blank = none."),
    )),
    Group("Daemon", (
        Field("rig_verbose", "Log every command", "switch", "Logs each command rigctld gets (PTT, frequency) and what it sends the radio. "
              "Noisy while the ALC meter polls. Takes effect at the next start."),
    )),
)

AUDIO_CHANNEL_GROUP = Group("Channels (VardeFM, Mercury input)", (
    Field("audio_in_channel", "Input channel", "choice", choices=enum_choices(ChannelIn, {ChannelIn.LEFT: "Left", ChannelIn.RIGHT: "Right"})),
    Field("audio_out_channel", "Output channel", "choice", choices=enum_choices(ChannelOut, {ChannelOut.LEFT: "Left", ChannelOut.RIGHT: "Right", ChannelOut.BOTH: "Both"})),
))

PROGRAM_PATH_ATTR = {s: f"{s.value}_path" for s in Service}

GROUPS: dict[Service, tuple[Group, ...]] = {
    Service.PAT: PAT_GROUPS, Service.DIREWOLF: DIREWOLF_GROUPS, Service.VARDEFM: VARDEFM_GROUPS,
    Service.MERCURY: MERCURY_GROUPS, Service.DATA2G: DATA2G_GROUPS, Service.RIGCTLD: RIG_GROUPS,
}

ALL_GROUPS = [g for gs in GROUPS.values() for g in gs] + [AUDIO_CHANNEL_GROUP]

#: Sidebar layout: (section title, [panel keys]).
SIDEBAR = (
    ("Services", ["pat"]),
    ("Modems", ["direwolf", "vardefm", "mercury", "data2g"]),
    ("Rig Control", ["rigctld"]),
    ("Audio", ["audio", "levels"]),
)
PANEL_TITLES = {"audio": "Sound card", "levels": "Levels and tests"}

LEVEL_HINT = ("Each modem wants its own levels: receive near -6 dBFS for VardeFM and about 50 for Direwolf, and its own "
              "transmit drive (Direwolf's only control is the output volume). Set the sliders while that modem runs, then "
              "save them here. The app applies both every time the modem starts. Needs a card whose volumes ALSA can set.")
