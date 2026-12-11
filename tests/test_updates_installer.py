import re
import subprocess
from pathlib import Path

import pytest

from linux_modem_control import installer, updates
from linux_modem_control.settings import Service
from linux_modem_control.updates import UpdateSource, Version

ROOT = Path(__file__).resolve().parent.parent


def v(t):
    return Version.parse(t)


def test_version_parsing_and_order():
    assert str(v("v1.0.1")) == "1.0.1" and str(v("1.0.0-beta1")) == "1.0.0-beta1"
    assert v("x") is None and v("1.a") is None and v("") is None
    assert v("1.0.0-beta1") < v("1.0.0") < v("1.0.1") < v("1.1") < v("2")
    assert v("1.0.0-beta2") > v("1.0.0-beta1")
    assert v("1.0.0-rc.10") > v("1.0.0-rc.9")          # numeric identifiers compare as numbers
    assert v("1.0.0-rc.1") > v("1.0.0-alpha.9")        # text compares as text
    assert v("4.7") <= v("4.7.0") <= v("4.7")          # missing parts count as zero
    assert v("1.0") >= v("1.0") and not v("1.0") > v("1.0")


def test_version_find():
    assert Version.find("Pat v1.0.1 (linux/amd64)", "Pat") == v("1.0.1")
    assert Version.find("hamlib 4.5.5", None) == v("4.5.5")
    assert Version.find("Release 1.8", "Release") == v("1.8")
    assert Version.find("nothing", None) is None and Version.find("Pat v1", "Missing") is None


def test_safe_tags():
    for ok in ("v1.2.3", "1.0.0-beta1", "4.7", "V2.0"):
        assert updates.is_safe_tag(ok), ok
    for bad in ("v1.0; rm -rf ~", "$(id)", "v1.0`x`", "latest", "", "v1.0 ", "1.0.0-"):
        assert not updates.is_safe_tag(bad), bad


def src(name="Pat", service=Service.PAT, major=False):
    return UpdateSource(service, name, "o/r", ("version",), None, major)


def run_newer(sources, installed, tags):
    return updates.newer(sources, lambda s: v(installed[s.name]) if installed.get(s.name) else None, lambda s: tags.get(s.name))


def test_newer_picks_the_top_stable_release():
    r = run_newer([src()], {"Pat": "1.0.1"}, {"Pat": ["v1.0.0", "v1.1.0", "v1.2.0-rc1", "v1.0.9", "bad;tag"]})
    assert [(u.tag, str(u.latest), str(u.installed)) for u in r] == [("v1.1.0", "1.1.0", "1.0.1")]
    assert "1.1.0 is available (installed 1.0.1)" in r[0].message


def test_newer_prereleases_only_for_prerelease_installs():
    tags = {"Pat": ["v1.0.0", "v1.1.0-beta2"]}
    assert run_newer([src()], {"Pat": "1.0.0"}, tags) == []
    assert [u.tag for u in run_newer([src()], {"Pat": "1.1.0-beta1"}, tags)] == ["v1.1.0-beta2"]


def test_newer_same_major_only_and_missing_data():
    s = src("Data2G", Service.DATA2G, True)
    assert run_newer([s], {"Data2G": "1.0.0-beta1"}, {"Data2G": ["v0.9.9", "v2.0.0", "v1.0.0-beta2"]})[0].tag == "v1.0.0-beta2"
    assert run_newer([s], {"Data2G": "1.0.0"}, {"Data2G": ["v2.0.0"]}) == []
    assert run_newer([src()], {}, {"Pat": ["v9"]}) == []         # not installed
    assert run_newer([src()], {"Pat": "1.0"}, {}) == []          # releases unavailable
    assert run_newer([src()], {"Pat": "1.0"}, {"Pat": ["v1.0"]}) == []


# ---- installer ---------------------------------------------------------------------------------------

def env(name):
    return dict(re.findall(r"^([A-Z0-9_]+)=(.*)$", (ROOT / name).read_text(), re.M))


