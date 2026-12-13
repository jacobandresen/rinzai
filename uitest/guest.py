"""Run commands in the guest over SSH (OpenSSH client, key authentication)."""
import os
import shlex
import subprocess

from .wait import wait_for


class GuestError(AssertionError):
    pass


class Guest:
    def __init__(self, host="127.0.0.1", port=22, user="root", key=None, connect_timeout=5, ssh="ssh"):
        self.host, self.port, self.user, self.key = host, int(port), user, key
        self.connect_timeout, self.ssh = connect_timeout, ssh

    def argv(self, cmd=None):
        a = [self.ssh, "-o", "StrictHostKeyChecking=no", "-o", f"UserKnownHostsFile={os.devnull}",
             "-o", "LogLevel=ERROR", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={self.connect_timeout}",
             "-p", str(self.port)]
        if self.key:
            a += ["-i", str(self.key)]
        a.append(f"{self.user}@{self.host}")
        if cmd is not None:
            a.append(cmd)
        return a

    def run(self, cmd, check=False, timeout=None, input=None):
        res = subprocess.run(self.argv(cmd), input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, encoding="utf-8", errors="replace", timeout=timeout)
        if check and res.returncode != 0:
            raise GuestError(f"guest command failed ({res.returncode}): {cmd}: {res.stderr.strip()}")
        return res

    def ok(self, cmd):
        return self.run(cmd).returncode == 0

    def out(self, cmd):
        return self.run(cmd, check=True).stdout.strip()

    def wait_ok(self, cmd, timeout, desc=None):
        return wait_for(lambda: self.ok(cmd), timeout, desc or cmd)

    @staticmethod
    def quote(s):
        return shlex.quote(str(s))
