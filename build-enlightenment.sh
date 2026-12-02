#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="${SRC_DIR:-$ROOT/sources}"
PREFIX="${PREFIX:-$ROOT/install}"
BUILD_DIR="${BUILD_DIR:-$ROOT/build}"
JOBS="${JOBS:-$(nproc)}"
REF="${REF:-master}"
EFL_URL="${EFL_URL:-https://github.com/jacobandresen/efl.git}"
EFL_REF="${EFL_REF:-fix/ecore-drm2-clear-stale-hw-cursor}"
INSTALL_DEPS=1
RUN_TEST=1
FETCH=1
SYSTEM_INSTALL=ask
SYSTEM_PREFIX="${SYSTEM_PREFIX:-/opt/enlightenment}"

usage() {
  cat <<'EOF'
Usage: build-enlightenment.sh [options]

Builds EFL and Enlightenment from their upstream Git repositories into a
local prefix. Installs Ubuntu build dependencies with apt (unless --no-deps);
"meson install" runs as root because EFL also installs a D-Bus service file
outside the prefix.

Options:
  --no-deps       Do not install Ubuntu build dependencies
  --no-test       Skip the Xvfb smoke test
  --no-fetch      Build the existing checkouts in SRC_DIR without git fetch
  --system-deps   Install dependencies with apt-get (default)
  --install       After a successful build, also install Enlightenment on this
                  machine under SYSTEM_PREFIX (default /opt/enlightenment) and
                  add it to the login screen. Without this flag you are asked
                  interactively; non-interactive runs never install.
  --no-install    Do not ask about installing on this machine
  -h, --help      Show this help

Environment: PREFIX, SRC_DIR, BUILD_DIR, JOBS, REF, EFL_URL, EFL_REF,
             SYSTEM_PREFIX
EOF
}

while (($#)); do
  case "$1" in
    --no-deps) INSTALL_DEPS=0 ;;
    --system-deps) INSTALL_DEPS=1 ;;
    --no-test) RUN_TEST=0 ;;
    --no-fetch) FETCH=0 ;;
    --install) SYSTEM_INSTALL=yes ;;
    --no-install) SYSTEM_INSTALL=no ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

as_root() {
  if [[ $EUID -eq 0 ]]; then
    "$@"
  elif [[ -n "${SUDO_ASKPASS:-}" ]]; then
    sudo -A "$@"
  else
    sudo "$@"
  fi
}

# Configure a fresh build dir, or reconfigure an existing one so reruns work.
meson_setup() {
  local build="$1" src="$2"
  shift 2
  # Meson records absolute paths; a build dir from a moved/renamed checkout
  # cannot be reconfigured, so start it over.
  local info="$build/meson-info/meson-info.json" recorded
  if [[ -f "$info" ]]; then
    recorded="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["directories"]["build"])' "$info")"
    if [[ "$(realpath -m "$recorded")" != "$(realpath -m "$build")" ]]; then
      echo "Build dir $build was configured at $recorded; recreating it" >&2
      rm -rf "$build"
    fi
  fi
  if [[ -f "$build/meson-private/coredata.dat" ]] \
    && ! grep -a -qF "$build/meson-private" "$build/meson-private/coredata.dat"; then
    echo "Build dir $build contains stale Meson paths; recreating it" >&2
    rm -rf "$build"
  fi
  if [[ -f "$build/meson-private/coredata.dat" && -d "$build/meson-private" ]]; then
    meson setup --reconfigure "$@" "$build" "$src"
  else
    [[ -d "$build" ]] && rm -rf "$build"
    meson setup "$@" "$build" "$src"
  fi
}

if [[ "$INSTALL_DEPS" == 1 ]]; then
  command -v apt-get >/dev/null || { echo "Ubuntu/Debian apt-get is required for dependency installation." >&2; exit 1; }
  as_root apt-get -o DPkg::Lock::Timeout=600 update
  as_root env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -y \
    build-essential git meson ninja-build pkg-config \
    libpam0g-dev libsystemd-dev libdbus-1-dev libudev-dev libmount-dev \
    libx11-dev libxcomposite-dev libxdamage-dev libxext-dev libxfixes-dev \
    libxinerama-dev libxrandr-dev libxss-dev libxkbfile-dev libxtst-dev libxpresent-dev \
    libxcb1-dev libxcb-keysyms1-dev libxcb-shape0-dev \
    libxcursor-dev libxi-dev libxrender-dev libx11-xcb-dev libgbm-dev \
    libharfbuzz-dev libunwind-dev uuid-dev libasound2-dev \
    libavif-dev libheif-dev libjxl-dev libopenjp2-7-dev libwebp-dev \
    libwayland-dev wayland-protocols libdrm-dev libinput-dev \
    libxkbcommon-dev libxkbcommon-x11-dev xwayland \
    libgl1-mesa-dev libgles2-mesa-dev libegl1-mesa-dev \
    libfontconfig1-dev libfreetype6-dev libfribidi-dev libpng-dev \
    libjpeg-dev zlib1g-dev libcurl4-openssl-dev libssl-dev \
    libpulse-dev libsndfile1-dev libgstreamer1.0-dev \
    libgstreamer-plugins-base1.0-dev libtiff-dev libgif-dev \
    libpipewire-0.3-dev \
    librsvg2-dev libspectre-dev libpoppler-cpp-dev libraw-dev \
    libbullet-dev libexif-dev libluajit-5.1-dev liblua5.1-0-dev gettext \
    xvfb xauth dbus-x11
