"""Installs the upstream programs. Versions are pinned and must match versions.env (a test checks it).

Nothing here needs root except the distribution packages (Direwolf, Hamlib, and Mercury's build libraries):
those go through `pkexec` in the desktop, or `sudo` in a terminal. Pat, VardeFM, Data2G and Mercury are installed
under ~/.local, so a failed or removed install never leaves anything outside your home directory.
"""
from __future__ import annotations

from .launch import LaunchSpec
from .settings import Service
from .updates import UpdateInfo, is_safe_tag

PAT_VERSION = "v1.0.1"
VARDEFM_VERSION = "0.3.3"
MERCURY_VERSION = "1.9.27"
MERCURY_COMMIT = "2433fa0d2141af4671b5b0d0391566667720c1c5"
DATA2G_VERSION = "1.0.0-beta1"

# SHA-256 of the pinned release archives. Upstream's checksums sit in the same release as the archive, so they
# cannot catch a replaced asset; these pins can.
PAT_SHA = {"amd64": "af1febc55db4fbfaf316327770880f0a7cffab7cc189886053b07f7c91ac76d5",
           "arm64": "28f9dc654224e01a44932ac907baf9f0f53607100161704e8dd937bbe10bd11a"}
VARDEFM_SHA = {"amd64": "cc2f59080a7c1b3da504c658670c44993bbefe85b315f31fd9bbb124c5729e62",
               "arm64": "2b4af10aaf2d81bc18ca009c21bde529aba5f665fae45ed100b77f1ef70e6136"}
DATA2G_SHA = {"x86_64": "cd6d8f295fb5d0957b719b39aae2aacc9b442da3a0cf889ef9e1b0d0fe1112f5",
              "aarch64": "90c0e9458280038b968d8ddf6a361041dfaaa3eafea2046bcae7c0914aa7eecf"}

HEAD = """set -euo pipefail
export PATH="$HOME/.local/bin:$HOME/go/bin:$PATH"
BIN="$HOME/.local/bin"; mkdir -p "$BIN"
# sys_cmd <name>: the program's absolute path in the system folders only. Anything run as root (and pkexec and
# sudo themselves, which ask for the password) is looked up here, never through the PATH above, where a program
# in ~/.local/bin or ~/go/bin would come first.
sys_cmd() {
  local p
  p="$(PATH=/usr/sbin:/usr/bin:/sbin:/bin; hash -r; command -v -- "$1")" || return 1
  case "$p" in /*) printf '%s\\n' "$p" ;; *) return 1 ;; esac
}
as_root() {
  local exe pk su
  exe="$(sys_cmd "$1")" || { echo "$1 was not found in the system folders."; return 1; }
  shift
  if [ "$(id -u)" -eq 0 ]; then "$exe" "$@"
  elif pk="$(sys_cmd pkexec)" && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then "$pk" "$exe" "$@"
  elif [ -t 0 ] && su="$(sys_cmd sudo)"; then "$su" "$exe" "$@"
  else echo "Root is needed for this step. Run it in a terminal:  sudo $exe $*"; return 1; fi
}
# fetch: HTTPS only, redirects included (curl otherwise follows a redirect to plain http).
fetch() { curl --proto '=https' --proto-redir '=https' -fsSL "$@"; }
# pkg <apt name> <dnf name> <pacman name> [upgrade]: install (or upgrade) a distribution package.
pkg() {
  if command -v apt-get >/dev/null; then
    [ "${4:-}" = upgrade ] && as_root apt-get update -qq
    as_root apt-get install -y ${4:+--only-upgrade} "$1"
  elif command -v dnf >/dev/null; then as_root dnf install -y "$2"
  elif command -v pacman >/dev/null; then as_root pacman -S --noconfirm --needed "$3"
  else echo "No supported package manager (apt, dnf, pacman). Install $1 by hand."; return 1; fi
}
"""


def _arch_case(name_map: dict[str, str], shas: dict[str, str], pinned: bool, var: str = "arch") -> str:
    lines = ['case "$(uname -m)" in']
    for uname, arch in name_map.items():
        sha = f'; sha="{shas[arch]}"' if pinned and arch in shas else ""
        lines.append(f"  {uname}) {var}={arch}{sha} ;;")
    lines.append('  *) echo "unsupported architecture: $(uname -m)"; exit 1 ;;')
    lines.append("esac")
    return "\n".join(lines)


