#!/usr/bin/env python3
"""Guest setup for the rinzai VM test; runs inside the Ubuntu or Arch VM as root.

Installs runtime packages, builds EFL, Enlightenment and Terminology with the
same build script as the host, configures the Danish locale/keyboard, a fresh
Enlightenment profile and sit.py, and tty1 autologin (or GDM with GDM_MODE=1
for the DRM-master handoff check). Standard library only.
"""
import glob
import hashlib
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

USER = "e"
HOME = Path("/home") / USER
PREFIX = Path("/opt/enlightenment")  # root-owned like a real install: setuid helpers stay root
GDM_MODE = os.environ.get("GDM_MODE", "0") == "1"
ENV = dict(os.environ, DEBIAN_FRONTEND="noninteractive")


class ProvisionError(Exception):
    pass


def sh(*cmd, check=True, **kw):
    res = subprocess.run([str(c) for c in cmd], env=kw.pop("env", ENV), **kw)
    if check and res.returncode != 0:
        raise ProvisionError(f"command failed ({res.returncode}): {' '.join(map(str, cmd))}")
    return res


def write(path, text, mode=0o644):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def chown_tree(path):
    pw = pwd.getpwnam(USER)
    for root, dirs, files in os.walk(path):
        for n in [root] + [os.path.join(root, f) for f in dirs + files]:
            try:
                os.lchown(n, pw.pw_uid, pw.pw_gid)
            except FileNotFoundError:
                pass


def as_user(*cmd, **kw):
    return sh("sudo", "-u", USER, "-H", *cmd, **kw)


def eet(*args, **kw):
    env = dict(ENV, LD_LIBRARY_PATH=f"{PREFIX}/lib/x86_64-linux-gnu:{PREFIX}/lib")
    return sh(PREFIX / "bin/eet", *args, env=env, **kw)


# ------------------------------------------------------------------ steps
def install_packages():
    print("== installing runtime packages", flush=True)
    if shutil.which("apt-get"):
        apt = ["apt-get", "-o", "DPkg::Lock::Timeout=600", "-o", "Acquire::Retries=3"]
        # An earlier VM run stopped mid-install leaves dpkg half-configured.
        sh("env", "DEBIAN_FRONTEND=noninteractive", "dpkg", "--configure", "-a")
        sh(*apt, "update")
        sh(*apt, "install", "-y", "--no-install-recommends",
           "locales", "keyboard-configuration", "console-setup", "vim",
           "libgtk-3-0t64", "libasound2t64", "libdbus-glib-1-2", "libpci3", "qt6-wayland", "fcitx5", "fcitx5-mozc", "zenity",
           "libgl1-mesa-dri", "libegl-mesa0", "fonts-dejavu-core", "dbus-user-session", "git", "sudo")
        if GDM_MODE:
            sh(*apt, "install", "-y", "--no-install-recommends", "gdm3")
        return "gdm3", Path("/etc/gdm3/custom.conf")
    if shutil.which("pacman"):
        sh("pacman", "-Syu", "--needed", "--noconfirm",
           "vim", "gtk3", "alsa-lib", "dbus-glib", "pciutils", "qt6-wayland", "fcitx5", "fcitx5-mozc", "zenity", "mesa", "ttf-dejavu", "dbus", "git", "sudo", "xorg-xkbcomp", "python")
        if GDM_MODE:
            sh("pacman", "-S", "--needed", "--noconfirm", "gdm", "accountsservice")
        return "gdm", Path("/etc/gdm/custom.conf")
    raise ProvisionError("Unsupported package manager (expected apt-get or pacman)")


def configure_gdm(gdm_conf: Path):
    sh("chpasswd", input="e:rinzai\n", text=True)
    write(gdm_conf, "[daemon]\nWaylandEnable=true\nAutomaticLoginEnable=true\nAutomaticLogin=e\n"
                    "DefaultSession=enlightenment-wayland.desktop\n")
    write("/var/lib/AccountsService/users/e", "[User]\nSession=enlightenment-wayland\n")


