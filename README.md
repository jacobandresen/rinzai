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
the `ecore_drm2` hardware-cursor and atomic-flip concurrency fixes). It then
**proves the result works**: it boots a VM running your Ubuntu release, logs
into a real Wayland session and drives it like a person would.

| The menu offers Terminology and Chromium | Vim saves `Hello world` | Danish keyboard: `æøå ÆØÅ` |
|---|---|---|
| ![Desktop menu with Terminology](docs/screenshots/menu-open.png) | ![Vim editing helloworld.txt](docs/screenshots/vim-helloworld.png) | ![Vim with Danish characters](docs/screenshots/vim-dansk.png) |

<sub>Unedited screenshots captured by the automated test. Note the Danish
flag in the shelf and no Wayland watermark in the corner.</sub>

## Quick start

```sh
./build-enlightenment.sh          # apt/pacman deps + fetch + build + Xvfb smoke test
./sit.sh                          # keep only Terminology and Chromium in E's app menu
./tests/test-wayland-build.sh     # static checks: Wayland/DRM enabled, setuid helpers, translations
./tests/run-wayland-vm.sh         # the real thing: Wayland session in a VM + UI tests
```

Everything lands in `sources/`, `build/` and `install/` inside this folder.
Your desktop is left untouched. Re-runs are incremental. Use `--no-deps`,
`--no-fetch`, `--no-test` and `--enlightenment-only` to skip steps. You need
`sudo`, because apt and `meson install` run as root.

Module fixes live as commits on `jacobandresen/enlightenment`'s `rinzai`
branch: edit in `sources/enlightenment`, rebuild with `--no-deps --no-fetch
--no-test --enlightenment-only`, commit, and test with `./tests/run-wayland-vm.sh`.

### Menu

Run `./sit.sh` as the session user to limit Enlightenment's application menu
to Terminology and Chromium. Settings, Logout, and Shutdown remain available
in Enlightenment's main menu. Enlightenment live-reloads the menus on change.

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

## Why a VM?

Under Wayland, Enlightenment *is* the compositor. It needs DRM/KMS, input
devices and a logind seat, and neither Xvfb nor a container provides those.
The approaches considered:

| | Native Meson build ⭐ | Container | VM |
|---|---|---|---|
| Speed | fastest, incremental | medium | slowest |
| Host impact | `-dev` packages | none | none |
| Proves Wayland works | no | no | **yes** |

The recommendation combines them: build natively for fast iteration, then
verify in a VM.

## The VM test

`run-wayland-vm.sh` does the following:

- Downloads the official cloud image for **your** Ubuntu release and verifies
  its checksum. It fails if the guest's version differs from yours.
- Builds your exact EFL and Enlightenment commits inside the guest, using the
  same build script.
- Configures `da_DK.UTF-8` and the `dk` keyboard layout, then auto-logs a user
  into Enlightenment on tty1. This is a real seat with real DRM, nothing nested.
- Types and clicks from the *host* through QEMU's virtual keyboard and tablet
  (QMP). No helper runs inside the guest. It checks results over SSH and with
  screenshots.

All thirteen UI tests must pass:

1. The compositor runs on Wayland: `wayland-0` socket, no `DISPLAY`, DRM held, active seat
2. Danish locale and keyboard are configured, including in Enlightenment's own config
3. `sit.sh` configures the menu with Terminology and a visible Chromium desktop entry
4. The desktop menu opens and closes
5. Updating `favorite.menu` and rerunning `sit.sh` live-reloads the menu without restart
6. The menu launches Chromium and Ctrl+Alt+X closes it
7. The menu launches a console with a Danish shell
8. Vim writes exactly `Hello world` to `helloworld.txt`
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
build-enlightenment.sh      build EFL + Enlightenment (Wayland on)
tests/test-wayland-build.sh static build checks
tests/run-wayland-vm.sh     VM orchestrator (host)
tests/wayland-ui-tests.sh   UI test suite (host -> QMP/SSH)
tests/vm/provision.sh       guest setup: build, Danish locale/keymap, autologin
tests/vm/qmp.py             QMP keyboard/mouse/screenshot helper
```

Upstream: [Enlightenment](https://github.com/Enlightenment/enlightenment) ·
[EFL](https://github.com/Enlightenment/efl) ·
[build guide](https://www.enlightenment.org/docs/distros/start)
