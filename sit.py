#!/usr/bin/env python3
"""Rinzai desktop setup for an Enlightenment session (run as the session user).

- limits E's application menu to Terminology, kitty and Chromium (installs
  kitty if missing); Settings, Logout and Shutdown stay in the main menu,
- removes Firefox from the shelf's launcher bar (IBar),
- puts an analog clock on the desktop (top right),
- configures HiDPI-friendly, easier-to-read UI and terminal defaults.

Tunables (environment):
  UI_SCALE       "auto" (DPI-scaled, 78 base DPI, 1.0x..4.0x) or a factor like 1.5
  TEXT_SCALE     relative UI font size in percent, 50..300 (default 125)
  CURSOR_SIZE    base cursor size in px, 16..128 (default 44)
  SHELF_SIZE     base shelf height in px, 24..128 (default 48)
  TERM_FONT_SIZE kitty/Terminology font size in pt, 8..48 (default 14)
  CLOCK_SECONDS  1 shows the clock's second hand (default 0)
  THEME          "solarized-light" (default) or "none" to keep the current colours
  SHELF_GADGETS  gadgets kept on the shelf, space separated, in E's module names
                 (default "start tasks xkbswitch clock", plus "battery" when the
                 machine has one); "all" leaves the shelf alone
  SYSTEM_PREFIX  rinzai's install prefix (default /opt/enlightenment)

Every value is validated before anything is written; a bad one exits 2.
Rerunning is safe: a second run with the same settings changes no file.
Standard library only.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path(os.environ.get("HOME") or Path.home())
CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
DATA_HOME = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
PREFIX = Path(os.environ.get("SYSTEM_PREFIX") or "/opt/enlightenment")
MENU_DIR = HOME / ".e/e/applications/menu"
CLOCK_ID = "clock.desk"
FONT_CLASSES = (
    "default e_basic_font application title_bar menu_item menu_title tb_plain tb_light tb_big "
    "winlist_title configure button_text dialog_error clock entry frame label button slider "
    "radio_button check_button tlist ilist_item ilist_header module_small module_normal "
    "module_large module_small_s module_normal_s module_large_s"
).split()
FIREFOX_IDS = ("firefox.desktop", "firefox_firefox.desktop", "org.mozilla.firefox.desktop",
               "firefox-esr.desktop")
CHROMIUM_IDS = ("chromium.desktop", "chromium_chromium.desktop", "chromium-browser.desktop",
                "google-chrome.desktop")
# Dirs E's <DefaultAppDirs/> always covers; any other dir gets an explicit
# <AppDir> (harmless if E would have found it anyway, e.g. a custom XDG_DATA_HOME).
DEFAULT_DIRS = {str(HOME / ".local/share/applications"),
                "/usr/local/share/applications", "/usr/share/applications"}


def die(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def warn(msg):
    print(f"warning: {msg}", file=sys.stderr)


# ------------------------------------------------------------------ settings
class Settings:
    def __init__(self, env):
        def get(name, default):
            v = env.get(name, "")
            return v if v != "" else default

        self.ui_scale = get("UI_SCALE", "auto")
        self.text_scale = self.int_in("TEXT_SCALE", get("TEXT_SCALE", "125"), 50, 300)
        self.cursor_size = self.int_in("CURSOR_SIZE", get("CURSOR_SIZE", "44"), 16, 128)
        self.shelf_size = self.int_in("SHELF_SIZE", get("SHELF_SIZE", "48"), 24, 128)
        self.term_font_size = self.int_in("TERM_FONT_SIZE", get("TERM_FONT_SIZE", "14"), 8, 48)
        secs = get("CLOCK_SECONDS", "0")
        if secs not in ("0", "1"):
            die(f"Invalid CLOCK_SECONDS='{secs}' (expected 0 or 1)", 2)
        self.clock_seconds = int(secs)
        gadgets = get("SHELF_GADGETS", " ".join(default_shelf_gadgets()))
        if gadgets == "all":
            self.shelf_gadgets = None
        else:
            names = gadgets.split()
            if not names or not all(re.fullmatch(r"[a-z0-9_-]+", n) for n in names):
                die(f"Invalid SHELF_GADGETS='{gadgets}' (expected 'all' or module names like 'start tasks clock')", 2)
            self.shelf_gadgets = names
        self.print_server = get("PRINT_SERVER", "remove")
        if self.print_server not in ("remove", "keep"):
            die(f"Invalid PRINT_SERVER='{self.print_server}' (expected remove or keep)", 2)
        self.theme = get("THEME", "solarized-light")
        if self.theme not in ("solarized-light", "none"):
            die(f"Invalid THEME='{self.theme}' (expected solarized-light or none)", 2)
        if self.ui_scale == "auto":
            self.use_dpi, self.use_custom, self.scale_factor, self.scale_max = 1, 0, "1.0", "4.0"
        elif re.fullmatch(r"[0-9]+(\.[0-9]+)?", self.ui_scale) and float(self.ui_scale) > 0:
            f = float(self.ui_scale)
            self.use_dpi, self.use_custom = 0, 1
            self.scale_factor = self.ui_scale
            self.scale_max = self.ui_scale if f > 4.0 else "4.0"
        else:
            die(f"Invalid UI_SCALE='{self.ui_scale}' (expected 'auto' or a positive number like 1.5 or 2.0)", 2)

    @staticmethod
    def int_in(name, value, lo, hi):
        if not re.fullmatch(r"[1-9][0-9]*", value) or not lo <= int(value) <= hi:
            die(f"Invalid {name}='{value}' (expected integer {lo}..{hi})", 2)
        return int(value)


def default_shelf_gadgets():
    names = ["start", "tasks", "xkbswitch", "clock"]  # left to right
    supplies = Path(os.environ.get("RINZAI_POWER_SUPPLY_DIR", "/sys/class/power_supply"))
    try:
        has_battery = any((p / "type").read_text().strip() == "Battery" for p in supplies.iterdir())
    except OSError:
        has_battery = False
    if has_battery:
        names.insert(3, "battery")
    return names


# ------------------------------------------------------------------ files
def atomic_write(path: Path, data: str, mode_from: Path = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        if mode_from is not None and mode_from.exists():
            shutil.copymode(mode_from, tmp)
        else:
            os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# ------------------------------------------------------------------ desktop entries
def app_dirs():
    yield DATA_HOME / "applications"
    yield PREFIX / "share/applications"  # rinzai's own builds (Terminology) first
    for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        if d:
            yield Path(d.rstrip("/") or "/") / "applications"
    yield Path("/var/lib/snapd/desktop/applications")
    yield Path("/var/lib/flatpak/exports/share/applications")


HIDDEN = re.compile(r"^(NoDisplay|Hidden)\s*=\s*true\s*$", re.I | re.M)


def find_desktop_file(*ids):
    for desktop_id in ids:
        for d in app_dirs():
            p = d / desktop_id
            if p.is_file() and not HIDDEN.search(p.read_text(encoding="utf-8", errors="replace")):
                return p
    return None


def install_hint(pkg):
    if shutil.which("pacman"):
        return f"Install it with: sudo pacman -S --needed {pkg}"
    if shutil.which("apt-get"):
        return f"Install it with: sudo apt-get install {pkg}"
    return ""


def install_kitty():
    print("kitty is not installed; installing it", file=sys.stderr)
    if shutil.which("pacman"):
        cmd = ["sudo", "pacman", "-S", "--needed", "--noconfirm", "kitty"]
    elif shutil.which("apt-get"):
        cmd = ["sudo", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get",
               "-o", "DPkg::Lock::Timeout=600", "install", "-y", "kitty"]
    else:
        die("Unsupported package manager (expected apt-get or pacman); install kitty manually.")
    if subprocess.run(cmd).returncode != 0:
        die("Installing kitty failed")


def remove_print_server(st):
    """Ubuntu's chromium snap pulls in the cups snap, whose run-cupsd always serves
    IPP on every interface (port 631). Purge it unless PRINT_SERVER=keep."""
    if st.print_server == "keep" or not shutil.which("snap"):
        return
    if subprocess.run(["snap", "list", "cups"], stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode != 0:
        return
    print("removing the cups snap (print server listening on all interfaces, port 631)", file=sys.stderr)
    if subprocess.run(["sudo", "snap", "remove", "--purge", "cups"]).returncode != 0:
        warn("removing the cups snap failed; run: sudo snap remove --purge cups")


def xml_escape(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def find_apps():
    term = find_desktop_file("terminology.desktop")
    if not term:
        die("Could not find terminology.desktop (is Terminology installed?)\n" + install_hint("terminology"))
    chromium = find_desktop_file(*CHROMIUM_IDS)
    if not chromium:
        die("Could not find a Chromium desktop entry\n" + install_hint("chromium"))
    kitty = find_desktop_file("kitty.desktop")
    if not kitty:
        install_kitty()
        kitty = find_desktop_file("kitty.desktop")
        if not kitty:
            die("Could not find kitty.desktop after installing kitty")
    return [term, kitty, chromium]


def menu_xml(name, apps):
    extra = []
    for p in apps:
        d = str(p.parent)
        if d not in DEFAULT_DIRS and d not in extra:
            extra.append(d)
    dirs = "".join(f"  <AppDir>{xml_escape(d)}</AppDir>\n" for d in extra)
    files = "".join(f"    <Filename>{xml_escape(p.name)}</Filename>\n" for p in apps)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE Menu PUBLIC "-//freedesktop//DTD Menu 1.0//EN" '
            '"http://standards.freedesktop.org/menu-spec/menu-spec-1.0.dtd">\n'
            f"<Menu>\n  <Name>{name}</Name>\n  <DefaultAppDirs/>\n{dirs}  <DefaultDirectoryDirs/>\n"
            f"  <Include>\n{files}  </Include>\n</Menu>\n")


def write_if_changed(path: Path, data: str):
    if not (path.is_file() and not path.is_symlink() and path.read_text(encoding="utf-8", errors="replace") == data):
        atomic_write(path, data)


# ------------------------------------------------------------------ ibar
def remove_ibar_launchers(ids):
    for order in sorted((HOME / ".e/e/applications/bar").glob("*/.order")):
        lines = order.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        kept = [l for l in lines if l.rstrip("\n") not in ids]
        if kept != lines:
            atomic_write(order, "".join(kept), mode_from=order)


# ------------------------------------------------------------------ eet
def eet_cmd():
    local = PREFIX / "bin/eet"
    if os.access(local, os.X_OK):
        env = dict(os.environ)
        libs = f"{PREFIX}/lib/x86_64-linux-gnu:{PREFIX}/lib"
        env["LD_LIBRARY_PATH"] = libs + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        return [str(local)], env
    found = shutil.which("eet")
    return ([found], dict(os.environ)) if found else (None, None)


def prefix_tool(name):
    """(argv, env) for one of rinzai's EFL tools, preferring SYSTEM_PREFIX's build."""
    local = PREFIX / "bin" / name
    if os.access(local, os.X_OK):
        env = dict(os.environ)
        libs = f"{PREFIX}/lib/x86_64-linux-gnu:{PREFIX}/lib"
        env["LD_LIBRARY_PATH"] = libs + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        return [str(local)], env
    found = shutil.which(name)
    return ([found], dict(os.environ)) if found else (None, None)


def eet(*args, **kw):
    cmd, env = eet_cmd()
    return subprocess.run(cmd + [str(a) for a in args], env=env, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)


def recode(cfg: Path, transform):
    """Decode cfg's "config" key, transform the text, write back atomically if changed."""
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "in.txt"
        eet("-d", cfg, "config", src)
        text = src.read_text(encoding="utf-8")
        new = transform(text)
        if new == text:
            return
        out = Path(td) / "out.txt"
        out.write_text(new, encoding="utf-8")
        fd, tmp = tempfile.mkstemp(prefix=f".{cfg.name}.", dir=cfg.parent)
        os.close(fd)
        try:
            shutil.copy2(cfg, tmp)
            eet("-e", tmp, "config", out, "1")
            os.replace(tmp, cfg)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


