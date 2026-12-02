#!/usr/bin/env bash
# Runs inside the Ubuntu test VM as root. Installs runtime packages, builds
# EFL + Enlightenment with the same build script as the host, configures the
# Danish locale/keyboard, and arranges for user "e" to auto-login on tty1
# straight into an Enlightenment Wayland (DRM) session.
set -Eeuo pipefail
trap 'echo "provision: failed at line $LINENO: $BASH_COMMAND" >&2' ERR

USER_NAME=e
HOME_DIR=/home/$USER_NAME
# Root-owned like a real install: enlightenment_system must stay setuid root.
PREFIX=/opt/enlightenment
export DEBIAN_FRONTEND=noninteractive

[[ $EUID -eq 0 ]] || { echo "provision.sh must run as root" >&2; exit 1; }
id "$USER_NAME" >/dev/null

apt_get() {
  apt-get -o DPkg::Lock::Timeout=600 -o Acquire::Retries=3 "$@"
}

echo "== installing runtime packages"
apt_get update
apt_get install -y --no-install-recommends \
  locales keyboard-configuration console-setup vim terminology \
  libgl1-mesa-dri libegl-mesa0 fonts-dejavu-core dbus-user-session git sudo

echo "== configuring Danish locale and keyboard"
sed -i 's/^# *\(da_DK.UTF-8 UTF-8\)/\1/' /etc/locale.gen
grep -q '^da_DK.UTF-8 UTF-8' /etc/locale.gen || echo 'da_DK.UTF-8 UTF-8' >>/etc/locale.gen
locale-gen
update-locale LANG=da_DK.UTF-8 LANGUAGE=da:en
cat >/etc/default/keyboard <<'EOF'
XKBMODEL="pc105"
XKBLAYOUT="dk"
XKBVARIANT=""
XKBOPTIONS=""
BACKSPACE="guess"
EOF

echo "== building EFL and Enlightenment"
stamp_value="$(cat "$HOME_DIR/sources/.source-id" "$HOME_DIR/build-enlightenment.sh" | sha256sum | cut -d' ' -f1)"
if [[ -x $PREFIX/bin/enlightenment_start && "$(cat "$HOME_DIR/.build-stamp" 2>/dev/null)" == "$stamp_value" ]]; then
  echo "build is up to date ($stamp_value)"
else
  chown -R "$USER_NAME:$USER_NAME" "$HOME_DIR"
  build() {
    sudo -u "$USER_NAME" -H env PREFIX="$PREFIX" SRC_DIR="$HOME_DIR/sources" BUILD_DIR="$HOME_DIR/build" \
      bash "$HOME_DIR/build-enlightenment.sh" --no-fetch --no-test --no-install
  }
  # An incremental build can fail on a build tree damaged by an earlier
  # unclean VM shutdown; fall back to one clean build before giving up.
  rm -rf "$HOME_DIR/install"  # prefix used by older harness versions
  if ! build; then
    echo "incremental build failed; retrying from a clean build directory" >&2
    rm -rf "$HOME_DIR/build"
    build
  fi
  sync
  echo "$stamp_value" >"$HOME_DIR/.build-stamp"
  sync
fi
[[ -x $PREFIX/bin/enlightenment_start ]] || { echo "enlightenment_start was not installed" >&2; exit 1; }
ls "$PREFIX"/lib/x86_64-linux-gnu/enlightenment/modules/wl_drm/*/module.so >/dev/null
for f in "$PREFIX"/lib/x86_64-linux-gnu/enlightenment/utils/enlightenment_{system,sys,ckpasswd}; do
  [[ -u $f && $(stat -c %u "$f") == 0 ]] || { echo "$f is not setuid root" >&2; exit 1; }
done

echo "== configuring the Enlightenment session"
cat >"$HOME_DIR/start-enlightenment.sh" <<EOF
#!/bin/bash
export LANG=da_DK.UTF-8
export LANGUAGE=da:en
export XKB_DEFAULT_MODEL=pc105
export XKB_DEFAULT_LAYOUT=dk
export PATH=$PREFIX/bin:/usr/local/bin:/usr/bin:/bin
export LD_LIBRARY_PATH=$PREFIX/lib/x86_64-linux-gnu:$PREFIX/lib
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
cat >/etc/systemd/system/getty@tty1.service.d/autologin.conf <<EOF
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin $USER_NAME --noclear %I \$TERM
EOF

# Fresh E config every provision: skip the first-run wizard via -profile
# standard, use Danish as E's language and seed the favourites menu (desktop right-click) with Terminology.
rm -rf "$HOME_DIR/.e" "$HOME_DIR/.config/terminology" "$HOME_DIR/wayland.log"
install -d "$HOME_DIR/.e/e/applications/menu"
cat >"$HOME_DIR/.e/e/applications/menu/favorite.menu" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE Menu PUBLIC "-//freedesktop//DTD Menu 1.0//EN" "http://standards.freedesktop.org/menu-spec/menu-1.0.dtd">
<Menu>
  <Name>Favorites</Name>
  <DefaultAppDirs/>
  <DefaultDirectoryDirs/>
  <Include>
    <Filename>terminology.desktop</Filename>
  </Include>
</Menu>
EOF
test -f /usr/share/applications/terminology.desktop

# The standard profile hard-codes language "en_US.UTF-8" (exported as LANG to
# every application E launches) and a "us" keyboard layout (which overrides
# XKB_DEFAULT_LAYOUT). Set both to Danish, as Settings > Language and
# Settings > Keyboard Layouts would, by editing a copy of the profile's e.cfg.
profile_src=$PREFIX/share/enlightenment/data/config/standard
profile_dst=$HOME_DIR/.e/e/config/standard
install -d "$profile_dst"
cp -a "$profile_src/." "$profile_dst/"
eet() { LD_LIBRARY_PATH="$PREFIX/lib/x86_64-linux-gnu" "$PREFIX/bin/eet" "$@"; }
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
systemctl daemon-reload

echo "provision: ok"
