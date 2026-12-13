---
name: sit-change
description: Rules for changing rinzai's sit.py (desktop setup: menus, launcher bar, clock, readability, theme). Use whenever editing sit.py or adding a sit.py option, and when its tests in tests/test_sit.py fail.
---

# Changing sit.py

`sit.py` configures a user's Enlightenment session. Users run it repeatedly, on
Arch and Ubuntu/Debian, against configs they may also edit by hand. It must stay
shareable from the rinzai repo alone: no references to other repos or to
dotfiles; copy any values (colours, fonts) into rinzai.

## Invariants

1. **Validate first.** Every tunable (env var) is read and validated in
   `Settings` before anything is written. A bad value exits 2 with
   `Invalid NAME='value' (expected ...)` and leaves no files behind. Integers
   use `Settings.int_in` (no leading zeros, inclusive range).
2. **Idempotent.** A second run with the same settings changes no file (byte for
   byte). When editing eet configs, only rewrite a value that differs (`setnum`
   compares numerically; eet prints doubles as `1.0000...`), and `recode` only
   re-encodes when the decoded text changed.
3. **Atomic writes.** Use `atomic_write` (temp file in the target dir, then
   `os.replace`). No temp files left behind on success or failure.
4. **Respect the user's files.** Edit only a managed block or the specific keys;
   keep everything else. Edit *through* symlinks (`os.path.realpath`), never replace
   them, because dotfiles checkouts are often symlinked.
5. **Fail clearly, early.** Missing required apps exit 1 with an install hint
   before anything is written. Missing optional tools (`eet`, a profile) print a
   `warning:` and skip that part only.
6. **Menu XML is escaped**: pass paths and IDs through `xml_escape`.
7. **Standard library only**, Python 3 as shipped by Arch and Ubuntu LTS; external
   tools only via `subprocess` (`eet`, `sudo`, the package manager).

## Gotchas seen here

- Desktop IDs differ per packaging: distro, snap (`firefox_firefox.desktop`),
  flatpak (`org.mozilla.firefox.desktop`). Handle all of them.
- E config files are eet: `recode(cfg, transform)` decodes the `config` key
  with `eet -d`, runs a text transform and encodes back with `eet -e ... 1`.
  Transforms work on brace blocks (`blocks()`, `braces()`). `profile.cfg` is a
  raw string (`eet -x` / `-i`), not a data descriptor.
- eet's text dump may order struct members differently after a re-encode;
  compare semantically (sorted or normalized), not by line order.
- The bash version of this script (sit.sh) hit bash 5.2's `&` in
  `${x//a/b}` and octal `0125`; don't reintroduce shell for string work.

## Tests: every change comes with them

`tests/test_sit.py` runs sit.py in a throwaway HOME (its path contains
`& < >` and spaces) with fake desktop entries, a fake SYSTEM_PREFIX and a
restricted PATH (no real sudo/pacman/apt-get). For a new option or behaviour,
add tests for:

- the default, a custom value, and both boundary values;
- invalid values (exit 2, snapshot of HOME stays empty);
- a rerun changes nothing (`test_second_run_changes_nothing` must stay green);
- switching a value and back;
- the tool or file being absent (warning, rest still configured);
- user content around the managed part being preserved.

Run `python3 tests/test_sit.py` (seconds). Then, for changes visible in the
session, the VM suite (see the vm-test skill); `test_sit_menu_config` checks
the result in a real guest. Update the README's "Menu & Readability" section
for any new option.
