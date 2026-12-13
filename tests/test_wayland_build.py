#!/usr/bin/env python3
"""Fast, deterministic static checks for the local Wayland/DRM build.

Cross-platform Python port of test-wayland-build.sh.
Run after ./build_enlightenment.py.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_cmd(cmd, env=None):
    return subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def meson_option(build_dir: Path, name: str, expected: str) -> bool:
    res = run_cmd(["meson", "introspect", "--buildoptions", str(build_dir)])
    if res.returncode != 0:
        return False
    opts = {o["name"]: o["value"] for o in json.loads(res.stdout)}
    return str(opts.get(name)).lower() == expected.lower()


def find_module(prefix: Path, mod_name: str):
    lib = prefix / "lib"
    if not lib.is_dir():
        return None
    for p in lib.rglob("module.so"):
        parts = p.parts
        if "enlightenment" in parts and "modules" in parts and mod_name in parts:
            return p
    return None


def find_utils_dir(prefix: Path):
    lib = prefix / "lib"
    if not lib.is_dir():
        return None
    for p in lib.rglob("utils"):
        if p.is_dir() and p.parent.name == "enlightenment":
            return p
    return None


def same_path(a: str, b: Path) -> bool:
    try:
        return Path(a).resolve() == b.resolve()
    except OSError:
        return a == str(b)


def check_ldd(binary: Path, lib_prefix: str, install_prefix: Path, env=None) -> bool:
    res = run_cmd(["ldd", str(binary)], env=env)
    if res.returncode != 0:
        return False
    resolved_prefix = str(install_prefix.resolve())
    for line in res.stdout.splitlines():
        if lib_prefix not in line or "=>" not in line:
            continue
        rhs = line.split("=>", 1)[1].strip().split()[0]
        if rhs.startswith(str(install_prefix) + "/") or rhs.startswith(resolved_prefix + "/"):
            return True
        try:
            if str(Path(rhs).resolve()).startswith(resolved_prefix + "/"):
                return True
        except OSError:
            pass
    return False


def main(argv=None) -> int:
    build_dir = Path(os.environ.get("BUILD_DIR", str(ROOT / "build"))).resolve()
    prefix = Path(os.environ.get("PREFIX", str(ROOT / "install"))).resolve()

    if sys.platform == "win32":
        print(
            "Note: static ELF/pkg-config build checks target a Linux build tree; "
            "for Windows hosts driving a Linux VM, run tests/run_wayland_vm.py.",
            file=sys.stderr,
        )

    for tool in ("meson", "pkg-config"):
        if not shutil.which(tool):
            print(f"{tool} is required", file=sys.stderr)
            return 1

    for sub in ("efl", "enlightenment", "terminology"):
        coredata = build_dir / sub / "meson-private" / "coredata.dat"
        if not coredata.is_file():
            print(f"{build_dir / sub} is not a configured meson build; run ./build_enlightenment.py", file=sys.stderr)
            return 1

    pkg_env = os.environ.copy()
    pkg_paths = [str(prefix / "lib" / "x86_64-linux-gnu" / "pkgconfig"), str(prefix / "lib" / "pkgconfig")]
    if pkg_env.get("PKG_CONFIG_PATH"):
        pkg_paths.append(pkg_env["PKG_CONFIG_PATH"])
    pkg_env["PKG_CONFIG_PATH"] = os.pathsep.join(pkg_paths)

    lib_env = os.environ.copy()
    lib_paths = [str(prefix / "lib" / "x86_64-linux-gnu"), str(prefix / "lib")]
    if lib_env.get("LD_LIBRARY_PATH"):
        lib_paths.append(lib_env["LD_LIBRARY_PATH"])
    lib_env["LD_LIBRARY_PATH"] = os.pathsep.join(lib_paths)

    clean_env = os.environ.copy()
    clean_env.pop("LD_LIBRARY_PATH", None)

    failures = 0

    def check(desc: str, ok: bool):
        nonlocal failures
        if ok:
            print(f"PASS: {desc}")
        else:
            print(f"FAIL: {desc}", file=sys.stderr)
            failures += 1

    check(
        "system Wayland/DRM/input development packages",
        run_cmd(
            ["pkg-config", "--exists", "wayland-client", "wayland-server", "wayland-egl",
             "wayland-protocols", "libdrm", "libinput", "xkbcommon"],
            env=pkg_env,
        ).returncode == 0,
    )
    check("EFL configured with wl=true", meson_option(build_dir / "efl", "wl", "true"))
    check("EFL configured with drm=true", meson_option(build_dir / "efl", "drm", "true"))
    check("EFL configured with input=true", meson_option(build_dir / "efl", "input", "true"))
    check("Enlightenment configured with wl=true", meson_option(build_dir / "enlightenment", "wl", "true"))
    e_prefix_opt = ""
    intro = run_cmd(["meson", "introspect", "--buildoptions", str(build_dir / "enlightenment")])
    if intro.returncode == 0:
        opts = {o["name"]: o["value"] for o in json.loads(intro.stdout)}
        e_prefix_opt = str(opts.get("prefix", ""))
    check("Enlightenment configured against EFL in " + str(prefix),
          bool(e_prefix_opt) and same_path(e_prefix_opt, prefix))

    pc_prefix = run_cmd(["pkg-config", "--variable=prefix", "ecore-wl2"], env=pkg_env).stdout.strip()
    efl_pc = (
        run_cmd(["pkg-config", "--exists", "ecore-wl2", "ecore-drm2", "elput"], env=pkg_env).returncode == 0
        and bool(pc_prefix) and same_path(pc_prefix, prefix)
    )
    check("installed EFL provides ecore-wl2, ecore-drm2 and elput", efl_pc)

    e_start = prefix / "bin" / "enlightenment_start"
    check("enlightenment_start is installed and executable", e_start.is_file() and os.access(e_start, os.X_OK))

    wl_drm_so = find_module(prefix, "wl_drm")
    check("Wayland DRM backend module (wl_drm) is installed", wl_drm_so is not None)
    check(
        "wl_drm module has Wayland watermark removed",
        wl_drm_so is not None and b"__e_wl_watermark" not in wl_drm_so.read_bytes(),
    )
    check("Wayland desktop shell module is installed", find_module(prefix, "wl_desktop_shell") is not None)

    utils_dir = find_utils_dir(prefix)
    setuid_ok = False
    if utils_dir is not None:
        setuid_ok = True
        for helper in ("enlightenment_system", "enlightenment_sys", "enlightenment_ckpasswd"):
            p = utils_dir / helper
            if not p.is_file():
                setuid_ok = False
                break
            st = p.stat()
            if not (st.st_mode & stat.S_ISUID) or st.st_uid != 0:
                setuid_ok = False
                break
    check("privileged helpers are setuid root (enlightenment_system, _sys, _ckpasswd)", setuid_ok)

    da_e = prefix / "share" / "locale" / "da" / "LC_MESSAGES" / "enlightenment.mo"
    da_efl = prefix / "share" / "locale" / "da" / "LC_MESSAGES" / "efl.mo"
    check(
        "Danish translations for EFL and Enlightenment are installed",
        da_e.is_file() and da_e.stat().st_size > 0 and da_efl.is_file() and da_efl.stat().st_size > 0,
    )

    e_bin = prefix / "bin" / "enlightenment"
    check(
        "enlightenment binary links against the local ecore-wl2",
        e_bin.is_file() and check_ldd(e_bin, "libecore_wl2", prefix, env=lib_env),
    )

    term_bin = prefix / "bin" / "terminology"
    term_desktop = prefix / "share" / "applications" / "terminology.desktop"
    check(
        "Terminology is installed with its desktop entry",
        term_bin.is_file() and os.access(term_bin, os.X_OK) and term_desktop.is_file(),
    )
    check(
        "terminology links against the local EFL",
        term_bin.is_file() and check_ldd(term_bin, "libelementary", prefix, env=clean_env),
    )

    if failures:
        print(f"Wayland build test failed: {failures} check(s) failed.", file=sys.stderr)
        return 1
    print("Wayland build test passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
