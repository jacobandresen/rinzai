#!/usr/bin/env python3
"""Build EFL, Enlightenment, Terminology and the Tagaini Jisho Japanese
dictionary from their Git repositories into a local prefix. Installs build dependencies with apt-get (Ubuntu/Debian) or
pacman (Arch Linux) unless --no-deps is given; "meson install" runs as root
for Enlightenment's setuid helpers and system prefix installs.

Environment: PREFIX, SRC_DIR, BUILD_DIR, JOBS, ENLIGHTENMENT_URL,
             ENLIGHTENMENT_REF (fallback: REF), EFL_URL, EFL_REF,
             TERMINOLOGY_URL, TERMINOLOGY_REF, TAGAINI_URL, TAGAINI_REF, SYSTEM_PREFIX, SESSION_DIR,
             DISPLAY_NUM, SMOKE_TIMEOUT
Standard library only.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = os.environ

APT_PACKAGES = """
build-essential git meson ninja-build pkg-config cmake
qt6-base-dev qt6-tools-dev qt6-tools-dev-tools qt6-l10n-tools
libpam0g-dev libsystemd-dev libdbus-1-dev libudev-dev libmount-dev
libx11-dev libxcomposite-dev libxdamage-dev libxext-dev libxfixes-dev
libxinerama-dev libxrandr-dev libxss-dev libxkbfile-dev libxtst-dev libxpresent-dev
libxcb1-dev libxcb-keysyms1-dev libxcb-shape0-dev
libxcursor-dev libxi-dev libxrender-dev libx11-xcb-dev libgbm-dev
libharfbuzz-dev libunwind-dev uuid-dev libasound2-dev
libavif-dev libheif-dev libjxl-dev libopenjp2-7-dev libwebp-dev
libwayland-dev wayland-protocols libdrm-dev libinput-dev
libxkbcommon-dev libxkbcommon-x11-dev xwayland
libgl1-mesa-dev libgles2-mesa-dev libegl1-mesa-dev
libfontconfig1-dev libfreetype6-dev libfribidi-dev libpng-dev
libjpeg-dev zlib1g-dev libcurl4-openssl-dev libssl-dev
libpulse-dev libsndfile1-dev libgstreamer1.0-dev
libgstreamer-plugins-base1.0-dev libtiff-dev libgif-dev
libpipewire-0.3-dev
librsvg2-dev libspectre-dev libpoppler-cpp-dev libraw-dev
libbullet-dev libexif-dev libluajit-5.1-dev liblua5.1-0-dev gettext
gperf ncurses-bin
xvfb xauth dbus-x11
""".split()

PACMAN_PACKAGES = """
base-devel git meson ninja pkgconf python gettext cmake
qt6-base qt6-tools
pam systemd-libs dbus util-linux-libs
libx11 libxcomposite libxdamage libxext libxfixes
libxinerama libxrandr libxss libxkbfile libxtst libxpresent
libxcb xcb-util-keysyms libxcursor libxi libxrender
mesa libglvnd libdrm libinput wayland wayland-protocols
libxkbcommon libxkbcommon-x11 xorg-xwayland
harfbuzz libunwind alsa-lib bluez-libs
libavif libheif libjxl openjpeg2 libwebp
fontconfig freetype2 fribidi libpng libjpeg-turbo zlib
curl openssl libpulse libsndfile gstreamer gst-plugins-base-libs
libtiff giflib libpipewire
librsvg libspectre poppler libraw libexif lua52
hicolor-icon-theme ttf-dejavu shared-mime-info mailcap
gperf ncurses
xorg-server-xvfb xorg-xauth
""".split()


def die(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def run(cmd, **kw):
    """Run a command, echoing nothing extra; exit with its status on failure."""
    res = subprocess.run([str(c) for c in cmd], **kw)
    if res.returncode != 0:
        sys.exit(res.returncode)
    return res


def as_root(cmd, **kw):
    if os.geteuid() == 0:
        return run(cmd, **kw)
    if ENV.get("SUDO_ASKPASS"):
        return run(["sudo", "-A", *cmd], **kw)
    return run(["sudo", *cmd], **kw)


def realpath(p):
    return os.path.realpath(os.path.abspath(str(p)))


def install_deps():
    if shutil.which("apt-get"):
        as_root(["apt-get", "-o", "DPkg::Lock::Timeout=600", "update"])
        as_root(["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-o", "DPkg::Lock::Timeout=600",
                 "install", "-y", *APT_PACKAGES])
    elif shutil.which("pacman"):
        as_root(["pacman", "-Syu", "--needed", "--noconfirm", *PACMAN_PACKAGES])
    else:
        die("Unsupported package manager (expected apt-get or pacman); install dependencies "
            "manually and rerun with --no-deps.")


def git(d, *args, check=True, capture=False):
    res = subprocess.run(["git", "-C", str(d), *args], text=True,
                         stdout=subprocess.PIPE if capture else None,
                         stderr=subprocess.PIPE if capture else None)
    if check and res.returncode != 0:
        if capture:
            sys.stderr.write(res.stderr)
        sys.exit(res.returncode)
    return res


def repo_slug(url):
    s = re.sub(r"^[a-z+]+://", "", url)
    s = re.sub(r"^git@", "", s)
    if "://" not in url:
        s = s.replace(":", "/", 1)
    return s[:-4] if s.endswith(".git") else s


def clone_or_update(url, d: Path, ref):
    if (d / ".git").is_dir():
        if git(d, "diff-index", "--quiet", "HEAD", "--", check=False).returncode != 0:
            die(f"{d} has uncommitted changes; commit/stash or use --no-fetch.")
        cur = git(d, "remote", "get-url", "origin", check=False, capture=True).stdout.strip()
        if repo_slug(cur) != repo_slug(url):
            git(d, "remote", "set-url", "origin", url)
        unpushed = git(d, "rev-list", "--count", "HEAD", "--not", "--remotes", "--tags", capture=True).stdout.strip()
        if git(d, "fetch", "--quiet", "origin", f"+refs/heads/{ref}:refs/remotes/origin/{ref}",
               check=False, capture=True).returncode != 0:
            git(d, "fetch", "--quiet", "origin", ref)
        if unpushed != "0" and git(d, "merge-base", "--is-ancestor", "HEAD", "FETCH_HEAD", check=False).returncode != 0:
            die(f"{d} has unpushed commits; push them or use --no-fetch.")
        git(d, "checkout", "--quiet", "-B", ref, "FETCH_HEAD")
    else:
        d.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--branch", ref, "--single-branch", url, d])


def meson_setup(build: Path, src: Path, args, env):
    """Configure a fresh build dir, or reconfigure an existing one so reruns work."""
    info = build / "meson-info/meson-info.json"
    if info.is_file():
        # Meson records absolute paths; a build dir from a moved checkout cannot be reconfigured.
        recorded = json.loads(info.read_text())["directories"]["build"]
        if realpath(recorded) != realpath(build):
            print(f"Build dir {build} was configured at {recorded}; recreating it", file=sys.stderr)
            shutil.rmtree(build)
    coredata = build / "meson-private/coredata.dat"
    if coredata.is_file() and str(build / "meson-private").encode() not in coredata.read_bytes():
        print(f"Build dir {build} contains stale Meson paths; recreating it", file=sys.stderr)
        shutil.rmtree(build)
    if coredata.is_file():
        run(["meson", "setup", "--reconfigure", *args, build, src], env=env)
    else:
        if build.exists():
            shutil.rmtree(build)
        run(["meson", "setup", *args, build, src], env=env)


EMPTY_OUTPUT = re.compile(r"(\.o|\.a|\.so(\..*)?|\.edj|\.eo\.h|\.eo\.c|\.eot\.h|\.eo\.legacy\.h)$")


def purge_empty_outputs(build: Path) -> bool:
    """Ninja treats an empty output (e.g. truncated by a crash) as up to date; delete those."""
    removed = False
    if build.is_dir():
        for p in build.rglob("*"):
            if p.is_file() and not p.is_symlink() and p.stat().st_size == 0 and EMPTY_OUTPUT.search(p.name):
                print(f"removed empty build output: {p}", file=sys.stderr)
                p.unlink()
                removed = True
    return removed


def compile_dir(build: Path, jobs, env):
    purge_empty_outputs(build)
    if subprocess.run(["meson", "compile", "-C", str(build), "-j", str(jobs)], env=env).returncode != 0:
        if not purge_empty_outputs(build):
            sys.exit(1)
        print(f"Retrying compile of {build} after removing empty build outputs", file=sys.stderr)
        run(["meson", "compile", "-C", build, "-j", jobs], env=env)


def libpath(prefix):
    return f"{prefix}/lib/x86_64-linux-gnu:{prefix}/lib"


def build_stack(prefix: Path, build: Path, src: Path, jobs, enlightenment_only):
    """Build EFL, then Enlightenment and Terminology against it, with the prefix's
    library path embedded so setuid helpers and login managers need no LD_LIBRARY_PATH."""
    rpath = f"-Wl,-rpath,{libpath(prefix)}"
    env = dict(ENV)
    env["PKG_CONFIG_PATH"] = (f"{prefix}/lib/x86_64-linux-gnu/pkgconfig:{prefix}/lib/pkgconfig:"
                              + ENV.get("PKG_CONFIG_PATH", ""))
    if enlightenment_only:
        res = subprocess.run(["pkg-config", "--variable=prefix", "ecore-wl2"], env=env,
                             stdout=subprocess.PIPE, text=True)
        if res.returncode != 0 or realpath(res.stdout.strip()) != realpath(prefix):
            die(f"EFL is not installed under {prefix}; rerun without --enlightenment-only.")
    else:
        meson_setup(build / "efl", src / "efl", [
            f"--prefix={prefix}", "--buildtype=release", f"-Dc_link_args={rpath}", f"-Dcpp_link_args={rpath}",
            "-Dbuild-tests=false", "-Dwl=true", "-Ddrm=true", "-Dinput=true",
            "-Decore-imf-loaders-disabler=scim,ibus"], env)
        compile_dir(build / "efl", jobs, env)
        as_root(["meson", "install", "--no-rebuild", "-C", build / "efl"], env=env)

    # Enlightenment's build runs tools from the freshly installed EFL. Set this
    # only now so EFL's in-tree tools never load an older installed EFL.
    env["LD_LIBRARY_PATH"] = libpath(prefix) + ":" + ENV.get("LD_LIBRARY_PATH", "")
    env["PATH"] = f"{prefix}/bin:" + ENV.get("PATH", "")
    meson_setup(build / "enlightenment", src / "enlightenment", [
        f"--prefix={prefix}", "--buildtype=release", f"-Dc_link_args={rpath}", f"-Dcpp_link_args={rpath}",
        "-Dtests=false", "-Dwl=true", f"-Dsystemdunitdir={prefix}/lib/systemd/user"], env)
    compile_dir(build / "enlightenment", jobs, env)
    as_root(["meson", "install", "--no-rebuild", "-C", build / "enlightenment"], env=env)

    meson_setup(build / "terminology", src / "terminology", [
        f"--prefix={prefix}", "--buildtype=release", f"-Dc_link_args={rpath}",
        f"-Dedje-cc={prefix}/bin/edje_cc", f"-Deet={prefix}/bin/eet"], env)
    compile_dir(build / "terminology", jobs, env)
    as_root(["meson", "install", "--no-rebuild", "-C", build / "terminology"], env=env)

    # Tagaini Jisho (Qt6/CMake); its configure step downloads JMdict and KANJIDIC2.
    tj = build / "tagainijisho"
    if not (tj / "build.ninja").is_file():
        run(["cmake", "-S", src / "tagainijisho", "-B", tj, "-GNinja", "-DCMAKE_BUILD_TYPE=Release",
             f"-DCMAKE_INSTALL_PREFIX={prefix}"], env=env)
    run(["ninja", "-C", tj, "-j", jobs], env=env)
    as_root(["ninja", "-C", tj, "install"], env=env)


def smoke_test(prefix: Path, build_dir: Path):
    for tool in ("Xvfb", "dbus-run-session"):
        if not shutil.which(tool):
            die(f"{tool} is required for the smoke test; rerun with --no-test.")
    display = ENV.get("DISPLAY_NUM", "99")
    timeout = ENV.get("SMOKE_TIMEOUT", "20")
    log = build_dir / "enlightenment-smoke.log"
    with open("/tmp/enlightenment-xvfb.log", "wb") as xlog:
        xvfb = subprocess.Popen(["Xvfb", f":{display}", "-screen", "0", "1280x800x24", "-nolisten", "tcp"],
                                stdout=xlog, stderr=subprocess.STDOUT)
    try:
        time.sleep(1)
        env = dict(ENV, DISPLAY=f":{display}",
                   LD_LIBRARY_PATH=libpath(prefix) + ":" + ENV.get("LD_LIBRARY_PATH", ""))
        with open(log, "wb") as out:
            status = subprocess.run(["dbus-run-session", "--", "timeout", timeout,
                                     f"{prefix}/bin/enlightenment_start", "-f"],
                                    env=env, stdout=out, stderr=subprocess.STDOUT).returncode
        if status not in (0, 124):
            sys.stderr.write(log.read_text(errors="replace"))
            sys.exit(status)
        if log.stat().st_size == 0:
            die("Smoke test produced no output")
    finally:
        xvfb.kill()
        xvfb.wait()
    print(f"Smoke test passed (startup remained alive for {timeout}s).")


def install_session(session_dir: Path, system_prefix: Path, kind, file):
    """Session entries go where login managers look; the name says which install they start."""
    src = (system_prefix / "share" / kind / file).read_text()
    text = re.sub(r"^(Name(\[[^]]*\])?=.*)$", lambda m: f"{m.group(1)} [{system_prefix}]", src, flags=re.M)
    as_root(["mkdir", "-p", session_dir / kind])
    as_root(["tee", session_dir / kind / f"rinzai-{file}"], input=text, text=True, stdout=subprocess.DEVNULL)


def system_install(args, prefix, build_dir, src, jobs):
    system_prefix = Path(ENV.get("SYSTEM_PREFIX", "/opt/enlightenment"))
    session_dir = Path(ENV.get("SESSION_DIR", "/usr/local/share"))
    if realpath(system_prefix) == realpath(prefix):
        die(f"SYSTEM_PREFIX equals PREFIX ({prefix}); already installed there.")
    as_root(["mkdir", "-p", system_prefix])
    build_stack(system_prefix, build_dir / "system", src, jobs, args.enlightenment_only)
    install_session(session_dir, system_prefix, "wayland-sessions", "enlightenment-wayland.desktop")
    install_session(session_dir, system_prefix, "xsessions", "enlightenment.desktop")

    exe = system_prefix / "bin/enlightenment"
    if not os.access(exe, os.X_OK):
        die("System install is missing enlightenment")
    env = {k: v for k, v in ENV.items() if k != "LD_LIBRARY_PATH"}
    ldd = subprocess.run(["ldd", str(exe)], env=env, stdout=subprocess.PIPE, text=True).stdout
    if not re.search(rf"libecore_wl2.* => {re.escape(str(system_prefix))}/", ldd):
        die(f"{exe} does not load its own EFL")
    helpers = [p for p in (system_prefix / "lib").glob("**/enlightenment/utils/enlightenment_system")]
    st = helpers[0].stat() if helpers else None
    if not st or not (st.st_mode & 0o4000) or st.st_uid != 0:
        die(f"{helpers[0] if helpers else 'enlightenment_system'} is not setuid root")
    print()
    print(f"Enlightenment is installed under {system_prefix}.")
    print(f'Log out and pick "Enlightenment (Wayland) [{system_prefix}]" on the login screen.')
    print("To uninstall:")
    print(f"  sudo rm -rf {system_prefix} {session_dir}/{{wayland-sessions,xsessions}}/rinzai-enlightenment*.desktop")


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog="build_enlightenment.py",
        description="Build EFL, Enlightenment and Terminology into a local prefix.",
        epilog=__doc__.split("\n\n", 1)[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--no-deps", action="store_true", help="do not install system build dependencies")
    p.add_argument("--no-test", action="store_true", help="skip the Xvfb smoke test")
    p.add_argument("--no-fetch", action="store_true", help="build the existing checkouts in SRC_DIR without git fetch")
    p.add_argument("--enlightenment-only", action="store_true",
                   help="skip fetching and building EFL (requires EFL in PREFIX)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--install", dest="system_install", action="store_const", const="yes",
                   help="also install Enlightenment on this machine under SYSTEM_PREFIX "
                        "(default /opt/enlightenment) and add it to the login screen")
    g.add_argument("--no-install", dest="system_install", action="store_const", const="no",
                   help="do not ask about installing on this machine")
    p.set_defaults(system_install="ask")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    src = Path(ENV.get("SRC_DIR", ROOT / "sources"))
    prefix = Path(ENV.get("PREFIX", ROOT / "install"))
    build_dir = Path(ENV.get("BUILD_DIR", ROOT / "build"))
    jobs = ENV.get("JOBS") or str(os.cpu_count() or 1)

    if not args.no_deps:
        install_deps()
    for tool in ("git", "meson", "ninja", "pkg-config", "gperf", "cmake"):
        if not shutil.which(tool):
            die(f"Missing required tool: {tool}")

    src.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir(parents=True, exist_ok=True)
    try:
        prefix.mkdir(parents=True, exist_ok=True)
    except PermissionError:
        as_root(["mkdir", "-p", prefix])

    if not args.no_fetch:
        if not args.enlightenment_only:
            clone_or_update(ENV.get("EFL_URL", "https://github.com/jacobandresen/efl.git"),
                            src / "efl", ENV.get("EFL_REF", "rinzai"))
        clone_or_update(ENV.get("ENLIGHTENMENT_URL", "https://github.com/jacobandresen/enlightenment.git"),
                        src / "enlightenment", ENV.get("ENLIGHTENMENT_REF") or ENV.get("REF") or "rinzai")
        clone_or_update(ENV.get("TERMINOLOGY_URL", "https://github.com/jacobandresen/terminology.git"),
                        src / "terminology", ENV.get("TERMINOLOGY_REF", "rinzai"))
        clone_or_update(ENV.get("TAGAINI_URL", "https://github.com/jacobandresen/tagainijisho.git"),
                        src / "tagainijisho", ENV.get("TAGAINI_REF", "rinzai"))
    if not (src / "tagainijisho" / "CMakeLists.txt").is_file():
        die(f"Missing source tree: {src / 'tagainijisho'}")
    projects = ["enlightenment", "terminology"] if args.enlightenment_only else ["efl", "enlightenment", "terminology"]
    for project in projects:
        if not (src / project / "meson.build").is_file():
            die(f"Missing source tree: {src / project}")

    build_stack(prefix, build_dir, src, jobs, args.enlightenment_only)
    if not args.no_test:
        smoke_test(prefix, build_dir)
    print(f"Built EFL, Enlightenment, Terminology and Tagaini Jisho under: {prefix}")

    choice = args.system_install
    if choice == "ask":
        choice = "no"
        if sys.stdin.isatty() and sys.stdout.isatty():
            print()
            print(f"Enlightenment can also be installed on this machine under {ENV.get('SYSTEM_PREFIX', '/opt/enlightenment')}.")
            print("This builds a second copy for that prefix (several minutes), installs it")
            print("with sudo, and adds Enlightenment (X11 and Wayland) to the login screen.")
            if re.match(r"[YyJj]", input("Install Enlightenment on this machine? [y/N] ") or ""):
                choice = "yes"
    if choice == "yes":
        system_install(args, prefix, build_dir, src, jobs)
    else:
        print(f"To try it in an X session: {prefix}/bin/enlightenment_start")
        print(f"To install it on this machine: {sys.argv[0]} --no-deps --no-fetch --no-test --install")
    return 0


if __name__ == "__main__":
    sys.exit(main())