def e_config_dir():
    profile = "standard"
    pcfg = HOME / ".e/e/config/profile.cfg"
    if pcfg.is_file():
        try:
            profile = eet("-x", pcfg, "config", "/dev/stdout").stdout.decode().replace("\0", "").strip() or "standard"
        except subprocess.CalledProcessError:
            pass
    cfg_dir = HOME / ".e/e/config" / profile
    if not (cfg_dir / "e.cfg").is_file():
        sys_dir = PREFIX / "share/enlightenment/data/config" / profile
        if not (sys_dir / "e.cfg").is_file():
            return None
        cfg_dir.mkdir(parents=True, exist_ok=True)
        for f in sys_dir.iterdir():
            if f.is_file() and not (cfg_dir / f.name).exists():
                shutil.copy2(f, cfg_dir / f.name)
    return cfg_dir


def braces(line):
    return line.count("{") - line.count("}")


def blocks(lines, start_re):
    """Yield (start, end) index ranges of brace blocks whose first line matches."""
    i = 0
    while i < len(lines):
        if re.search(start_re, lines[i]):
            depth, j = 0, i
            while j < len(lines):
                depth += braces(lines[j])
                if depth == 0:
                    break
                j += 1
            yield i, j
            i = j + 1
        else:
            i += 1


# ------------------------------------------------------------------ clock
def clock_client():
    return ("group \"E_Config_Gadcon_Client\" struct {\n"
            "value \"name\" string: \"clock\";\n"
            f"value \"id\" string: \"{CLOCK_ID}\";\n"
            "value \"geom.pos\" int: 0;\nvalue \"geom.size\" int: 0;\nvalue \"geom.res\" int: 800;\n"
            "value \"geom.pos_x\" double: 0.80;\nvalue \"geom.pos_y\" double: 0.04;\n"
            "value \"geom.size_w\" double: 0.17;\nvalue \"geom.size_h\" double: 0.272;\n"
            "value \"state_info.seq\" int: 0;\nvalue \"state_info.flags\" int: 0;\n"
            "value \"style\" string: \"plain\";\nvalue \"autoscroll\" uchar: 0;\nvalue \"resizable\" uchar: 1;\n}")


