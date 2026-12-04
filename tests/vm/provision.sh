#!/usr/bin/env bash
# Runs inside the Ubuntu or Arch test VM as root. Installs runtime packages,
# builds EFL, Enlightenment and Terminology with the same build script as the host, configures
# the Danish locale/keyboard, and optionally tests the GDM-to-Enlightenment
# DRM-master transition.
set -Eeuo pipefail
trap 'echo "provision: failed at line $LINENO: $BASH_COMMAND" >&2' ERR

USER_NAME=e
HOME_DIR=/home/$USER_NAME
# Root-owned like a real install: enlightenment_system must stay setuid root.
PREFIX=/opt/enlightenment
GDM_MODE="${GDM_MODE:-0}"
export DEBIAN_FRONTEND=noninteractive

[[ $EUID -eq 0 ]] || { echo "provision.sh must run as root" >&2; exit 1; }
id "$USER_NAME" >/dev/null

apt_get() {
  apt-get -o DPkg::Lock::Timeout=600 -o Acquire::Retries=3 "$@"
}

echo "== installing runtime packages"
if command -v apt-get >/dev/null; then
  GDM_SERVICE=gdm3
  GDM_CONF=/etc/gdm3/custom.conf
  apt_get update
  apt_get install -y --no-install-recommends \
    locales keyboard-configuration console-setup vim chromium kitty \
    libgl1-mesa-dri libegl-mesa0 fonts-dejavu-core dbus-user-session git sudo
  [[ "$GDM_MODE" == 1 ]] && apt_get install -y --no-install-recommends gdm3
elif command -v pacman >/dev/null; then
  GDM_SERVICE=gdm
  GDM_CONF=/etc/gdm/custom.conf
  pacman -Syu --needed --noconfirm \
    vim chromium kitty mesa ttf-dejavu dbus git sudo xorg-xkbcomp
  [[ "$GDM_MODE" == 1 ]] && pacman -S --needed --noconfirm gdm accountsservice
else
  echo "Unsupported package manager (expected apt-get or pacman)" >&2
  exit 1
fi
if [[ "$GDM_MODE" == 1 ]]; then
  printf 'e:rinzai\n' | chpasswd
  install -d "$(dirname "$GDM_CONF")"
  cat >"$GDM_CONF" <<'EOF'
[daemon]
WaylandEnable=true
AutomaticLoginEnable=true
AutomaticLogin=e
DefaultSession=enlightenment-wayland.desktop
EOF
  install -d /var/lib/AccountsService/users
  cat >/var/lib/AccountsService/users/e <<'EOF'
[User]
Session=enlightenment-wayland
EOF
fi

echo "== configuring Danish locale and keyboard"
sed -i 's/^# *\(da_DK.UTF-8 UTF-8\)/\1/' /etc/locale.gen
grep -q '^da_DK.UTF-8 UTF-8' /etc/locale.gen || echo 'da_DK.UTF-8 UTF-8' >>/etc/locale.gen
locale-gen
if command -v update-locale >/dev/null; then
  update-locale LANG=da_DK.UTF-8 LANGUAGE=da:en
  cat >/etc/default/keyboard <<'EOF'
XKBMODEL="pc105"
XKBLAYOUT="dk"
XKBVARIANT=""
XKBOPTIONS=""
BACKSPACE="guess"
EOF
else
  printf 'LANG=da_DK.UTF-8\nLANGUAGE=da:en\n' >/etc/locale.conf
  printf 'KEYMAP=dk\n' >/etc/vconsole.conf
fi

echo "== building EFL, Enlightenment and Terminology"
efl_stamp="$(cat "$HOME_DIR/sources/.efl-id" "$HOME_DIR/build-enlightenment.sh" | sha256sum | cut -d' ' -f1)"
stamp_value="$(cat "$HOME_DIR/sources/.efl-id" "$HOME_DIR/sources/.enlightenment-id" "$HOME_DIR/sources/.terminology-id" \
  "$HOME_DIR/build-enlightenment.sh" "$HOME_DIR/sit.sh" | sha256sum | cut -d' ' -f1)"
if [[ -x $PREFIX/bin/enlightenment_start && -x $PREFIX/bin/terminology && "$(cat "$HOME_DIR/.build-stamp" 2>/dev/null)" == "$stamp_value" ]]; then
  echo "build is up to date ($stamp_value)"
