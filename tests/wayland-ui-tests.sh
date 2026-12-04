#!/usr/bin/env bash
# UI tests for an Enlightenment Wayland session running in the test VM.
# Normally invoked by tests/run-wayland-vm.sh; can be rerun against a VM left
# running with KEEP_VM=1:  VM_DIR=.vm SSH_PORT=2222 tests/wayland-ui-tests.sh
#
# Input goes through QEMU's virtual keyboard/tablet (tests/vm/qmp.py), so key
# presses are physical scancodes interpreted by the compositor's keymap.
set -Euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
VM_DIR="${VM_DIR:-$ROOT/.vm}"
SSH_PORT="${SSH_PORT:-2222}"
QMP_SOCK="${QMP_SOCK:-$VM_DIR/qmp.sock}"
ARTIFACTS="${ARTIFACTS:-$VM_DIR/artifacts}"
QMP="$ROOT/tests/vm/qmp.py"
GUEST_HOME=/home/e
RUNTIME_DIR=/run/user/1000
# Where provision.sh installs the rinzai builds (EFL, Enlightenment, Terminology).
PREFIX=/opt/enlightenment
SCREEN="${SCREEN:-1280x800}"

mkdir -p "$ARTIFACTS"
[[ -S "$QMP_SOCK" ]] || { echo "QMP socket $QMP_SOCK not found; is the VM running?" >&2; exit 2; }

guest() {
  ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR \
    -o BatchMode=yes -o ConnectTimeout=5 -i "$VM_DIR/id_ed25519" -p "$SSH_PORT" e@127.0.0.1 "$@"
}
qmp() { python3 "$QMP" "$QMP_SOCK" "$@"; }
shot() { qmp screendump "$ARTIFACTS/$1.ppm"; }
screen_diff() { python3 "$QMP" - diff "$ARTIFACTS/$1.ppm" "$ARTIFACTS/$2.ppm"; }
# float comparison: gt A B
gt() { python3 -c 'import sys; sys.exit(0 if float(sys.argv[1]) > float(sys.argv[2]) else 1)' "$1" "$2"; }

die() {
  echo "    assertion failed: $*" >&2
  return 1
}

# wait_for TIMEOUT DESCRIPTION COMMAND... (polls until COMMAND succeeds)
wait_for() {
  local timeout="$1" desc="$2" deadline
  shift 2
  deadline=$((SECONDS + timeout))
  until "$@" >/dev/null 2>&1; do
    ((SECONDS < deadline)) || die "timed out after ${timeout}s waiting for: $desc"  || return 1
    sleep 0.5
  done
}

# wait_screen_change TIMEOUT BASE NAME MIN_FRACTION: poll screenshots until
# NAME differs from BASE by more than MIN_FRACTION of the pixels.
wait_screen_change() {
  local timeout="$1" base="$2" name="$3" min="$4" deadline d
  deadline=$((SECONDS + timeout))
  while :; do
    shot "$name"
    d="$(screen_diff "$base" "$name")"
    gt "$d" "$min" && return 0
    ((SECONDS < deadline)) || die "screen did not change (diff $d <= $min) within ${timeout}s" || return 1
    sleep 0.5
  done
}

# wait_screen_restore TIMEOUT BASE NAME MAX_FRACTION
wait_screen_restore() {
  local timeout="$1" base="$2" name="$3" max="$4" deadline d
  deadline=$((SECONDS + timeout))
  while :; do
    shot "$name"
    d="$(screen_diff "$base" "$name")"
    gt "$max" "$d" && return 0
    ((SECONDS < deadline)) || die "screen did not return to baseline (diff $d >= $max) within ${timeout}s" || return 1
    sleep 0.5
  done
}

e_pid() { guest 'pgrep -u e -x enlightenment | head -n1'; }
term_pid() { guest 'pgrep -u e -x terminology | head -n1'; }
no_terminal() { guest '! pgrep -u e -x terminology'; }
has_terminal() { guest 'pgrep -u e -x terminology'; }
no_chromium() { guest '! pgrep -u e -x "chrome|chromium"'; }
has_chromium() { guest 'pgrep -u e -x "chrome|chromium"'; }
# The terminal must be the rinzai Terminology build, not a distro package.
rinzai_terminal() { guest "p=\$(pgrep -u e -x terminology | head -n1) && [ \"\$(readlink /proc/\$p/exe)\" = '$PREFIX/bin/terminology' ]"; }
terminal_shell_ready() { guest 'p=$(pgrep -u e -x terminology | head -n1) && pgrep -u e -P "$p" -x bash'; }

