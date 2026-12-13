"""uitest: generic native-UI testing of a QEMU guest from the host.

Knows nothing about the application under test. It gives you:

- qmp:     QEMU Machine Protocol client: keyboard (by keymap), tablet, screendump
- keymaps: character -> physical key tables (us, dk)
- screen:  PPM screenshots, pixel diffs, waiting for the screen to change
- guest:   commands in the guest over SSH
- wait:    polling with a deadline
- cidata:  NoCloud seed ISO (pure Python) for cloud images
- vm:      QEMU command line, overlay-disk check, image download, run lock
- security: guest probes (listening sockets, setuid, world-writable)
- pytest_plugin: fixtures (qmp, screen, guest, artifacts) from command-line options

Standard library only; Pillow is optional (PNG export).
"""
from .wait import WaitTimeout, wait_for

__all__ = ["WaitTimeout", "wait_for"]