fi

for tool in git meson ninja pkg-config; do
  command -v "$tool" >/dev/null || { echo "Missing required tool: $tool" >&2; exit 1; }
done

clone_or_update() {
  local url="$1" dir="$2" ref="$3"
  if [[ -d "$dir/.git" ]]; then
    git -C "$dir" remote set-url origin "$url"
    git -C "$dir" fetch --quiet origin "$ref"
    git -C "$dir" checkout --quiet -B "$ref" FETCH_HEAD
  else
    mkdir -p "$(dirname "$dir")"
    git clone --branch "$ref" --single-branch "$url" "$dir"
  fi
}

mkdir -p "$SRC_DIR" "$BUILD_DIR"
mkdir -p "$PREFIX" 2>/dev/null || as_root mkdir -p "$PREFIX"
if [[ "$FETCH" == 1 ]]; then
  clone_or_update "$EFL_URL" "$SRC_DIR/efl" "$EFL_REF"
  clone_or_update https://github.com/Enlightenment/enlightenment.git "$SRC_DIR/enlightenment" "$REF"
fi
for project in efl enlightenment; do
  [[ -f "$SRC_DIR/$project/meson.build" ]] || { echo "Missing source tree: $SRC_DIR/$project" >&2; exit 1; }
done

# Ninja treats an existing output as up to date even when it is empty, e.g.
# after a crash or power loss truncated it. Delete such outputs so they are
# rebuilt instead of failing the link or install much later.
purge_empty_outputs() {
  [[ -d "$1" ]] || return 1
  find "$1" -type f -size 0 \( -name '*.o' -o -name '*.a' -o -name '*.so*' -o -name '*.edj' \
    -o -name '*.eo.h' -o -name '*.eo.c' -o -name '*.eot.h' -o -name '*.eo.legacy.h' \) -print -delete \
    | sed 's/^/removed empty build output: /' | grep . >&2
}
compile() {
  purge_empty_outputs "$1" || true
  if ! meson compile -C "$1" -j "$JOBS"; then
    purge_empty_outputs "$1" || exit 1
    echo "Retrying compile of $1 after removing empty build outputs" >&2
    meson compile -C "$1" -j "$JOBS"
  fi
}
libpath() { echo "$1/lib/x86_64-linux-gnu:$1/lib"; }

# build_stack PREFIX BUILD_ROOT [LINK_ARG]: configure, build and install EFL,
# then Enlightenment against that EFL. The prefix is compiled into the
# binaries, so each prefix needs its own build directories.
build_stack() {
  local prefix="$1" build="$2" link=("${@:3}")
  (
    export PKG_CONFIG_PATH="$prefix/lib/x86_64-linux-gnu/pkgconfig:$prefix/lib/pkgconfig:${PKG_CONFIG_PATH:-}"
    meson_setup "$build/efl" "$SRC_DIR/efl" --prefix="$prefix" --buildtype=release "${link[@]}" \
      -Dbuild-tests=false -Dwl=true -Ddrm=true -Dinput=true \
      -Decore-imf-loaders-disabler=scim,ibus
    compile "$build/efl"
    as_root meson install --no-rebuild -C "$build/efl"

    # Enlightenment's build runs tools from the freshly installed EFL. Set this
    # only now so EFL's in-tree tools never load an older installed EFL.
    LD_LIBRARY_PATH="$(libpath "$prefix"):${LD_LIBRARY_PATH:-}"
    PATH="$prefix/bin:$PATH"
    export LD_LIBRARY_PATH PATH
    meson_setup "$build/enlightenment" "$SRC_DIR/enlightenment" --prefix="$prefix" --buildtype=release "${link[@]}" \
      -Dtests=false -Dwl=true
    compile "$build/enlightenment"
    as_root meson install --no-rebuild -C "$build/enlightenment"
  )
}

build_stack "$PREFIX" "$BUILD_DIR"
LD_LIBRARY_PATH="$(libpath "$PREFIX"):${LD_LIBRARY_PATH:-}"
export LD_LIBRARY_PATH

