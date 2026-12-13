"""Rinzai's minimal Firefox: install layout, sandboxing and network silence.

Each test starts its own Firefox with a throwaway profile on the session's
Wayland display and stops it afterwards."""
import json
import re
import time

import pytest

from rinzai_ui import AssertionFailed

SESSION_ENV = "XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 MOZ_ENABLE_WAYLAND=1"
LEFTOVERS = ("crashreporter", "updater", "pingsender", "minidump-analyzer", "maintenanceservice",
             "default-browser-agent", "update-settings.ini")


def ff_dir(d):
    return f"{d.prefix}/lib/firefox"


def require_firefox(d):
    if not d.guest_ok(f"test -x {ff_dir(d)}/firefox && test -f {ff_dir(d)}/libxul.so"):
        raise AssertionFailed(f"rinzai Firefox is not installed under {ff_dir(d)} (./build_firefox.py build)")


REMOTE_SETTINGS = {"firefox.settings.services.mozilla.com", "content-signature-2.cdn.mozilla.net",
                   "firefox-settings-attachments.cdn.mozilla.net"}


@pytest.fixture
def firefox(d):
    """A running Firefox on about:blank with a fresh profile; yields its main pid."""
    require_firefox(d)
    d.guest(f"pkill -u e -f '^{ff_dir(d)}/firefox'; rm -rf /tmp/ff-test; mkdir -p /tmp/ff-test")
    d.guest(f"cd /tmp; setsid -f env {SESSION_ENV} MOZ_LOG=nsHostResolver:5 MOZ_LOG_FILE=/tmp/ff-dns.log "
            f"{d.prefix}/bin/firefox --no-remote --profile /tmp/ff-test "
            "about:blank </dev/null >/tmp/ff-test.log 2>&1")
    d.wait_for(60, "firefox main process", lambda: d.guest_ok("pgrep -u e -x firefox >/dev/null"))
    d.wait_for(60, "a firefox content process", lambda: bool(content_pids(d)))
    pid = d.guest_out("pgrep -u e -x firefox | head -n1")
    yield pid
    d.guest(f"kill {pid}; sleep 2; pkill -9 -u e -f '^{ff_dir(d)}/firefox'")


def content_pids(d):
    """Tab content processes (not the unsandboxed fork server)."""
    out = d.guest_out(f"pgrep -a -u e -f '^{ff_dir(d)}/firefox.* -contentproc' || true")
    return [line.split()[0] for line in out.splitlines()
            if line.split() and line.split()[-1] == "tab" and "forkserver" not in line]


def proc_status(d, pid, field):
    return d.guest_out(f"sed -n 's/^{field}:[[:space:]]*//p' /proc/{pid}/status")


@pytest.mark.requires("test_compositor_running")
def test_firefox_install_is_minimal(d):
    require_firefox(d)
    listing = d.guest_out(f"ls -1 {ff_dir(d)}")
    found = [f for f in listing.split() if any(f.startswith(x) for x in LEFTOVERS)]
    if found:
        raise AssertionFailed(f"Firefox ships components rinzai removes: {found}")
    if d.guest_ok("snap list firefox >/dev/null 2>&1") or d.guest_ok("test -e /usr/bin/firefox"):
        raise AssertionFailed("a distro Firefox is installed next to rinzai's")


@pytest.mark.requires("test_compositor_running")
def test_firefox_policies_installed(d):
    require_firefox(d)
    raw = d.guest_out(f"cat {ff_dir(d)}/distribution/policies.json")
    pol = json.loads(raw)["policies"]
    for key in ("DisableTelemetry", "DisableFirefoxStudies", "DisableAppUpdate", "DisablePocket",
                "DisableFirefoxAccounts"):
        if pol.get(key) is not True:
            raise AssertionFailed(f"policy {key} is not enabled")
    if pol.get("HttpsOnlyMode") != "force_enabled":
        raise AssertionFailed("HTTPS-only mode is not forced")
    if pol.get("AIControls", {}).get("Default", {}).get("Value") != "blocked":
        raise AssertionFailed("AI features are not blocked")
    if d.guest_ok(f"test -w {ff_dir(d)}/distribution/policies.json"):
        raise AssertionFailed("the session user can rewrite Firefox's policies")


