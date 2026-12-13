"""rinzai-specific UI helpers on top of the generic uitest library.

Everything that knows about Enlightenment, Terminology, the menu layout or the
guest user lives here (and in tests/ui), never in uitest/.
"""
import time
from pathlib import Path

from uitest.wait import wait_for

AssertionFailed = AssertionError


class RinzaiDesktop:
    def __init__(self, guest, screen, qmp_connect, screen_size="1280x800", prefix="/opt/enlightenment"):
        self.g = guest
        self.scr = screen
        self.qmp_connect = qmp_connect
        self.artifacts = screen.artifacts
        self.screen = screen_size
        self.prefix = prefix
        self.guest_home = f"/home/{guest.user}"
        self.runtime_dir = "/run/user/1000"

    # thin adapters so the test bodies read like the original suite
    def guest(self, cmd, check=False):
        return self.g.run(cmd, check=check)

    def guest_ok(self, cmd):
        return self.g.ok(cmd)

    def guest_out(self, cmd):
        return self.g.run(cmd).stdout.strip()

    def qmp_call(self, fn):
        with self.qmp_connect() as client:
            return fn(client)

    def shot(self, name):
        return self.scr.shot(name)

    def screen_diff(self, a, b):
        return self.scr.diff(a, b)

    def wait_for(self, timeout, desc, predicate):
        wait_for(predicate, timeout, desc)

    def wait_screen_change(self, timeout, base, name, min_frac):
        self.scr.wait_change(timeout, base, name, min_frac)

    def wait_screen_restore(self, timeout, base, name, max_frac):
        self.scr.wait_restore(timeout, base, name, max_frac)

    def reset(self):
        """After a failure: close menus and the apps the tests start."""
        try:
            self.qmp_call(lambda q: q.combo("esc"))
        except Exception:
            pass
        self.guest('pkill -u e -x terminology; pkill -u e -x "chrome|chromium"')

    def e_pid(self) -> str:
        return self.guest_out("pgrep -u e -x enlightenment | head -n1")

    def term_pid(self) -> str:
        return self.guest_out("pgrep -u e -x terminology | head -n1")

    def has_terminal(self) -> bool:
        return self.guest_ok("pgrep -u e -x terminology")

    def no_terminal(self) -> bool:
        return self.guest_ok("! pgrep -u e -x terminology")

    def has_chromium(self) -> bool:
        return self.guest_ok('pgrep -u e -x "chrome|chromium"')

    def no_chromium(self) -> bool:
        return self.guest_ok('! pgrep -u e -x "chrome|chromium"')

    def rinzai_terminal(self) -> bool:
        return self.guest_ok(
            f"p=$(pgrep -u e -x terminology | head -n1) && [ \"$(readlink /proc/$p/exe)\" = '{self.prefix}/bin/terminology' ]"
        )

    def terminal_shell_ready(self) -> bool:
        return self.guest_ok('p=$(pgrep -u e -x terminology | head -n1) && pgrep -u e -P "$p" -x bash')

    def decode_e_cfg(self) -> str:
        res = self.guest(
            f"LD_LIBRARY_PATH={self.prefix}/lib/x86_64-linux-gnu:{self.prefix}/lib "
            f"{self.prefix}/bin/eet -d ~/.e/e/config/standard/e.cfg config /dev/stdout"
        )
        if res.returncode != 0:
            raise AssertionFailed("cannot decode E's e.cfg")
        return res.stdout

    def open_terminal_via_menu(self, tag: str):
        self.shot(f"{tag}-before-menu")
        self.qmp_call(lambda q: q.click(0.5, 0.45, "right"))
        self.wait_screen_change(10, f"{tag}-before-menu", f"{tag}-menu-open", 0.002)
        self.qmp_call(lambda q: [q.combo(k) for k in ("down", "down", "down", "ret")])
        self.wait_for(30, "terminology process", self.has_terminal)
        self.wait_for(30, "shell inside terminology", self.terminal_shell_ready)
        self.wait_screen_change(15, f"{tag}-before-menu", f"{tag}-terminal", 0.05)
        time.sleep(1.0)

    def vim_write(self, file_path: str, text: str):
        base = Path(file_path).name
        stem = Path(file_path).stem
        parent = str(Path(file_path).parent).replace("\\", "/")
        tag = f"vim-{stem}"
        self.guest(f"rm -f '{file_path}' '{parent}/.{base}.swp'")
        self.shot(f"{tag}-before")
        self.qmp_call(lambda q: q.type(f"vim {file_path}\n"))
        self.wait_for(20, "vim started", lambda: self.guest_ok(f"pgrep -u e -f '^vim {file_path}$'"))
        in_term = self.guest_ok(
            f"p=$(pgrep -u e -f '^vim {file_path}$' | head -n1); [ -n \"$p\" ] || exit 1; "
            f"while [ \"$p\" -gt 1 ]; do "
            f"[ \"$(readlink /proc/$p/exe)\" = '{self.prefix}/bin/terminology' ] && exit 0; "
            f"p=$(ps -o ppid= -p $p | tr -d ' '); done; exit 1"
        )
        if not in_term:
            raise AssertionFailed(f"vim is not running inside {self.prefix}/bin/terminology")
        self.wait_screen_change(15, f"{tag}-before", f"{tag}-open", 0.002)
        time.sleep(0.5)
        self.qmp_call(lambda q: (q.combo("i"), q.type(text), q.combo("esc"), q.type(":wq")))
        time.sleep(0.5)
        self.shot(tag)
        self.qmp_call(lambda q: q.combo("ret"))
        self.wait_for(
            20,
            "vim exited cleanly",
            lambda: self.guest_ok(f"! pgrep -u e -f '^vim {file_path}$' && test ! -e '{parent}/.{base}.swp'"),
        )