def configure_locale():
    print("== configuring Danish locale and keyboard", flush=True)
    gen = Path("/etc/locale.gen")
    text = gen.read_text() if gen.exists() else ""
    text = re.sub(r"^# *(da_DK\.UTF-8 UTF-8)", r"\1", text, flags=re.M)
    if not re.search(r"^da_DK\.UTF-8 UTF-8", text, re.M):
        text += "da_DK.UTF-8 UTF-8\n"
    gen.write_text(text)
    sh("locale-gen")
    if shutil.which("update-locale"):
        sh("update-locale", "LANG=da_DK.UTF-8", "LANGUAGE=da:en")
        write("/etc/default/keyboard",
              'XKBMODEL="pc105"\nXKBLAYOUT="dk"\nXKBVARIANT=""\nXKBOPTIONS=""\nBACKSPACE="guess"\n')
    else:
        write("/etc/locale.conf", "LANG=da_DK.UTF-8\nLANGUAGE=da:en\n")
        write("/etc/vconsole.conf", "KEYMAP=dk\n")


def digest(*paths):
    h = hashlib.sha256()
    for p in paths:
        h.update(Path(p).read_bytes())
    return h.hexdigest()


def read(p):
    try:
        return Path(p).read_text().strip()
    except OSError:
        return ""


def build():
    print("== building EFL, Enlightenment, Terminology and Tagaini Jisho", flush=True)
    src = HOME / "sources"
    script = HOME / "build_enlightenment.py"
    efl_stamp = digest(src / ".efl-id", script)
    stamp = digest(src / ".efl-id", src / ".enlightenment-id", src / ".terminology-id", src / ".tagainijisho-id",
                   script, HOME / "sit.py")
    if (os.access(PREFIX / "bin/enlightenment_start", os.X_OK) and os.access(PREFIX / "bin/terminology", os.X_OK)
            and os.access(PREFIX / "bin/tagainijisho", os.X_OK)
            and read(HOME / ".build-stamp") == stamp):
        print(f"build is up to date ({stamp})", flush=True)
        return
    chown_tree(HOME)
    args, clean_dir = [], HOME / "build"
    have_efl = any((PREFIX / d / "ecore-wl2.pc").is_file()
                   for d in ("lib/x86_64-linux-gnu/pkgconfig", "lib/pkgconfig"))
    if read(HOME / ".efl-build-stamp") == efl_stamp and have_efl:
        args, clean_dir = ["--no-deps", "--enlightenment-only"], HOME / "build/enlightenment"

    def run_build():
        return as_user("env", f"PREFIX={PREFIX}", f"SRC_DIR={src}", f"BUILD_DIR={HOME / 'build'}",
                       "python3", script, "--no-fetch", "--no-test", "--no-install", *args, check=False).returncode
    # A build tree damaged by an earlier unclean VM shutdown can fail an
    # incremental build; retry once from a clean build directory.
    if run_build() != 0:
        print("incremental build failed; retrying from a clean build directory", file=sys.stderr, flush=True)
        shutil.rmtree(clean_dir, ignore_errors=True)
        if run_build() != 0:
            raise ProvisionError("build_enlightenment.py failed")
    os.sync()
    (HOME / ".efl-build-stamp").write_text(efl_stamp + "\n")
    (HOME / ".build-stamp").write_text(stamp + "\n")
    os.sync()


def check_install():
    if not os.access(PREFIX / "bin/enlightenment_start", os.X_OK):
        raise ProvisionError("enlightenment_start was not installed")
    if not (os.access(PREFIX / "bin/terminology", os.X_OK) and (PREFIX / "share/applications/terminology.desktop").is_file()):
        raise ProvisionError(f"terminology was not installed under {PREFIX}")
    wl_drm = glob.glob(f"{PREFIX}/lib/**/enlightenment/modules/wl_drm/*/module.so", recursive=True)
    if not wl_drm or b"__e_wl_watermark" in Path(wl_drm[0]).read_bytes():
        raise ProvisionError("wl_drm module check failed")
    utils = glob.glob(f"{PREFIX}/lib/**/enlightenment/utils", recursive=True)
    if not utils:
        raise ProvisionError(f"enlightenment utils dir not found under {PREFIX}/lib")
    for name in ("enlightenment_system", "enlightenment_sys", "enlightenment_ckpasswd"):
        st = (Path(utils[0]) / name).stat()
        if not (st.st_mode & 0o4000) or st.st_uid != 0:
            raise ProvisionError(f"{Path(utils[0]) / name} is not setuid root")


# Shell text for the generated session scripts.
DATA_DIRS = (f"{PREFIX}/share:" + "$" + "{XDG_DATA_DIRS:-/usr/local/share:/usr/share}:/var/lib/snapd/desktop")
SESSION_ID = "$" + "{XDG_SESSION_ID:-none}"
WAYLAND_UNSET = "$" + "{WAYLAND_DISPLAY:-}"


