"""The first-run screens, once per laptop: sign in to GitHub, then make the vault (first laptop) or prove it's you
(every new laptop: your GitHub sign-in plus your passphrase or recovery key). After that the laptop opens by itself."""
import asyncio
import webbrowser

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static

from . import config, github, system, vault

TOKEN_PAGE = "https://github.com/settings/personal-access-tokens/new"


class SetupForm(ModalScreen):
    DEFAULT_CSS = """
    SetupForm, SignInScreen, CreateVaultScreen, UnlockScreen, RecoveryScreen { align: center middle; background: rgba(5,6,8,0.85); }
    .setup { width: 90; height: auto; max-height: 92%; border: round #f2a93b; background: #171a1f; padding: 1 2; }
    .setup-title { color: #f2a93b; text-style: bold; margin-bottom: 1; }
    .setup-text { color: #ece8e1; margin-bottom: 1; }
    .setup-muted { color: #9aa3ad; }
    .setup Input { background: #0f1216; border: tall #2a2f37; margin-bottom: 1; }
    .setup-buttons { height: 3; margin-top: 1; }
    .setup-buttons Button { margin-right: 1; }
    .setup-error { color: #e5534b; height: auto; }
    .recovery { color: #f2a93b; text-style: bold; border: round #f2a93b; padding: 1 2; margin: 1 0; content-align: center middle; }
    """

    def error(self, text: str):
        self.query_one(".setup-error", Static).update(text)


class SignInScreen(SetupForm):
    """GitHub, once per laptop: a fine-grained token that can reach your automation-flow-desk repo (Relay Desk's token, if this
    laptop has one and you added automation-flow-desk to it on GitHub, works as it is)."""

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="setup"):
            yield Static("Step 1 of 2 · Sign in to GitHub", classes="setup-title")
            yield Static(
                "Automation-Flow Desk keeps your orders encrypted in your private repo, so any laptop of yours can get them back.\n\n"
                "Already use Relay Desk on this laptop? On GitHub, edit its token (Settings → Developer settings →\n"
                f"Fine-grained tokens → Relay Desk · …) and add {config.APP_REPO} under Repository access (it already\n"
                f"reaches {config.GIG_REPO}); then press Use Relay Desk's sign-in. Otherwise make a token (2 minutes):\n"
                "  1. Open GitHub's token page (button below) and sign in.\n"
                f"  2. Token name: Automation-Flow Desk · {system.device_name()}\n"
                f"     Resource owner: {config.GITHUB_OWNER}. Expiration: 1 year (366 days).\n"
                "  3. Repository access → Only select repositories, then pick both:\n"
                f"       • {config.APP_REPO}\n"
                f"       • {config.GIG_REPO}\n"
                "  4. Permissions → Repositories tab → Add permissions:\n"
                "       • type Contents in the search box and tick it;\n"
                "       • close the list, find the Contents row and change\n"
                "         Read-only to Read and write.\n"
                "     Metadata (Read-only) is added by GitHub by itself: leave it.\n"
                "     Nothing else: no Account permissions, no other repository ones.\n"
                "  5. Generate token, copy it (it starts with github_pat_), paste it below.",
                classes="setup-text")
            yield Label("GitHub username", classes="setup-muted")
            yield Input(github.settings().get("github_user") or config.GITHUB_OWNER, id="user")
            yield Label("Token (kept in this laptop's keychain, never shown again)", classes="setup-muted")
            yield Input(password=True, placeholder="github_pat_…", id="token")
            yield Static("", classes="setup-error")
            with Horizontal(classes="setup-buttons"):
                yield Button("Connect", variant="primary", id="connect")
                yield Button("Open GitHub's token page", id="page")
                if github.relay_desk_token()[1]:
                    yield Button("Use Relay Desk's sign-in", id="reuse")

    @on(Button.Pressed, "#page")
    def page(self):
        webbrowser.open(TOKEN_PAGE)

    @on(Button.Pressed, "#reuse")
    def reuse(self):
        user, tok = github.relay_desk_token()
        self.query_one("#user", Input).value = user
        self.query_one("#token", Input).value = tok
        self.connect()

    @on(Button.Pressed, "#connect")
    @work(exclusive=True)
    async def connect(self):
        user = self.query_one("#user", Input).value.strip()
        tok = self.query_one("#token", Input).value.strip()
        if not user or not tok:
            self.error("Fill in both.")
            return
        self.error("Checking with GitHub…")
        problems = await asyncio.to_thread(github.verify, user, tok)
        if problems:
            self.error("\n".join(problems))
            return
        github.save_token(user, tok)
        self.dismiss(True)


