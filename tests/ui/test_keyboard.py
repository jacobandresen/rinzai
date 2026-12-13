"""Keyboard layouts: the shelf flag's menu switches dk / jp / us
(sit.py KEYBOARD_LAYOUTS), the flag follows, and jp types Japanese via
fcitx5 + Mozc (started by E only while jp is selected)."""
import time

import pytest

from rinzai_ui import AssertionFailed
from uitest.screen import read_ppm

BAND = 80  # px at the bottom of the screen that hold the shelf
SESSION_ENV = ("XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 "
               "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus")


def is_red(r, g, b):
    return r > 170 and g < 70 and b < 90


def is_blue(r, g, b):
    return b > 100 and r < 90 and g < 110


def flag_colours(path, top=None, bottom=None):
    """(red px, blue px, bbox of red px) between rows top and bottom
    (default: the shelf band)."""
    w, h, px = read_ppm(path)
    top = h - BAND if top is None else top
    bottom = h if bottom is None else bottom
    red = blue = 0
    x0, y0, x1, y1 = w, h, -1, -1
    for y in range(top, bottom):
        row = y * w * 3
        for x in range(w):
            r, g, b = px[row + 3 * x], px[row + 3 * x + 1], px[row + 3 * x + 2]
            if is_red(r, g, b):
                red += 1
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
            elif is_blue(r, g, b):
                blue += 1
    return red, blue, (x0, y0, x1, y1)