def script_for(service: Service, update: UpdateInfo | None = None) -> str:
    """The bash script that installs `service`. With `update`, installs that newer release instead of the pinned
    one. The pins stay as they are: they say what a fresh Install gets, and versions.env is bumped by hand once a
    newer release is trusted. The tag comes from GitHub and is pasted into a script, so a tag that is not a plain
    version is refused here as well as in the update check."""
    tag = update.tag if update else None
    if tag is not None and not is_safe_tag(tag):
        return HEAD + "echo 'Refusing to install: the release tag is not a plain version number.'; exit 1\n"
    unpinned = f'echo "Not pinned: installing upstream\'s current release {tag}"\n' if tag else ""
    upgrade = " upgrade" if update else ""
    if service is Service.DIREWOLF:
        return HEAD + f'pkg direwolf direwolf direwolf{upgrade}\ncommand -v direwolf >/dev/null && echo "installed $(command -v direwolf)"\n'
    if service is Service.RIGCTLD:
        return HEAD + f'pkg libhamlib-utils hamlib hamlib{upgrade}\ncommand -v rigctld >/dev/null && echo "installed $(command -v rigctld)"\n'
    if service is Service.PAT:
        ver = tag or PAT_VERSION
        plain = ver.lstrip("vV")
        sha_lookup = "" if not update else (
            'sha="$(gh_digest la5nta/pat "$tag" "$name")"\n[ -n "$sha" ] || { echo "GitHub lists no checksum for $name"; exit 1; }\n')
        return (HEAD + unpinned + GH_DIGEST + _arch_case({"x86_64": "amd64", "aarch64": "arm64"}, PAT_SHA, update is None) + f"""
tag="v{plain}"; name="pat_{plain}_linux_${{arch}}.tar.gz"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
echo "Downloading Pat {plain}"
fetch -o "$tmp/$name" "https://github.com/la5nta/pat/releases/download/$tag/$name"
{sha_lookup}echo "$sha  $tmp/$name" | sha256sum -c -
mkdir "$tmp/x" && tar -xzf "$tmp/$name" -C "$tmp/x"
bin="$(find "$tmp/x" -type f -name pat | head -1)"
[ -n "$bin" ] || {{ echo "pat binary not found in archive"; exit 1; }}
install -m 0755 "$bin" "$BIN/pat"
echo "installed $BIN/pat"
""")
    if service is Service.VARDEFM:
        ver = (tag or "v" + VARDEFM_VERSION)
        plain = ver.lstrip("vV")
        sha_lookup = "" if not update else (
            'fetch -o "$tmp/checksums.txt" "$base/checksums.txt"\n'
            'sha="$(awk -v n="$name" \'$2 == n { print $1 }\' "$tmp/checksums.txt")"\n'
            '[ -n "$sha" ] || { echo "checksums.txt lists no checksum for $name"; exit 1; }\n')
        return (HEAD + unpinned + _arch_case({"x86_64": "amd64", "aarch64": "arm64"}, VARDEFM_SHA, update is None) + f"""
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
base="https://github.com/notepid/vardeFM/releases/download/v{plain}"
name="vardefm_{plain}_linux_${{arch}}.tar.gz"
fetch -o "$tmp/$name" "$base/$name"
{sha_lookup}echo "$sha  $tmp/$name" | sha256sum -c -
mkdir "$tmp/x" && tar -xzf "$tmp/$name" -C "$tmp/x"
bin="$(find "$tmp/x" -type f -name vardefm | head -1)"
[ -n "$bin" ] || {{ echo "vardefm binary not found in archive"; exit 1; }}
install -m 0755 "$bin" "$BIN/vardefm"
echo "installed $BIN/vardefm"
""")
    if service is Service.DATA2G:
        ver = (tag or "v" + DATA2G_VERSION).lstrip("vV")
        sha_lookup = "" if not update else (
            f'sha="$(gh_digest arodland/Data2G "v{ver}" "$name")"\n[ -n "$sha" ] || {{ echo "GitHub lists no checksum for $name"; exit 1; }}\n')
        return (HEAD + unpinned + GH_DIGEST + _arch_case({"x86_64": "x86_64", "aarch64": "aarch64"}, DATA2G_SHA, update is None) + f"""
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
name="data2g-{ver}-linux-${{arch}}.tar.gz"
echo "Downloading Data2G {ver} (about 190 MB)"
fetch -o "$tmp/$name" "https://github.com/arodland/Data2G/releases/download/v{ver}/$name"
{sha_lookup}echo "$sha  $tmp/$name" | sha256sum -c -
dest="$HOME/.local/share/linux-modem-control/data2g/{ver}"
rm -rf "$dest"; mkdir -p "$dest"
tar -xzf "$tmp/$name" -C "$dest"
[ -x "$dest/data2g/data2g" ] || {{ echo "the data2g launcher was not found in the archive"; exit 1; }}
# The bundle carries its own Qt and the launcher sets LD_LIBRARY_PATH, so link to the launcher with a wrapper.
printf '#!/bin/sh\\nexec "%s" "$@"\\n' "$dest/data2g/data2g" > "$BIN/data2g"
chmod 755 "$BIN/data2g"
echo "installed $BIN/data2g"
""")
    if service is Service.MERCURY:
        # Mercury publishes no Linux binary: build the pinned commit. An update's tag can be moved upstream, so log
        # the commit it pointed to; the pin is checked.
        ref = f"refs/tags/{tag}" if tag else MERCURY_COMMIT
        check = (f'echo "tag {tag} is commit $(git -C "$tmp/src" rev-parse HEAD)"' if tag else
                 f'[ "$(git -C "$tmp/src" rev-parse HEAD)" = "{MERCURY_COMMIT}" ] || {{ echo "fetched commit does not match the pin"; exit 1; }}')
        label = tag or f"{MERCURY_VERSION} from commit {MERCURY_COMMIT[:8]}"
        return (HEAD + unpinned + f"""
for t in git make cc pkg-config; do command -v $t >/dev/null || NEED=1; done
if [ -n "${{NEED:-}}" ] || ! pkg-config --exists alsa libpulse hamlib 2>/dev/null; then
  echo "Installing Mercury's build tools and libraries"
  if command -v apt-get >/dev/null; then as_root apt-get install -y --no-install-recommends git build-essential pkg-config libasound2-dev libpulse-dev libhamlib-dev
  elif command -v dnf >/dev/null; then as_root dnf install -y git make gcc gcc-c++ pkgconf-pkg-config alsa-lib-devel pulseaudio-libs-devel hamlib-devel
  elif command -v pacman >/dev/null; then as_root pacman -S --noconfirm --needed git base-devel alsa-lib libpulse hamlib
  else echo "Install git, make, a C compiler, pkg-config and the ALSA, PulseAudio and Hamlib development packages."; exit 1; fi
fi
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
echo "Building Mercury {label}"
git init -q "$tmp/src"
git -c protocol.allow=never -c protocol.https.allow=always -C "$tmp/src" fetch -q --depth 1 https://github.com/Rhizomatica/mercury.git {ref}
git -C "$tmp/src" checkout -q FETCH_HEAD
{check}
make -C "$tmp/src" -j"$(nproc)" >"$tmp/build.log" 2>&1 || {{ tail -n 30 "$tmp/build.log"; echo "Mercury build failed"; exit 1; }}
[ -x "$tmp/src/mercury" ] || {{ echo "build produced no mercury binary"; exit 1; }}
install -m 0755 "$tmp/src/mercury" "$BIN/mercury"
echo "installed $BIN/mercury"
""")
    raise ValueError(service)


GH_DIGEST = """gh_digest() { # repo tag asset -> the SHA-256 GitHub records for a release asset, over TLS
  fetch "https://api.github.com/repos/$1/releases/tags/$2" | python3 -c 'import json,sys; n=sys.argv[1]; print(next((a["digest"][7:] for a in json.load(sys.stdin)["assets"] if a["name"]==n and a.get("digest","").startswith("sha256:")), ""))' "$3"
}
"""


def spec_for(service: Service, update: UpdateInfo | None = None) -> LaunchSpec:
    return LaunchSpec("/bin/bash", ["-c", script_for(service, update)])
