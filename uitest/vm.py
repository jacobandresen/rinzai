"""Generic QEMU guest plumbing: command line, overlay disk check, image download,
port probing and a cross-platform run lock. No knowledge of what the guest runs.
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from .qmp import parse_endpoint

__all__ = ["port_available", "disk_backing_ok", "FileLock", "build_qemu_cmd", "ssh_opts",
           "download_file", "sha256_file"]


def port_available(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            s.listen(1)
            return True
        except OSError:
            return False


def disk_backing_ok(disk: Path, image: Path) -> bool:
    """True when the overlay disk is backed by this run's cloud image.

    A disk created for another release, or inside a container with another
    path (e.g. /work/.vm/...), cannot boot here; it must be recreated.
    """
    res = subprocess.run(["qemu-img", "info", "--output=json", str(disk)],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    if res.returncode != 0:
        return False
    try:
        backing = json.loads(res.stdout).get("backing-filename", "")
    except ValueError:
        return False
    if not backing:
        return False
    path = Path(backing)
    if not path.is_absolute():
        path = disk.parent / path
    try:
        return path.resolve() == image.resolve()
    except OSError:
        return False


class FileLock:
    """Cross-platform non-blocking advisory lockfile."""

    def __init__(self, path: Path):
        self.path = path
        self.fp = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fp = open(self.path, "a+b")
        try:
            if sys.platform == "win32":
                import msvcrt
                self.fp.seek(0)
                if self.path.stat().st_size == 0:
                    self.fp.write(b"0")
                    self.fp.flush()
                self.fp.seek(0)
                msvcrt.locking(self.fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.fp.close()
            self.fp = None
            return False

    def release(self):
        if self.fp is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt
                self.fp.seek(0)
                msvcrt.locking(self.fp.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fp.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self.fp.close()
            self.fp = None


def build_qemu_cmd(
    *,
    disk: Path,
    seed: Path,
    screen: str,
    vm_cpus: int,
    vm_memory: int,
    ssh_port: int,
    serial_log: Path,
    qmp_endpoint: str,
    pid_file: Path,
    host_platform: str = sys.platform,
    accel_override: str = "",
    name: str = "uitest-vm",
) -> list:
    xres, yres = screen.split("x", 1)
    if accel_override:
        accel = accel_override
        cpu = "host" if accel == "kvm" else "max"
    elif host_platform.startswith("linux"):
        accel = "kvm"
        cpu = "host"
    elif host_platform == "win32":
        accel = "whpx:tcg"
        cpu = "max"
    elif host_platform == "darwin":
        accel = "hvf:tcg"
        cpu = "max"
    else:
        accel = "tcg"
        cpu = "max"

    kind, addr = parse_endpoint(qmp_endpoint)
    if kind == "tcp":
        qmp_arg = f"tcp:{addr[0]}:{addr[1]},server=on,wait=off"
    else:
        qmp_arg = f"unix:{addr},server=on,wait=off"

    cmd = [
        "qemu-system-x86_64",
        "-name", name,
        "-machine", f"q35,accel={accel}",
        "-cpu", cpu,
        "-smp", str(vm_cpus),
        "-m", str(vm_memory),
        "-drive", f"file={disk},if=virtio,format=qcow2",
        "-drive", f"file={seed},if=virtio,format=raw,readonly=on",
        "-vga", "none",
        "-device", f"bochs-display,xres={xres},yres={yres},xmax={xres},ymax={yres}",
        "-device", "virtio-keyboard-pci",
        "-device", "virtio-tablet-pci",
        "-display", "none",
        "-serial", f"file:{serial_log}",
        "-qmp", qmp_arg,
        "-netdev", f"user,id=net0,hostfwd=tcp:127.0.0.1:{ssh_port}-:22",
        "-device", "virtio-net-pci,netdev=net0",
    ]
    if host_platform != "win32":
        cmd += ["-pidfile", str(pid_file), "-daemonize"]
    return cmd


def ssh_opts(key_path: Path):
    return [
        "-o", "StrictHostKeyChecking=no",
        "-o", f"UserKnownHostsFile={os.devnull}",
        "-o", "LogLevel=ERROR",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=5",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=4",
        "-i", str(key_path),
    ]


def download_file(url: str, dst: Path):
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=60) as resp, tmp.open("wb") as out:
                shutil.copyfileobj(resp, out)
            tmp.replace(dst)
            return
        except Exception:
            tmp.unlink(missing_ok=True)
            if attempt == 2:
                raise
            time.sleep(2)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