test_sit_menu_config() {
  local f menu
  for f in "$GUEST_HOME/.e/e/applications/menu/favorite.menu" "$GUEST_HOME/.config/menus/applications.menu"; do
    menu="$(guest "cat '$f'")" || die "sit.sh did not create $f" || return 1
    [[ "$(grep -c '<Filename>' <<<"$menu")" == 3 ]] \
      || die "$f does not contain exactly three applications" || return 1
    grep -q '<Filename>kitty.desktop</Filename>' <<<"$menu" \
      || die "$f does not contain kitty" || return 1
    grep -q '<Filename>terminology.desktop</Filename>' <<<"$menu" \
      || die "$f does not contain Terminology" || return 1
    grep -Eq '<Filename>(chromium|chromium-browser|chromium_chromium|google-chrome)\.desktop</Filename>' <<<"$menu" \
      || die "$f does not contain Chromium" || return 1
  done
  guest "test -f $PREFIX/share/applications/terminology.desktop" \
    || die "rinzai Terminology desktop entry is missing from $PREFIX" || return 1
  guest "LD_LIBRARY_PATH=$PREFIX/lib/x86_64-linux-gnu:$PREFIX/lib $PREFIX/bin/eet -d ~/.e/e/config/standard/e.cfg config /dev/stdout | grep -q '\"clock.desk\"'" \
    || die "sit.sh did not put the analog clock on the desktop" || return 1
  guest 'command -v kitty && test -f /usr/share/applications/kitty.desktop' \
    || die "kitty is not installed" || return 1
  guest '! test -e /usr/share/applications/terminology.desktop && ! test -e /usr/bin/terminology' \
    || die "a distro Terminology package is installed; the menu could launch it" || return 1
  guest 'for d in /usr/share/applications /var/lib/snapd/desktop/applications ~/.local/share/applications; do
      for f in chromium.desktop chromium_chromium.desktop chromium-browser.desktop google-chrome.desktop; do
        [ -f "$d/$f" ] && ! grep -Eiq "^(NoDisplay|Hidden)[[:space:]]*=[[:space:]]*true[[:space:]]*$" "$d/$f" && exit 0
      done
    done; exit 1' \
    || die "visible Chromium desktop entry is missing" || return 1
}

# Opens the desktop favourites menu (right-click on the background) and
# launches its third entry, the rinzai Terminology. E sorts entries by name
# with strcoll in da_DK: Chromium, kitty, Terminology.
open_terminal_via_menu() {
  local tag="$1"
  shot "$tag-before-menu"
  qmp click 0.5 0.45 right
  wait_screen_change 10 "$tag-before-menu" "$tag-menu-open" 0.002 || return 1
  qmp keys down down down ret
  wait_for 30 "terminology process" has_terminal || return 1
  wait_for 30 "shell inside terminology" terminal_shell_ready || return 1
  wait_screen_change 15 "$tag-before-menu" "$tag-terminal" 0.05 || return 1
  sleep 1
}

# Types a command line into the focused terminal, physical dk keys.
term_type() { qmp type "$1"; }

