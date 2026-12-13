#!/usr/bin/env python3
"""Build rinzai's minimal Firefox fork and install it into the rinzai prefix.

  build_firefox.py build             mach build + package (hours on 4 cores)
  build_firefox.py install TARBALL   unpack into PREFIX/lib/firefox, add the
                                     rinzai policies, PREFIX/bin/firefox and
                                     PREFIX/share/applications/firefox.desktop

Environment: PREFIX (default ./install), SRC_DIR (default ./sources),
FIREFOX_POLICIES (default SRC_DIR/firefox/rinzai/policies.json).
Standard library only.
"""
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = os.environ

DESKTOP = """[Desktop Entry]
Type=Application
Name=Firefox
GenericName=Web Browser
Comment=Minimal Firefox (rinzai)
Exec={prefix}/bin/firefox %u
Icon={prefix}/lib/firefox/browser/chrome/icons/default/default128.png
Terminal=false
Categories=Network;WebBrowser;
MimeType=text/html;x-scheme-handler/http;x-scheme-handler/https;
StartupWMClass=firefox
"""


def die(msg):
    print(f"build_firefox.py: {msg}", file=sys.stderr)
    sys.exit(1)


def package_path(src: Path):
    dist = ROOT / "build" / "firefox" / "dist"
    found = sorted(dist.glob("firefox-*.tar.*"))
    return found[-1] if found else None


def build(src: Path):
    mozconfig = src / "rinzai" / "mozconfig"
    if not mozconfig.is_file():
        die(f"{mozconfig} is missing; is {src} the rinzai Firefox fork?")
    env = dict(ENV, MOZCONFIG=str(mozconfig))
    for cmd in (["./mach", "--no-interactive", "build"], ["./mach", "package"]):
        if subprocess.run(cmd, cwd=src, env=env).returncode != 0:
            die(" ".join(cmd) + " failed")
    pkg = package_path(src)
    if not pkg:
        die("mach package produced no tarball")
    print(pkg)


def safe_members(tar: tarfile.TarFile):
    for m in tar.getmembers():
        p = Path(m.name)
        if p.is_absolute() or ".." in p.parts or not p.parts or p.parts[0] != "firefox":
            die(f"unexpected path in package: {m.name}")
        if m.issym() or m.islnk():
            die(f"links are not expected in the package: {m.name}")
        yield m


def install(tarball: Path, prefix: Path, src: Path):
    policies = Path(ENV.get("FIREFOX_POLICIES") or src / "rinzai" / "policies.json")
    if not policies.is_file():
        die(f"{policies} is missing")
    lib = prefix / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=lib) as td:
        with tarfile.open(tarball) as tar:
            tar.extractall(td, members=list(safe_members(tar)))
        new = Path(td) / "firefox"
        (new / "distribution").mkdir(exist_ok=True)
        shutil.copy2(policies, new / "distribution" / "policies.json")
        dest = lib / "firefox"
        if dest.exists():
            shutil.rmtree(dest)
        new.rename(dest)
    (prefix / "bin").mkdir(exist_ok=True)
    link = prefix / "bin" / "firefox"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(prefix / "lib" / "firefox" / "firefox")
    apps = prefix / "share" / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    (apps / "firefox.desktop").write_text(DESKTOP.format(prefix=prefix))
    allow_userns(prefix / "lib" / "firefox")
    print(f"installed Firefox under {prefix / 'lib' / 'firefox'}")


APPARMOR = """abi <abi/4.0>,
include <tunables/global>

# rinzai's Firefox: unconfined, but allowed the unprivileged user
# namespaces its content sandbox is built on (as Ubuntu's own profile).
profile rinzai-firefox {dir}/{{firefox,firefox-bin,glxtest,vaapitest}} flags=(unconfined) {{
  userns,

  include if exists <local/rinzai-firefox>
}}
"""


def allow_userns(ffdir: Path):
    """Ubuntu (kernel.apparmor_restrict_unprivileged_userns=1) denies user
    namespaces to unprofiled programs, which leaves Firefox's sandbox without
    its pid/network namespaces."""
    knob = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
    if not knob.is_file() or knob.read_text().strip() != "1":
        return
    parser = shutil.which("apparmor_parser")
    if os.geteuid() != 0 or not parser or not Path("/etc/apparmor.d").is_dir():
        print("warning: user namespaces are restricted by AppArmor; run the install as root "
              "so Firefox's sandbox gets its AppArmor profile", file=sys.stderr)
        return
    if any(c in str(ffdir) for c in " {}[]*?,\"\n"):
        die(f"{ffdir}: path not usable in an AppArmor profile")
    prof = Path("/etc/apparmor.d/rinzai-firefox")
    prof.write_text(APPARMOR.format(dir=ffdir))
    subprocess.run([parser, "-r", str(prof)], check=True)


def main(argv):
    src = Path(ENV.get("SRC_DIR", ROOT / "sources")) / "firefox"
    prefix = Path(ENV.get("PREFIX", ROOT / "install"))
    if argv[:1] == ["build"]:
        build(src)
    elif argv[:1] == ["install"] and len(argv) == 2:
        install(Path(argv[1]), prefix, src)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
