# rinzai

*Rinzai is the Zen school of sudden enlightenment. This repo is the build
variety.*

Rinzai builds the [Enlightenment](https://www.enlightenment.org) desktop and
its EFL toolkit from Git on Ubuntu/Debian and Arch Linux, with Wayland enabled. Enlightenment is
fetched from the [`rinzai`](https://github.com/jacobandresen/enlightenment/tree/rinzai)
branch of the personal fork (carrying local fixes such as removing the `wl_drm`
Wayland watermark, dropping the 10-second Wayland startup pause, and honoring
XDG user `applications.menu`), and EFL is fetched from the
[`rinzai`](https://github.com/jacobandresen/efl/tree/rinzai) branch (carrying
the `ecore_drm2` hardware-cursor and atomic-flip concurrency fixes). The
[Terminology](https://github.com/jacobandresen/terminology/tree/rinzai)
terminal is built from its own `rinzai` branch against that EFL. A VM test
then logs into a real Wayland session and drives it like a person would.

| The restricted app menu | Vim saves `Hello world` | Danish keyboard: `æøå ÆØÅ` |
|---|---|---|
| ![Desktop menu with Terminology](docs/screenshots/menu-open.png) | ![Vim editing helloworld.txt](docs/screenshots/vim-helloworld.png) | ![Vim with Danish characters](docs/screenshots/vim-dansk.png) |

<sub>Unedited screenshots captured by the automated test. Note the Danish
flag in the shelf and no Wayland watermark in the corner.</sub>

## Quick start

```sh
./build-enlightenment.sh          # apt/pacman deps + fetch + build + Xvfb smoke test
./sit.sh                          # keep only Terminology, kitty and Chromium in E's app menu
./tests/test-wayland-build.sh     # static checks: Wayland/DRM enabled, setuid helpers, translations
./tests/run-wayland-vm.sh         # the real thing: Wayland session in a VM + UI tests
```

Everything lands in `sources/`, `build/` and `install/` inside this folder.
Your desktop is left untouched. Re-runs are incremental. Use `--no-deps`,
`--no-fetch`, `--no-test` and `--enlightenment-only` to skip steps. You need
`sudo`, because apt and `meson install` run as root.

Module fixes live as commits on the `rinzai` branches of
`jacobandresen/enlightenment`, `jacobandresen/efl` and
`jacobandresen/terminology`. For Enlightenment: edit in `sources/enlightenment`, rebuild with `--no-deps --no-fetch
--no-test --enlightenment-only`, commit, and test with `./tests/run-wayland-vm.sh`.

### Menu

Run `./sit.sh` as the session user. It:

- limits the application menu to Terminology, kitty and Chromium (installing
  kitty if missing); Settings, Logout and Shutdown stay in the main menu,
- removes Firefox from the shelf's launcher bar,
- puts an analog clock in the top-right corner of the desktop
  (`CLOCK_SECONDS=1` adds the second hand; off by default to keep the VM
  tests' screenshot diffs stable).

Menus and the launcher bar update live; the clock needs a fresh login.

### Install it for real

When the build succeeds, the script asks whether to install Enlightenment on
your machine. You can also say so up front:

```sh
./build-enlightenment.sh --no-deps --no-fetch --no-test --install
```

This builds a second copy into `/opt/enlightenment` (override with
`SYSTEM_PREFIX`), with its own library path baked in. It then adds
*Enlightenment (Wayland) [/opt/enlightenment]* to the login screen.
To remove it: `sudo rm -rf /opt/enlightenment /usr/local/share/{wayland-sessions,xsessions}/rinzai-enlightenment*.desktop`.

## The VM test

Under Wayland, Enlightenment *is* the compositor: it needs DRM/KMS, input
devices and a logind seat, which neither Xvfb nor a container provides.
`run-wayland-vm.sh`:

- Downloads the official cloud image for your Ubuntu release (or Arch with
  `DISTRO=arch`) and verifies its checksum.
- Builds your exact EFL, Enlightenment and Terminology commits inside the guest, using the
  same build script.
- Configures `da_DK.UTF-8` and the `dk` keyboard layout, then auto-logs a user
  into Enlightenment on tty1. This is a real seat with real DRM, nothing nested.
- Types and clicks from the *host* through QEMU's virtual keyboard and tablet
  (QMP). No helper runs inside the guest. It checks results over SSH and with
  screenshots.

All thirteen UI tests must pass:

1. The compositor runs on Wayland: `wayland-0` socket, no `DISPLAY`, DRM held, active seat
2. Danish locale and keyboard are configured, including in Enlightenment's own config
3. `sit.sh` configures the menu with the rinzai Terminology build, kitty and a visible Chromium desktop entry, and the desktop clock
4. The desktop menu opens and closes
5. Updating `favorite.menu` and rerunning `sit.sh` live-reloads the menu without restart
6. The menu launches Chromium and Ctrl+Alt+X closes it
7. The menu launches the rinzai Terminology (`/opt/enlightenment/bin/terminology`) with a Danish shell
8. Vim, running inside that Terminology, writes exactly `Hello world` to `helloworld.txt`
9. `æøå ÆØÅ` types correctly; a US keymap fails this
10. Ctrl+Alt+N maximizes/restores the window and Ctrl+Alt+Right/Left switches virtual desktops
11. `exit` closes the console
12. Ctrl+Alt+X closes a window
13. The compositor never restarted and logged no crashes or Enlightenment errors

Options: `KEEP_VM=1` leaves the VM running so you can log in.
`REBUILD=1` starts from a fresh disk. `SCREEN`, `VM_CPUS` and `VM_MEMORY`
are also available. Logs and screenshots go to `.vm/artifacts/`. A run takes
about 2 minutes, or about 10 minutes when it rebuilds from scratch.

To reproduce the stale hardware-cursor transition from a graphical login
manager, run `GDM=1 REBUILD=1 tests/run-wayland-vm.sh`. The guest installs GDM,
boots to its login screen, logs user `e` into Enlightenment through it, and
checks that the login cursor is cleared after the DRM handoff. This focused
mode stops after the cursor check; the normal tty mode runs the full UI suite.

## Lessons the tests taught us

- Enlightenment's `standard` profile hard-codes **English and a US keyboard**.
  These override `LANG` and `XKB_DEFAULT_LAYOUT`, so the profile has to be
  configured Danish.
- Enlightenment picks the **largest** display mode. The VM display is capped
  at 1280x800 so that clicks land where intended.
- **Killing a VM** mid-build leaves empty object files that Ninja treats as up
  to date. The harness shuts the VM down cleanly, and the build purges empty
  outputs.
- **setuid helpers** must stay root-owned. Otherwise an error dialog appears
  at login.

## Layout

```
build-enlightenment.sh      build EFL, Enlightenment and Terminology (Wayland on)
sit.sh                      desktop setup: app menu, launcher bar, clock
tests/test-wayland-build.sh static build checks
tests/run-wayland-vm.sh     VM orchestrator (host)
tests/wayland-ui-tests.sh   UI test suite (host -> QMP/SSH)
tests/vm/provision.sh       guest setup: build, Danish locale/keymap, autologin
tests/vm/qmp.py             QMP keyboard/mouse/screenshot helper
tests/vm/cursor-test.py     GDM stale-cursor check
```

Upstream: [Enlightenment](https://github.com/Enlightenment/enlightenment) ·
[EFL](https://github.com/Enlightenment/efl) ·
[build guide](https://www.enlightenment.org/docs/distros/start)
