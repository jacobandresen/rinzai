#!/usr/bin/env python3
"""Exhaustive host-side tests for sit.py (Linux).

Every test runs the current sit.py in a throwaway HOME with fake desktop
entries and a restricted PATH (no real sudo/pacman/apt-get), then checks the
menus, launcher bar, e.cfg (decoded with eet), clock config and
Terminology configs it leaves behind. Needs bash and eet; skipped otherwise.
  python3 tests/test_sit.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIT = ROOT / "sit.py"
REAL_PREFIX = Path(os.environ.get("PREFIX", "/opt/enlightenment"))
EET = shutil.which("eet") or (str(REAL_PREFIX / "bin" / "eet") if (REAL_PREFIX / "bin" / "eet").exists() else None)
SYS_CONFIG = REAL_PREFIX / "share" / "enlightenment" / "data" / "config"
TOOLS = ("bash", "awk", "gawk", "mktemp", "cat", "mv", "rm", "mkdir", "dirname", "basename",
         "grep", "cmp", "cp", "chmod", "tr", "env", "ls", "head", "sed", "readlink")

FONT_CLASSES = 30


def entry(name, extra=""):
    return f"[Desktop Entry]\nType=Application\nName={name}\nExec={name.lower()}\n{extra}"


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("bash") and EET
                     and (SYS_CONFIG / "standard" / "e.cfg").is_file(),
                     "needs Linux, bash, eet and an Enlightenment install with its standard profile")
class SitTests(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp(prefix="sit test & <x> "))
        self.home = self.td / "home"
        self.home.mkdir()
        self.data = self.td / "data"
        self.apps = self.data / "applications"
        self.apps.mkdir(parents=True)
        # A fake prefix: E's system config, but none of the real desktop entries.
        self.prefix = self.td / "prefix"
        (self.prefix / "share" / "enlightenment" / "data").mkdir(parents=True)
        os.symlink(SYS_CONFIG, self.prefix / "share" / "enlightenment" / "data" / "config")
        if (REAL_PREFIX / "share" / "elementary").is_dir():
            os.symlink(REAL_PREFIX / "share" / "elementary", self.prefix / "share" / "elementary")
        (self.prefix / "share" / "applications").mkdir()
        self.bin = self.td / "bin"
        self.bin.mkdir()
        for tool in TOOLS:
            path = shutil.which(tool)
            if path:
                os.symlink(path, self.bin / tool)
        os.symlink(EET, self.bin / "eet")
        for app in ("terminology", "firefox"):
            self.app(app + ".desktop", entry(app.capitalize()))

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    # ------------------------------------------------------------- helpers
    def app(self, name, text, where=None):
        d = Path(where) if where else self.apps
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(text)

    def run_sit(self, **env):
        base = {
            "HOME": str(self.home),
            "PATH": str(self.bin),
            "XDG_DATA_DIRS": str(self.data),
            "SYSTEM_PREFIX": str(self.prefix),
            "LANG": "C.UTF-8",
            "RINZAI_POWER_SUPPLY_DIR": str(self.td / "power_supply"),
        }
        base.update({k: str(v) for k, v in env.items()})
        return subprocess.run([sys.executable, str(SIT)], env=base, cwd=self.td, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True)

    def ok(self, **env):
        res = self.run_sit(**env)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res

    @property
    def cfg_dir(self):
        return self.home / ".e" / "e" / "config" / "standard"

    def decode(self, path, key="config"):
        res = subprocess.run([EET, "-d", str(path), key, "/dev/stdout"], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def encode(self, path, text, key="config"):
        src = self.td / "enc.txt"
        src.write_text(text)
        subprocess.run([EET, "-e", str(path), key, str(src), "1"], check=True, stdout=subprocess.DEVNULL)

    def ecfg(self):
        return self.decode(self.cfg_dir / "e.cfg")

    def menus(self):
        return [self.home / ".e/e/applications/menu/favorite.menu",
                self.home / ".config/menus/applications.menu"]

    def menu_ids(self, path):
        root = ET.parse(path).getroot()
        return [f.text for f in root.iter("Filename")], [d.text for d in root.iter("AppDir")], root.findtext("Name")

    def snapshot(self):
        out = {}
        for p in sorted(self.home.rglob("*")):
            if p.is_file() and not p.is_symlink():
                out[str(p.relative_to(self.home))] = p.read_bytes()
        return out

    def assertNoTempFiles(self):
        leftovers = [str(p) for p in self.home.rglob(".*") if re.fullmatch(r"\..+\.[A-Za-z0-9]{6}", p.name)]
        self.assertEqual(leftovers, [])

    # ------------------------------------------------------------- menus
    def test_fresh_run_writes_both_menus(self):
        res = self.ok()
        for path, name in zip(self.menus(), ("Favorites", "Applications")):
            ids, dirs, menu_name = self.menu_ids(path)
            self.assertEqual(ids, ["terminology.desktop", "firefox.desktop"])
            self.assertEqual(menu_name, name)
            self.assertEqual(dirs, [str(self.apps)])
        self.assertIn("terminology.desktop", res.stdout)
        self.assertFalse((self.home / ".local").exists())
        self.assertNoTempFiles()

    def test_tagaini_jisho_added_when_installed(self):
        self.app("tagainijisho.desktop", entry("Tagaini Jisho"), where=self.prefix / "share" / "applications")
        res = self.ok()
        for path in self.menus():
            self.assertEqual(self.menu_ids(path)[0][-1], "tagainijisho.desktop")
        self.assertNotIn("Tagaini", res.stderr)

    def test_missing_tagaini_jisho_only_warns(self):
        res = self.ok()
        self.assertIn("Tagaini Jisho", res.stderr)

    def test_menu_is_well_formed_with_xml_special_chars_in_paths(self):
        # The temp dir name contains '&', '<' and '>'; AppDir must be escaped.
        for path in self.menus():
            ET.parse(path) if path.exists() else None
        self.ok()
        for path in self.menus():
            _, dirs, _ = self.menu_ids(path)
            self.assertEqual(dirs, [str(self.apps)])

    def test_prefers_user_then_prefix_then_system_entries(self):
        user_apps = self.home / ".local/share/applications"
        self.app("terminology.desktop", entry("UserTerm"), user_apps)
        self.app("firefox.desktop", entry("PrefixFirefox"), self.prefix / "share/applications")
        self.ok()
        _, dirs, _ = self.menu_ids(self.menus()[0])
        # ~/.local/share/applications is a default dir; the prefix is not.
        self.assertEqual(dirs, [str(self.prefix / "share/applications")])

    def test_xdg_data_home_and_trailing_slashes(self):
        alt = self.td / "alt home data"
        self.app("terminology.desktop", entry("AltTerm"), alt / "applications")
        self.ok(XDG_DATA_HOME=alt, XDG_DATA_DIRS=str(self.data) + "/:")
        _, dirs, _ = self.menu_ids(self.menus()[0])
        self.assertEqual(dirs, [str(alt / "applications"), str(self.apps)])

    def test_hidden_and_nodisplay_entries_are_skipped(self):
        self.app("firefox.desktop", entry("PrefixFirefox"), self.prefix / "share/applications")
        for flag in ("NoDisplay=true", "Hidden=true", "NoDisplay = TRUE"):
            with self.subTest(flag=flag):
                self.app("firefox.desktop", entry("Firefox", flag + "\n"), self.home / ".local/share/applications")
                self.ok()
                ids, dirs, _ = self.menu_ids(self.menus()[0])
                self.assertEqual(ids[1], "firefox.desktop")
                self.assertIn(str(self.prefix / "share/applications"), dirs)

    def test_nodisplay_false_is_kept(self):
        self.app("firefox.desktop", entry("Firefox", "NoDisplay=false\n"))
        self.ok()
        self.assertEqual(self.menu_ids(self.menus()[0])[0][1], "firefox.desktop")

    def test_rinzai_firefox_shadows_system_firefox(self):
        self.app("firefox.desktop", entry("RinzaiFirefox"), self.prefix / "share/applications")
        self.ok()
        _, dirs, _ = self.menu_ids(self.menus()[0])
        self.assertCountEqual(dirs, [str(self.prefix / "share/applications"), str(self.apps)])

    def test_missing_terminology_fails_without_writing(self):
        (self.apps / "terminology.desktop").unlink()
        res = self.run_sit()
        self.assertEqual(res.returncode, 1)
        self.assertIn("terminology.desktop", res.stderr)
        self.assertEqual(self.snapshot(), {})

    def test_missing_firefox_only_warns(self):
        (self.apps / "firefox.desktop").unlink()
        res = self.ok()
        self.assertIn("build_firefox.py", res.stderr)
        self.assertEqual(self.menu_ids(self.menus()[0])[0], ["terminology.desktop"])

    def fake_snap(self, has_cups=True):
        log = self.td / "snap.log"
        (self.bin / "sudo").write_text('#!/bin/bash\n"$@"\n')
        (self.bin / "snap").write_text(
            f'#!/bin/bash\necho "$*" >>"{log}"\n'
            f'[ "$1" = list ] && exit {0 if has_cups else 1}\nexit 0\n')
        for f in ("sudo", "snap"):
            (self.bin / f).chmod(0o755)
        return log

    def test_cups_snap_is_purged(self):
        log = self.fake_snap()
        self.ok()
        self.assertEqual(log.read_text().splitlines(), ["list cups", "remove --purge cups"])

    def test_print_server_keep_leaves_cups(self):
        log = self.fake_snap()
        self.ok(PRINT_SERVER="keep")
        self.assertFalse(log.exists())

    def test_no_cups_snap_nothing_removed(self):
        log = self.fake_snap(has_cups=False)
        self.ok()
        self.assertEqual(log.read_text().splitlines(), ["list cups"])

    def test_invalid_print_server_rejected(self):
        res = self.run_sit(PRINT_SERVER="maybe")
        self.assertEqual(res.returncode, 2)
        self.assertEqual(self.snapshot(), {})

    def test_menu_rewrite_replaces_user_edits(self):
        self.ok()
        self.menus()[0].write_text("<Menu><Name>Favorites</Name></Menu>")
        self.ok()
        self.assertEqual(len(self.menu_ids(self.menus()[0])[0]), 2)

    # ------------------------------------------------------------- idempotency
    def test_second_run_changes_nothing(self):
        self.ok()
        first = self.snapshot()
        self.ok()
        self.assertEqual(self.snapshot(), first)
        self.assertNoTempFiles()

    # ------------------------------------------------------------- ibar
    def test_firefox_removed_from_every_ibar(self):
        for bar, items in {"default": ["terminology.desktop", "firefox.desktop", "kitty.desktop"],
                           "other": ["firefox_firefox.desktop", "org.mozilla.firefox.desktop"],
                           "keep": ["firefoxy.desktop"]}.items():
            d = self.home / ".e/e/applications/bar" / bar
            d.mkdir(parents=True)
            (d / ".order").write_text("\n".join(items) + "\n")
            (d / ".order").chmod(0o640)
        self.ok()
        bars = self.home / ".e/e/applications/bar"
        self.assertEqual((bars / "default/.order").read_text(), "terminology.desktop\nkitty.desktop\n")
        self.assertEqual((bars / "other/.order").read_text(), "")
        self.assertEqual((bars / "keep/.order").read_text(), "firefoxy.desktop\n")
        self.assertEqual((bars / "default/.order").stat().st_mode & 0o777, 0o640)

    # ------------------------------------------------------------- clock
    def clock_items(self):
        text = self.decode(self.cfg_dir / "module.clock.cfg")
        return re.findall(r'group "Config_Item" struct \{(.*?)\n\s*\}', text, re.S)

    def test_clock_added_once_on_desktop(self):
        self.ok()
        self.ok()
        cfg = self.ecfg()
        self.assertEqual(cfg.count('"clock.desk"'), 1)
        mine = [i for i in self.clock_items() if '"clock.desk"' in i]
        self.assertEqual(len(mine), 1)
        self.assertIn('value "digital_clock" int: 0;', mine[0])
        self.assertIn('value "show_seconds" int: 0;', mine[0])

    def test_clock_seconds_toggle(self):
        self.ok(CLOCK_SECONDS=1)
        mine = [i for i in self.clock_items() if '"clock.desk"' in i]
        self.assertEqual(len(mine), 1)
        self.assertIn('value "show_seconds" int: 1;', mine[0])
        self.ok(CLOCK_SECONDS=0)
        mine = [i for i in self.clock_items() if '"clock.desk"' in i]
        self.assertEqual(len(mine), 1)
        self.assertIn('value "show_seconds" int: 0;', mine[0])

    def test_clock_restored_after_user_removed_it(self):
        self.ok()
        cfg = self.ecfg()
        cut = re.sub(r'group "E_Config_Gadcon_Client" struct \{\s*value "name" string: "clock";\s*'
                     r'value "id" string: "clock\.desk";.*?\n\s*\}\n', "", cfg, count=1, flags=re.S)
        self.assertNotIn("clock.desk", cut)
        self.encode(self.cfg_dir / "e.cfg", cut)
        self.ok()
        self.assertEqual(self.ecfg().count('"clock.desk"'), 1)

    def test_other_clock_items_kept(self):
        self.ok()
        text = self.decode(self.cfg_dir / "module.clock.cfg")
        other = ('group "Config_Item" struct {\nvalue "id" string: "clock.shelf";\n'
                 'value "digital_clock" int: 1;\n}\n')
        text = text.replace('group "items" list {', 'group "items" list {\n' + other, 1)
        self.encode(self.cfg_dir / "module.clock.cfg", text)
        self.ok(CLOCK_SECONDS=1)
        ids = [re.search(r'"id" string: "([^"]+)"', i).group(1) for i in self.clock_items()]
        self.assertEqual(sorted(ids), ["clock.desk", "clock.shelf"])

    def test_invalid_clock_seconds_rejected_before_writing(self):
        for bad in ("yes", "2", "-1", "1.0", ""):
            with self.subTest(bad=bad):
                res = self.run_sit(CLOCK_SECONDS=bad)
                if bad == "":
                    self.assertEqual(res.returncode, 0, res.stderr)
                    shutil.rmtree(self.home); self.home.mkdir()
                    continue
                self.assertEqual(res.returncode, 2, res.stderr)
                self.assertIn("CLOCK_SECONDS", res.stderr)
                self.assertEqual(self.snapshot(), {})

    # ------------------------------------------------------------- readability
    def test_default_readability(self):
        self.ok()
        cfg = self.ecfg()
        for line in ('value "cursor_size" int: 44;', 'value "font_hinting" int: 1;',
                     'value "scale.base_dpi" int: 78;', 'value "scale.use_dpi" uchar: 1;',
                     'value "scale.use_custom" uchar: 0;', 'value "scale.set_xapp_dpi" uchar: 1;'):
            self.assertIn(line, cfg)
        self.assertRegex(cfg, r'value "scale\.max" double: 4\.0+;')
        self.assertRegex(cfg, r'value "scale\.min" double: 1\.0+;')
        self.assertEqual(cfg.count('group "font_defaults" list'), 1)
        self.assertEqual(cfg.count('value "size" int: -125;'), FONT_CLASSES)
        shelves = re.findall(r'group "E_Config_Shelf" struct \{.*?\n    \}', cfg, re.S)
        self.assertTrue(shelves)
        for s in shelves:
            self.assertRegex(s, r'\n            value "size" int: 48;')

    def test_custom_readability_values(self):
        self.ok(UI_SCALE="2.5", TEXT_SCALE=150, CURSOR_SIZE=64, SHELF_SIZE=60, TERM_FONT_SIZE=18)
        cfg = self.ecfg()
        self.assertIn('value "scale.use_dpi" uchar: 0;', cfg)
        self.assertIn('value "scale.use_custom" uchar: 1;', cfg)
        self.assertRegex(cfg, r'value "scale\.factor" double: 2\.50*;')
        self.assertRegex(cfg, r'value "scale\.max" double: 4\.0+;')
        self.assertIn('value "cursor_size" int: 64;', cfg)
        self.assertEqual(cfg.count('value "size" int: -150;'), FONT_CLASSES)
        self.assertEqual(cfg.count('value "size" int: -125;'), 0)

    def test_large_ui_scale_raises_max(self):
        self.ok(UI_SCALE="6")
        cfg = self.ecfg()
        self.assertRegex(cfg, r'value "scale\.factor" double: 6\.0+;')
        self.assertRegex(cfg, r'value "scale\.max" double: 6\.0+;')

    def test_back_to_auto_after_custom(self):
        self.ok(UI_SCALE="2")
        self.ok()
        cfg = self.ecfg()
        self.assertIn('value "scale.use_dpi" uchar: 1;', cfg)
        self.assertRegex(cfg, r'value "scale\.factor" double: 1\.0+;')

    def test_boundary_values_accepted(self):
        for env in ({"TEXT_SCALE": 50}, {"TEXT_SCALE": 300}, {"CURSOR_SIZE": 16}, {"CURSOR_SIZE": 128},
                    {"SHELF_SIZE": 24}, {"SHELF_SIZE": 128}, {"TERM_FONT_SIZE": 8}, {"TERM_FONT_SIZE": 48},
                    {"UI_SCALE": "1"}, {"UI_SCALE": "0.5"}):
            with self.subTest(env=env):
                self.ok(**env)

    def test_invalid_values_rejected_before_writing(self):
        cases = {"UI_SCALE": ["big", "-1", "0", "0.0", ".5", "1e2", "2,5"],
                 "TEXT_SCALE": ["49", "301", "12.5", "abc", "0125", "08"],
                 "CURSOR_SIZE": ["15", "129", "x"], "SHELF_SIZE": ["23", "129"],
                 "TERM_FONT_SIZE": ["7", "49", "14.5"]}
        for var, values in cases.items():
            for bad in values:
                with self.subTest(var=var, bad=bad):
                    res = self.run_sit(**{var: bad})
                    self.assertEqual(res.returncode, 2, f"{var}={bad}: {res.stderr}")
                    self.assertIn(var, res.stderr)
                    self.assertEqual(self.snapshot(), {}, f"{var}={bad} left files behind")

    def test_non_c_locale_keeps_dot_decimals(self):
        self.ok(UI_SCALE="1.5", LC_ALL="da_DK.UTF-8", LC_NUMERIC="da_DK.UTF-8")
        self.assertRegex(self.ecfg(), r'value "scale\.factor" double: 1\.50*;')

    # ------------------------------------------------------------- profiles
    def test_existing_user_config_is_edited_not_replaced(self):
        self.ok()
        cfg = self.ecfg().replace('value "cursor_size" int: 44;', 'value "cursor_size" int: 44;', 1)
        marker = cfg.replace('value "font_hinting" int: 1;', 'value "font_hinting" int: 1;', 1)
        (self.cfg_dir / "module.battery.cfg").write_bytes(b"user")
        self.ok()
        self.assertEqual((self.cfg_dir / "module.battery.cfg").read_bytes(), b"user")

    def test_non_standard_profile(self):
        prof = self.home / ".e/e/config"
        prof.mkdir(parents=True)
        src = self.td / "p.txt"
        src.write_text("default")
        subprocess.run([EET, "-i", str(prof / "profile.cfg"), "config", str(src), "0"], check=True,
                       stdout=subprocess.DEVNULL)
        if not (SYS_CONFIG / "default" / "e.cfg").is_file():
            self.skipTest("no default profile installed")
        self.ok()
        self.assertTrue((prof / "default" / "e.cfg").is_file())
        # The minimal "default" profile has no desktop gadcon yet; readability still applies.
        self.assertIn('value "cursor_size" int: 44;', self.decode(prof / "default" / "e.cfg"))
        self.assertFalse((prof / "standard").exists())

    def test_without_eet_menus_still_configured(self):
        (self.bin / "eet").unlink()
        res = self.ok()
        self.assertIn("eet not found", res.stderr)
        for path in self.menus():
            self.assertEqual(len(self.menu_ids(path)[0]), 2)
        self.assertFalse(self.cfg_dir.exists())

    def test_without_system_profile_warns(self):
        os.unlink(self.prefix / "share/enlightenment/data/config")
        (self.prefix / "share/enlightenment/data/config").mkdir()
        res = self.ok()
        self.assertIn("no e.cfg", res.stderr)

    # ------------------------------------------------------------- shelf
    def shelf_gadgets(self):
        cfg = self.ecfg().split("\n")
        out = []
        for i, l in enumerate(cfg):
            if l.strip() == 'group "E_Config_Gadcon" struct {':
                depth, j, names = 0, i, []
                while True:
                    depth += cfg[j].count("{") - cfg[j].count("}")
                    m = re.match(r'\s{20}value "name" string: "([^"]+)";', cfg[j])
                    if m:
                        names.append(m.group(1))
                    if depth == 0:
                        break
                    j += 1
                if any(cfg[k].strip() == 'value "name" string: "shelf";' and cfg[k].startswith(" " * 12 + "value")
                       for k in range(i, j + 1)):
                    out.append(names)
        return out

    def test_default_shelf_is_minimal(self):
        self.ok()
        shelves = self.shelf_gadgets()
        self.assertTrue(shelves)
        for names in shelves:
            self.assertEqual(names, ["start", "tasks", "xkbswitch"])  # left to right
        seqs = re.findall(r'value "state_info\.seq" int: (\d+);', self.ecfg())
        self.assertIn("3", seqs)

    def test_battery_kept_when_present(self):
        bat = self.td / "power_supply" / "BAT0"
        bat.mkdir(parents=True)
        (bat / "type").write_text("Battery\n")
        self.ok()
        for names in self.shelf_gadgets():
            self.assertEqual(names, ["start", "tasks", "xkbswitch", "battery"])

    def test_custom_and_all_shelf_gadgets(self):
        self.ok(SHELF_GADGETS="all")
        full = self.shelf_gadgets()
        self.assertIn("pager", full[0])
        self.ok(SHELF_GADGETS="clock tasks")
        for names in self.shelf_gadgets():
            self.assertEqual(names, ["clock", "tasks"])
        self.assertIn('"clock.desk"', self.ecfg())  # the desktop clock is not a shelf gadget

    def layouts(self):
        m = re.search(r'group "xkb\.used_layouts" list \{\n(.*?)\n    \}', self.ecfg(), re.S)
        return re.findall(r'value "name" string: "([^"]*)";\s*value "model" string: "([^"]*)";\s*'
                          r'value "variant" string: "([^"]*)";', m.group(1)) if m else []

    def test_default_keyboard_layouts_dk_jp_us(self):
        self.ok()
        names = [l[0] for l in self.layouts()]
        self.assertEqual(names, ["dk", "jp", "us"])
        self.assertEqual({l[1] for l in self.layouts()}, {"default"})  # model kept from the profile

    def test_custom_keyboard_layout_variants(self):
        self.ok(KEYBOARD_LAYOUTS="us(intl) jp")
        self.assertEqual([(l[0], l[2]) for l in self.layouts()], [("us", "intl"), ("jp", "basic")])

    def test_keep_keyboard_layouts(self):
        self.ok(KEYBOARD_LAYOUTS="us")
        self.ok(KEYBOARD_LAYOUTS="keep")
        self.assertEqual([l[0] for l in self.layouts()], ["us"])

    def fake_fcitx5(self):
        for b in ("fcitx5", "fcitx5-remote"):
            (self.bin / b).write_text("#!/bin/sh\n")
            (self.bin / b).chmod(0o755)

    def test_fcitx5_profile_mozc_with_jp_keyboard(self):
        self.fake_fcitx5()
        self.ok()
        prof = (self.home / ".config/fcitx5/profile").read_text()
        self.assertEqual(re.findall(r"^Name=(.*)$", prof, re.M), ["Default", "keyboard-jp", "mozc"])
        self.assertIn("DefaultIM=mozc", prof)
        self.assertIn("ActiveByDefault=True", (self.home / ".config/fcitx5/config").read_text())
        self.assertFalse((self.home / ".e/e/applications/startup/.order").exists())
        self.assertIn("Hidden=true", (self.home / ".config/autostart/org.fcitx.Fcitx5.desktop").read_text())

    def test_old_fcitx5_autostart_removed(self):
        self.fake_fcitx5()
        order = self.home / ".e/e/applications/startup/.order"
        order.parent.mkdir(parents=True)
        order.write_text("mine.desktop\norg.fcitx.Fcitx5.desktop\n")
        self.ok()
        self.assertEqual(order.read_text(), "mine.desktop\n")

    def test_no_fcitx5_only_warns(self):
        res = self.ok()
        self.assertIn("fcitx5", res.stderr)
        self.assertFalse((self.home / ".config/fcitx5").exists())

    def test_no_japanese_layout_no_input_method(self):
        self.fake_fcitx5()
        self.ok(KEYBOARD_LAYOUTS="dk us")
        self.assertFalse((self.home / ".config/fcitx5").exists())

    def test_invalid_keyboard_layouts_rejected(self):
        for bad in ("DK", "dk dk", "dk;rm", "de(", " "):
            with self.subTest(bad=bad):
                res = self.run_sit(KEYBOARD_LAYOUTS=bad)
                if bad.strip():
                    self.assertEqual(res.returncode, 2, res.stderr)
                    self.assertEqual(self.snapshot(), {})

    def test_invalid_shelf_gadgets_rejected(self):
        for bad in ("Start", "tasks;rm", "../x"):
            with self.subTest(bad=bad):
                res = self.run_sit(SHELF_GADGETS=bad)
                self.assertEqual(res.returncode, 2)
                self.assertIn("SHELF_GADGETS", res.stderr)
                self.assertEqual(self.snapshot(), {})

    # ------------------------------------------------------------- theme
    def palette_colors(self):
        text = self.decode(self.home / ".elementary/colors/solarized-light.pal", key="palette")
        return {m.group(1): "%02x%02x%02x" % tuple(int(x) for x in m.group(2, 3, 4)) for m in re.finditer(
            r'"name" string: "([^"]+)";\s*value "r" uchar: (\d+);\s*value "g" uchar: (\d+);\s*value "b" uchar: (\d+);', text)}

    def test_solarized_palette_selected(self):
        if not (self.prefix / "share/elementary/colors/light.pal").is_file():
            self.skipTest("no elementary light.pal installed")
        self.ok()
        base = self.decode(self.home / ".elementary/config/standard/base.cfg")
        self.assertEqual(base.count('value "palette" string: "solarized-light";'), 1)
        colors = self.palette_colors()
        self.assertGreater(len(colors), 50)
        self.assertEqual(colors[":selected"], "268bd2")       # Solarized blue
        self.assertEqual(colors[":bg-light"], "fdf6e3")       # base3
        for name, c in colors.items():                        # no neutral greys left
            r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
            if max(r, g, b) - min(r, g, b) < 4 and c not in ("000000", "ffffff"):
                self.fail(f"{name} is still grey: {c}")

    def test_solarized_wallpaper(self):
        if not shutil.which("edje_cc") and not (REAL_PREFIX / "bin/edje_cc").exists():
            self.skipTest("no edje_cc")
        os.symlink(shutil.which("edje_cc") or REAL_PREFIX / "bin/edje_cc", self.bin / "edje_cc")
        self.ok()
        edj = self.home / ".e/e/backgrounds/solarized-light.edj"
        self.assertTrue(edj.is_file())
        self.assertIn(f'value "desktop_default_background" string: "{edj}";', self.ecfg())
        first = self.snapshot()
        self.ok()
        self.assertEqual(self.snapshot(), first)

    def test_without_edje_cc_wallpaper_skipped(self):
        res = self.ok()
        self.assertIn("edje_cc not found", res.stderr)
        self.assertNotIn("desktop_default_background", self.ecfg())

    def test_saved_terminology_config_gets_solarized_scheme(self):
        tcfg = self.home / ".config/terminology/config/standard/base.cfg"
        tcfg.parent.mkdir(parents=True)
        self.encode(tcfg, 'group "Config" struct {\n    value "font.size" int: 10;\n'
                          '    value "color_scheme_name" string: "Default";\n}\n')
        self.ok()
        self.assertIn('value "color_scheme_name" string: "Solarized Light";', self.decode(tcfg))
        self.ok(THEME="none")
        self.assertIn('value "color_scheme_name" string: "Solarized Light";', self.decode(tcfg))

    def test_theme_none_leaves_colours_alone(self):
        self.ok(THEME="none")
        self.assertFalse((self.home / ".elementary").exists())

    def test_invalid_theme_rejected(self):
        res = self.run_sit(THEME="dark")
        self.assertEqual(res.returncode, 2)
        self.assertIn("THEME", res.stderr)
        self.assertEqual(self.snapshot(), {})

    def test_user_palette_choice_overwritten_only_when_themed(self):
        self.ok()
        cfg = self.home / ".elementary/config/standard/base.cfg"
        self.encode(cfg, self.decode(cfg).replace('"solarized-light"', '"default"'))
        self.ok(THEME="none")
        self.assertIn('value "palette" string: "default";', self.decode(cfg))
        self.ok()
        self.assertIn('value "palette" string: "solarized-light";', self.decode(cfg))

    # ------------------------------------------------------------- terminals
    def test_terminology_saved_font_size_updated(self):
        tcfg = self.home / ".config/terminology/config/standard/base.cfg"
        tcfg.parent.mkdir(parents=True)
        self.encode(tcfg, 'group "Config" struct {\n    value "font.size" int: 10;\n    value "font.name" string: "nexus.pcf";\n}\n')
        self.ok(TERM_FONT_SIZE=20)
        text = self.decode(tcfg)
        self.assertIn('value "font.size" int: 20;', text)
        self.assertIn('value "font.name" string: "nexus.pcf";', text)

    def test_no_terminology_config_is_not_created(self):
        self.ok()
        self.assertFalse((self.home / ".config/terminology").exists())


if __name__ == "__main__":
    unittest.main(verbosity=1)