def test_installer_pins_match_versions_env():
    e = env("versions.env")
    assert installer.PAT_VERSION == e["PAT_VERSION"]
    assert installer.VARDEFM_VERSION == e["VARDEFM_VERSION"]
    assert installer.MERCURY_VERSION == e["MERCURY_VERSION"] and installer.MERCURY_COMMIT == e["MERCURY_COMMIT"]
    assert installer.DATA2G_VERSION == e["DATA2G_VERSION"]
    assert installer.PAT_SHA == {"amd64": e["PAT_SHA256_AMD64"], "arm64": e["PAT_SHA256_ARM64"]}
    assert installer.VARDEFM_SHA == {"amd64": e["VARDEFM_SHA256_AMD64"], "arm64": e["VARDEFM_SHA256_ARM64"]}
    assert installer.DATA2G_SHA == {"x86_64": e["DATA2G_SHA256_X86_64"], "aarch64": e["DATA2G_SHA256_AARCH64"]}


@pytest.mark.parametrize("service", list(Service))
def test_install_scripts_are_valid_bash(service):
    script = installer.script_for(service)
    subprocess.run(["bash", "-n", "-c", script], check=True)
    assert script.startswith("set -euo pipefail")


def test_pinned_installs_check_the_pinned_sha():
    pat = installer.script_for(Service.PAT)
    assert installer.PAT_SHA["amd64"] in pat and "sha256sum -c" in pat and "pat_1.0.1_linux_${arch}.tar.gz" in pat
    assert installer.VARDEFM_SHA["arm64"] in installer.script_for(Service.VARDEFM)
    d = installer.script_for(Service.DATA2G)
    assert installer.DATA2G_SHA["x86_64"] in d and "data2g-1.0.0-beta1-linux-${arch}.tar.gz" in d
    assert installer.MERCURY_COMMIT in installer.script_for(Service.MERCURY)


def info(service, tag):
    s = next(x for x in updates.SOURCES if x.service is service)
    return updates.UpdateInfo(s, v("1.0.0"), v(tag), tag)


def test_update_scripts_use_upstream_checksums_not_the_pins():
    pat = installer.script_for(Service.PAT, info(Service.PAT, "v1.2.0"))
    assert "gh_digest la5nta/pat" in pat and installer.PAT_SHA["amd64"] not in pat and "pat_1.2.0_linux" in pat
    vf = installer.script_for(Service.VARDEFM, info(Service.VARDEFM, "v0.4.0"))
    assert "checksums.txt" in vf and installer.VARDEFM_SHA["amd64"] not in vf
    assert "gh_digest arodland/Data2G" in installer.script_for(Service.DATA2G, info(Service.DATA2G, "v1.0.1"))
    m = installer.script_for(Service.MERCURY, info(Service.MERCURY, "v1.9.30"))
    assert "refs/tags/v1.9.30" in m and installer.MERCURY_COMMIT not in m
    assert "--only-upgrade" in installer.HEAD and "upgrade" in installer.script_for(Service.DIREWOLF, info(Service.DIREWOLF, "v1.8"))


@pytest.mark.parametrize("tag", ["v1.0; touch /tmp/pwned", "$(id)", "`id`", "v1' ; id ; '"])
def test_hostile_tags_are_refused_everywhere(tag):
    for svc in (Service.PAT, Service.VARDEFM, Service.DATA2G, Service.MERCURY, Service.DIREWOLF, Service.RIGCTLD):
        s = installer.script_for(svc, updates.UpdateInfo(updates.SOURCES[0], v("1.0"), v("1.1"), tag))
        body = s.replace(installer.HEAD, "")
        assert "Refusing to install" in s and "fetch" not in body and "curl" not in body and tag not in body


def test_root_steps_ignore_programs_earlier_in_path(tmp_path):
    """A fake `ls`, `pkexec` or `apt-get` in ~/.local/bin must never be what runs as root."""
    planted = tmp_path / "ls"
    planted.write_text("#!/bin/sh\necho planted\n")
    planted.chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path)}
    r = subprocess.run(["/bin/bash", "-c", installer.HEAD + "type ls >/dev/null; sys_cmd ls"],
                       capture_output=True, text=True, env=env, check=True)
    assert r.stdout.strip() in ("/bin/ls", "/usr/bin/ls")
    r = subprocess.run(["/bin/bash", "-c", installer.HEAD + "as_root no-such-program-xyz"],
                       capture_output=True, text=True, env=env, check=False)
    assert r.returncode == 1 and "not found in the system folders" in r.stdout
    assert 'pkexec "$@"' not in installer.HEAD and 'sudo "$@"' not in installer.HEAD


