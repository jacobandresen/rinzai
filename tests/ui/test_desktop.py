"""rinzai desktop UI tests, in order; each test may require an earlier one to have passed.

Run by tests/run_wayland_vm.py, or against a VM left running with KEEP_VM=1:
  python3 -m pytest -p uitest.pytest_plugin tests/ui --qmp .vm/qmp.sock --ssh-port 2222 \\
      --ssh-user e --ssh-key .vm/id_ed25519 --keymap dk --artifacts .vm/artifacts
"""
import re
import time

import pytest

from uitest import screen as screen_mod
from rinzai_ui import AssertionFailed


def test_compositor_running(d):
    if not d.guest_ok(f"test -S {d.runtime_dir}/wayland-0"):
        raise AssertionFailed(f"no Wayland socket {d.runtime_dir}/wayland-0")
    pid = d.e_pid()
    if not pid:
        raise AssertionFailed("enlightenment is not running")
    if d.guest_ok(f"tr '\\0' '\\n' </proc/{pid}/environ | grep -qx 'DISPLAY=.*'"):
        raise AssertionFailed("compositor was started with DISPLAY set (X11, not Wayland)")
    if not d.guest_ok(f"ls -l /proc/{pid}/fd | grep -q '/dev/dri/card'"):
        raise AssertionFailed("enlightenment holds no DRM device (/dev/dri/card*) open")
    session = d.guest_out(f"ps -o lsession= -p {pid} | tr -d ' '")
    if d.guest_out(f"loginctl show-session '{session}' -p Seat --value") != "seat0":
        raise AssertionFailed(f"compositor session '{session}' is not on seat0")
    if d.guest_out(f"loginctl show-session '{session}' -p Active --value") != "yes":
        raise AssertionFailed(f"compositor session '{session}' is not active")
    d.wait_for(
        30,
        "privileged enlightenment_system helper running as root",
        lambda: d.guest_ok("pgrep -u 0 -f '/enlightenment/utils/enlightenment_system$' >/dev/null"),
    )
    desktop_ppm = d.shot("desktop")
    if screen_mod.distinct(desktop_ppm) <= 20:
        raise AssertionFailed("screen output looks blank")
    w, h, _ = screen_mod.read_ppm(desktop_ppm)
    shot_size = f"{w}x{h}"
    e_size = d.guest_out("grep -o 'RRR: result max: [0-9]*x[0-9]*' ~/.e-log.log | tail -1 | cut -d' ' -f4")
    if e_size != shot_size or shot_size != d.screen:
        raise AssertionFailed(
            f"compositor output '{e_size or 'unknown'}', screen {shot_size}, expected {d.screen}"
        )


@pytest.mark.requires("test_compositor_running")
def test_danish_locale_and_keyboard_config(d):
    if not d.guest_ok(
        'grep -qx "LANG=da_DK.UTF-8" /etc/default/locale 2>/dev/null || '
        'grep -qx "LANG=da_DK.UTF-8" /etc/locale.conf 2>/dev/null'
    ):
        raise AssertionFailed("system LANG is not da_DK.UTF-8")
    if not d.guest_ok('locale -a | grep -qix "da_DK.utf8"'):
        raise AssertionFailed("da_DK.UTF-8 locale not generated")
    if not d.guest_ok("LC_ALL=da_DK.UTF-8 locale day | grep -q mandag"):
        raise AssertionFailed("Danish locale data not active")
    if not d.guest_ok(
        'grep -qx \'XKBLAYOUT="dk"\' /etc/default/keyboard 2>/dev/null || '
        'grep -qx "KEYMAP=dk" /etc/vconsole.conf 2>/dev/null'
    ):
        raise AssertionFailed("console keyboard is not dk")
    if not d.guest_ok(f"test -s {d.prefix}/share/locale/da/LC_MESSAGES/enlightenment.mo"):
        raise AssertionFailed("Enlightenment Danish translation is not installed")
    pid = d.e_pid()
    if not d.guest_ok(f"tr '\\0' '\\n' </proc/{pid}/environ | grep -qx 'LANG=da_DK.UTF-8'"):
        raise AssertionFailed("compositor does not run with LANG=da_DK.UTF-8")
    cfg = d.decode_e_cfg()
    if 'value "language" string: "da_DK.UTF-8";' not in cfg:
        raise AssertionFailed("Enlightenment's configured language is not da_DK.UTF-8")
    m = re.search(r'E_Config_XKB_Layout[^\n]*\n[^\n]*string: "([^"]*)"', cfg)
    if not m or m.group(1) != "dk":
        raise AssertionFailed("Enlightenment's first keyboard layout is not dk")