def install_gdm_session():
    write("/usr/local/bin/rinzai-enlightenment-wayland", "\n".join([
        "#!/bin/sh",
        f"export PATH={PREFIX}/bin:$PATH:/snap/bin",
        f'export XDG_DATA_DIRS="{DATA_DIRS}"',
        f'echo "=== enlightenment session start $(date -Is) session={SESSION_ID}" >>"$HOME/wayland.log"',
        "export EINA_LOG_BACKTRACE=1",
        f'exec {PREFIX}/bin/enlightenment_start -profile standard >>"$HOME/wayland.log" 2>&1', ""]), 0o755)
    desktop = (PREFIX / "share/wayland-sessions/enlightenment-wayland.desktop").read_text()
    desktop = re.sub(r"^TryExec=.*$", "TryExec=/usr/local/bin/rinzai-enlightenment-wayland", desktop, flags=re.M)
    desktop = re.sub(r"^Exec=.*$", "Exec=/usr/local/bin/rinzai-enlightenment-wayland", desktop, flags=re.M)
    write("/usr/share/wayland-sessions/enlightenment-wayland.desktop", desktop)


def configure_session(gdm_service):
    print("== configuring the Enlightenment session", flush=True)
    write(HOME / "start-enlightenment.sh", "\n".join([
        "#!/bin/bash",
        "export LANG=da_DK.UTF-8",
        "export LANGUAGE=da:en",
        "export XKB_DEFAULT_MODEL=pc105",
        "export XKB_DEFAULT_LAYOUT=dk",
        f"export PATH={PREFIX}/bin:/usr/local/bin:/usr/bin:/bin:/snap/bin",
        f'export XDG_DATA_DIRS="{DATA_DIRS}"',
        "unset DISPLAY WAYLAND_DISPLAY",
        f'echo "=== enlightenment session start $(date -Is) tty=$(tty) session={SESSION_ID}" >>"$HOME/wayland.log"',
        "export EINA_LOG_BACKTRACE=1",
        f'exec {PREFIX}/bin/enlightenment_start -profile standard >>"$HOME/wayland.log" 2>&1', ""]), 0o755)
    write(HOME / ".bash_profile", "\n".join([
        "[[ -f ~/.bashrc ]] && . ~/.bashrc",
        f'if [[ "$(tty)" == /dev/tty1 && -z "{WAYLAND_UNSET}" && ! -e ~/.no-enlightenment ]]; then',
        "  exec ~/start-enlightenment.sh",
        "fi", ""]))
    dropin = Path("/etc/systemd/system/getty@tty1.service.d/autologin.conf")
    dropin.parent.mkdir(parents=True, exist_ok=True)
    if GDM_MODE:
        dropin.unlink(missing_ok=True)
        sh("systemctl", "enable", gdm_service)
        sh("systemctl", "set-default", "graphical.target")
    else:
        sh("systemctl", "disable", gdm_service, check=False, stderr=subprocess.DEVNULL)
        sh("systemctl", "set-default", "multi-user.target")
        write(dropin, f"[Service]\nExecStart=\nExecStart=-/sbin/agetty --autologin {USER} --noclear %I $TERM\n")

    # Stop the previous boot's session before wiping ~/.e and wayland.log so
    # it cannot write back stale config or log entries.
    sh("systemctl", "stop", gdm_service, "getty@tty1.service", check=False, stderr=subprocess.DEVNULL)
    sh("pkill", "-u", USER, "-x", "enlightenment_start|enlightenment", check=False)
    for _ in range(10):
        if sh("pgrep", "-u", USER, "-x", "enlightenment_start|enlightenment", check=False,
              stdout=subprocess.DEVNULL).returncode != 0:
            break
        time.sleep(0.3)
    # Fresh E config every provision (no first-run wizard: -profile standard).
    for p in (".e", ".config/terminology", ".config/menus", "wayland.log", ".e-crashdump.txt"):
        target = HOME / p
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)