else
  chown -R "$USER_NAME:$USER_NAME" "$HOME_DIR"
  build() {
    sudo -u "$USER_NAME" -H env PREFIX="$PREFIX" SRC_DIR="$HOME_DIR/sources" BUILD_DIR="$HOME_DIR/build" \
      bash "$HOME_DIR/build-enlightenment.sh" --no-fetch --no-test --no-install "$@"
  }
  build_args=() clean_dir="$HOME_DIR/build"
  if [[ "$(cat "$HOME_DIR/.efl-build-stamp" 2>/dev/null)" == "$efl_stamp" ]] \
    && { [[ -f "$PREFIX/lib/x86_64-linux-gnu/pkgconfig/ecore-wl2.pc" ]] || [[ -f "$PREFIX/lib/pkgconfig/ecore-wl2.pc" ]]; }; then
    build_args=(--no-deps --enlightenment-only)
    clean_dir="$HOME_DIR/build/enlightenment"
  fi
  # An incremental build can fail on a build tree damaged by an earlier
  # unclean VM shutdown; fall back to one clean build before giving up.
  if ! build "${build_args[@]}"; then
    echo "incremental build failed; retrying from a clean build directory" >&2
    rm -rf "$clean_dir"
    build "${build_args[@]}"
  fi
  sync
  echo "$efl_stamp" >"$HOME_DIR/.efl-build-stamp"
  echo "$stamp_value" >"$HOME_DIR/.build-stamp"
  sync
fi
[[ -x $PREFIX/bin/enlightenment_start ]] || { echo "enlightenment_start was not installed" >&2; exit 1; }
[[ -x $PREFIX/bin/terminology && -f $PREFIX/share/applications/terminology.desktop ]] \
  || { echo "terminology was not installed under $PREFIX" >&2; exit 1; }
wl_drm_so="$(find "$PREFIX/lib" -maxdepth 5 -path '*/enlightenment/modules/wl_drm/*/module.so' -print -quit)"
[[ -n "$wl_drm_so" ]] && ! grep -a -q '__e_wl_watermark' "$wl_drm_so" || { echo "wl_drm module check failed" >&2; exit 1; }
if [[ "$GDM_MODE" == 1 ]]; then
  cat >/usr/local/bin/rinzai-enlightenment-wayland <<EOF
#!/bin/sh
export PATH=$PREFIX/bin:\$PATH:/snap/bin
export XDG_DATA_DIRS="$PREFIX/share:\${XDG_DATA_DIRS:-/usr/local/share:/usr/share}:/var/lib/snapd/desktop"
echo "=== enlightenment session start \$(date -Is) session=\${XDG_SESSION_ID:-none}" >>"\$HOME/wayland.log"
exec $PREFIX/bin/enlightenment_start -profile standard >>"\$HOME/wayland.log" 2>&1
EOF
  chmod 755 /usr/local/bin/rinzai-enlightenment-wayland
  install -D -m 644 \
    "$PREFIX/share/wayland-sessions/enlightenment-wayland.desktop" \
    /usr/share/wayland-sessions/enlightenment-wayland.desktop
  sed -i \
    -e 's|^TryExec=.*$|TryExec=/usr/local/bin/rinzai-enlightenment-wayland|' \
    -e 's|^Exec=.*$|Exec=/usr/local/bin/rinzai-enlightenment-wayland|' \
    /usr/share/wayland-sessions/enlightenment-wayland.desktop
fi
utils_dir="$(find "$PREFIX/lib" -maxdepth 3 -type d -path '*/enlightenment/utils' -print -quit)"
[[ -n "$utils_dir" ]] || { echo "enlightenment utils dir not found under $PREFIX/lib" >&2; exit 1; }
for f in "$utils_dir"/enlightenment_{system,sys,ckpasswd}; do
  [[ -u $f && $(stat -c %u "$f") == 0 ]] || { echo "$f is not setuid root" >&2; exit 1; }
done

echo "== configuring the Enlightenment session"
cat >"$HOME_DIR/start-enlightenment.sh" <<EOF
#!/bin/bash
export LANG=da_DK.UTF-8
export LANGUAGE=da:en
export XKB_DEFAULT_MODEL=pc105
export XKB_DEFAULT_LAYOUT=dk
export PATH=$PREFIX/bin:/usr/local/bin:/usr/bin:/bin:/snap/bin
export XDG_DATA_DIRS="$PREFIX/share:\${XDG_DATA_DIRS:-/usr/local/share:/usr/share}:/var/lib/snapd/desktop"
unset DISPLAY WAYLAND_DISPLAY
echo "=== enlightenment session start \$(date -Is) tty=\$(tty) session=\${XDG_SESSION_ID:-none}" >>"\$HOME/wayland.log"
exec $PREFIX/bin/enlightenment_start -profile standard >>"\$HOME/wayland.log" 2>&1
EOF
chmod 755 "$HOME_DIR/start-enlightenment.sh"

