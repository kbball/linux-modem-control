# Permissions

Three kinds of device need access. `make doctor` (or `linux-modem-control doctor`) checks all three.

## PTT through a CM108 `hidraw` device

DRA-50, Digirig, AIOC and other CM108/CM119 interfaces key the radio by toggling a GPIO pin through `/dev/hidrawN`. Only root can open it by default, which shows up as "permission denied" in Direwolf's or VardeFM's log, and the radio never keys.

```
make udev      # installs packaging/99-linux-modem-control.rules and reloads udev
```

Then unplug and replug the interface and restart the modem. The rule uses `TAG+="uaccess"`, which grants whoever is logged in at the console; no group needed. On a box with no desktop session (SSH only), edit the rule to `GROUP="plugdev", MODE="0660"` and add yourself to `plugdev`. The rule matches only C-Media (`0d8c`) devices.

If your interface is not C-Media, add its vendor id to the rule. If several C-Media devices are attached (the IC-7300's codec also has one), set the **PTT device** in the Direwolf panel, or use `cm108@/dev/hidrawN` in VardeFM's PTT field, to name the right one.

## Sound cards

A desktop session gets audio access on login. On a headless box, add yourself to the `audio` group: `sudo usermod -aG audio $USER`, then log in again.

## Serial CAT cable

`/dev/ttyUSB*` and `/dev/ttyACM*` belong to the `dialout` group (Debian, Ubuntu, Fedora) or `uucp` (Arch): `sudo usermod -aG dialout $USER`, then log in again. Replugging a USB serial adapter can change its number; the Rig Control panel flags a port that is no longer present.
