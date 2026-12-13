---
name: vm-test
description: Run, iterate on and triage rinzai's Wayland VM test suite (tests/run_wayland_vm.py). Use when running the VM/UI tests, when a VM run fails, or before claiming an Enlightenment/EFL/Terminology/sit.py change works in a real session.
---

# Running and triaging the rinzai VM tests

The VM test boots a cloud image under QEMU/KVM, builds the exact local EFL,
Enlightenment and Terminology commits inside the guest, auto-logs user `e`
into a real Wayland session on tty1 and drives it from the host over QMP.

## Before a run

1. `./setup_deps.py --check`: QEMU, ssh/scp/ssh-keygen, git, python3 and a
   writable `/dev/kvm` are present. If not, the user runs `! ./setup_deps.py`
   (it needs sudo; never try to sudo yourself).
2. Run the cheap suites first; they catch most mistakes in seconds:
   `python3 tests/test_sit.py`, `python3 tests/test_harness_unit.py`,
   `python3 tests/test_wayland_build.py`.
3. Commit (or set `ALLOW_DIRTY=1`): the guest builds the checked-out commits of
   `sources/{efl,enlightenment,terminology}`.

## Running

```sh
python3 tests/run_wayland_vm.py                  # guest = host distro (arch on Arch)
DISTRO=ubuntu python3 tests/run_wayland_vm.py    # Ubuntu guest (default release: resolute)
REBUILD=1 ...    # fresh disk (about 10 min); otherwise reuse it (about 2 min)
KEEP_VM=1 ...    # leave the VM up; rerun only the UI suite with
                 #   python3 -m pytest -p uitest.pytest_plugin tests/ui --qmp .vm/qmp.sock --ssh-port 2222 --ssh-user e --ssh-key .vm/id_ed25519 --keymap dk --artifacts .vm/artifacts
GDM=1 REBUILD=1 ... # GDM stale-cursor check only
```

A run takes 2–10 minutes: start it unattended, write its output to a log file and
wait for it rather than polling. Only one run per VM dir at a time (`.lock`).

## Triage, in this order

1. The last lines of the run log say which phase failed: download, boot,
   cloud-init, provisioning (guest build) or the UI tests.
2. **Provisioning**: `.vm/artifacts/provision.log`. Search for `ERROR`,
   `Dependency .* not found`, `ninja: build stopped`.
3. **UI test**: `FAIL-<test>.png` in the artifacts dir shows the screen at failure;
   the before/after `.ppm` shots for the test show what changed. In the guest
   (`KEEP_VM=1`, `ssh -i .vm/id_ed25519 -p 2222 e@127.0.0.1`): `~/.e-log.log`,
   `~/wayland.log`, `~/.e-crashdump.txt`.
4. **Boot/early**: `.vm/serial.log`.

## Known traps (fixed in the harness, but recognise them)

- **Guest too old for EFL**: EFL needs PipeWire >= 1.4. Ubuntu noble ships 1.0.5.
  The default Ubuntu guest is `resolute`; override with `UBUNTU_CODENAME` only
  for releases that are at least that new.
- **Root-owned VM dir** (`.vm-arch`, `.vm`) from an earlier sudo run: the harness
  stops with a `chown` hint. The user has to run that themselves.
- **Stale disk backing file** (a disk made in a container, or for another release):
  the harness recreates the overlay disk automatically.
- **Killed VM mid-build** leaves empty object files; the harness shuts down cleanly
  and the build purges empty outputs. Never kill qemu with -9 during provisioning.
- **Display size**: E picks the largest mode; the VM is capped at 1280x800 so
  clicks land where intended. Keep `SCREEN` consistent with tests' coordinates.

## Lessons (moved from the README)

- E's `standard` profile hard-codes English and a US keyboard, overriding
  `LANG`/`XKB_DEFAULT_LAYOUT`; provisioning rewrites the profile to Danish.
- setuid helpers (`enlightenment_system` etc.) must stay root-owned, or an
  error dialog appears at login.
- `GDM=1 REBUILD=1` runs only the GDM stale-hardware-cursor check.

## Reporting

Report which phase failed, the exact error line, and the artifact paths. A run
that was not started or did not finish is "not verified"; never call it a pass.
When a failure teaches something general, add it to "Lessons the tests taught us"
in README.md.
