from linux_modem_control import audio

PROC = """ 0 [PCH            ]: HDA-Intel - HDA Intel PCH
                      HDA Intel PCH at 0xf7210000 irq 130
 2 [Device         ]: USB-Audio - USB PnP Sound Device
                      C-Media Electronics Inc. USB PnP Sound Device at usb-0000:00:14.0-2, full speed
"""

SGET_OUT = """Simple mixer control 'Speaker',0
  Capabilities: pvolume pswitch
  Playback channels: Front Left - Front Right
  Limits: Playback 0 - 151
  Mono:
  Front Left: Playback 134 [89%] [-3.25dB] [on]
  Front Right: Playback 120 [79%] [-5.00dB] [on]
"""
SGET_MIC = """Simple mixer control 'Mic',0
  Capabilities: cvolume cswitch
  Capture channels: Mono
  Limits: Capture 0 - 16
  Mono: Capture 16 [100%] [23.81dB] [on]
"""
SGET_AGC = """Simple mixer control 'Auto Gain Control',0
  Capabilities: pswitch pswitch-joined
  Playback channels: Mono
  Mono: Playback [on]
"""


def test_parse_cards():
    cards = audio.parse_cards(PROC, {0, 2}, {2})
    assert [(c.index, c.id, c.name, c.playback, c.capture) for c in cards] == [
        (0, "PCH", "HDA Intel PCH", True, False), (2, "Device", "USB PnP Sound Device", True, True)]
    assert cards[1].label == "USB PnP Sound Device (Device)"


def test_cards_with_devices():
    listing = "**** List of PLAYBACK Hardware Devices ****\ncard 0: PCH [HDA Intel PCH], device 0: ALC\ncard 2: Device [USB PnP Sound Device], device 0: USB Audio\n"
    assert audio._cards_with_devices(listing) == {0, 2}


def test_pcm_resolution(cards):
    assert audio.pcm_for("Device", cards) == "plughw:2,0"
    assert audio.pcm_for("USB PnP Sound Device", cards) == "plughw:2,0"
    assert audio.pcm_for("plughw:1,0", cards) == "plughw:1,0"
    assert audio.pcm_for("default", cards) == "default"
    assert audio.pcm_for("Gone", cards) == "plughw:CARD=Gone,DEV=0"


def test_listed_name(cards):
    assert audio.listed_name_for("Device", cards) == "USB PnP Sound Device"
    assert audio.listed_name_for("default", cards) == "default"
    assert audio.listed_name_for("Gone", cards) == "Gone"


def test_presence(cards):
    assert audio.is_present("Device", cards, True)
    assert audio.is_present("default", cards, True)
    assert not audio.is_present("Gone", cards, True)
    assert not audio.is_present("Speaker", cards, True)   # playback only
    assert audio.is_present("Speaker", cards, False)


def test_parse_percent():
    assert abs(audio.parse_percent(SGET_OUT, input_=False) - 0.84) < 1e-9
    assert audio.parse_percent(SGET_MIC, input_=True) == 1.0
    assert audio.parse_percent(SGET_MIC, input_=False) is None


def test_volume_control_prefers_known_names_and_needs_a_volume(cards):
    outputs = {"scontrols": "Simple mixer control 'Auto Gain Control',0\nSimple mixer control 'Speaker',0\nSimple mixer control 'Mic',0\n",
               "Speaker": SGET_OUT, "Mic": SGET_MIC, "Auto Gain Control": SGET_AGC}

    def run(argv):
        return outputs[argv[-1]] if argv[-2] == "sget" else outputs["scontrols"]

    assert audio.volume_control(2, False, run)[0] == "Speaker"
    assert audio.volume_control(2, True, run)[0] == "Mic"
    dev = cards[1]
    assert audio.get_volume(dev, True, run) == 1.0
    assert abs(audio.get_volume(dev, False, run) - 0.84) < 1e-9


def test_set_volume_command(cards):
    calls = []
    outputs = {"scontrols": "Simple mixer control 'Speaker',0\n", "Speaker": SGET_OUT}
    run = lambda argv: outputs[argv[-1]] if argv[-2] == "sget" else outputs["scontrols"]
    ok = audio.set_volume(cards[1], 0.9, False, run, lambda argv: calls.append(argv) or True)
    assert ok and calls == [["amixer", "-c", "2", "-q", "sset", "Speaker", "90%", "playback"]]
    audio.set_volume(cards[1], 5, False, run, lambda argv: calls.append(argv) or True)
    assert calls[-1][-2] == "100%"


def test_set_volume_without_a_control(cards):
    assert audio.set_volume(cards[1], 0.5, True, lambda argv: "", lambda argv: True) is False
    assert audio.get_volume(cards[1], True, lambda argv: "") is None
