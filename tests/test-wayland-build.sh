#!/usr/bin/env bash
# Fast, deterministic check that the local build has Wayland/DRM support
# configured, built and installed. Run after ./build-enlightenment.sh.
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${BUILD_DIR:-$ROOT/build}"
PREFIX="${PREFIX:-$ROOT/install}"
failures=0

check() {
  local desc="$1"
  shift
  if "$@" >/dev/null 2>&1; then
    printf 'PASS: %s\n' "$desc"
  else
    printf 'FAIL: %s\n' "$desc" >&2
    failures=$((failures + 1))
  fi
}

# meson_option BUILD_DIR NAME EXPECTED (uses machine-readable introspection)
meson_option() {
  meson introspect --buildoptions "$1" | python3 -c '
import json, sys
opts = {o["name"]: o["value"] for o in json.load(sys.stdin)}
name, expected = sys.argv[1], sys.argv[2]
value = opts.get(name)
sys.exit(0 if str(value).lower() == expected.lower() else 1)' "$2" "$3"
}

for tool in meson pkg-config python3; do
  command -v "$tool" >/dev/null || { echo "$tool is required" >&2; exit 1; }
done
for dir in "$BUILD_DIR/efl" "$BUILD_DIR/enlightenment" "$BUILD_DIR/terminology"; do
  [[ -f "$dir/meson-private/coredata.dat" ]] || { echo "$dir is not a configured meson build; run ./build-enlightenment.sh" >&2; exit 1; }
done

export PKG_CONFIG_PATH="$PREFIX/lib/x86_64-linux-gnu/pkgconfig:$PREFIX/lib/pkgconfig:${PKG_CONFIG_PATH:-}"

check "system Wayland/DRM/input development packages" pkg-config --exists wayland-client wayland-server wayland-egl wayland-protocols libdrm libinput xkbcommon
check "EFL configured with wl=true" meson_option "$BUILD_DIR/efl" wl true
check "EFL configured with drm=true" meson_option "$BUILD_DIR/efl" drm true
check "EFL configured with input=true" meson_option "$BUILD_DIR/efl" input true
check "Enlightenment configured with wl=true" meson_option "$BUILD_DIR/enlightenment" wl true
check "Enlightenment configured against EFL in $PREFIX" meson_option "$BUILD_DIR/enlightenment" prefix "$PREFIX"
check "installed EFL provides ecore-wl2, ecore-drm2 and elput" \
  bash -c 'pkg-config --exists ecore-wl2 ecore-drm2 elput && [[ "$(pkg-config --variable=prefix ecore-wl2)" == "$1" ]]' _ "$PREFIX"
check "enlightenment_start is installed and executable" test -x "$PREFIX/bin/enlightenment_start"
check "Wayland DRM backend module (wl_drm) is installed" \
  bash -c 'compgen -G "$1/lib/*/enlightenment/modules/wl_drm/*/module.so" || compgen -G "$1/lib/enlightenment/modules/wl_drm/*/module.so"' _ "$PREFIX"
check "wl_drm module has Wayland watermark removed" \
  bash -c 'so="$(find "$1/lib" -maxdepth 5 -path "*/enlightenment/modules/wl_drm/*/module.so" -print -quit)"; [[ -n "$so" ]] && ! grep -a -q "__e_wl_watermark" "$so"' _ "$PREFIX"
check "Wayland desktop shell module is installed" \
  bash -c 'compgen -G "$1/lib/*/enlightenment/modules/wl_desktop_shell/*/module.so" || compgen -G "$1/lib/enlightenment/modules/wl_desktop_shell/*/module.so"' _ "$PREFIX"
check "privileged helpers are setuid root (enlightenment_system, _sys, _ckpasswd)" \
  bash -c 'dir="$(find "$1/lib" -maxdepth 3 -type d -path "*/enlightenment/utils" -print -quit)"; [[ -n "$dir" ]] || exit 1; for f in "$dir"/enlightenment_{system,sys,ckpasswd}; do [[ -u $f && $(stat -c %u "$f") == 0 ]] || exit 1; done' _ "$PREFIX"
check "Danish translations for EFL and Enlightenment are installed" \
  test -s "$PREFIX/share/locale/da/LC_MESSAGES/enlightenment.mo" -a -s "$PREFIX/share/locale/da/LC_MESSAGES/efl.mo"
check "enlightenment binary links against the local ecore-wl2" \
  bash -c 'LD_LIBRARY_PATH="$1/lib/x86_64-linux-gnu:$1/lib" ldd "$1/bin/enlightenment" | grep -q "libecore_wl2.*=> $1/"' _ "$PREFIX"
check "Terminology is installed with its desktop entry" \
  test -x "$PREFIX/bin/terminology" -a -f "$PREFIX/share/applications/terminology.desktop"
check "terminology links against the local EFL" \
  bash -c 'env -u LD_LIBRARY_PATH ldd "$1/bin/terminology" | grep -q "libelementary.*=> $1/"' _ "$PREFIX"

if ((failures)); then
  echo "Wayland build test failed: $failures check(s) failed." >&2
  exit 1
fi
echo "Wayland build test passed."