@pytest.mark.requires("test_compositor_running")
def test_sit_menu_config(d):
    for f in (
        f"{d.guest_home}/.e/e/applications/menu/favorite.menu",
        f"{d.guest_home}/.config/menus/applications.menu",
    ):
        res = d.guest(f"cat '{f}'")
        if res.returncode != 0:
            raise AssertionFailed(f"sit.py did not create {f}")
        menu = res.stdout
        if len(re.findall(r"<Filename>", menu)) != 3:
            raise AssertionFailed(f"{f} does not contain exactly three applications")
        if "<Filename>kitty.desktop</Filename>" not in menu:
            raise AssertionFailed(f"{f} does not contain kitty")
        if "<Filename>terminology.desktop</Filename>" not in menu:
            raise AssertionFailed(f"{f} does not contain Terminology")
        if not re.search(r"<Filename>(chromium|chromium-browser|chromium_chromium|google-chrome)\.desktop</Filename>", menu):
            raise AssertionFailed(f"{f} does not contain Chromium")
    if not d.guest_ok(f"test -f {d.prefix}/share/applications/terminology.desktop"):
        raise AssertionFailed(f"rinzai Terminology desktop entry is missing from {d.prefix}")
    cfg = d.decode_e_cfg()
    if '"clock.desk"' not in cfg:
        raise AssertionFailed("sit.py did not put the analog clock on the desktop")
    if 'value "scale.use_dpi" uchar: 1;' not in cfg:
        raise AssertionFailed("sit.py did not enable DPI scaling")
    if 'value "cursor_size" int: 44;' not in cfg:
        raise AssertionFailed("sit.py did not configure larger cursor_size")
    if 'group "font_defaults" list' not in cfg:
        raise AssertionFailed("sit.py did not configure font_defaults readability scaling")
    if not d.guest_ok(
        f"LD_LIBRARY_PATH={d.prefix}/lib/x86_64-linux-gnu:{d.prefix}/lib {d.prefix}/bin/eet "
        "-d ~/.elementary/config/standard/base.cfg config /dev/stdout | grep 'value \"palette\" string: \"solarized-light\";' >/dev/null"
        " && test -s ~/.elementary/colors/solarized-light.pal"
    ):
        raise AssertionFailed("sit.py did not select the solarized-light palette")
    if not d.guest_ok('grep -q "^font_size 14\\.0$" ~/.config/kitty/kitty.conf'):
        raise AssertionFailed("sit.py did not configure readable kitty font_size")
    if not d.guest_ok("command -v kitty && test -f /usr/share/applications/kitty.desktop"):
        raise AssertionFailed("kitty is not installed")
    if not d.guest_ok("! test -e /usr/share/applications/terminology.desktop && ! test -e /usr/bin/terminology"):
        raise AssertionFailed("a distro Terminology package is installed; the menu could launch it")
    if not d.guest_ok(
        'for d in /usr/share/applications /var/lib/snapd/desktop/applications ~/.local/share/applications; do '
        'for f in chromium.desktop chromium_chromium.desktop chromium-browser.desktop google-chrome.desktop; do '
        '[ -f "$d/$f" ] && ! grep -Eiq "^(NoDisplay|Hidden)[[:space:]]*=[[:space:]]*true[[:space:]]*$" "$d/$f" && exit 0; '
        'done; done; exit 1'
    ):
        raise AssertionFailed("visible Chromium desktop entry is missing")


