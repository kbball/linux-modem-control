# App guide

Details of the Linux Modem Control app. For install and first run, see the [README](../README.md).

The sidebar has four sections: **Services** (Pat), **Modems** (Direwolf, VardeFM, Mercury, Data2G), **Rig Control** (rigctld) and **Audio** (the shared sound card, and levels and tests). The app installs each program when missing (Install button) and starts and stops it. A modem's panel has a **Log** tab and a **Settings** tab; the sidebar dot shows green when running, red when failed.

Only one modem can run at a time (they share the sound card): starting a second shows a warning asking you to stop the running one first. Mercury and Data2G are HF modems that only talk to their own kind; Pat reaches them through its VARA HF transport.

## Sound card

Cards are listed from ALSA (`/proc/asound/cards`, the same ids `aplay -l` shows). The setting holds the **card id** (for example `Device`, a stable name, unlike the card number), or `default`, or a full PCM name you typed with the CLI. At each start the app resolves it for the program being launched:

| Program | Gets | Why |
|---|---|---|
| Direwolf | `plughw:<number>,0` | Direwolf can only find the CM108's `hidraw` from a plain numeric ADEVICE. The number is looked up at every start, so a card that moved is still found. |
| Mercury | `-x alsa`, `plughw:<number>,0` | As the linux-gateway runs it. |
| VardeFM, Data2G | the card's long name (the bracketed text in `aplay -l`) | They match a unique part of a listed device name. **Unverified**: check `vardefm devices` / `data2g host --list-audio-devices` on your system. |

The input and output channel (left/right/both) apply to VardeFM and Mercury; Direwolf runs one mono channel.

## Pat

Pat's config follows the running modem: starting a modem points Pat's transport address at it and sets Pat's `listen` list to that modem's transport (other entries such as telnet are kept). Pat reads its config only at start, so if Pat is already running the app shows a **Restart Pat** button. Call sign and locator are written to Pat each time. The Winlink password is stored in Pat's own `config.json` (0600), after a one-time backup of your original.

## Direwolf

Baud (1200 or 9600), PTT (CM108 GPIO or none), TXDELAY and TXTAIL (10 ms units), the statistics interval, ports, and a list of stations that only speak AX.25 v2.0 (LinBPQ gateways). When Direwolf logs that a station "doesn't understand AX.25 v2.2" the app offers to add it. **PTT device** is blank by default; set `/dev/hidrawN` only if Direwolf cannot find it (the panel lists the CM108 devices it detects).

## VardeFM

Mode (wide or narrow), PTT (a VardeFM `--ptt` spec: `cm108`, `none`, `cm108@/dev/hidraw3`, `rts:/dev/ttyUSB0`, …), command port (the data port is +1), TX gain, delay and tail. **Apply the tested values** sets narrow mode, 0.4 s leader, 0.1 s tail, 0.75 gain and Direwolf TXDELAY 40 / TXTAIL 30: values proven on air with a handheld on a Digirig Lite on the Mac. The long leader probably covers the handheld's key-up time, so other radios may not need it.

## Mercury and Data2G

Mercury has no Linux binary release, so Install builds the pinned commit (it installs the build tools and development libraries through your package manager first). Data2G installs the pinned 1.0.0-beta1 bundle under `~/.local/share/linux-modem-control/data2g/` with a `~/.local/bin/data2g` wrapper. Data2G is a pre-release: 0.x and 1.x cannot talk on the air.

Set either modem's PTT to **CAT via rigctld** and starting it starts rigctld first. Before such a modem starts, the app checks that rigctld can really read the radio (a listening port is not enough) and restarts a silent rigctld once.

## Rig Control

Runs Hamlib's `rigctld` on localhost for the radio's CAT cable: choose the model from Hamlib's list (searchable) and the serial port (`/dev/ttyUSB*`, `/dev/ttyACM*`), then the baud rate and flow control. Most USB CAT cables do not wire RTS/CTS, so the default is flow control **None**. Pat also gets the rig (frequency control) while a rigctld-keyed modem runs; the modem keeps PTT. **Read frequency and mode** is read-only. If PTT stops working while rigctld shows running, restart rigctld.

## Levels and tests

Tunes send and receive levels: the ALSA input/output volume of the chosen cards (through `amixer`; many USB codecs expose none), Direwolf's receive level (its `-a` statistics line and each decoded packet; aim for about 50 on a 0-200 scale), the radio's ALC (read through rigctld; shows the peak) and test transmissions. Saved volumes per modem are applied every time that modem starts. Receive level matters a lot: with VardeFM, set the radio's volume so received bursts peak near -6 dBFS.

Tests key the radio, so they are off at every launch until you switch on "Allow transmitting tests", and each one asks for confirmation (use a dummy load). *Stop now* always works. Direwolf and VardeFM have calibration tones (stop all modems first: the tone needs the sound card). Mercury and Data2G have no tone command, so the transmit test makes the running modem send its real connect frames to NOCALL over its command port.

## Updates

With the launch check switched on (off by default; Pat > Settings, or "Check now") the app asks GitHub whether newer releases of the installed tools exist and flags them in the service's header. "Update to X" installs that release. Updates are not pinned (they trust upstream's current release, see [SECURITY.md](../SECURITY.md)); a fresh Install still gets what `versions.env` pins.

## Files

Settings: `~/.config/linux-modem-control/settings.json`; generated `direwolf.conf` and `mercury.ini` beside it; Pat's `~/.config/pat/config.json` is merged in place. Programs: `~/.local/bin`.

## Verified and not verified

Tested in CI: settings, config generation, command lines, process control, the rigctld wait/restart logic, update comparison, install scripts (syntax and pins), ALSA and amixer parsing against sample output, and the GTK window building and refreshing under Xvfb.

Not yet tested on a real Linux desktop with a radio: the device names VardeFM and Data2G accept, Direwolf's CM108 PTT with the numeric ADEVICE, amixer control selection on real interfaces, and installs on Fedora and Arch. See [plan.md](../plan.md).