def add_desktop_clock(text):
    lines = text.split("\n")
    out, last = [], 0
    for s, e in blocks(lines, r'group "E_Config_Gadcon" struct \{'):
        block = lines[s:e + 1]
        is_gadman = any('value "name" string: "gadman";' in l for l in block)
        has_clock = any('value "name" string: "clock";' in l for l in block)
        out += lines[last:s]
        if is_gadman and not has_clock:
            idx = next((k for k, l in enumerate(block) if re.search(r'group "clients" list \{', l)), None)
            if idx is not None:
                block = block[:idx + 1] + [clock_client()] + block[idx + 1:]
            else:
                block = block[:1] + ['group "clients" list {', clock_client(), "}"] + block[1:]
        out += block
        last = e + 1
    out += lines[last:]
    return "\n".join(out)


def set_clock_item(text, seconds):
    item = ("group \"Config_Item\" struct {\n"
            f"value \"id\" string: \"{CLOCK_ID}\";\n"
            "value \"weekend.start\" int: 6;\nvalue \"weekend.len\" int: 2;\nvalue \"week.start\" int: 1;\n"
            "value \"digital_clock\" int: 0;\nvalue \"digital_24h\" int: 1;\n"
            f"value \"show_seconds\" int: {seconds};\nvalue \"show_date\" int: 0;\n}}")
    lines = text.split("\n")
    keep = [True] * len(lines)
    for s, e in blocks(lines, r'group "Config_Item" struct \{'):
        if any(f'value "id" string: "{CLOCK_ID}";' in l for l in lines[s:e + 1]):
            keep[s:e + 1] = [False] * (e + 1 - s)
    lines = [l for l, k in zip(lines, keep) if k]
    idx = next((k for k, l in enumerate(lines) if re.search(r'group "items" list \{', l)), None)
    if idx is not None:
        lines = lines[:idx + 1] + [item] + lines[idx + 1:]
    else:
        close = max(k for k, l in enumerate(lines) if l.strip() == "}")
        lines = lines[:close] + ["group \"items\" list {\n" + item + "\n}"] + lines[close:]
    return "\n".join(lines)


