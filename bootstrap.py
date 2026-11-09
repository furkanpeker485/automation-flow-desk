"""Automation-Flow Desk's launcher, the same on macOS, Linux and Windows (standard library only).

First run: makes Automation-Flow Desk's own Python environment and installs requirements.txt; again only when it changes. Then
starts the app with any arguments you give (`list`, `run <order> [step]`).
"""
import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent


def home() -> Path:
    if os.environ.get("AUTOMATION_FLOW_DESK_HOME"):
        return Path(os.environ["AUTOMATION_FLOW_DESK_HOME"])
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "AutomationFlowDesk"
    return Path.home() / ".automation-flow-desk"


def main() -> int:
    if sys.version_info < (3, 9):
        print("Automation-Flow Desk needs Python 3.9 or later: https://www.python.org/downloads/")
        return 1
    env_dir = Path(os.environ.get("AUTOMATION_FLOW_DESK_VENV") or home() / "venv")
    py = env_dir / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not py.exists():
        print("First run: setting up Automation-Flow Desk's Python environment…")
        venv.EnvBuilder(with_pip=True, clear=False).create(env_dir)
    req = HERE / "requirements.txt"
    stamp = env_dir / ".requirements.sha"
    digest = hashlib.sha256(req.read_bytes()).hexdigest()
    if not stamp.exists() or stamp.read_text().strip() != digest:
        subprocess.run([str(py), "-m", "pip", "install", "-q", "--upgrade", "pip"], check=False)
        subprocess.run([str(py), "-m", "pip", "install", "-q", "-r", str(req)], check=True)
        stamp.write_text(digest)
    env = dict(os.environ, PYTHONUTF8="1",  # UTF-8 everywhere, Windows included
               PYTHONPATH=str(HERE) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    return subprocess.call([str(py), "-m", "automation_flow_desk", *sys.argv[1:]], env=env)


if __name__ == "__main__":
    sys.exit(main())
