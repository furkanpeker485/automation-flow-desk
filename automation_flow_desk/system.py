"""What differs between macOS, Linux and Windows: the clipboard, opening a folder, a browser to print PDFs, the SSH key."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import config

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"


def clip(text: str) -> bool:
    """Copy with the system's own tool; False if there is none (the app then uses the terminal's clipboard)."""
    if WINDOWS:
        p = subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
                           input=text.encode("utf-8"), capture_output=True)
        return p.returncode == 0
    for cmd in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-ib"]):
        if shutil.which(cmd[0]):
            return subprocess.run(cmd, input=text, text=True).returncode == 0
    return False


def open_folder(path: Path):
    path.mkdir(parents=True, exist_ok=True)
    if WINDOWS:
        os.startfile(str(path))  # noqa: S606 — the user's own folder
    else:
        subprocess.Popen(["open" if MAC else "xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def browser() -> str:
    """Chrome, Chromium or Edge (any of them prints a page to PDF); CHROME=/path wins."""
    if os.environ.get("CHROME"):
        return os.environ["CHROME"]
    candidates = []
    if MAC:
        candidates = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                      "/Applications/Chromium.app/Contents/MacOS/Chromium",
                      "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    elif WINDOWS:
        for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
            if base:
                candidates += [rf"{base}\Google\Chrome\Application\chrome.exe", rf"{base}\Microsoft\Edge\Application\msedge.exe"]
    for c in candidates:
        if Path(c).exists():
            return c
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "msedge"):
        if shutil.which(name):
            return shutil.which(name)
    return ""


def short(path: Path) -> str:
    """A path as you'd type it: ~/… when it is under your home folder."""
    try:
        return str(Path("~") / Path(path).resolve().relative_to(Path.home().resolve()))
    except ValueError:
        return str(path)


def html_to_pdf(html: Path, pdf: Path) -> tuple:
    b = browser()
    if not b:
        return False, "No Chrome, Chromium or Edge found (set CHROME=/path)."
    r = subprocess.run([b, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--virtual-time-budget=10000",
                        f"--print-to-pdf={pdf}", html.resolve().as_uri()], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    return pdf.exists() and pdf.stat().st_size > 0, (r.stderr or "")[-300:]


def lock_down(path: Path):
    """Only you can read it: chmod 600, or on Windows an ACL for the current user alone (OpenSSH insists on it)."""
    if WINDOWS:
        user = os.environ.get("USERNAME", "")
        subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"], capture_output=True)
    else:
        os.chmod(path, 0o600)


def ensure_ssh_key() -> str:
    """Your SSH key (made once, if this laptop has none); returns the public line."""
    if not config.pubkey():
        config.SSH_DIR.mkdir(parents=True, exist_ok=True)
        import platform
        host = platform.node() or "laptop"
        subprocess.run(["ssh-keygen", "-t", "ed25519", "-N", "", "-q", "-C", f"automation-flow-desk@{host}", "-f", str(config.SSH_KEY)],
                       check=True, capture_output=True)
        lock_down(config.SSH_KEY)
    return config.pubkey()


def device_name() -> str:
    import platform
    osname = {"Darwin": "macOS"}.get(platform.system(), platform.system())
    return f"{(platform.node() or 'laptop').split('.')[0]} ({osname})"