def clock_items(text):
    """Normalized (id -> block) view, so reruns can tell nothing changed."""
    lines = text.split("\n")
    return sorted(" ".join(l.strip() for l in lines[s:e + 1]) for s, e in blocks(lines, r'group "Config_Item" struct \{'))


def setup_clock(cfg_dir, st):
    recode(cfg_dir / "e.cfg", add_desktop_clock)
    clock_cfg = cfg_dir / "module.clock.cfg"
    if not clock_cfg.is_file():
        with tempfile.TemporaryDirectory() as td:
            seed = Path(td) / "seed.txt"
            seed.write_text('group "Config" struct {\n}\n')
            eet("-e", clock_cfg, "config", seed, "1")

    def apply(text):
        new = set_clock_item(text, st.clock_seconds)
        return text if clock_items(new) == clock_items(text) else new
    recode(clock_cfg, apply)


# ------------------------------------------------------------------ shelf
def minimal_shelf(text, order):
    """Keep only the "shelf" gadcon's clients named in order, laid out in that order.

    E lays shelf gadgets out by state_info.seq, then geom.pos; both are rewritten
    (only when they differ, so reruns change nothing).
    """
    lines = text.split("\n")
    out, last = [], 0
    for s, e in blocks(lines, r'group "E_Config_Gadcon" struct \{'):
        block = lines[s:e + 1]
        indent = len(lines[s]) - len(lines[s].lstrip()) + 4
        own = [l for l in block if l.startswith(" " * indent + 'value "name" string: ')]
        if not own or '"shelf"' not in own[0]:
            continue
        clients = {}
        spans = list(blocks(block, r'group "E_Config_Gadcon_Client" struct \{'))
        for cs, ce in spans:
            m = re.search(r'value "name" string: "([^"]+)";', "\n".join(block[cs:ce + 1]))
            if m and m.group(1) in order and m.group(1) not in clients:
                clients[m.group(1)] = block[cs:ce + 1]
        ordered = []
        for i, name in enumerate(n for n in order if n in clients):
            for l in clients[name]:
                if re.search(r'value "state_info\.seq" int:', l):
                    l = setnum(l, i + 1)
                elif re.search(r'value "geom\.pos" int:', l):
                    l = setnum(l, i * 64)
                ordered.append(l)
        if spans:
            first, end = spans[0][0], spans[-1][1]
            block = block[:first] + ordered + block[end + 1:]
        out += lines[last:s] + block
        last = e + 1
    out += lines[last:]
    return "\n".join(out)


