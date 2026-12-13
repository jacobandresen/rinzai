"""pytest plugin: fixtures for a running QEMU guest.

Enable with `-p uitest.pytest_plugin` or `pytest_plugins = ["uitest.pytest_plugin"]`.
Options (or UITEST_* environment variables):
  --qmp ENDPOINT       QMP socket path or tcp:HOST:PORT    (UITEST_QMP)
  --ssh-port N         guest SSH port forwarded on 127.0.0.1 (UITEST_SSH_PORT)
  --ssh-user USER      (UITEST_SSH_USER, default root)
  --ssh-key PATH       (UITEST_SSH_KEY)
  --keymap NAME        guest keyboard layout for typing, us|dk (UITEST_KEYMAP, default us)
  --artifacts DIR      screenshots and logs (UITEST_ARTIFACTS, default ./uitest-artifacts)
Tests needing a fixture whose option is missing are skipped. A failing test gets a
`<test>-failure.ppm` screenshot when the screen is reachable.
"""
import os
import re
from pathlib import Path

import pytest

from .guest import Guest
from .qmp import QMP
from .screen import Screen

OPTIONS = [
    ("--qmp", "UITEST_QMP", None),
    ("--ssh-port", "UITEST_SSH_PORT", None),
    ("--ssh-user", "UITEST_SSH_USER", "root"),
    ("--ssh-key", "UITEST_SSH_KEY", None),
    ("--keymap", "UITEST_KEYMAP", "us"),
    ("--artifacts", "UITEST_ARTIFACTS", "uitest-artifacts"),
]


def pytest_addoption(parser):
    group = parser.getgroup("uitest", "QEMU guest UI testing")
    for flag, env, default in OPTIONS:
        group.addoption(flag, default=None, help=f"(env {env}, default {default})")


def option(config, flag):
    for f, env, default in OPTIONS:
        if f == flag:
            value = config.getoption(flag.lstrip("-").replace("-", "_"))
            return value if value is not None else os.environ.get(env, default)
    raise KeyError(flag)


@pytest.fixture(scope="session")
def artifacts(pytestconfig):
    path = Path(option(pytestconfig, "--artifacts"))
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture(scope="session")
def qmp_connect(pytestconfig):
    endpoint = option(pytestconfig, "--qmp")
    if not endpoint:
        pytest.skip("no QMP endpoint (--qmp / UITEST_QMP)")
    keymap = option(pytestconfig, "--keymap")
    return lambda: QMP(endpoint, keymap=keymap)


@pytest.fixture
def qmp(qmp_connect):
    with qmp_connect() as client:
        yield client


@pytest.fixture(scope="session")
def screen(qmp_connect, artifacts):
    return Screen(qmp_connect, artifacts)


@pytest.fixture(scope="session")
def guest(pytestconfig):
    port = option(pytestconfig, "--ssh-port")
    if not port:
        pytest.skip("no guest SSH port (--ssh-port / UITEST_SSH_PORT)")
    return Guest(port=int(port), user=option(pytestconfig, "--ssh-user"), key=option(pytestconfig, "--ssh-key"))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when != "call" or not report.failed or "screen" not in getattr(item, "fixturenames", ()):
        return
    try:
        scr = item.funcargs.get("screen")
        if scr is not None:
            name = re.sub(r"[^A-Za-z0-9_.-]+", "_", item.nodeid) + "-failure"
            report.sections.append(("uitest", f"failure screenshot: {scr.shot(name)}"))
    except Exception as exc:  # the screen may be gone with the guest
        report.sections.append(("uitest", f"no failure screenshot: {exc}"))
