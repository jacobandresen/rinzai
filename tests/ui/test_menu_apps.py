"""UI and security tests for the other apps in the rinzai menu: Tagaini Jisho
and Terminology."""
import shlex
import time

import pytest

from rinzai_ui import AssertionFailed

SESSION_ENV = "XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0"


def tagaini_pid(d):
    return d.guest_out("pgrep -u e -x tagainijisho | head -n1")


def connections(d, comm):
    out = d.guest_out(f"sudo -n ss -Htunp state all 2>/dev/null | grep '\"{comm}\"' || true")
    found = set()
    for line in out.splitlines():
        cols = line.split()
        if len(cols) >= 6 and not cols[5].startswith(("127.", "[::1]", "*")):
            found.add(f"{cols[0]} {cols[5]}")
    return found


@pytest.mark.requires("test_menu_launches_terminal")
def test_tagaini_launches_from_menu_and_closes(d):
    d.guest("pkill -u e -x tagainijisho")
    d.launch_via_menu("tagaini", "tagainijisho.desktop")
    d.wait_for(60, "tagainijisho process", lambda: bool(tagaini_pid(d)))
    d.wait_screen_change(30, "tagaini-before-menu", "tagaini-open", 0.05)
    pid = tagaini_pid(d)
    if d.guest_out(f"ps -o user= -p {pid}").strip() != "e":
        raise AssertionFailed("Tagaini Jisho does not run as the session user")
    if not d.guest_ok(f"test \"$(readlink /proc/{pid}/exe)\" = '{d.prefix}/bin/tagainijisho'"):
        raise AssertionFailed("the menu launched a Tagaini Jisho that is not rinzai's build")
    if not d.guest_ok(f"grep -q libQt6WaylandClient /proc/{pid}/maps"):
        raise AssertionFailed("Tagaini Jisho is not a native Wayland client (Qt Wayland plugin missing?)")
    time.sleep(2)
    d.qmp_call(lambda q: q.type("neko\n"))
    time.sleep(2)
    d.shot("tagaini-search")
    if d.screen_diff("tagaini-open", "tagaini-search") <= 0.002:
        raise AssertionFailed("typing a search into Tagaini Jisho changed nothing on screen")
    if d.guest_ok("ls ~/.config/*againi* ~/.config/tagaini.net 2>/dev/null | grep -q .") and d.guest_ok(
            "grep -rqs 'autoCheckUpdates=true' ~/.config/tagaini.net"):
        raise AssertionFailed("Tagaini Jisho has automatic update checks on")
    d.qmp_call(lambda q: q.combo("ctrl-alt-x"))
    d.wait_for(30, "Tagaini Jisho closed", lambda: not tagaini_pid(d))
    d.wait_screen_restore(15, "tagaini-before-menu", "tagaini-closed", 0.01)


@pytest.mark.requires("test_compositor_running")
def test_tagaini_is_network_silent(d):
    """A dictionary has no reason to go online: no update check, no telemetry."""
    d.guest("pkill -u e -x tagainijisho")
    d.guest(f"cd /tmp; setsid -f env {SESSION_ENV} {d.prefix}/bin/tagainijisho </dev/null >/tmp/tagaini.log 2>&1")
    try:
        d.wait_for(60, "tagainijisho process", lambda: bool(tagaini_pid(d)))
        seen = set()
        for _ in range(30):
            seen |= connections(d, "tagainijisho")
            time.sleep(1)
        if seen:
            raise AssertionFailed(f"Tagaini Jisho contacted the network: {sorted(seen)}")
        if d.guest_out("sudo -n ss -Htulnp 2>/dev/null | grep tagainijisho || true"):
            raise AssertionFailed("Tagaini Jisho listens on a port")
    finally:
        d.guest("pkill -u e -x tagainijisho")


@pytest.mark.requires("test_compositor_running")
def test_tagaini_user_data_is_private(d):
    d.guest("pkill -u e -x tagainijisho")
    d.guest(f"cd /tmp; setsid -f env {SESSION_ENV} {d.prefix}/bin/tagainijisho </dev/null >/tmp/tagaini.log 2>&1")
    try:
        d.wait_for(60, "tagainijisho process", lambda: bool(tagaini_pid(d)))
        time.sleep(5)
    finally:
        d.guest("pkill -u e -x tagainijisho")
    files = d.guest_out("find ~/.local/share ~/.config -ipath '*tagaini*' -type f 2>/dev/null || true").split("\n")
    files = [f for f in files if f]
    if not files:
        raise AssertionFailed("Tagaini Jisho wrote no user data to check")
    if not d.guest_ok("sudo -n true"):
        raise AssertionFailed("guest user cannot sudo to test access as another user")
    # Mode bits alone do not decide it: the home directory may be closed.
    leaked = [f for f in files if d.guest_ok(f"sudo -n -u nobody test -r {shlex.quote(f)}")]
    if leaked:
        raise AssertionFailed(f"Tagaini Jisho data readable by other users: {leaked}")