# ------------------------------------------------------------------ readability
NUM = re.compile(r"^(\s*value \"[^\"]+\" \w+: )([^;]+)(;.*)$")


def setnum(line, value):
    m = NUM.match(line)
    if not m:
        return line
    try:
        if float(m.group(2)) == float(value):
            return line
    except ValueError:
        pass
    return f"{m.group(1)}{value}{m.group(3)}"


def font_block(size):
    out = ['    group "font_defaults" list {']
    for cls in FONT_CLASSES:
        out += ['        group "E_Font_Default" struct {',
                f'            value "text_class" string: "{cls}";',
                '            value "font" string: "Sans";',
                f'            value "size" int: {size};',
                '        }']
    return out + ["    }"]


def readability(text, st):
    values = {
        "cursor_size": st.cursor_size, "font_hinting": 1, "scale.min": "1.0", "scale.max": st.scale_max,
        "scale.factor": st.scale_factor, "scale.base_dpi": 78, "scale.use_dpi": st.use_dpi,
        "scale.use_custom": st.use_custom, "scale.xapp_base_dpi": 96, "scale.set_xapp_dpi": 1,
    }
    lines = text.split("\n")
    fonts = font_block(-st.text_scale)  # Edje: negative = relative percent
    out, i, replaced = [], 0, False
    in_shelf, sdepth = False, 0
    while i < len(lines):
        line = lines[i]
        if re.search(r'group "font_defaults" list \{', line):
            depth, j = 0, i
            while j < len(lines):
                depth += braces(lines[j])
                if depth == 0:
                    break
                j += 1
            old = lines[i:j + 1]
            # Keep the user's identical block byte-for-byte.
            out += old if [l.strip() for l in old] == [l.strip() for l in fonts] else fonts
            replaced, i = True, j + 1
            continue
        if not in_shelf and re.search(r'group "E_Config_Shelf" struct \{', line):
            in_shelf, sdepth = True, 0
        if in_shelf:
            sdepth += braces(line)
            if re.match(r'\s*value "size" int: [0-9]+;', line):
                line = setnum(line, st.shelf_size)
            if sdepth == 0:
                in_shelf = False
        m = re.match(r'\s*value "([^"]+)" (int|uchar|double):', line)
        if m and m.group(1) in values:
            line = setnum(line, values[m.group(1)])
        out.append(line)
        i += 1
    if not replaced:
        close = max(k for k, l in enumerate(out) if l.strip() == "}")
        out = out[:close] + fonts + out[close:]
    return "\n".join(out)


