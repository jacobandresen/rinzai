#!/usr/bin/env python3
"""Cross-platform (Linux, Windows, macOS) VM orchestrator for Enlightenment Wayland tests.

Boots an Ubuntu or Arch VM under QEMU, builds EFL, Enlightenment, and Terminology
inside it from the host's checked-out sources, logs user "e" into a real Wayland
DRM/KMS session, and runs the pytest UI suite in tests/ui (on the uitest library).

Works on Windows hosts as well as Linux:
  - Uses pure-Python ISO9660 NoCloud seed generation (no cloud-localds needed)
  - Uses pure-Python HTTP download + SHA256 verification (no curl/sha256sum needed)
  - Uses TCP QMP on Windows (Unix socket on POSIX)
  - Auto-selects KVM (Linux), WHPX/TCG (Windows), or HVF/TCG (macOS)

Environment:
  DISTRO            guest OS: ubuntu or arch (default: host /etc/os-release ID, or ubuntu on Windows)
  VM_DIR            state dir (default: .vm for ubuntu, .vm-arch for arch)
  UBUNTU_CODENAME   Ubuntu guest release (default: host codename on Ubuntu hosts, else resolute)
  SSH_PORT          host port forwarded to guest SSH (default: 2222)
  QMP_PORT          TCP QMP port on Windows or when QMP_TRANSPORT=tcp (default: 4444)
  VM_MEMORY/VM_CPUS guest resources (default: 4096 MiB / os.cpu_count())
  QEMU_ACCEL        override QEMU accelerator (e.g. kvm, whpx:tcg, tcg)
  REBUILD=1         discard the guest disk and provision from scratch
  KEEP_VM=1         leave the VM running afterwards
  GDM=1             boot through GDM and run the stale-cursor handoff test
  SCREEN            guest display size (default: 1280x800; try 3840x2160 for 4K)
"""
import datetime
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
sys.path.insert(0, str(TESTS / "vm"))
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(ROOT))  # uitest

import cidata
import qmp as qmp_mod


def log(msg: str):
    now = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{now}] {msg}", flush=True)


def fail(msg: str):
    print(f"VM Wayland test failed: {msg}", file=sys.stderr)
    raise SystemExit(1)


DEFAULT_UBUNTU = "resolute"


def read_os_release() -> dict:
    info = {}
    p = Path("/etc/os-release")
    if not p.is_file():
        return info
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" not in line or line.startswith("#"):
            continue
        k, v = line.split("=", 1)
        info[k.strip()] = v.strip().strip('"')
    return info


from uitest.vm import (  # noqa: E402  generic QEMU plumbing
    FileLock, build_qemu_cmd, disk_backing_ok, download_file, port_available, sha256_file, ssh_opts)