@pytest.mark.requires("test_compositor_running")
def test_menu_opens_and_closes(d):
    d.shot("menu-baseline")
    d.qmp_call(lambda q: q.click(0.5, 0.45, "right"))
    d.wait_screen_change(10, "menu-baseline", "menu-open", 0.002)
    d.qmp_call(lambda q: q.combo("esc"))
    d.wait_screen_restore(10, "menu-baseline", "menu-closed", 0.005)
    d.qmp_call(lambda q: q.click(0.5, 0.45, "left"))
    d.wait_screen_change(10, "menu-baseline", "main-menu-open", 0.002)
    d.qmp_call(lambda q: [q.combo(k) for k in ("down", "down", "right")])
    time.sleep(0.5)
    d.shot("main-menu-apps")
    d.qmp_call(lambda q: q.combo("esc"))
    d.wait_screen_restore(10, "menu-baseline", "main-menu-closed", 0.005)
    if not d.no_terminal():
        raise AssertionFailed("closing the menu launched an application")


@pytest.mark.requires("test_menu_opens_and_closes")
def test_menu_live_reload(d):
    fav = f"{d.guest_home}/.e/e/applications/menu/favorite.menu"
    one_entry = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE Menu PUBLIC "-//freedesktop//DTD Menu 1.0//EN" '
        '"http://standards.freedesktop.org/menu-spec/menu-spec-1.0.dtd">\n'
        '<Menu><Name>Favorites</Name><DefaultAppDirs/><DefaultDirectoryDirs/>'
        '<Include><Filename>terminology.desktop</Filename></Include></Menu>\n'
    )
    d.guest(f"cat >'{fav}' <<'EOF'\n{one_entry}EOF")
    time.sleep(1.0)
    d.shot("live-before")
    try:
        d.qmp_call(lambda q: q.click(0.5, 0.45, "right"))
        d.wait_screen_change(10, "live-before", "live-one-menu", 0.002)
        d.qmp_call(lambda q: q.combo("esc"))
        d.wait_screen_restore(10, "live-before", "live-one-closed", 0.005)
    except Exception:
        d.guest(f"python3 '{d.guest_home}/sit.py'")
        raise
    if not d.guest_ok(f"python3 '{d.guest_home}/sit.py' >/dev/null"):
        raise AssertionFailed("live sit.py rerun failed")
    time.sleep(1.0)
    d.qmp_call(lambda q: q.click(0.5, 0.45, "right"))
    d.wait_screen_change(10, "live-before", "live-restored-menu", 0.002)
    if d.screen_diff("live-one-menu", "live-restored-menu") <= 0.002:
        raise AssertionFailed("Favorites menu did not live-reload after rerunning sit.py")
    d.qmp_call(lambda q: q.combo("esc"))
    d.wait_screen_restore(10, "live-before", "live-restored-closed", 0.005)


@pytest.mark.requires("test_menu_live_reload")
def test_menu_launches_chromium(d):
    if not d.no_chromium():
        raise AssertionFailed("chromium is already running")
    d.shot("chromium-before-menu")
    d.qmp_call(lambda q: q.click(0.5, 0.45, "right"))
    d.wait_screen_change(10, "chromium-before-menu", "chromium-menu-open", 0.002)
    d.qmp_call(lambda q: (q.combo("down"), q.combo("ret")))
    d.wait_for(60, "chromium process", d.has_chromium)
    d.wait_screen_change(30, "chromium-before-menu", "chromium-open", 0.05)
    time.sleep(1.0)
    d.qmp_call(lambda q: q.combo("ctrl-alt-x"))
    d.wait_for(30, "chromium exited", d.no_chromium)
    d.wait_screen_restore(15, "chromium-before-menu", "chromium-closed", 0.01)