KITTY_BEGIN, KITTY_END = "# >>> rinzai readability >>>", "# <<< rinzai readability <<<"


def setup_kitty(st):
    conf = CONFIG_HOME / "kitty/kitty.conf"
    if conf.is_symlink():  # e.g. a dotfiles checkout: edit the target, keep the link
        conf = Path(os.path.realpath(conf))
    old = conf.read_text(encoding="utf-8") if conf.is_file() else ""
    kept, skip = [], False
    for line in old.splitlines():
        if line == KITTY_BEGIN:
            skip = True
        elif line == KITTY_END:
            skip = False
        elif not skip:
            kept.append(line)
    new = "".join(l + "\n" for l in kept) + (
        f"{KITTY_BEGIN}\nfont_size {st.term_font_size}.0\ncursor_beam_thickness 2.5\n"
        f"cursor_underline_thickness 2.5\nwindow_padding_width 6\n{KITTY_END}\n")
    if new != old:
        atomic_write(conf, new, mode_from=conf if conf.exists() else None)


def setup_readability(st, cfg_dir):
    if cfg_dir is not None:
        recode(cfg_dir / "e.cfg", lambda t: readability(t, st))
        term_cfg = CONFIG_HOME / "terminology/config/standard/base.cfg"
        if term_cfg.is_file():
            recode(term_cfg, lambda t: "\n".join(
                setnum(l, st.term_font_size) if re.search(r'value "font\.size" int:', l) else l
                for l in t.split("\n")))
    setup_kitty(st)


# ------------------------------------------------------------------ theme
# Solarized (Ethan Schoonover), the same values rinzai's kitty and Neovim
# setups use. Kept here so the repo is self-contained.
SOLARIZED = {
    "base03": "002b36", "base02": "073642", "base01": "586e75", "base00": "657b83",
    "base0": "839496", "base1": "93a1a1", "base2": "eee8d5", "base3": "fdf6e3",
    "yellow": "b58900", "orange": "cb4b16", "red": "dc322f", "magenta": "d33682",
    "violet": "6c71c4", "blue": "268bd2", "cyan": "2aa198", "green": "859900",
}
ACCENTS = ("yellow", "orange", "red", "magenta", "violet", "blue", "cyan", "green")
PALETTE_NAME = "solarized-light"


def rgb(hexstr):
    return tuple(int(hexstr[i:i + 2], 16) for i in (0, 2, 4))


