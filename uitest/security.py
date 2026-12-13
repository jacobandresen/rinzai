"""Generic security probes of a guest, over a uitest.guest.Guest.

Each probe returns plain data (lists of dicts or paths); policy (what is
allowed) belongs to the caller's tests, not to this module.
"""
import re

PSEUDO_FS = ("/proc", "/sys", "/dev", "/run")


def listening_sockets(guest):
    """TCP and UDP sockets in LISTEN/UNCONN state: [{proto, addr, port, process}]."""
    out = guest.run("sudo -n ss -Htulnp 2>/dev/null || ss -Htulnp 2>/dev/null || ss -Htuln", check=True).stdout
    return parse_ss(out)


def parse_ss(text):
    socks = []
    for line in text.splitlines():
        f = line.split()
        if len(f) < 5:
            continue
        local = f[4]
        addr, _, port = local.rpartition(":")
        m = re.search(r'users:\(\("([^"]+)"', line)
        socks.append({"proto": f[0], "addr": addr.strip("[]").split("%")[0], "port": int(port) if port.isdigit() else port,
                      "process": m.group(1) if m else None})
    return socks


def exposed(sockets):
    """Sockets reachable from outside the guest (not bound to loopback)."""
    return [s for s in sockets if not (s["addr"].startswith("127.") or s["addr"] in ("::1", "localhost"))]


def _find(guest, roots, predicate):
    prune = " -o ".join(f"-path {p}" for p in PSEUDO_FS)
    cmd = f"find {' '.join(guest.quote(r) for r in roots)} -xdev \\( {prune} \\) -prune -o \\( {predicate} \\) -print 2>/dev/null; true"
    return sorted(l for l in guest.run(cmd, check=True).stdout.splitlines() if l)


def setuid_files(guest, roots=("/",)):
    """Regular files with the setuid or setgid bit."""
    return _find(guest, roots, "-type f \\( -perm -4000 -o -perm -2000 \\)")


def world_writable(guest, roots=("/",)):
    """World-writable regular files and directories without the sticky bit."""
    return _find(guest, roots, "\\( -type f -perm -0002 \\) -o \\( -type d -perm -0002 ! -perm -1000 \\)")


def unexpected(found, allowed):
    """Entries of found not matched by any allowed regex (full match)."""
    pats = [re.compile(a) for a in allowed]
    return [f for f in found if not any(p.fullmatch(f) for p in pats)]
