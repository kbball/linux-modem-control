"""Compares installed tools with their newest upstream releases (GitHub). Off unless the user turns it on."""
from __future__ import annotations

import json
import re
import subprocess
import urllib.request
from dataclasses import dataclass
from collections.abc import Callable

from . import launch
from .settings import Service


@dataclass(frozen=True, order=False)
class Version:
    """A dotted version such as `v1.0.1`, `4.7.2` or `1.0.0-beta1`, comparable by semver rules (a pre-release sorts
    before its release; numeric identifiers compare as numbers)."""
    numbers: tuple[int, ...]
    pre: tuple[str, ...] = ()

    @classmethod
    def parse(cls, text: str) -> "Version | None":
        t = text.strip()
        if t[:1] in "vV":
            t = t[1:]
        core, _, pre = t.partition("-")
        parts = core.split(".")
        if not parts or not all(p.isdigit() for p in parts):
            return None
        return cls(tuple(int(p) for p in parts), tuple(pre.split(".")) if pre else ())

    @property
    def major(self) -> int:
        return self.numbers[0]

    def __str__(self) -> str:
        return ".".join(map(str, self.numbers)) + ("-" + ".".join(self.pre) if self.pre else "")

    def _key(self, other: "Version") -> int:
        n = max(len(self.numbers), len(other.numbers))
        a = self.numbers + (0,) * (n - len(self.numbers))
        b = other.numbers + (0,) * (n - len(other.numbers))
        if a != b:
            return -1 if a < b else 1
        if bool(self.pre) != bool(other.pre):
            return -1 if self.pre else 1  # 1.0.0-beta1 < 1.0.0
        for p, q in zip(self.pre, other.pre, strict=False):
            if p == q:
                continue
            if p.isdigit() and q.isdigit():
                return -1 if int(p) < int(q) else 1
            if p.isdigit() != q.isdigit():
                return -1 if p.isdigit() else 1
            return -1 if p < q else 1
        return (len(self.pre) > len(other.pre)) - (len(self.pre) < len(other.pre))

    def __lt__(self, o: "Version") -> bool: return self._key(o) < 0
    def __gt__(self, o: "Version") -> bool: return self._key(o) > 0
    def __le__(self, o: "Version") -> bool: return self._key(o) <= 0
    def __ge__(self, o: "Version") -> bool: return self._key(o) >= 0

    @classmethod
    def find(cls, text: str, after: str | None = None) -> "Version | None":
        """The first version-looking token in a program's output, after `after` when given."""
        if after is not None:
            i = text.find(after)
            if i < 0:
                return None
            text = text[i + len(after):]
        m = re.search(r"v?\d+\.\d+(\.\d+)*(-[0-9A-Za-z.]+)?", text)
        return cls.parse(m.group(0)) if m else None


@dataclass(frozen=True)
class UpdateSource:
    service: Service
    name: str
    repo: str                      # owner/repo on GitHub
    version_args: tuple[str, ...]  # make the installed binary print its version
    marker: str | None             # text that precedes the number
    same_major_only: bool = False  # Data2G 0.x and 1.x cannot talk on the air
    how_to: str = "Use Update to install it."


SOURCES = [
    UpdateSource(Service.PAT, "Pat", "la5nta/pat", ("version",), "Pat"),
    UpdateSource(Service.VARDEFM, "VardeFM", "notepid/vardeFM", ("--version",), "vardefm"),
    UpdateSource(Service.MERCURY, "Mercury", "Rhizomatica/mercury", ("-V",), "Version"),
    UpdateSource(Service.DATA2G, "Data2G", "arodland/Data2G", ("--version",), None, True),
    UpdateSource(Service.RIGCTLD, "Hamlib", "Hamlib/Hamlib", ("--version",), "Hamlib",
                 how_to="Use Update to install it (your package manager)."),
    UpdateSource(Service.DIREWOLF, "Direwolf", "wb2osz/direwolf", ("-h",), "Release",
                 how_to="Use Update to install it (your package manager)."),
]


@dataclass(frozen=True)
class UpdateInfo:
    source: UpdateSource
    installed: Version
    latest: Version
    tag: str  # the release tag as upstream writes it (`v1.1.0`), which the installer fetches

    @property
    def message(self) -> str:
        return f"{self.source.name} {self.latest} is available (installed {self.installed}). {self.source.how_to}"


_SAFE_TAG = re.compile(r"[vV]?[0-9]+(\.[0-9]+){0,3}(-[0-9A-Za-z][0-9A-Za-z.-]*)?")


def is_safe_tag(tag: str) -> bool:
    """Whether a release tag is a plain version. Tags come from GitHub, and git allows `$ ( ) ; | & ' "` and
    backticks in them; the installer pastes the tag into a bash script, so anything else is never offered."""
    return _SAFE_TAG.fullmatch(tag) is not None


def newer(sources: list[UpdateSource], installed: Callable[[UpdateSource], Version | None],
          releases: Callable[[UpdateSource], list[str] | None]) -> list[UpdateInfo]:
    """The newer releases among `sources`. Pure, so tests can run it without a network or any installed tool."""
    found = []
    for src in sources:
        have, tags = installed(src), releases(src)
        if have is None or tags is None:
            continue
        cands = [(t, v) for t in tags if is_safe_tag(t) and (v := Version.parse(t)) is not None]
        cands = [(t, v) for t, v in cands if not src.same_major_only or v.major == have.major]
        usable = [(t, v) for t, v in cands if (not v.pre) or have.pre]  # stable only, unless installed is a pre-release
        if not usable:
            continue
        tag, top = max(usable, key=lambda tv: tv[1])
        if top > have:
            found.append(UpdateInfo(src, have, top, tag))
    return found


def installed_version(src: UpdateSource, override: str = "", timeout: float = 5) -> Version | None:
    exe = launch.find(src.service.binary_name, override)
    if not exe:
        return None
    try:
        r = subprocess.run([exe, *src.version_args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL, check=False)
        text = r.stdout
    except (OSError, subprocess.SubprocessError):
        return None
    v = Version.find(text, src.marker)
    if v:
        return v
    if src.service is Service.DATA2G:  # the wrapper script names the version in the path it execs
        try:
            return Version.find(open(exe, encoding="utf-8").read(), "/data2g/")
        except (OSError, UnicodeDecodeError):
            return None
    return None


def release_tags(repo: str, timeout: float = 8) -> list[str] | None:
    """Release tags from GitHub (the newest 30, including pre-releases). None when offline or rate limited."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases?per_page=30",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "linux-modem-control"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (fixed https URL)
            data = json.load(r)
    except (OSError, ValueError):
        return None
    if not isinstance(data, list):
        return None
    return [d["tag_name"] for d in data if isinstance(d, dict) and not d.get("draft") and isinstance(d.get("tag_name"), str)]


def live(overrides: dict[Service, str] | None = None) -> list[UpdateInfo]:
    """The live check: every installed tool against GitHub. Blocks; call it off the main thread."""
    ov = overrides or {}
    return newer(SOURCES, lambda s: installed_version(s, ov.get(s.service, "")), lambda s: release_tags(s.repo))