@pytest.mark.requires("test_compositor_running")
def test_menu_launches_terminal(d):
    if not d.no_terminal():
        raise AssertionFailed("a terminal is already running")
    d.open_terminal_via_menu("launch")
    pid = d.term_pid()
    if not d.rinzai_terminal():
        exe = d.guest_out(f"readlink /proc/{pid}/exe")
        raise AssertionFailed(f"menu launched '{exe}', not {d.prefix}/bin/terminology")
    if not d.guest_ok(f"tr '\\0' '\\n' </proc/{pid}/environ | grep -qx 'WAYLAND_DISPLAY=wayland-0'"):
        raise AssertionFailed("terminology is not a Wayland client of wayland-0")
    if not d.guest_ok(f"tr '\\0' '\\n' </proc/{pid}/environ | grep -Eqx 'E_SCALE=[0-9]+\\.[0-9]{{3}}'"):
        raise AssertionFailed("E_SCALE in launched client env is missing or locale-broken (comma instead of dot?)")
    if not d.guest_ok(f"tr '\\0' '\\n' </proc/{pid}/environ | grep -Eqx 'XCURSOR_SIZE=[0-9]+'"):
        raise AssertionFailed("XCURSOR_SIZE is not exported to launched clients")
    if not d.guest_ok(
        f"s=$(pgrep -u e -P {pid} -x bash | head -n1); "
        "tr '\\0' '\\n' </proc/$s/environ | grep -qx 'LANG=da_DK.UTF-8'"
    ):
        raise AssertionFailed("console shell does not use the Danish locale")


@pytest.mark.requires("test_menu_launches_terminal")
def test_vim_hello_world(d):
    target = f"{d.guest_home}/helloworld.txt"
    d.vim_write(target, "Hello world")
    if not d.guest_ok(f"printf 'Hello world\\n' | cmp -s - {target}"):
        got = d.guest_out(f"cat -A {target}")
        raise AssertionFailed(f"helloworld.txt contains '{got}'")


@pytest.mark.requires("test_menu_launches_terminal")
def test_danish_keyboard_typing(d):
    target = f"{d.guest_home}/dansk.txt"
    d.vim_write(target, "æøå ÆØÅ")
    if not d.guest_ok(f"printf 'æøå ÆØÅ\\n' | cmp -s - {target}"):
        got = d.guest_out(f"cat -A {target}")
        raise AssertionFailed(f"dansk.txt contains '{got}'")


@pytest.mark.requires("test_menu_launches_terminal")
def test_window_maximize_and_desk_switch(d):
    if not d.has_terminal():
        raise AssertionFailed("no terminal to maximize")
    d.shot("wm-normal")
    d.qmp_call(lambda q: q.combo("ctrl-alt-n"))
    d.wait_screen_change(10, "wm-normal", "wm-maximized", 0.15)
    d.qmp_call(lambda q: q.combo("ctrl-alt-n"))
    d.wait_screen_restore(10, "wm-normal", "wm-unmaximized", 0.02)
    d.qmp_call(lambda q: q.combo("ctrl-alt-right"))
    d.wait_screen_change(10, "wm-normal", "wm-desk2", 0.05)
    d.qmp_call(lambda q: q.combo("ctrl-alt-left"))
    d.wait_screen_restore(10, "wm-normal", "wm-desk1", 0.02)


@pytest.mark.requires("test_menu_launches_terminal")
def test_console_closes_with_exit(d):
    if not d.has_terminal():
        raise AssertionFailed("no terminal to close")
    d.qmp_call(lambda q: q.type("exit\n"))
    d.wait_for(15, "terminology exited", d.no_terminal)
    d.wait_screen_restore(10, "launch-before-menu", "console-closed", 0.01)


@pytest.mark.requires("test_compositor_running")
def test_window_close_keybinding(d):
    d.open_terminal_via_menu("rebind")
    d.qmp_call(lambda q: q.combo("ctrl-alt-x"))
    d.wait_for(15, "terminology closed by window manager", d.no_terminal)
    d.wait_screen_restore(10, "rebind-before-menu", "rebind-closed", 0.01)


@pytest.mark.requires("test_compositor_running")
def test_compositor_stable(d):
    starts = d.guest_out('grep -c "^=== enlightenment session start" ~/wayland.log')
    if starts != "1":
        raise AssertionFailed(f"compositor (re)started {starts} times during the session")
    if not d.guest_ok("test -S /run/user/1000/wayland-0 && pgrep -u e -x enlightenment >/dev/null"):
        raise AssertionFailed("compositor is no longer running")
    if not d.guest_ok("test ! -s ~/.e-crashdump.txt"):
        raise AssertionFailed("compositor wrote ~/.e-crashdump.txt")
    errs = d.guest_out('grep -E "^ERR<" ~/.e-log.log || true')
    if errs:
        raise AssertionFailed(f"compositor logged errors in ~/.e-log.log: {errs}")
