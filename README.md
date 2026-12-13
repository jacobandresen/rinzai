# rinzai

Builds the [Enlightenment](https://www.enlightenment.org) Wayland desktop,
EFL, Terminology, Firefox and the Tagaini Jisho Japanese dictionary from the
`rinzai` branches of
[enlightenment](https://github.com/jacobandresen/enlightenment/tree/rinzai),
[efl](https://github.com/jacobandresen/efl/tree/rinzai),
[terminology](https://github.com/jacobandresen/terminology/tree/rinzai),
[firefox](https://github.com/jacobandresen/firefox) (minimal, Wayland only) and
[tagainijisho](https://github.com/jacobandresen/tagainijisho/tree/rinzai),
sets up a calm, readable Solarized Light desktop, and tests it in a real
Wayland session in a VM. Arch Linux and Ubuntu/Debian; Python 3, standard
library only.

![rinzai desktop](docs/screenshots/desktop.png)

## Use

```sh
./setup_deps.py                   # test tools (QEMU, KVM, ssh, git, eet); --check only reports
./build_enlightenment.py          # deps, fetch, build into ./install, Xvfb smoke test
./build_enlightenment.py --no-deps --no-fetch --no-test --install   # also install to /opt/enlightenment
./build_firefox.py build          # minimal Firefox (hours); then, as root: ./build_firefox.py install build/firefox/dist/firefox-*.tar.xz
./sit.py                          # configure your Enlightenment session (below)
```

## sit.py

Run as the session user; safe to rerun. Bad values exit 2 before anything is
written.

| Setting | Default | Effect |
|---|---|---|
| `THEME` | `solarized-light` | palette, base3 wallpaper, Terminology scheme; `none` keeps yours |
| `SHELF_GADGETS` | `start tasks xkbswitch` (+`battery` if present) | shelf gadgets, left to right; `all` keeps E's shelf |
| `UI_SCALE` | `auto` | DPI scaling, or a factor like `2.0` |
| `TEXT_SCALE` | `125` | UI font size, percent |
| `CURSOR_SIZE` / `SHELF_SIZE` | `44` / `48` | pixels |
| `TERM_FONT_SIZE` | `14` | Terminology, pt |
| `KEYBOARD_LAYOUTS` | `dk jp us` | layouts in the shelf flag's menu, first is default; `name(variant)`; `keep`. `jp` types Japanese with fcitx5 + Mozc, which E runs only while jp is picked |
| `PRINT_SERVER` | `remove` | purges the cups snap (it serves IPP on all interfaces); `keep` leaves it |
| `CLOCK_SECONDS` | `0` | `1` adds a second hand to the desktop clock |

It also limits the app menu to Terminology, Firefox (rinzai's minimal fork) and Tagaini Jisho (Japanese dictionary).

## Tests

```sh
python3 tests/test_sit.py           # sit.py in a throwaway HOME
python3 tests/test_harness_unit.py  # VM harness units
python3 -m pytest tests/test_uitest.py  # uitest/: the generic QEMU UI-testing library
python3 tests/test_wayland_build.py # static build checks
python3 -m pytest tests/test_firefox_build.py  # Firefox package hardening (PIE, RELRO, no X11, no telemetry helpers)
python3 tests/run_wayland_vm.py     # VM: real Wayland session, pytest UI and security tests (tests/ui) over QMP
```

The VM test builds your checked-out commits in an Ubuntu (`DISTRO=ubuntu`) or
Arch (`DISTRO=arch`) guest (default: the host's distro), logs into Enlightenment with a Danish locale and
keyboard, and drives it with QEMU's virtual keyboard and mouse. `KEEP_VM=1`
keeps it running, `REBUILD=1` starts fresh; artifacts go to `.vm/artifacts/`.