vim_running() { guest "pgrep -u e -f '^vim $1\$'"; }
# vim_in_rinzai_terminal FILE: vim's process ancestry reaches the rinzai
# Terminology, i.e. Terminology is the terminal driving this vim.
vim_in_rinzai_terminal() {
  guest "p=\$(pgrep -u e -f '^vim $1\$' | head -n1); [ -n \"\$p\" ] || exit 1
    while [ \"\$p\" -gt 1 ]; do
      [ \"\$(readlink /proc/\$p/exe)\" = '$PREFIX/bin/terminology' ] && exit 0
      p=\$(ps -o ppid= -p \$p | tr -d ' ')
    done; exit 1"
}
vim_exited() { guest "! pgrep -u e -f '^vim $1\$' && test ! -e '$(dirname "$1")/.$(basename "$1").swp'"; }

# Edits FILE in vim inside the focused terminal: insert TEXT, save, quit.
vim_write() {
  local file="$1" text="$2" tag
  tag="vim-$(basename "$file" .txt)"
  guest "rm -f '$file' '$(dirname "$file")/.$(basename "$file").swp'"
  shot "$tag-before"
  term_type "vim $file"$'\n'
  wait_for 20 "vim started" vim_running "$file" || return 1
  vim_in_rinzai_terminal "$file" || die "vim is not running inside $PREFIX/bin/terminology" || return 1
  wait_screen_change 15 "$tag-before" "$tag-open" 0.002 || return 1
  sleep 0.5
  qmp keys i
  term_type "$text"
  qmp keys esc
  term_type ":wq"
  sleep 0.5
  shot "$tag"
  qmp keys ret
  wait_for 20 "vim exited cleanly" vim_exited "$file" || return 1
}

# ------------------------------------------------------------------- tests
test_compositor_running() {
  local pid session
  guest "test -S $RUNTIME_DIR/wayland-0" || die "no Wayland socket $RUNTIME_DIR/wayland-0" || return 1
  pid="$(e_pid)"
  [[ -n "$pid" ]] || die "enlightenment is not running" || return 1
  guest "tr '\\0' '\\n' </proc/$pid/environ | grep -qx 'DISPLAY=.*'" \
    && { die "compositor was started with DISPLAY set (X11, not Wayland)"; return 1; }
  guest "ls -l /proc/$pid/fd | grep -q '/dev/dri/card'" \
    || die "enlightenment holds no DRM device (/dev/dri/card*) open" || return 1
  session="$(guest "ps -o lsession= -p $pid | tr -d ' '")"
  [[ "$(guest "loginctl show-session '$session' -p Seat --value")" == seat0 ]] \
    || die "compositor session '$session' is not on seat0" || return 1
  [[ "$(guest "loginctl show-session '$session' -p Active --value")" == yes ]] \
    || die "compositor session '$session' is not active" || return 1
  wait_for 30 "privileged enlightenment_system helper running as root" \
    guest "pgrep -u 0 -f '/enlightenment/utils/enlightenment_system\$' >/dev/null" || return 1
  shot desktop
  (($(python3 "$QMP" - distinct "$ARTIFACTS/desktop.ppm") > 20)) || die "screen output looks blank" || return 1
  # Absolute pointer input is scaled to E's output size; it must match the
  # scanout QEMU captures or every click lands in the wrong place.
  local shot_size e_size
  shot_size="$(sed -n 2p "$ARTIFACTS/desktop.ppm" | tr ' ' x)"
  e_size="$(guest "grep -o 'RRR: result max: [0-9]*x[0-9]*' ~/.e-log.log | tail -1 | cut -d' ' -f4")"
  [[ "$e_size" == "$shot_size" && "$shot_size" == "$SCREEN" ]] \
    || die "compositor output '${e_size:-unknown}', screen $shot_size, expected $SCREEN (wrong GPU/mode?)" || return 1
}

test_danish_locale_and_keyboard_config() {
  local pid
  guest 'grep -qx "LANG=da_DK.UTF-8" /etc/default/locale 2>/dev/null || grep -qx "LANG=da_DK.UTF-8" /etc/locale.conf 2>/dev/null' \
    || die "system LANG is not da_DK.UTF-8" || return 1
  guest 'locale -a | grep -qix "da_DK.utf8"' || die "da_DK.UTF-8 locale not generated" || return 1
  guest 'LC_ALL=da_DK.UTF-8 locale day | grep -q mandag' || die "Danish locale data not active" || return 1
  guest 'grep -qx "XKBLAYOUT=\"dk\"" /etc/default/keyboard 2>/dev/null || grep -qx "KEYMAP=dk" /etc/vconsole.conf 2>/dev/null' \
    || die "console keyboard is not dk" || return 1
  guest 'test -s /opt/enlightenment/share/locale/da/LC_MESSAGES/enlightenment.mo' \
    || die "Enlightenment Danish translation is not installed" || return 1
  pid="$(e_pid)"
  guest "tr '\\0' '\\n' </proc/$pid/environ | grep -qx 'LANG=da_DK.UTF-8'" \
    || die "compositor does not run with LANG=da_DK.UTF-8" || return 1
  # E's own config overrides the environment for both of these, so check the
  # configuration the running compositor actually loaded.
  local cfg
  cfg="$(guest 'LD_LIBRARY_PATH=/opt/enlightenment/lib/x86_64-linux-gnu:/opt/enlightenment/lib /opt/enlightenment/bin/eet \
    -d ~/.e/e/config/standard/e.cfg config /dev/stdout')" || die "cannot decode E's e.cfg" || return 1
  grep -q 'value "language" string: "da_DK.UTF-8";' <<<"$cfg" \
    || die "Enlightenment's configured language is not da_DK.UTF-8" || return 1
  [[ "$(grep -A1 'E_Config_XKB_Layout' <<<"$cfg" | grep -o 'string: "[^"]*"' | head -n1)" == 'string: "dk"' ]] \
    || die "Enlightenment's first keyboard layout is not dk" || return 1
}

test_menu_opens_and_closes() {
  shot menu-baseline
  qmp click 0.5 0.45 right
  wait_screen_change 10 menu-baseline menu-open 0.002 || return 1
  qmp keys esc
  wait_screen_restore 10 menu-baseline menu-closed 0.005 || return 1
  qmp click 0.5 0.45 left
  wait_screen_change 10 menu-baseline main-menu-open 0.002 || return 1
  qmp keys down down right
  sleep 0.5
  shot main-menu-apps
  qmp keys esc
  wait_screen_restore 10 menu-baseline main-menu-closed 0.005 || return 1
  no_terminal || die "closing the menu launched an application" || return 1
}

test_menu_live_reload() {
  # Replace favorite.menu with a 1-entry menu while E is running, verify the
  # Favorites menu updates live without restarting E, then rerun sit.sh and
  # verify the 3-entry menu (Chromium, kitty, Terminology) is restored live.
  local fav="$GUEST_HOME/.e/e/applications/menu/favorite.menu"
  guest "cat >'$fav' <<'EOF'
<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE Menu PUBLIC \"-//freedesktop//DTD Menu 1.0//EN\" \"http://standards.freedesktop.org/menu-spec/menu-spec-1.0.dtd\">
<Menu><Name>Favorites</Name><DefaultAppDirs/><DefaultDirectoryDirs/><Include><Filename>terminology.desktop</Filename></Include></Menu>
EOF"
  sleep 1
  shot live-before
  qmp click 0.5 0.45 right
  wait_screen_change 10 live-before live-one-menu 0.002 || { guest "bash '$GUEST_HOME/sit.sh'" >/dev/null 2>&1 || true; return 1; }
  qmp keys esc
  wait_screen_restore 10 live-before live-one-closed 0.005 || { guest "bash '$GUEST_HOME/sit.sh'" >/dev/null 2>&1 || true; return 1; }
  guest "bash '$GUEST_HOME/sit.sh'" >/dev/null || die "live sit.sh rerun failed" || return 1
  sleep 1
  qmp click 0.5 0.45 right
  wait_screen_change 10 live-before live-restored-menu 0.002 || return 1
  gt "$(screen_diff live-one-menu live-restored-menu)" 0.002 \
    || die "Favorites menu did not live-reload after rerunning sit.sh" || return 1
  qmp keys esc
  wait_screen_restore 10 live-before live-restored-closed 0.005 || return 1
}

test_menu_launches_chromium() {
  no_chromium || die "chromium is already running" || return 1
  shot chromium-before-menu
  qmp click 0.5 0.45 right
  wait_screen_change 10 chromium-before-menu chromium-menu-open 0.002 || return 1
  qmp keys down ret
  wait_for 60 "chromium process" has_chromium || return 1
  wait_screen_change 30 chromium-before-menu chromium-open 0.05 || return 1
  sleep 1
  qmp keys ctrl-alt-x
  wait_for 30 "chromium exited" no_chromium || return 1
  wait_screen_restore 15 chromium-before-menu chromium-closed 0.01 || return 1
}

test_menu_launches_terminal() {
  local pid
  no_terminal || die "a terminal is already running" || return 1
  open_terminal_via_menu launch || return 1
  pid="$(term_pid)"
  rinzai_terminal || die "menu launched '$(guest "readlink /proc/$pid/exe")', not $PREFIX/bin/terminology" || return 1
  guest "tr '\\0' '\\n' </proc/$pid/environ | grep -qx 'WAYLAND_DISPLAY=wayland-0'" \
    || die "terminology is not a Wayland client of wayland-0" || return 1
  guest "s=\$(pgrep -u e -P $pid -x bash | head -n1); tr '\\0' '\\n' </proc/\$s/environ | grep -qx 'LANG=da_DK.UTF-8'" \
    || die "console shell does not use the Danish locale" || return 1
}

test_vim_hello_world() {
  vim_write "$GUEST_HOME/helloworld.txt" "Hello world" || return 1
  guest "printf 'Hello world\\n' | cmp -s - $GUEST_HOME/helloworld.txt" \
    || die "helloworld.txt contains '$(guest "cat -A $GUEST_HOME/helloworld.txt")'" || return 1
}

test_danish_keyboard_typing() {
  # æ ø å sit where US layouts have ; ' [ so this only passes with the dk keymap.
  vim_write "$GUEST_HOME/dansk.txt" "æøå ÆØÅ" || return 1
  guest "printf 'æøå ÆØÅ\\n' | cmp -s - $GUEST_HOME/dansk.txt" \
    || die "dansk.txt contains '$(guest "cat -A $GUEST_HOME/dansk.txt")'" || return 1
}

test_window_maximize_and_desk_switch() {
  has_terminal || die "no terminal to maximize" || return 1
  shot wm-normal
  # Ctrl+Alt+N toggles maximize in Enlightenment's standard profile.
  qmp keys ctrl-alt-n
  wait_screen_change 10 wm-normal wm-maximized 0.15 || return 1
  qmp keys ctrl-alt-n
  wait_screen_restore 10 wm-normal wm-unmaximized 0.02 || return 1
  # Ctrl+Alt+Right switches to the next virtual desktop; Ctrl+Alt+Left returns.
  qmp keys ctrl-alt-right
  wait_screen_change 10 wm-normal wm-desk2 0.05 || return 1
  qmp keys ctrl-alt-left
  wait_screen_restore 10 wm-normal wm-desk1 0.02 || return 1
}

test_console_closes_with_exit() {
  has_terminal || die "no terminal to close" || return 1
  term_type "exit"$'\n'
  wait_for 15 "terminology exited" no_terminal || return 1
  wait_screen_restore 10 launch-before-menu console-closed 0.01 || return 1
}

test_window_close_keybinding() {
  open_terminal_via_menu rebind || return 1
  # Enlightenment's standard profile binds Ctrl+Alt+X to "window_close".
  qmp keys ctrl-alt-x
  wait_for 15 "terminology closed by window manager" no_terminal || return 1
  wait_screen_restore 10 rebind-before-menu rebind-closed 0.01 || return 1
}

test_compositor_stable() {
  local starts errs
  starts="$(guest 'grep -c "^=== enlightenment session start" ~/wayland.log')"
  [[ "$starts" == 1 ]] || die "compositor (re)started $starts times during the session" || return 1
  guest 'test -S /run/user/1000/wayland-0 && pgrep -u e -x enlightenment' >/dev/null \
    || die "compositor is no longer running" || return 1
  guest 'test ! -s ~/.e-crashdump.txt' || die "compositor wrote ~/.e-crashdump.txt" || return 1
  errs="$(guest 'grep -E "^ERR<" ~/.e-log.log || true')"
  [[ -z "$errs" ]] || die "compositor logged errors in ~/.e-log.log: $errs" || return 1
}

# ------------------------------------------------------------------ runner
declare -A RESULT
failures=0
run_test() {
  local name="$1" deps=("${@:2}") dep
  for dep in "${deps[@]}"; do
    if [[ "${RESULT[$dep]:-}" != PASS ]]; then
      RESULT[$name]=SKIP
      printf 'SKIP: %s (requires %s)\n' "$name" "$dep"
      failures=$((failures + 1))
      return
    fi
  done
  printf 'RUN : %s\n' "$name"
  if "$name"; then
    RESULT[$name]=PASS
    printf 'PASS: %s\n' "$name"
  else
    RESULT[$name]=FAIL
    failures=$((failures + 1))
    shot "FAIL-$name" 2>/dev/null && python3 "$QMP" - png "$ARTIFACTS/FAIL-$name.ppm" "$ARTIFACTS/FAIL-$name.png" || true
    printf 'FAIL: %s (screenshot: %s)\n' "$name" "$ARTIFACTS/FAIL-$name.ppm"
    # Leave a clean desktop for independent tests.
    qmp keys esc >/dev/null 2>&1 || true
    guest 'pkill -u e -x terminology; pkill -u e -x "chrome|chromium"' >/dev/null 2>&1 || true
  fi
}

run_test test_compositor_running
run_test test_danish_locale_and_keyboard_config test_compositor_running
run_test test_sit_menu_config test_compositor_running
run_test test_menu_opens_and_closes test_compositor_running
run_test test_menu_live_reload test_menu_opens_and_closes
run_test test_menu_launches_chromium test_menu_live_reload
run_test test_menu_launches_terminal test_compositor_running
run_test test_vim_hello_world test_menu_launches_terminal
run_test test_danish_keyboard_typing test_menu_launches_terminal
run_test test_window_maximize_and_desk_switch test_menu_launches_terminal
run_test test_console_closes_with_exit test_menu_launches_terminal
run_test test_window_close_keybinding test_compositor_running
run_test test_compositor_stable test_compositor_running

python3 "$QMP" - png "$ARTIFACTS/desktop.ppm" "$ARTIFACTS/desktop.png" 2>/dev/null || true
echo "----"
total=${#RESULT[@]}
echo "UI tests: $((total - failures))/$total passed"
((failures == 0))