def luma(c):
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def solarize(c):
    """Map one colour of a light palette onto Solarized Light.

    Greys follow the base03..base3 tone ramp by brightness (so the palette's
    gradations survive); colours snap to the Solarized accent nearest in hue,
    and pale ones are blended towards base3 like the original was.
    """
    import colorsys
    h, l, s = colorsys.rgb_to_hls(*(x / 255 for x in c))
    if s < 0.1 or l < 0.06 or l > 0.97:
        ramp = sorted((luma(rgb(SOLARIZED[k])), rgb(SOLARIZED[k])) for k in
                      ("base03", "base02", "base01", "base00", "base0", "base1", "base2", "base3"))
        y = luma(c)
        if y >= 128:  # lift light greys so backgrounds land on base2/base3, not grey-beige
            y += (255 - y) * 0.4
        if y <= ramp[0][0]:
            return ramp[0][1]
        for (y0, c0), (y1, c1) in zip(ramp, ramp[1:]):
            if y <= y1:
                return lerp(c0, c1, (y - y0) / (y1 - y0))
        return ramp[-1][1]

    def hue_dist(name):
        ah = colorsys.rgb_to_hls(*(x / 255 for x in rgb(SOLARIZED[name])))[0]
        d = abs(ah - h)
        return min(d, 1 - d)
    accent = rgb(SOLARIZED[min(ACCENTS, key=hue_dist)])
    pale = max(0.0, (l - 0.55) / 0.4)  # 0 for saturated mid tones, up to 1 for near-white
    return lerp(accent, rgb(SOLARIZED["base3"]), min(pale, 0.85))


PAL_COLOR = re.compile(r'(value "r" uchar: )(\d+);(\s*value "g" uchar: )(\d+);(\s*value "b" uchar: )(\d+);')


def solarized_palette(text):
    def sub(m):
        r, g, b = solarize((int(m.group(2)), int(m.group(4)), int(m.group(6))))
        return f"{m.group(1)}{r};{m.group(3)}{g};{m.group(5)}{b};"
    return PAL_COLOR.sub(sub, text)


def elm_config_dir():
    elm = HOME / ".elementary/config"
    profile = "standard"
    pcfg = elm / "profile.cfg"
    if pcfg.is_file():
        try:
            profile = eet("-x", pcfg, "config", "/dev/stdout").stdout.decode().replace("\0", "").strip() or "standard"
        except subprocess.CalledProcessError:
            pass
    d = elm / profile
    if not (d / "base.cfg").is_file():
        src = PREFIX / "share/elementary/config" / profile / "base.cfg"
        if not src.is_file():
            return None
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, d / "base.cfg")
    return d


def set_elm_palette(text, name):
    line = f'    value "palette" string: "{name}";'
    if re.search(r'^\s*value "palette" string: ', text, re.M):
        return re.sub(r'^\s*value "palette" string: "[^"]*";', line, text, flags=re.M)
    lines = text.rstrip("\n").split("\n")
    close = max(k for k, l in enumerate(lines) if l.strip() == "}")
    return "\n".join(lines[:close] + [line] + lines[close:]) + "\n"


WALLPAPER_EDC = """collections {
   group { name: "e/desktop/background";
      parts {
         part { name: "bg"; type: RECT; mouse_events: 0;
            description { state: "default" 0.0; color: %d %d %d 255; }
         }
      }
   }
}
"""


