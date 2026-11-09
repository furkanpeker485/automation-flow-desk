"""The client's server over SSH: scripts go in on stdin (secrets never on a command line), output streams back."""
import re
import shlex
import subprocess

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


class Remote:
    def __init__(self, host: str, user: str = "root", port: str = "22"):
        self.host, self.user, self.port = host, user or "root", str(port or "22")

    def _ssh(self):
        return ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=15",
                "-o", "ServerAliveInterval=30", "-p", self.port, f"{self.user}@{self.host}"]

    @property
    def shell(self) -> str:
        """bash as root: directly for root, through passwordless sudo otherwise."""
        return "bash -s" if self.user == "root" else "sudo -n bash -s"

    def run(self, script: str, on_line=None, root=True, timeout=None):
        """Run a bash script on the server; returns (exit code, output). on_line(str) sees each line live."""
        cmd = self._ssh() + [self.shell if root else "bash -s"]
        # Bytes, not text: on Windows a text pipe turns every \n into \r\n, and bash on the server would choke on \r.
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        # bash parses the whole { } group before running it, and the commands inside read /dev/null: a tool that reads
        # stdin can't swallow the rest of the script.
        p.stdin.write(("set -o pipefail\n{\n" + script.replace("\r\n", "\n") + "\n} </dev/null\n").encode("utf-8"))
        p.stdin.close()
        lines = []
        for raw in p.stdout:
            line = ANSI.sub("", raw.decode("utf-8", "replace").rstrip("\r\n"))
            lines.append(line)
            if on_line:
                on_line(line)
        p.wait(timeout=timeout)
        return p.returncode, "\n".join(lines)

    def put(self, local, remote_path: str):
        cmd = ["scp", "-q", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-P", self.port, str(local),
               f"{self.user}@{self.host}:{remote_path}"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        return r.returncode, (r.stdout + r.stderr).strip()

    def read(self, path: str) -> str:
        rc, out = self.run(f"cat {shlex.quote(path)}")
        return out if rc == 0 else ""


def exports(env: dict) -> str:
    """`export K=V` lines, safely quoted."""
    return "\n".join(f"export {k}={shlex.quote(str(v))}" for k, v in env.items() if v not in (None, ""))