def menu_rows(path):
    """Flag rows of the layout menu above the shelf, top to bottom:
    [(y centre, x centre, red px, blue px)]."""
    w, h, px = read_ppm(path)
    rows = []
    for y in range(h // 2, h - BAND):
        row = y * w * 3
        red = blue = 0
        xs = []
        for x in range(w):
            c = (px[row + 3 * x], px[row + 3 * x + 1], px[row + 3 * x + 2])
            if is_red(*c):
                red += 1
                xs.append(x)
            elif is_blue(*c):
                blue += 1
                xs.append(x)
        if red or blue:
            if rows and y - rows[-1]["y1"] <= 6:
                g = rows[-1]
                g["y1"], g["red"], g["blue"] = y, g["red"] + red, g["blue"] + blue
                g["xs"] += xs
            else:
                rows.append({"y0": y, "y1": y, "red": red, "blue": blue, "xs": xs})
    return [((g["y0"] + g["y1"]) / 2 / h, (min(g["xs"]) + max(g["xs"])) / 2 / w, g["red"], g["blue"])
            for g in rows if g["red"] + g["blue"] > 20]


def shelf_flag(d, tag):
    path = d.shot(tag)
    w, h, _ = read_ppm(path)
    red, blue, (x0, y0, x1, y1) = flag_colours(path)
    return red, blue, ((x0 + x1) / 2 / w if red else None, (y0 + y1) / 2 / h if red else None)


def pick_layout(d, which, flag_xy, tag):
    """Open the flag's menu and click the dk/jp/us entry."""
    d.qmp_call(lambda q: q.click(flag_xy[0], flag_xy[1], "left"))
    time.sleep(1.5)
    rows = menu_rows(d.shot(f"{tag}-menu"))
    if len(rows) != 3:
        d.qmp_call(lambda q: q.combo("esc"))
        raise AssertionFailed(f"layout menu does not show three flags: {rows}")
    us = max(rows, key=lambda r: r[3])
    dk, jp = sorted([r for r in rows if r is not us], key=lambda r: -r[2])
    y, x, _, _ = {"dk": dk, "jp": jp, "us": us}[which]
    d.qmp_call(lambda q: q.click(x + 0.06, y, "left"))
    time.sleep(1.5)
    d.qmp_call(lambda q: q.move(0.5, 0.4))
    time.sleep(0.5)


def wait_mozc(d, timeout=15):
    """fcitx5 is up with Mozc loaded (the input method itself is per text
    field, so with no field focused there is nothing more to ask)."""
    end = time.time() + timeout
    while time.time() < end:
        if d.guest_ok(f"pgrep -u e -x fcitx5 >/dev/null && env {SESSION_ENV} fcitx5-remote >/dev/null 2>&1"):
            return True
        time.sleep(1)
    return False


def fcitx5_state(d):
    return d.guest_out(
        f"(pgrep -a fcitx5; env {SESSION_ENV} fcitx5-remote -n; ls ~/.config/fcitx5; "
        "cat ~/.config/fcitx5/profile; dpkg -l fcitx5-mozc | tail -1; "
        "ls /etc/xdg/autostart /usr/share/dbus-1/services | grep -i fcitx; "
        "for p in $(pgrep fcitx5); do tr '\\0' '\\n' </proc/$p/environ | grep -E '^(WAYLAND|DISPLAY|DBUS)'; done; "
        "grep -i fcitx ~/.e-log.log ~/wayland.log | tail -8) 2>&1 || true")


@pytest.mark.requires("test_compositor_running")
def test_shelf_flag_switches_dk_jp_us(d):
    red, blue, xy = shelf_flag(d, "kb-dk")
    if red < 500 or blue > 50:
        raise AssertionFailed(f"no Danish flag on the shelf (red {red}, blue {blue})")
    try:
        pick_layout(d, "jp", xy, "kb-jp")
        jp = shelf_flag(d, "kb-jp")
        if not (50 < jp[0] < red / 2 and jp[1] < 50):
            raise AssertionFailed(f"after picking jp the shelf does not show the Japanese flag (red {jp[0]})")
        if not wait_mozc(d):
            raise AssertionFailed("fcitx5 did not start after picking jp: " + fcitx5_state(d))
        pick_layout(d, "us", jp[2], "kb-us")
        us = shelf_flag(d, "kb-us")
        if us[1] < 100:
            raise AssertionFailed(f"after picking us the shelf does not show the US flag (blue {us[1]})")
        d.wait_for(15, "fcitx5 stopped off jp", lambda: not d.guest_ok("pgrep -u e -x fcitx5 >/dev/null"))
    finally:
        cur = shelf_flag(d, "kb-restore")
        if cur[1] > 50 or cur[0] < red * 0.9:
            pick_layout(d, "dk", cur[2] if cur[2][0] else xy, "kb-restore")
    back = shelf_flag(d, "kb-dk-again")
    if abs(back[0] - red) > red * 0.1 or back[1] > 50:
        raise AssertionFailed(f"could not switch back to the Danish layout (red {back[0]})")


@pytest.mark.requires("test_shelf_flag_switches_dk_jp_us")
def test_japanese_typing_with_jp_layout(d):
    """With jp picked, typing nihon, Space, Enter into a GTK entry gives 日本."""
    if not d.guest_ok("command -v zenity >/dev/null"):
        raise AssertionFailed("zenity (test helper) is not installed in the guest")
    _, _, xy = shelf_flag(d, "jp-before")
    d.guest("rm -f /tmp/jp.txt; pkill -u e -x zenity || true")
    try:
        pick_layout(d, "jp", xy, "jp-pick")
        if not wait_mozc(d):
            raise AssertionFailed("fcitx5 is not on Mozc after picking jp: " + fcitx5_state(d))
        d.guest(f"cd /tmp; setsid -f env {SESSION_ENV} sh -c 'zenity --entry --text=jp >/tmp/jp.txt' "
                "</dev/null >/tmp/zenity.log 2>&1")
        d.wait_for(20, "zenity window", lambda: d.guest_ok("pgrep -u e -x zenity >/dev/null"))
        time.sleep(3)
        d.qmp_call(lambda q: (q.type("nihon"), q.combo("spc")))
        time.sleep(1)
        d.qmp_call(lambda q: q.combo("ret"))
        time.sleep(1)
        d.shot("jp-typed")
        d.qmp_call(lambda q: q.combo("ret"))
        d.wait_for(15, "zenity closed", lambda: not d.guest_ok("pgrep -u e -x zenity >/dev/null"))
        text = d.guest_out("cat /tmp/jp.txt")
        if "日本" not in text:
            raise AssertionFailed(f"typing nihon with the jp layout did not give 日本: {text!r}")
    finally:
        d.guest("pkill -u e -x zenity || true")
        cur = shelf_flag(d, "jp-restore")
        if cur[2][0] and (cur[1] > 50 or cur[0] < 500):
            pick_layout(d, "dk", cur[2], "jp-restore")