def test_downloads_are_https_only():
    for svc in Service:
        for upd in (None, info(svc, "v9.9.9") if any(x.service is svc for x in updates.SOURCES) else None):
            body = installer.script_for(svc, upd).replace(installer.HEAD, "").replace(installer.GH_DIGEST, "")
            assert "curl" not in body
            if svc is Service.MERCURY:
                assert "protocol.allow=never -c protocol.https.allow=always" in body
    assert "--proto '=https' --proto-redir '=https'" in installer.HEAD
    assert "curl" not in installer.GH_DIGEST


def test_spec_runs_bash():
    sp = installer.spec_for(Service.RIGCTLD)
    assert sp.executable == "/bin/bash" and sp.arguments[0] == "-c"


# ---- the live pieces, against fakes ----------------------------------------------------------------------

def script(tmp_path, name, body):
    p = tmp_path / name
    p.write_text("#!/bin/sh\n" + body)
    p.chmod(0o755)
    return str(p)


def test_installed_version_runs_the_program(tmp_path):
    exe = script(tmp_path, "pat", 'echo "Pat v1.0.1 (linux/amd64)"\n')
    s = next(x for x in updates.SOURCES if x.service is Service.PAT)
    assert updates.installed_version(s, exe) == v("1.0.1")
    assert updates.installed_version(s, str(tmp_path / "missing")) is None
    assert updates.installed_version(s, script(tmp_path, "silent", "exit 0\n")) is None


def test_installed_version_reads_data2g_from_its_wrapper(tmp_path):
    # prints nothing useful for --version, but the wrapper names the version in the path it execs
    exe = script(tmp_path, "data2g", '# exec "/home/u/.local/share/linux-modem-control/data2g/1.0.0-beta1/data2g/data2g" "$@"\nexit 1\n')
    s = next(x for x in updates.SOURCES if x.service is Service.DATA2G)
    assert updates.installed_version(s, exe) == v("1.0.0-beta1")


def test_installed_version_times_out(tmp_path):
    exe = script(tmp_path, "slow", "sleep 5\n")
    s = next(x for x in updates.SOURCES if x.service is Service.PAT)
    assert updates.installed_version(s, exe, timeout=0.2) is None


class FakeResponse:
    def __init__(self, body): self.body = body
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n=-1): return self.body


def test_release_tags(monkeypatch):
    body = b'[{"tag_name": "v1.1.0", "draft": false}, {"tag_name": "v9.9.9", "draft": true}, {"tag_name": "v1.0.1"}, {"x": 1}]'
    seen = []
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: seen.append(req) or FakeResponse(body))
    assert updates.release_tags("la5nta/pat") == ["v1.1.0", "v1.0.1"]
    assert seen[0].full_url == "https://api.github.com/repos/la5nta/pat/releases?per_page=30"
    assert seen[0].get_header("User-agent") == "linux-modem-control"     # a generic client name, no personal details
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: FakeResponse(b'{"message": "rate limited"}'))
    assert updates.release_tags("x/y") is None
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: FakeResponse(b"not json"))
    assert updates.release_tags("x/y") is None

    def offline(req, timeout):
        raise OSError("offline")
    monkeypatch.setattr("urllib.request.urlopen", offline)
    assert updates.release_tags("x/y") is None


def test_live_combines_both(monkeypatch, tmp_path):
    exe = script(tmp_path, "pat", 'echo "Pat v1.0.1"\n')
    real = updates.installed_version
    # only Pat is "installed": whatever else this machine has must not leak into the test
    monkeypatch.setattr(updates, "installed_version", lambda src, override="": real(src, override) if src.service is Service.PAT else None)
    monkeypatch.setattr(updates, "release_tags", lambda repo: ["v1.2.0", "v1.0.1"])
    found = updates.live({Service.PAT: exe})
    assert [(u.source.service, u.tag) for u in found] == [(Service.PAT, "v1.2.0")]
