---
name: uitest-author
description: How to write and change UI tests on rinzai's generic uitest/ library (QEMU guest driven over QMP + SSH, pytest). Use when adding a UI test under tests/ui, changing uitest/, or adding security checks on top of it.
---

# Writing UI tests with uitest

## The boundary (do not cross it)

- `uitest/` is generic: QMP input/screendump, keymaps, screenshots and diffs,
  SSH guest commands, waits, NoCloud seed, pytest fixtures. It must not know
  about Enlightenment, menus, Terminology, the user `e`, paths under /opt or
  rinzai. A grep for `enlightenment|terminology|rinzai|/home/e` in uitest/ must
  stay empty.
- rinzai knowledge lives in `tests/rinzai_ui.py` (RinzaiDesktop helpers) and
  `tests/ui/` (conftest + tests).

## Adding a desktop test

1. Add `def test_<what>(d):` to `tests/ui/test_desktop.py` in the order it
   should run; mark `@pytest.mark.requires("test_<earlier>")` when it needs an
   earlier test's state (a skipped dependency still fails the run).
2. Act through the keyboard/mouse only (`d.qmp_call(lambda q: q.click(...))`,
   `q.type`, `q.combo`) and assert through the guest (`d.guest_ok`) and the
   screen (`d.wait_screen_change/restore`). Never sleep for a result you can
   wait for.
3. Leave the desktop as you found it (close what you open); a failure is
   cleaned up by `RinzaiDesktop.reset`, which closes Terminology and Chromium
   — extend it if your test starts something else.
4. Run against a kept VM (`KEEP_VM=1`, see the vm-test skill), then the full
   run must stay N/N.

## Changing uitest/

- Standard library only (Pillow optional). Keep the pytest plugin's options
  mirrored by `UITEST_*` variables; a missing option skips, never errors.
- Every change gets a VM-free test in `tests/test_uitest.py` (fake QMP server,
  fake ssh, pytester for plugin behaviour): `python3 -m pytest tests/test_uitest.py`.

## Security checks (planned: uitest.security)

Generic probes that take a Guest/QMP and report findings, never rinzai
assumptions: listening sockets, setuid files outside an allowlist,
world-writable paths, input fuzzing through the keymap. rinzai's allowlists
go in tests/ui, not in the library.
