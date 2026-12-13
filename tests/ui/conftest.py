"""rinzai fixtures for the UI tests: the RinzaiDesktop helper, ordered dependencies, summary."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # tests/rinzai_ui.py
from rinzai_ui import RinzaiDesktop  # noqa: E402

_outcomes = {}


def pytest_configure(config):
    config.addinivalue_line("markers", "requires(test): skip unless that earlier test passed")


@pytest.fixture(scope="session")
def d(guest, screen, qmp_connect):
    screen.wait_pointer_ready(timeout=90)  # clicks before the tablet is bound land at 0,0
    return RinzaiDesktop(guest, screen, qmp_connect,
                         screen_size=os.environ.get("RINZAI_SCREEN", "1280x800"),
                         prefix=os.environ.get("RINZAI_PREFIX", "/opt/enlightenment"))


def pytest_runtest_setup(item):
    for mark in item.iter_markers("requires"):
        for dep in mark.args:
            if _outcomes.get(dep) != "passed":
                pytest.skip(f"requires {dep}")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.when == "call" or (rep.when == "setup" and not rep.passed):
        _outcomes[item.name] = "xfailed" if hasattr(rep, "wasxfail") else rep.outcome
    if rep.when == "call" and rep.failed and "d" in item.funcargs:
        desk = item.funcargs["d"]
        try:
            ppm = desk.shot(f"FAIL-{item.name}")
            from uitest.screen import to_png
            to_png(ppm, ppm.with_suffix(".png"))
        except Exception:
            pass
        desk.reset()


def pytest_sessionfinish(session, exitstatus):
    # A test skipped for a failed dependency still means the desktop is broken.
    if _outcomes and any(o not in ("passed", "xfailed") for o in _outcomes.values()) and session.exitstatus == 0:
        session.exitstatus = 1
    art = os.environ.get("UITEST_ARTIFACTS") or session.config.getoption("artifacts", None)
    if art and (Path(art) / "desktop.ppm").is_file():
        from uitest.screen import to_png
        to_png(Path(art) / "desktop.ppm", Path(art) / "desktop.png")


def pytest_terminal_summary(terminalreporter):
    total = len(_outcomes)
    if total:
        passed = sum(1 for o in _outcomes.values() if o == "passed")
        known = sum(1 for o in _outcomes.values() if o == "xfailed")
        terminalreporter.write_line(f"UI tests: {passed}/{total} passed" + (f" ({known} known findings, xfail)" if known else ""))