class CreateVaultScreen(SetupForm):
    """The first laptop: choose the passphrase that encrypts everything."""

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="setup"):
            yield Static("Step 2 of 2 · Your passphrase", classes="setup-title")
            yield Static(
                "It encrypts your orders, your clients' secrets and your SSH key before anything reaches GitHub. "
                "Choose a long one you'll remember (a short sentence works well): nobody, GitHub included, can "
                "open your data without it. This laptop then opens by itself; a new laptop asks for it once.",
                classes="setup-text")
            yield Label(f"Passphrase (at least {vault.MIN_PASSPHRASE} characters)", classes="setup-muted")
            yield Input(password=True, id="p1")
            yield Label("Again", classes="setup-muted")
            yield Input(password=True, id="p2")
            yield Label("This laptop's name (you'll see it in your device list)", classes="setup-muted")
            yield Input(system.device_name(), id="name")
            yield Static("", classes="setup-error")
            with Horizontal(classes="setup-buttons"):
                yield Button("Create", variant="primary", id="create")

    @on(Button.Pressed, "#create")
    @work(exclusive=True)
    async def create(self):
        p1, p2 = self.query_one("#p1", Input).value, self.query_one("#p2", Input).value
        if p1 != p2:
            self.error("The two don't match.")
            return
        if len(p1) < vault.MIN_PASSPHRASE:
            self.error(f"At least {vault.MIN_PASSPHRASE} characters.")
            return
        self.error("Encrypting…")
        master, recovery = await asyncio.to_thread(vault.create, p1)
        name = self.query_one("#name", Input).value.strip() or system.device_name()
        await self.app.push_screen_wait(RecoveryScreen(recovery))
        await asyncio.to_thread(vault.enroll, master, github.settings()["device_id"], name)
        self.dismiss(master)


class RecoveryScreen(SetupForm):
    """The recovery key, shown once."""

    def __init__(self, code: str):
        super().__init__()
        self.code = code

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="setup"):
            yield Static("Your recovery key — shown only now", classes="setup-title")
            yield Static("If you ever forget the passphrase, this key is the only way back in. Write it down or keep "
                         "it in your password manager, away from this laptop.", classes="setup-text")
            yield Static(self.code, classes="recovery")
            with Horizontal(classes="setup-buttons"):
                yield Button("I've saved it", variant="primary", id="saved")
                yield Button("Copy", id="copy")

    @on(Button.Pressed, "#copy")
    def copy(self):
        if not system.clip(self.code):
            self.app.copy_to_clipboard(self.code)
        self.app.notify("Copied — paste it into your password manager")

    @on(Button.Pressed, "#saved")
    def saved(self):
        self.dismiss(True)


class UnlockScreen(SetupForm):
    """A new laptop: prove it's you with your passphrase (or the recovery key). Your GitHub sign-in was the first proof."""

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="setup"):
            yield Static("New laptop · Prove it's you", classes="setup-title")
            yield Static("Your GitHub sign-in got this laptop your encrypted data. Your passphrase opens it. This "
                         "laptop then joins your device list, and your other laptops will show that it was added.",
                         classes="setup-text")
            yield Label("Passphrase — or your recovery key", classes="setup-muted")
            yield Input(password=True, id="secret")
            yield Label("This laptop's name", classes="setup-muted")
            yield Input(system.device_name(), id="name")
            yield Static("", classes="setup-error")
            with Horizontal(classes="setup-buttons"):
                yield Button("Unlock", variant="primary", id="unlock")

    @on(Button.Pressed, "#unlock")
    @work(exclusive=True)
    async def unlock(self):
        secret = self.query_one("#secret", Input).value
        self.error("Checking…")
        try:
            master = await asyncio.to_thread(vault.unlock_passphrase, secret)
        except vault.Locked:
            try:
                master = await asyncio.to_thread(vault.unlock_recovery, secret)
            except vault.Locked:
                self.error("That isn't your passphrase or recovery key.")
                return
        name = self.query_one("#name", Input).value.strip() or system.device_name()
        await asyncio.to_thread(vault.enroll, master, github.settings()["device_id"], name)
        self.dismiss(master)