if [[ "$RUN_TEST" == 1 ]]; then
  command -v Xvfb >/dev/null || { echo "Xvfb is required for the smoke test; rerun with --no-test." >&2; exit 1; }
  command -v dbus-run-session >/dev/null || { echo "dbus-run-session is required for the smoke test; rerun with --no-test." >&2; exit 1; }
  DISPLAY_NUM="${DISPLAY_NUM:-99}"
  Xvfb ":$DISPLAY_NUM" -screen 0 1280x800x24 -nolisten tcp >/tmp/enlightenment-xvfb.log 2>&1 &
  XVFB_PID=$!
  trap 'kill "$XVFB_PID" 2>/dev/null || true' EXIT
  sleep 1
  DISPLAY=":$DISPLAY_NUM" dbus-run-session -- \
    timeout "${SMOKE_TIMEOUT:-20}" "$PREFIX/bin/enlightenment_start" -f >"$BUILD_DIR/enlightenment-smoke.log" 2>&1 || {
      status=$?
      if [[ "$status" -ne 124 ]]; then
        cat "$BUILD_DIR/enlightenment-smoke.log" >&2
        exit "$status"
      fi
    }
  test -s "$BUILD_DIR/enlightenment-smoke.log"
  echo "Smoke test passed (startup remained alive for ${SMOKE_TIMEOUT:-20}s)."
fi

echo "Built EFL and Enlightenment under: $PREFIX"

if [[ "$SYSTEM_INSTALL" == ask ]]; then
  SYSTEM_INSTALL=no
  if [[ -t 0 && -t 1 ]]; then
    echo
    echo "Enlightenment can also be installed on this machine under $SYSTEM_PREFIX."
    echo "This builds a second copy for that prefix (several minutes), installs it"
    echo "with sudo, and adds Enlightenment (X11 and Wayland) to the login screen."
    read -r -p "Install Enlightenment on this machine? [y/N] " reply
    [[ "$reply" =~ ^[YyJj] ]] && SYSTEM_INSTALL=yes
  fi
fi

# Session entries go where login managers look (XDG_DATA_DIRS); the name
# says which install they start, so they don't clash with other entries.
SESSION_DIR=/usr/local/share
SESSION_TAG=rinzai
install_session() {
  local kind="$1" file="$2"
  as_root mkdir -p "$SESSION_DIR/$kind"
  sed -E "s|^(Name(\[[^]]*\])?=.*)$|\1 [$SYSTEM_PREFIX]|" "$SYSTEM_PREFIX/share/$kind/$file" \
    | as_root tee "$SESSION_DIR/$kind/$SESSION_TAG-$file" >/dev/null
}

if [[ "$SYSTEM_INSTALL" == yes ]]; then
  [[ "$(realpath -m "$SYSTEM_PREFIX")" != "$(realpath -m "$PREFIX")" ]] \
    || { echo "SYSTEM_PREFIX equals PREFIX ($PREFIX); already installed there." >&2; exit 1; }
  as_root mkdir -p "$SYSTEM_PREFIX"
  # Embed the library path: other EFL installs (e.g. in /usr/local) must not
  # be picked up through the system linker path, and LD_LIBRARY_PATH does
  # not survive the setuid helpers or the login manager.
  rpath="-Wl,-rpath,$(libpath "$SYSTEM_PREFIX")"
  build_stack "$SYSTEM_PREFIX" "$BUILD_DIR/system" -Dc_link_args="$rpath" -Dcpp_link_args="$rpath"
  install_session wayland-sessions enlightenment-wayland.desktop
  install_session xsessions enlightenment.desktop

  [[ -x "$SYSTEM_PREFIX/bin/enlightenment" ]] || { echo "System install is missing enlightenment" >&2; exit 1; }
  env -u LD_LIBRARY_PATH ldd "$SYSTEM_PREFIX/bin/enlightenment" | grep -q "libecore_wl2.* => $SYSTEM_PREFIX/" \
    || { echo "$SYSTEM_PREFIX/bin/enlightenment does not load its own EFL" >&2; exit 1; }
  helper="$(compgen -G "$SYSTEM_PREFIX/lib/*/enlightenment/utils/enlightenment_system" | head -n1)"
  [[ -u "$helper" && "$(stat -c %u "$helper")" == 0 ]] || { echo "$helper is not setuid root" >&2; exit 1; }

  echo
  echo "Enlightenment is installed under $SYSTEM_PREFIX."
  echo "Log out and pick \"Enlightenment (Wayland) [$SYSTEM_PREFIX]\" on the login screen."
  echo "To uninstall:"
  echo "  sudo rm -rf $SYSTEM_PREFIX $SESSION_DIR/{wayland-sessions,xsessions}/$SESSION_TAG-enlightenment*.desktop"
else
  echo "To try it in an X session: $PREFIX/bin/enlightenment_start"
  echo "To install it on this machine: $0 --no-deps --no-fetch --no-test --install"
fi
