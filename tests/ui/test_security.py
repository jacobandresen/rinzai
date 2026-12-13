"""rinzai's security policy for the guest, checked with the generic uitest.security probes.

Read-only; runs after the desktop tests, so it sees the state a session leaves.
"""
import os

import pytest

from uitest import security

PREFIX = os.environ.get("RINZAI_PREFIX", "/opt/enlightenment")

# Enlightenment's privileged helpers are the only setuid files rinzai installs.
SETUID_ALLOWED = [rf"{PREFIX}/lib/(.*/)?enlightenment/utils/enlightenment_(system|sys|ckpasswd)"]
# The test harness's sshd and DHCP clients; the desktop itself must not listen.
EXPOSED_ALLOWED = {("tcp", 22), ("udp", 68), ("udp", 546)}


@pytest.mark.requires("test_compositor_running")
def test_no_unexpected_listeners(guest):
    socks = security.listening_sockets(guest)
    extra = [s for s in security.exposed(socks) if (s["proto"], s["port"]) not in EXPOSED_ALLOWED]
    assert not extra, f"unexpected sockets reachable from outside the guest: {extra}"


@pytest.mark.requires("test_compositor_running")
def test_setuid_only_e_helpers(guest):
    found = security.setuid_files(guest, [PREFIX])
    assert len(found) == 3, f"expected the 3 enlightenment setuid helpers, found {found}"
    assert not security.unexpected(found, SETUID_ALLOWED)


@pytest.mark.requires("test_compositor_running")
def test_nothing_world_writable(guest):
    found = security.world_writable(guest, [PREFIX, "/home/e"])
    assert not found, f"world-writable paths: {found}"
