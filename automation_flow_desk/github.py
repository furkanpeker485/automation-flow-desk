"""GitHub: your sign-in (a fine-grained token, kept in this laptop's keychain), and every git operation the app does for
you: fetch the gig repo (the server tool and every text the app sends), keep the encrypted data branch in sync, update
the app itself. The token reaches git only
through its environment (an HTTP header), never a command line or a file."""
import base64
import json
import os
import subprocess
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from . import config

TOKEN_SERVICE = "automation-flow-desk-github"
APP_DIR = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ settings (no secrets)
def settings() -> dict:
    s = json.loads(config.SETTINGS.read_text(encoding="utf-8")) if config.SETTINGS.exists() else {}
    if "device_id" not in s:
        s["device_id"] = uuid.uuid4().hex[:12]
        save_settings(s)
    return s


def save_settings(s: dict):
    config.HOME.mkdir(parents=True, exist_ok=True)
    config.SETTINGS.write_text(json.dumps(s, indent=2), encoding="utf-8")


# ------------------------------------------------------------------ the token
def _keyring():
    from .vault import _keyring as k
    return k()


def save_token(user: str, token: str):
    s = settings()
    s["github_user"] = user
    kr = _keyring()
    if kr:
        kr.set_password(TOKEN_SERVICE, user, token)
        s.pop("github_token_file", None)
    else:  # no keychain (some Linux servers): a file only you can read
        from .system import lock_down
        p = config.HOME / "github-token"
        p.write_text(token, encoding="utf-8")
        lock_down(p)
        s["github_token_file"] = str(p)
    save_settings(s)


def token() -> str:
    s = settings()
    user = s.get("github_user")
    if not user:
        return ""
    if s.get("github_token_file"):
        p = Path(s["github_token_file"])
        return p.read_text(encoding="utf-8").strip() if p.exists() else ""
    kr = _keyring()
    return (kr.get_password(TOKEN_SERVICE, user) or "") if kr else ""


def relay_desk_token():
    """(user, token) of Relay Desk's sign-in on this laptop, if there is one: the same fine-grained token can reach
    automation-flow-desk once you add it to the token's repositories on GitHub."""
    p = config.HOME.parent / (".relay-desk" if os.name != "nt" else "RelayDesk") / "settings.json"
    try:
        user = json.loads(p.read_text(encoding="utf-8")).get("github_user", "")
        kr = _keyring()
        return (user, (kr.get_password("relay-desk-github", user) or "") if kr and user else "")
    except (OSError, ValueError):
        return ("", "")


def signed_in() -> bool:
    return bool(settings().get("github_user") and token())


def api(path_: str, tok: str = None):
    req = urllib.request.Request(f"https://api.github.com{path_}",
                                 headers={"Authorization": f"Bearer {tok or token()}", "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "automation-flow-desk"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())


def verify(user: str, tok: str) -> list:
    """What's wrong with this sign-in (empty: all good): the token works, belongs to you, and reaches both repos."""
    problems = []
    try:
        who = api("/user", tok)["login"]
        if who.lower() != user.lower():
            problems.append(f"The token belongs to {who}, not {user}.")
    except urllib.error.HTTPError as e:
        return [f"GitHub refused the token ({e.code}). Check it was copied whole and hasn't expired."]
    except OSError as e:
        return [f"Can't reach GitHub: {e}"]
    for repo in (config.APP_REPO, config.GIG_REPO):
        try:
            api(f"/repos/{config.GITHUB_OWNER}/{repo}", tok)
        except urllib.error.HTTPError:
            problems.append(f"The token can't see {config.GITHUB_OWNER}/{repo}: add it under Repository access.")
    return problems


# ------------------------------------------------------------------ git, with the token in the environment only
def _env():
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    s, tok = settings(), token()
    if tok:
        basic = base64.b64encode(f"{s.get('github_user')}:{tok}".encode()).decode()
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                   GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {basic}")
    return env


def git(*args, cwd=None, check=True) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, env=_env(), capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args[:2])}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def url(repo: str) -> str:
    return f"https://github.com/{config.GITHUB_OWNER}/{repo}.git"



def ensure_gig(log=print):
    """The gig repo (Tools/ and each platform's texts): cloned the first time, updated after."""
    if os.environ.get("AUTOMATION_FLOW_DESK_GIG"):
        return
    if (config.REPO / ".git").exists():
        git("pull", "--ff-only", "-q", cwd=config.REPO, check=False)
    else:
        log(f"→ fetching {config.GIG_REPO}")
        git("clone", "-q", "--depth", "1", url(config.GIG_REPO), str(config.REPO))


def ensure_data(log=print, remote: str = None):
    """The data branch checked out in DATA; made (empty, orphan) the very first time."""
    remote = remote or url(config.APP_REPO)
    if (config.DATA / ".git").exists():
        git("pull", "--ff-only", "-q", cwd=config.DATA, check=False)
        return
    config.DATA.parent.mkdir(parents=True, exist_ok=True)
    has_branch = bool(git("ls-remote", "--heads", remote, config.DATA_BRANCH).strip())
    if has_branch:
        log("→ fetching your encrypted data")
        git("clone", "-q", "--branch", config.DATA_BRANCH, "--single-branch", remote, str(config.DATA))
    else:
        log("→ first laptop: making the encrypted data branch")
        config.DATA.mkdir(parents=True, exist_ok=True)
        git("init", "-q", cwd=config.DATA)
        git("checkout", "-q", "--orphan", config.DATA_BRANCH, cwd=config.DATA)
        git("remote", "add", "origin", remote, cwd=config.DATA)
        (config.DATA / "README.md").write_text(
            "# Automation-Flow Desk data\n\nEncrypted with your Automation-Flow Desk passphrase. Don't edit by hand; Automation-Flow Desk syncs it.\n",
            encoding="utf-8")
        _commit("Automation-Flow Desk data branch", push=True)


def _commit(message: str, push: bool = True) -> bool:
    d = config.DATA
    git("add", "-A", cwd=d)
    if not git("status", "--porcelain", cwd=d).strip():
        return False
    git("-c", "user.name=Automation-Flow Desk", "-c", "user.email=automation-flow-desk@localhost", "commit", "-q", "-m", message, cwd=d)
    if push:
        git("push", "-q", "-u", "origin", config.DATA_BRANCH, cwd=d)
    return True


def pull_data():
    git("pull", "--ff-only", "-q", cwd=config.DATA, check=False)


def push_data(message: str) -> bool:
    return _commit(message, push=True)


def self_update(log=print) -> bool:
    """Update the app itself (its own checkout); True when new code arrived (restart to use it)."""
    if not (APP_DIR / ".git").exists() or not token():
        return False
    before = git("rev-parse", "HEAD", cwd=APP_DIR, check=False).strip()
    git("pull", "--ff-only", "-q", cwd=APP_DIR, check=False)
    after = git("rev-parse", "HEAD", cwd=APP_DIR, check=False).strip()
    if before and after and before != after:
        log("✓ Automation-Flow Desk updated: restart it to use the new version.")
        return True
    return False