# Python run in the guest: writes escape sequences known to stress terminals.
HOSTILE = r'''
E = "\033"
parts = [
    E + "]8;;" + "A" * 200000 + E + "\\x" + E + "]8;;" + E + "\\",  # huge OSC 8 hyperlink
    E + "]2;" + "T" * 100000 + "\a",                              # huge title
    E + "]50;" + "F" * 50000 + "\a",                              # font change
    E + "]52;c;" + "QUFB" * 50000 + "\a",                         # clipboard write
    E + "[" + ";".join(["4294967295"] * 400) + "m",               # oversized SGR params
    E + "[99999999;99999999H" + E + "[99999999X" + E + "[99999999@",
    (E + "[?1049h" + E + "[?1049l") * 2000,                        # alt screen thrash
    E + "P$qm" + E + "\\" + E + "[c" + E + "[>c" + E + "[6n",       # queries
    E + "]777;notify;x;" + "N" * 10000 + "\a",                    # notification
    E + "[8;99999;99999t" + E + "[3;-99999;-99999t",               # window ops
    E + "c",
]
open("/tmp/hostile", "w").write("".join(parts))
'''


@pytest.mark.requires("test_compositor_running")
def test_terminology_survives_hostile_escape_sequences(d):
    d.guest("pkill -u e -x terminology; rm -f /tmp/hostile /tmp/hostile.done")
    d.guest("python3 - <<'EOF'\n" + HOSTILE + "EOF")
    if not d.guest_ok("test $(stat -c %s /tmp/hostile) -gt 500000"):
        raise AssertionFailed("could not write the hostile payload")
    # -e joins its arguments into one string for the user's shell: pass one
    d.guest(f"cd /tmp; setsid -f env {SESSION_ENV} {d.prefix}/bin/terminology "
            "-e 'cat /tmp/hostile; touch /tmp/hostile.done; sleep 600' </dev/null >/tmp/term-hostile.log 2>&1")
    try:
        d.wait_for(60, "terminology process", d.has_terminal)
        end = time.time() + 120
        while not d.guest_ok("test -e /tmp/hostile.done"):
            if time.time() > end:
                raise AssertionFailed("terminology did not finish printing the hostile payload in 120 s: " + d.guest_out(
                    "(c=$(pgrep -u e -x cat | head -n1); echo cat=$c; "
                    "[ -n \"$c\" ] && grep pos /proc/$c/fdinfo/3; "
                    "ps -o pid,stat,pcpu,rss,etime,comm -u e | grep -E 'terminology|cat|sh'; "
                    "tail -n 5 /tmp/term-hostile.log) 2>&1 || true"))
            time.sleep(2)
        time.sleep(3)
        if not d.has_terminal():
            raise AssertionFailed("terminology died on hostile escape sequences: "
                                  + d.guest_out("tail -n 20 /tmp/term-hostile.log"))
        pid = d.term_pid()
        kids = d.guest_out(f"pgrep -P {pid} -a || true").splitlines()
        odd = [k for k in kids if k.split()[1:2] not in (["sh"], ["/bin/sh"], ["bash"], ["/bin/bash"], ["sleep"])]
        if odd:
            raise AssertionFailed(f"escape sequences made terminology start processes: {odd}")
    finally:
        d.guest("pkill -u e -x terminology")


@pytest.mark.requires("test_compositor_running")
def test_terminology_is_network_silent(d):
    d.guest("pkill -u e -x terminology")
    d.guest(f"cd /tmp; setsid -f env {SESSION_ENV} {d.prefix}/bin/terminology -e sleep 60 </dev/null >/dev/null 2>&1")
    try:
        d.wait_for(60, "terminology process", d.has_terminal)
        seen = set()
        for _ in range(15):
            seen |= connections(d, "terminology")
            time.sleep(1)
        if seen:
            raise AssertionFailed(f"terminology contacted the network: {sorted(seen)}")
    finally:
        d.guest("pkill -u e -x terminology")