cat >"$HOME_DIR/.bash_profile" <<'EOF'
[[ -f ~/.bashrc ]] && . ~/.bashrc
if [[ "$(tty)" == /dev/tty1 && -z "${WAYLAND_DISPLAY:-}" && ! -e ~/.no-enlightenment ]]; then
  exec ~/start-enlightenment.sh
fi
EOF

install -d /etc/systemd/system/getty@tty1.service.d
if [[ "$GDM_MODE" == 1 ]]; then
  rm -f /etc/systemd/system/getty@tty1.service.d/autologin.conf
  systemctl enable "$GDM_SERVICE"
  systemctl set-default graphical.target
else
  systemctl disable "$GDM_SERVICE" 2>/dev/null || true
  systemctl set-default multi-user.target
cat >/etc/systemd/system/getty@tty1.service.d/autologin.conf <<EOF
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin $USER_NAME --noclear %I \$TERM
EOF
fi

# Stop any session from the previous boot before wiping ~/.e and wayland.log
# so it cannot write back stale config or log entries during reboot.
systemctl stop "$GDM_SERVICE" getty@tty1.service 2>/dev/null || true
pkill -u "$USER_NAME" -x 'enlightenment_start|enlightenment' 2>/dev/null || true
for _ in {1..10}; do pgrep -u "$USER_NAME" -x 'enlightenment_start|enlightenment' >/dev/null || break; sleep 0.3; done
# Fresh E config every provision: skip the first-run wizard via -profile
# standard and use Danish as E's language.
rm -rf "$HOME_DIR/.e" "$HOME_DIR/.config/terminology" "$HOME_DIR/.config/menus" "$HOME_DIR/wayland.log" "$HOME_DIR/.e-crashdump.txt"

# The standard profile hard-codes language "en_US.UTF-8" (exported as LANG to
# every application E launches) and a "us" keyboard layout (which overrides
# XKB_DEFAULT_LAYOUT). Set both to Danish, as Settings > Language and
# Settings > Keyboard Layouts would, by editing a copy of the profile's e.cfg.
profile_src=$PREFIX/share/enlightenment/data/config/standard
profile_dst=$HOME_DIR/.e/e/config/standard
install -d "$profile_dst"
cp -a "$profile_src/." "$profile_dst/"
eet() { LD_LIBRARY_PATH="$PREFIX/lib/x86_64-linux-gnu:$PREFIX/lib" "$PREFIX/bin/eet" "$@"; }
cfg_text="$(mktemp)"
eet -d "$profile_src/e.cfg" config "$cfg_text"
sed -i -e 's|value "language" string: "[^"]*";|value "language" string: "da_DK.UTF-8";|' \
  -e '/group "xkb.used_layouts" list/,/^    }/{s|value "name" string: "[^"]*";|value "name" string: "dk";|;s|value "model" string: "[^"]*";|value "model" string: "pc105";|}' \
  -e 's|value "xkb.default_model" string: "[^"]*";|value "xkb.default_model" string: "pc105";|' "$cfg_text"
eet -e "$profile_dst/e.cfg" config "$cfg_text" 1
eet -d "$profile_dst/e.cfg" config "$cfg_text"
grep -q 'value "language" string: "da_DK.UTF-8";' "$cfg_text" \
  || { echo "failed to set Enlightenment's language to da_DK.UTF-8" >&2; exit 1; }
[[ "$(grep -A2 'E_Config_XKB_Layout' "$cfg_text" | grep -c '"dk"\|"pc105"')" == 2 ]] \
  || { echo "failed to set Enlightenment's keyboard layout to dk/pc105" >&2; exit 1; }
rm -f "$cfg_text"
chown -R "$USER_NAME:$USER_NAME" "$HOME_DIR"
# After the profile copy above: sit.sh adds the desktop clock to that e.cfg.
sudo -u "$USER_NAME" -H bash "$HOME_DIR/sit.sh"
for m in "$HOME_DIR/.e/e/applications/menu/favorite.menu" "$HOME_DIR/.config/menus/applications.menu"; do
  grep -q '<Filename>terminology.desktop</Filename>' "$m"
  grep -q '<Filename>kitty.desktop</Filename>' "$m"
  grep -Eq '<Filename>(chromium|chromium-browser|chromium_chromium|google-chrome)\.desktop</Filename>' "$m"
done
eet -d "$profile_dst/e.cfg" config /dev/stdout | grep -q '"clock.desk"' \
  || { echo "sit.sh did not add the desktop clock" >&2; exit 1; }
systemctl daemon-reload

echo "provision: ok"
