"""Polling with a deadline."""
import time


class WaitTimeout(AssertionError):
    """A condition did not become true in time (an AssertionError, so tests fail, not error)."""


def wait_for(predicate, timeout, desc="condition", interval=0.5, clock=time.monotonic, sleep=time.sleep):
    """Call predicate until it returns a truthy value; return that value or raise WaitTimeout."""
    deadline = clock() + timeout
    while True:
        value = predicate()
        if value:
            return value
        if clock() >= deadline:
            raise WaitTimeout(f"timed out after {timeout}s waiting for: {desc}")
        sleep(interval)