def main(argv=None) -> int:
    os_rel = read_os_release()
    host_id = os_rel.get("ID", "ubuntu")
    host_ver = os_rel.get("VERSION_ID", "")
    distro = os.environ.get("DISTRO", host_id if sys.platform.startswith("linux") else "ubuntu")
    src_dir = Path(os.environ.get("SRC_DIR", str(ROOT / "sources")))

    if distro == "ubuntu":
        vm_dir = Path(os.environ.get("VM_DIR", str(ROOT / ".vm")))
        # The host's release only when the host is Ubuntu (a Debian or Arch host's
        # codename is not an Ubuntu image). EFL needs PipeWire >= 1.4, which
        # noble (1.0.5) lacks, so default to the current LTS.
        host_codename = os_rel.get("VERSION_CODENAME", "") if host_id == "ubuntu" else ""
        codename = os.environ.get("UBUNTU_CODENAME", host_codename or DEFAULT_UBUNTU)
        image_base = os.environ.get("IMAGE_BASE_URL", f"https://cloud-images.ubuntu.com/{codename}/current")
        image_name = f"{codename}-server-cloudimg-amd64.img"
        checksum_url = f"{image_base}/SHA256SUMS"
        vm_label = codename
    elif distro in ("arch", "archlinux"):
        distro = "arch"
        vm_dir = Path(os.environ.get("VM_DIR", str(ROOT / ".vm-arch")))
        codename = ""
        image_base = os.environ.get("IMAGE_BASE_URL", "https://geo.mirror.pkgbuild.com/images/latest")
        image_name = "Arch-Linux-x86_64-cloudimg.qcow2"
        checksum_url = f"{image_base}/{image_name}.SHA256"
        vm_label = "arch"
    else:
        print(f"Unsupported DISTRO='{distro}' (expected ubuntu or arch)", file=sys.stderr)
        return 2

    image = vm_dir / image_name
    disk = vm_dir / "enlightenment-test.qcow2"
    seed = vm_dir / "seed.img"
    pid_file = vm_dir / "qemu.pid"
    serial_log = vm_dir / "serial.log"
    artifacts = vm_dir / "artifacts"
    key_path = vm_dir / "id_ed25519"

    ssh_port = int(os.environ.get("SSH_PORT", "2222"))
    qmp_port = int(os.environ.get("QMP_PORT", "4444"))
    use_tcp_qmp = (sys.platform == "win32") or (os.environ.get("QMP_TRANSPORT") == "tcp")
    qmp_endpoint = f"tcp:127.0.0.1:{qmp_port}" if use_tcp_qmp else str(vm_dir / "qmp.sock")
    vm_memory = int(os.environ.get("VM_MEMORY", "4096"))
    vm_cpus = int(os.environ.get("VM_CPUS", str(os.cpu_count() or 2)))
    rebuild = os.environ.get("REBUILD", "0") == "1"
    keep_vm = os.environ.get("KEEP_VM", "0") == "1"
    gdm_mode = os.environ.get("GDM", "0") == "1"
    boot_timeout = int(os.environ.get("BOOT_TIMEOUT", "600"))
    provision_timeout = int(os.environ.get("PROVISION_TIMEOUT", "5400"))
    session_timeout = int(os.environ.get("SESSION_TIMEOUT", "180"))
    screen = os.environ.get("SCREEN", "1280x800")
    allow_dirty = os.environ.get("ALLOW_DIRTY", "0") == "1"

    # Preflight checks
    for tool in ("qemu-img", "qemu-system-x86_64", "ssh", "scp", "ssh-keygen", "git"):
        if not shutil.which(tool):
            fail(f"{tool} is required in PATH")
    if sys.platform.startswith("linux") and not os.environ.get("QEMU_ACCEL"):
        if not (os.access("/dev/kvm", os.R_OK | os.W_OK)):
            fail("/dev/kvm is not accessible; add yourself to the kvm group or set QEMU_ACCEL=tcg")

    for proj in ("efl", "enlightenment", "terminology", "tagainijisho"):
        pdir = src_dir / proj
        if subprocess.run(["git", "-C", str(pdir), "rev-parse", "HEAD"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
            fail(f"{pdir} is not a git checkout; run ./build_enlightenment.py first")
        if not allow_dirty:
            if subprocess.run(["git", "-C", str(pdir), "diff-index", "--quiet", "HEAD", "--"]).returncode != 0:
                fail(f"{pdir} has uncommitted changes (commit them or set ALLOW_DIRTY=1)")

    vm_dir.mkdir(parents=True, exist_ok=True)
    stale = [p for p in (vm_dir, vm_dir / ".lock", artifacts) if p.exists() and not os.access(p, os.W_OK)]
    if stale:
        # Typically left behind by an earlier run under sudo.
        fail(f"{stale[0]} is not writable by you; fix with: sudo chown -R \"$(id -un):\" '{vm_dir}'")
    artifacts.mkdir(parents=True, exist_ok=True)
    lock = FileLock(vm_dir / ".lock")
    if not lock.acquire():
        fail(f"another VM test run holds {vm_dir / '.lock'}")

    qemu_proc = None

    def guest_run(cmd: str, capture=True, timeout=None):
        return subprocess.run(
            ["ssh", *ssh_opts(key_path), "-p", str(ssh_port), "e@127.0.0.1", cmd],
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )

    def to_guest(files, remote_dir: str):
        subprocess.run(
            ["scp", "-q", *ssh_opts(key_path), "-P", str(ssh_port), *[str(f) for f in files], f"e@127.0.0.1:{remote_dir}"],
            check=True,
        )

    def qemu_alive() -> bool:
        if qemu_proc is not None:
            return qemu_proc.poll() is None
        if pid_file.is_file():
            try:
                pid = int(pid_file.read_text().strip())
                os.kill(pid, 0)
                return True
            except (ValueError, OSError):
                return False
        return False

    def stop_vm():
        nonlocal qemu_proc
        if qemu_alive():
            try:
                guest_run("sync; sudo systemctl poweroff", timeout=20)
            except Exception:
                try:
                    with qmp_mod.QMP(qmp_endpoint, timeout=5) as q:
                        q.cmd("system_powerdown")
                except Exception:
                    pass
            deadline = time.monotonic() + 60
            while qemu_alive() and time.monotonic() < deadline:
                time.sleep(0.5)
            if qemu_alive():
                print("warning: guest did not power off in 60s; forcing QEMU to quit", file=sys.stderr)
                try:
                    with qmp_mod.QMP(qmp_endpoint, timeout=5) as q:
                        q.cmd("quit")
                except Exception:
                    pass
                time.sleep(2)
                if qemu_proc is not None and qemu_proc.poll() is None:
                    qemu_proc.kill()
                elif pid_file.is_file():
                    try:
                        os.kill(int(pid_file.read_text().strip()), 9)
                    except OSError:
                        pass
        pid_file.unlink(missing_ok=True)
        if not use_tcp_qmp:
            Path(qmp_endpoint).unlink(missing_ok=True)
        qemu_proc = None

    def collect_diagnostics():
        if not qemu_alive():
            return
        try:
            ppm = artifacts / "failure.ppm"
            with qmp_mod.QMP(qmp_endpoint, timeout=10) as q:
                q.cmd("screendump", filename=str(ppm))
            qmp_mod.to_png(ppm, artifacts / "failure.png")
        except Exception:
            pass
        for remote, local in (
            ("cat ~/wayland.log", "wayland.log"),
            ("cat ~/.e-log.log", "e-log.log"),
            ("sed -n '/^eina_btlog << EOF/,/^EOF/{/^eina_btlog/d;/^EOF/q;p}' ~/.e-log.log | "
             "/opt/enlightenment/bin/eina_btlog 2>&1 || true", "e-btlog.txt"),
            ("cat ~/.e-crashdump.txt", "e-crashdump.txt"),
            ("sudo journalctl -b --no-pager -n 300", "journal.log"),
        ):
            try:
                res = guest_run(remote, timeout=15)
                (artifacts / local).write_text(res.stdout, encoding="utf-8")
            except Exception:
                pass
        print(f"Diagnostics: {artifacts} (serial log: {serial_log})", file=sys.stderr)

    status = 1
    try:
        if qemu_alive():
            log("stopping stale VM from a previous run")
            stop_vm()
        if not port_available(ssh_port):
            fail(f"TCP port {ssh_port} is in use; set SSH_PORT")
        if use_tcp_qmp and not port_available(qmp_port):
            fail(f"TCP port {qmp_port} is in use; set QMP_PORT")
        for f in artifacts.iterdir():
            if f.is_file():
                f.unlink()

        # Download & verify guest image
        if not (image.is_file() and image.stat().st_size > 0):
            log(f"downloading {image_base}/{image_name}")
            download_file(f"{image_base}/{image_name}", image)
        sha_stamp = vm_dir / f"{image_name}.sha256-ok"
        if not (sha_stamp.is_file() and sha_stamp.stat().st_size > 0):
            with urllib.request.urlopen(checksum_url, timeout=60) as resp:
                sums = resp.read().decode("utf-8", errors="replace")
            expected = ""
            for line in sums.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[1].lstrip("*") == image_name:
                    expected = parts[0]
                    break
            if not expected:
                fail(f"could not obtain checksum for {image_name}")
            actual = sha256_file(image)
            if actual != expected:
                image.unlink(missing_ok=True)
                fail(f"checksum mismatch for {image_name} (deleted; rerun to download again)")
            sha_stamp.write_text(expected + "\n", encoding="utf-8")

        if rebuild or (disk.is_file() and not disk_backing_ok(disk, image)):
            disk.unlink(missing_ok=True)
        if not (disk.is_file() and disk.stat().st_size > 0):
            subprocess.run(
                ["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2", "-b", str(image), str(disk), "40G"],
                check=True,
            )
        if not (key_path.is_file() and key_path.stat().st_size > 0):
            subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "enlightenment-vm-test", "-f", str(key_path)],
                check=True,
            )

        pubkey = (vm_dir / "id_ed25519.pub").read_text(encoding="utf-8").strip()
        user_data = (
            "#cloud-config\n"
            "users:\n"
            "  - name: e\n"
            "    uid: 1000\n"
            "    groups: [adm, audio, video, input, render, tty]\n"
            "    sudo: ALL=(ALL) NOPASSWD:ALL\n"
            "    shell: /bin/bash\n"
            "    ssh_authorized_keys:\n"
            f"      - {pubkey}\n"
            "ssh_pwauth: false\n"
            "package_update: false\n"
            "package_upgrade: false\n"
        ).encode("utf-8")
        meta_data = b"instance-id: enlightenment-wayland-test\nlocal-hostname: enlightenment-wayland-test\n"
        cidata.write_nocloud_iso(seed, user_data, meta_data)

        # Boot VM
        log(f"booting {vm_label} VM (cpus={vm_cpus} mem={vm_memory}M ssh=127.0.0.1:{ssh_port} qmp={qmp_endpoint})")
        serial_log.unlink(missing_ok=True)
        if not use_tcp_qmp:
            Path(qmp_endpoint).unlink(missing_ok=True)

        cmd = build_qemu_cmd(
            disk=disk,
            seed=seed,
            screen=screen,
            vm_cpus=vm_cpus,
            vm_memory=vm_memory,
            ssh_port=ssh_port,
            serial_log=serial_log,
            qmp_endpoint=qmp_endpoint,
            pid_file=pid_file,
            accel_override=os.environ.get("QEMU_ACCEL", ""),
            name="enlightenment-wayland-test",
        )
        if sys.platform == "win32":
            qemu_proc = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            subprocess.run(cmd, check=True)
        for _ in range(20):
            if qemu_alive():
                break
            time.sleep(0.5)
        if not qemu_alive():
            fail("QEMU did not start")

        # Wait for SSH
        deadline = time.monotonic() + boot_timeout
        while guest_run("true").returncode != 0:
            if not qemu_alive():
                fail("QEMU exited during boot")
            if time.monotonic() >= deadline:
                fail(f"guest SSH not available after {boot_timeout}s")
            time.sleep(3)

        log("waiting for cloud-init")
        ci = guest_run("cloud-init status --wait >/dev/null")
        if ci.returncode not in (0, 2):
            fail("cloud-init failed")

        if distro == "arch":
            gid = guest_run('. /etc/os-release; echo "$ID"').stdout.strip()
            if gid != "arch":
                fail(f"expected Arch Linux guest, got {gid}")
            log("guest Arch Linux ready")
        else:
            gver = guest_run('. /etc/os-release; echo "$VERSION_ID"').stdout.strip()
            if host_id == "ubuntu" and host_ver and codename == os_rel.get("VERSION_CODENAME", ""):
                if gver != host_ver:
                    fail(f"guest is Ubuntu {gver} but host is {host_ver}")
            log(f"guest Ubuntu {gver} ready")

        # Transfer git checkouts & scripts
        for proj in ("efl", "enlightenment", "terminology", "tagainijisho"):
            rev = subprocess.check_output(["git", "-C", str(src_dir / proj), "rev-parse", "HEAD"], text=True).strip()
            cur = guest_run(f"cat ~/sources/.{proj}-id 2>/dev/null || true").stdout.strip()
            if cur != rev:
                log(f"transferring {proj} ({rev})")
                tarball = vm_dir / f"{proj}.tar.gz"
                subprocess.run(
                    ["git", "-C", str(src_dir / proj), "archive", "--format=tar.gz", f"--prefix={proj}/", "-o", str(tarball), "HEAD"],
                    check=True,
                )
                to_guest([tarball], f"/tmp/{proj}.tar.gz")
                guest_run(
                    f"mkdir -p ~/sources && rm -rf ~/sources/{proj} && "
                    f"tar -m -C ~/sources -xzf /tmp/{proj}.tar.gz && rm -f /tmp/{proj}.tar.gz && "
                    f"printf '%s\\n' '{rev}' >~/sources/.{proj}-id"
                )
                tarball.unlink(missing_ok=True)

        to_guest([ROOT / "build_enlightenment.py", ROOT / "build_firefox.py", ROOT / "sit.py",
                  TESTS / "vm" / "provision.py"], "/home/e/")
        ff_pkg = sorted((ROOT / "build" / "firefox" / "dist").glob("firefox-*.tar.xz"))
        guest_run("rm -f ~/firefox.tar.xz ~/firefox-policies.json")
        if ff_pkg:
            log(f"transferring {ff_pkg[-1].name}")
            to_guest([ff_pkg[-1]], "/home/e/firefox.tar.xz")
            to_guest([src_dir / "firefox" / "rinzai" / "policies.json"], "/home/e/firefox-policies.json")
        else:
            log("WARNING: no Firefox package in build/firefox/dist (./build_firefox.py build); "
                "the guest gets no Firefox and its tests fail")
        log(f"provisioning guest (log: {artifacts / 'provision.log'})")
        prov = guest_run(f"sudo env GDM_MODE={1 if gdm_mode else 0} timeout {provision_timeout} python3 ~/provision.py")
        (artifacts / "provision.log").write_text(prov.stdout + prov.stderr, encoding="utf-8")
        if prov.returncode != 0:
            fail("guest provisioning failed")

        # Reboot into Enlightenment
        log("rebooting into GDM" if gdm_mode else "rebooting into the autologin Enlightenment session")
        boot_id = guest_run("cat /proc/sys/kernel/random/boot_id").stdout.strip()
        guest_run("sudo systemctl reboot")
        deadline = time.monotonic() + boot_timeout
        while True:
            res = guest_run("cat /proc/sys/kernel/random/boot_id")
            if res.returncode == 0 and res.stdout.strip() and res.stdout.strip() != boot_id:
                break
            if not qemu_alive():
                fail("QEMU exited during reboot")
            if time.monotonic() >= deadline:
                fail("guest did not come back after reboot")
            time.sleep(3)

        if gdm_mode:
            log("waiting for GDM to start Enlightenment")
            time.sleep(5)
            with qmp_mod.QMP(qmp_endpoint) as q:
                q.cmd("screendump", filename=str(artifacts / "gdm-login.ppm"))

        log("waiting for the Wayland compositor")
        deadline = time.monotonic() + session_timeout
        while guest_run("test -S /run/user/1000/wayland-0 && pgrep -u e -x enlightenment >/dev/null").returncode != 0:
            if time.monotonic() >= deadline:
                fail(f"Enlightenment did not create a Wayland socket within {session_timeout}s")
            time.sleep(2)

        # Wait for startup animation to settle
        prev = artifacts / "settle-a.ppm"
        cur = artifacts / "settle-b.ppm"
        with qmp_mod.QMP(qmp_endpoint) as q:
            q.cmd("screendump", filename=str(prev))
            for _ in range(30):
                time.sleep(2)
                q.cmd("screendump", filename=str(cur))
                if qmp_mod.diff(prev, cur) < 0.01 and qmp_mod.distinct(cur) > 20:
                    break
                cur.replace(prev)
        prev.unlink(missing_ok=True)
        cur.unlink(missing_ok=True)

        if gdm_mode:
            with qmp_mod.QMP(qmp_endpoint) as q:
                q.cmd("screendump", filename=str(artifacts / "cursor-before.ppm"))
                q.move(0.2, 0.2)
                time.sleep(1)
                q.cmd("screendump", filename=str(artifacts / "cursor-after.ppm"))
            res = subprocess.run(
                [sys.executable, str(TESTS / "vm" / "cursor-test.py"),
                 str(artifacts / "cursor-before.ppm"), str(artifacts / "cursor-after.ppm"),
                 "640", "400", "24", "0.01"],
            )
            if res.returncode != 0:
                fail("stale hardware cursor remained at the pre-login pointer position")
            log("GDM cursor regression test passed.")
            status = 0
            return 0

        status = run_ui_tests(qmp_endpoint, ssh_port, key_path, artifacts, screen)
        if status != 0:
            fail("UI tests failed")
        log("Wayland VM runtime test passed.")
        return 0
    finally:
        if status != 0:
            collect_diagnostics()
        if keep_vm and qemu_alive():
            log(f"VM left running: ssh -i {key_path} -p {ssh_port} e@127.0.0.1")
        else:
            stop_vm()
        lock.release()


def ui_test_command(qmp_endpoint, ssh_port, key_path, artifacts):
    return [sys.executable, "-m", "pytest", "-p", "uitest.pytest_plugin", str(TESTS / "ui"), "-v",
            f"--qmp={qmp_endpoint}", f"--ssh-port={ssh_port}", "--ssh-user=e", f"--ssh-key={key_path}",
            "--keymap=dk", f"--artifacts={artifacts}"]


def run_ui_tests(qmp_endpoint, ssh_port, key_path, artifacts, screen):
    env = dict(os.environ, RINZAI_SCREEN=screen, PYTHONPATH=os.pathsep.join(
        p for p in (str(ROOT), os.environ.get("PYTHONPATH", "")) if p))
    return subprocess.run(ui_test_command(qmp_endpoint, ssh_port, key_path, artifacts), cwd=ROOT, env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