@pytest.mark.requires("test_compositor_running")
def test_firefox_not_linked_to_x11(d):
    require_firefox(d)
    needed = d.guest_out(f"LC_ALL=C readelf -d {ff_dir(d)}/libxul.so | sed -n 's/.*NEEDED.*\\[\\(.*\\)\\]/\\1/p'")
    bad = [l for l in needed.split() if l.startswith(("libX11", "libxcb", "libXext", "libXrandr"))]
    if bad:
        raise AssertionFailed(f"libxul links X11 libraries in a Wayland-only build: {bad}")


@pytest.mark.requires("test_compositor_running")
def test_firefox_runs_as_session_user_on_wayland(d, firefox):
    if d.guest_out(f"ps -o user= -p {firefox}").strip() != "e":
        raise AssertionFailed("firefox does not run as the session user")
    env = d.guest_out(f"tr '\\0' '\\n' </proc/{firefox}/environ")
    if "WAYLAND_DISPLAY=wayland-0" not in env.split():
        raise AssertionFailed("firefox is not a Wayland client")
    # Distro GTK3 always links libX11; what matters is that Firefox never
    # talks to an X server (the package test checks libxul has no X11 link).
    if any(v.startswith("DISPLAY=") for v in env.split()):
        raise AssertionFailed("firefox was given an X display")
    if d.guest_ok(f"ss -xp | grep -F X11-unix | grep -q 'pid={firefox},'"):
        raise AssertionFailed("firefox is connected to an X server")


@pytest.mark.requires("test_compositor_running")
def test_firefox_content_processes_sandboxed(d, firefox):
    pids = content_pids(d)
    main_ns = {ns: d.guest_out(f"readlink /proc/{firefox}/ns/{ns}") for ns in ("user", "net")}
    for pid in pids:
        if proc_status(d, pid, "Seccomp") != "2":
            raise AssertionFailed(f"content process {pid} has no seccomp-bpf filter")
        if proc_status(d, pid, "NoNewPrivs") != "1":
            raise AssertionFailed(f"content process {pid} may gain privileges")
        if proc_status(d, pid, "CapEff").strip("0"):
            raise AssertionFailed(f"content process {pid} has capabilities")
        for ns in ("user", "net"):
            if d.guest_out(f"readlink /proc/{pid}/ns/{ns}") == main_ns[ns]:
                raise AssertionFailed(f"content process {pid} shares the browser's {ns} namespace "
                                      "(user-namespace sandbox unavailable)")


@pytest.mark.requires("test_compositor_running")
def test_firefox_listens_nowhere(d, firefox):
    time.sleep(5)
    out = d.guest_out("sudo -n ss -Htulnp 2>/dev/null | grep -i firefox || true")
    if out:
        raise AssertionFailed(f"firefox listens on a port: {out}")


@pytest.mark.requires("test_compositor_running")
def test_firefox_idle_start_is_network_silent(d, firefox):
    """A fresh profile on about:blank must not phone home (telemetry, studies,
    messaging, captive portal checks, push, suggestions, region/geolocation)
    for a minute. Remote settings stays on: it carries the signed
    certificate revocation lists (CRLite/OneCRL) and add-on blocklist."""
    seen = set()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        out = d.guest_out("sudo -n ss -Htunp state all 2>/dev/null | grep -E 'firefox|Socket Process|Web Content' || true")
        for line in out.splitlines():
            cols = line.split()
            if len(cols) >= 6 and not cols[5].startswith(("127.", "[::1]", "*")):
                seen.add(f"{cols[0]} {cols[5]}")
        time.sleep(1)
    log = d.guest_out("cat /tmp/ff-dns.log* 2>/dev/null | grep 'CompleteLookup: ' || true")
    looked = {}
    for host, ip in re.findall(r"CompleteLookup: (\S+) has (\S+)", log):
        looked.setdefault(host, set()).add(ip)
    odd = set(looked) - REMOTE_SETTINGS
    if odd:
        raise AssertionFailed(f"firefox looked up hosts while idle: {sorted(odd)}")
    allowed = set().union(*looked.values()) if looked else set()
    # not every lookup reaches the log (e.g. ones done in the socket process)
    allowed |= set(d.guest_out("getent ahosts " + " ".join(sorted(REMOTE_SETTINGS))
                               + " | awk '{print $1}' | sort -u || true").split())
    stray = [s for s in seen if s.split()[1].rsplit(":", 1)[0].strip("[]") not in allowed]
    if stray:
        raise AssertionFailed(f"firefox connected to addresses no remote-settings lookup returned: {sorted(stray)}")