def danish_profile():
    """The standard profile hard-codes en_US.UTF-8 (exported as LANG to every app)
    and a "us" layout (overriding XKB_DEFAULT_LAYOUT); set both to Danish."""
    src = PREFIX / "share/enlightenment/data/config/standard"
    dst = HOME / ".e/e/config/standard"
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        txt = Path(td) / "e.txt"
        eet("-d", src / "e.cfg", "config", txt)
        text = txt.read_text()
        text = re.sub(r'value "language" string: "[^"]*";', 'value "language" string: "da_DK.UTF-8";', text)
        text = re.sub(r'value "xkb\.default_model" string: "[^"]*";', 'value "xkb.default_model" string: "pc105";', text)

        def layouts(m):
            b = re.sub(r'value "name" string: "[^"]*";', 'value "name" string: "dk";', m.group(0))
            return re.sub(r'value "model" string: "[^"]*";', 'value "model" string: "pc105";', b)
        text = re.sub(r'group "xkb\.used_layouts" list \{.*?\n    \}', layouts, text, flags=re.S)
        txt.write_text(text)
        eet("-e", dst / "e.cfg", "config", txt, "1")
        eet("-d", dst / "e.cfg", "config", txt)
        text = txt.read_text()
    if 'value "language" string: "da_DK.UTF-8";' not in text:
        raise ProvisionError("failed to set Enlightenment's language to da_DK.UTF-8")
    m = re.search(r'E_Config_XKB_Layout[^\n]*\n[^\n]*\n[^\n]*', text)
    if not m or '"dk"' not in m.group(0) or '"pc105"' not in m.group(0):
        raise ProvisionError("failed to set Enlightenment's keyboard layout to dk/pc105")
    chown_tree(HOME)
    return dst


def install_firefox():
    """rinzai's Firefox fork, built on the host (build_firefox.py build) and
    shipped as ~/firefox.tar.xz with its policies."""
    print("== installing rinzai Firefox", flush=True)
    tarball, policies = HOME / "firefox.tar.xz", HOME / "firefox-policies.json"
    if not tarball.is_file() or not policies.is_file():
        print("WARNING: no Firefox package was shipped; Firefox is not installed", flush=True)
        return
    sh("env", f"PREFIX={PREFIX}", f"FIREFOX_POLICIES={policies}", "python3", HOME / "build_firefox.py",
       "install", tarball)
    if not os.access(PREFIX / "bin/firefox", os.X_OK):
        raise ProvisionError("firefox was not installed")


def run_sit(profile_dst: Path):
    # After the profile copy: sit.py adds the desktop clock to that e.cfg.
    as_user("python3", HOME / "sit.py")
    for menu in (HOME / ".e/e/applications/menu/favorite.menu", HOME / ".config/menus/applications.menu"):
        text = menu.read_text()
        for want in ("<Filename>terminology.desktop</Filename>", "<Filename>tagainijisho.desktop</Filename>"):
            if want not in text:
                raise ProvisionError(f"{menu} lacks {want}")
        if "<Filename>firefox.desktop</Filename>" not in text and (PREFIX / "bin/firefox").exists():
            raise ProvisionError(f"{menu} lacks Firefox")
    out = eet("-d", profile_dst / "e.cfg", "config", "/dev/stdout", stdout=subprocess.PIPE, text=True).stdout
    if '"clock.desk"' not in out:
        raise ProvisionError("sit.py did not add the desktop clock")


def remove_chromium_snap():
    """Earlier rinzai guests had Chromium; Firefox replaced it."""
    if shutil.which("snap") and sh("snap", "list", "chromium", check=False, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL).returncode == 0:
        sh("snap", "remove", "--purge", "chromium")


def remove_cups_snap():
    """Ubuntu's chromium snap pulls in the cups snap, whose run-cupsd always writes
    "Port 631" (IPP on every interface; no setting changes that). The test guest
    does not print, so drop it rather than allowlist an exposed port."""
    if shutil.which("snap") and sh("snap", "list", "cups", check=False, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL).returncode == 0:
        sh("snap", "remove", "--purge", "cups")
        print("== removed the cups snap (IPP on 0.0.0.0:631)", flush=True)


def main():
    if os.geteuid() != 0:
        raise ProvisionError("provision.py must run as root")
    pwd.getpwnam(USER)
    gdm_service, gdm_conf = install_packages()
    if GDM_MODE:
        configure_gdm(gdm_conf)
    configure_locale()
    remove_chromium_snap()
    remove_cups_snap()
    build()
    check_install()
    install_firefox()
    if GDM_MODE:
        install_gdm_session()
    configure_session(gdm_service)
    profile = danish_profile()
    run_sit(profile)
    sh("systemctl", "daemon-reload")
    print("provision: ok", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ProvisionError, OSError, KeyError) as exc:
        print(f"provision: failed: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
