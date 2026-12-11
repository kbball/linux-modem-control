# Security

Please report security problems privately through GitHub's "Report a vulnerability" (Security tab) rather than a public issue.

Areas that matter most here: the Winlink password in Pat's `config.json`, the install and update paths, and anything that could key a transmitter unintentionally.

Install and Update do not trust upstream to the same degree:

- **Install** gets the versions pinned in `versions.env`. Pat, VardeFM and Data2G archives are checked against SHA-256 sums stored in this repo, and Mercury is built from a pinned commit (checked after the fetch). Direwolf and Hamlib come from your distribution's package manager.
- **Update** installs upstream's newest release, which is not pinned. It trusts what upstream publishes under that tag now: VardeFM's checksum comes from the release's own `checksums.txt`, Pat's and Data2G's from GitHub's asset digest, and Mercury builds whatever commit the tag points to (the log names it). Only tags that are plain version numbers are offered or installed, because the tag is pasted into a bash script.
- Installs run as your user under `~/.local`. Only the distribution-package steps ask for root, through `pkexec` or `sudo`, with a fixed command line. The package manager, `pkexec` and `sudo` are looked up in the system folders only (`/usr/sbin`, `/usr/bin`, `/sbin`, `/bin`), never through your `PATH`, so a program in `~/.local/bin` cannot stand in for them.
- Downloads are HTTPS only, including redirects (curl's `--proto '=https' --proto-redir '=https'`, and git's `protocol.allow` for Mercury's source).
- Programs the app starts get SIGTERM from the kernel if the app dies, even when it is killed or crashes, and quitting kills anything that has not stopped within a few seconds. Tone tests also run under `timeout`, so they stop keying on time without the app.
- Pat's `config.json` and the app's one-time backup of it are kept private to your account (mode 0600), and so is the app's `settings.json`.
- The app is offline unless you switch on the launch update check (Pat > Settings > Updates) or press "Check now".
- A program path set in Settings is launched only if it is owned by you or root and not writable by other users, and every folder on the way to it (along the path as written and along where its symlinks lead) is owned by you or root and not writable by others unless it has the sticky bit. Programs found automatically are looked up in the usual install folders and in the absolute entries of `PATH` (relative entries such as `.` are skipped). Call sign, locator and sound card names are validated before they are written into a config file or sent to a modem.
- The udev rule in `packaging/` gives the logged-in desktop user access to C-Media `hidraw` devices (the PTT line of CM108 interfaces) and nothing else.

Only the latest release is supported.