def setup_wallpaper(cfg_dir):
    """A plain Solarized base3 desktop background, compiled with edje_cc."""
    cmd, env = prefix_tool("edje_cc")
    if cmd is None:
        warn("edje_cc not found; keeping the current wallpaper")
        return
    bg_dir = HOME / ".e/e/backgrounds"
    edj = bg_dir / f"{PALETTE_NAME}.edj"
    edc_text = WALLPAPER_EDC % rgb(SOLARIZED["base3"])
    stamp = bg_dir / f".{PALETTE_NAME}.edc"
    if not (edj.is_file() and stamp.is_file() and stamp.read_text() == edc_text):
        bg_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as td:
            src, out = Path(td) / "bg.edc", Path(td) / "bg.edj"
            src.write_text(edc_text)
            subprocess.run(cmd + [str(src), str(out)], env=env, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            fd, tmp = tempfile.mkstemp(prefix=f".{edj.name}.", dir=bg_dir)
            os.close(fd)
            shutil.copyfile(out, tmp)
            os.chmod(tmp, 0o644)
            os.replace(tmp, edj)
        atomic_write(stamp, edc_text)

    def set_bg(text):
        line = f'    value "desktop_default_background" string: "{edj}";'
        if re.search(r'^\s*value "desktop_default_background" string: ', text, re.M):
            return re.sub(r'^\s*value "desktop_default_background" string: "[^"]*";', lambda m: line, text, flags=re.M)
        lines = text.rstrip("\n").split("\n")
        close = max(k for k, l in enumerate(lines) if l.strip() == "}")
        return "\n".join(lines[:close] + [line] + lines[close:]) + "\n"
    recode(cfg_dir / "e.cfg", set_bg)


def setup_terminology_colors():
    """Switch a saved Terminology config to its built-in Solarized Light scheme.

    Terminology keeps defaults in code until the user saves a setting, so
    there is nothing to edit for a user who never opened its settings.
    """
    term_cfg = CONFIG_HOME / "terminology/config/standard/base.cfg"
    if not term_cfg.is_file():
        return

    def scheme(text):
        line = '    value "color_scheme_name" string: "Solarized Light";'
        if re.search(r'^\s*value "color_scheme_name" string: ', text, re.M):
            return re.sub(r'^\s*value "color_scheme_name" string: "[^"]*";', lambda m: line, text, flags=re.M)
        lines = text.rstrip("\n").split("\n")
        close = max(k for k, l in enumerate(lines) if l.strip() == "}")
        return "\n".join(lines[:close] + [line] + lines[close:]) + "\n"
    recode(term_cfg, scheme)


def setup_theme(st, e_cfg_dir=None):
    if st.theme == "none":
        return
    base = PREFIX / "share/elementary/colors/light.pal"
    if eet_cmd()[0] is None or not base.is_file():
        warn(f"eet or {base} not found; skipping the {PALETTE_NAME} colours")
        return
    cfg_dir = elm_config_dir()
    if cfg_dir is None:
        warn("no elementary base.cfg; skipping the Solarized colours")
        return
    pal = HOME / ".elementary/colors" / f"{PALETTE_NAME}.pal"
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "light.txt"
        eet("-d", base, "palette", src)
        want = solarized_palette(src.read_text(encoding="utf-8"))
        if pal.is_file():
            cur = Path(td) / "cur.txt"
            eet("-d", pal, "palette", cur)
            if cur.read_text(encoding="utf-8") == want:
                want = None
        if want is not None:
            pal.parent.mkdir(parents=True, exist_ok=True)
            out = Path(td) / "pal.txt"
            out.write_text(want, encoding="utf-8")
            fd, tmp = tempfile.mkstemp(prefix=f".{pal.name}.", dir=pal.parent)
            os.close(fd)
            os.unlink(tmp)
            try:
                eet("-e", tmp, "palette", out, "1")
                os.replace(tmp, pal)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
    recode(cfg_dir / "base.cfg", lambda t: set_elm_palette(t, PALETTE_NAME))
    if e_cfg_dir is not None:
        setup_wallpaper(e_cfg_dir)
    setup_terminology_colors()


# ------------------------------------------------------------------ main
def main():
    st = Settings(os.environ)
    apps = find_apps()
    write_if_changed(MENU_DIR / "favorite.menu", menu_xml("Favorites", apps))
    write_if_changed(CONFIG_HOME / "menus/applications.menu", menu_xml("Applications", apps))
    remove_ibar_launchers(FIREFOX_IDS)
    remove_print_server(st)

    cfg_dir = None
    if eet_cmd()[0] is None:
        warn("eet not found; skipping the desktop clock and E readability settings")
    else:
        cfg_dir = e_config_dir()
        if cfg_dir is None:
            warn("no e.cfg for profile; skipping the desktop clock and E readability settings")
        else:
            setup_clock(cfg_dir, st)
            if st.shelf_gadgets is not None:
                recode(cfg_dir / "e.cfg", lambda t: minimal_shelf(t, st.shelf_gadgets))
    setup_readability(st, cfg_dir)
    setup_theme(st, cfg_dir)

    print("Enlightenment application menu now contains:")
    for p in apps:
        print(f"  {p.name}")
    print()
    print("Settings, Logout, and Shutdown remain in Enlightenment's main menu.")
    print("A desktop clock (analog, top right) and HiDPI/readability settings")
    print(f"(UI_SCALE={st.ui_scale}, TEXT_SCALE={st.text_scale}%, CURSOR_SIZE={st.cursor_size}, "
          f"TERM_FONT_SIZE={st.term_font_size})")
    print("are configured; log in again if they are not active yet.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
