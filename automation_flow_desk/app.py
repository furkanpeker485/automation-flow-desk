"""Turnkey Flows · Automation-Flow Desk: every Fiverr and Upwork n8n-server order (built by Ansible) in five steps."""
import asyncio
import os

from rich.markup import escape
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.css.query import NoMatches
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Input, Label, ListItem, ListView, RichLog, Select, Static, TextArea

from . import config, github, intake, messages, steps, store, sync, system, vault
from .setup_screens import CreateVaultScreen, SignInScreen, UnlockScreen

STATE_STYLE = {
    "done": ("#43b581", "✓", "done"),
    "waiting": ("#e8b04a", "!", "needs the client"),
    "blocked": ("#e5534b", "✗", "blocked"),
    "failed": ("#e5534b", "✗", "failed"),
    "todo": ("#5b636e", None, "next"),
}
CHOICES = {
    "platform": [("Upwork", "upwork"), ("Fiverr (self-host custom offer, Basic only)", "fiverr")],
    "tier": [("Basic", "basic"), ("Standard (backups, SMTP, 1 workflow)", "standard"),
             ("Premium (queue mode, alerts, Ansible handover)", "premium")],
    "source": [("Nothing to move", "none"), ("n8n Cloud", "cloud"), ("Another n8n server", "server")],
    "lab": [("No: a real order", "no"), ("Yes: a test VM", "yes")],
}
LONG = {"services"}
LOGO = "[b #f2a93b]◉━┳━[/] "


def mini(order) -> str:
    out = []
    for s in store.STEPS:
        st = order.step(s)["state"]
        color, mark, _ = STATE_STYLE.get(st, STATE_STYLE["todo"])
        out.append(f"[{color}]{'●' if st == 'done' else '◐' if st in ('waiting',) else '✗' if mark == '✗' else '○'}[/]")
    return " ".join(out)


class OrderForm(ModalScreen):
    """New order, or edit one: the client's answers from Fiverr / Upwork, the server's access, the secrets."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, order=None):
        super().__init__()
        self.order = order

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="form"):
            yield Static("Edit order" if self.order else "New order — paste the client's answers", id="form-title")
            yield Label("Paste the whole requirements page from Fiverr / Upwork here, then Fill from paste",
                        classes="field-label")
            yield TextArea("", id="paste")
            yield Button("Fill from paste", id="fill")
            for key, (label, default) in store.FIELDS.items():
                value = self.order.get(key, default) if self.order else default
                yield Label(label, classes="field-label")
                if key in CHOICES:
                    yield Select(CHOICES[key], value=value if value in dict((v, 1) for _, v in CHOICES[key]) else
                                 CHOICES[key][0][1], allow_blank=False, id=f"f-{key}")
                elif key in LONG:
                    yield TextArea(str(value), id=f"f-{key}")
                else:
                    yield Input(str(value), id=f"f-{key}")
            for key, label in store.SECRETS.items():
                yield Label(f"{label} (kept only in this order's secrets.json, never shown)", classes="field-label")
                yield Input(password=True, placeholder="•••• (leave empty to keep the saved one)", id=f"s-{key}")
            with Horizontal(id="form-buttons"):
                yield Button("Save", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    @on(Button.Pressed, "#fill")
    def fill(self):
        platform = self.query_one("#f-platform", Select).value
        asked = messages.library(platform).get("M0", "") if platform == "fiverr" else ""
        found = intake.parse(self.query_one("#paste", TextArea).text, intake.numbered_questions(asked))
        if platform == "fiverr":  # the self-host custom offer is Basic only
            found["tier"] = "basic"
        if "_alert_webhook" in found:
            self.query_one("#s-alert_webhook", Input).value = found.pop("_alert_webhook")
        for key, value in found.items():
            w = self.query_one(f"#f-{key}")
            if isinstance(w, TextArea):
                w.text = value
            else:
                w.value = value
        self.app.notify(f"Filled {len(found)} field{'s' if len(found) != 1 else ''} — check them, then Save")

    @on(Button.Pressed, "#cancel")
    def cancel(self):
        self.dismiss(None)

    @on(Button.Pressed, "#save")
    def save(self):
        data = {}
        for key in store.FIELDS:
            w = self.query_one(f"#f-{key}")
            data[key] = w.text if isinstance(w, TextArea) else w.value
        data["_secrets"] = {k: self.query_one(f"#s-{k}", Input).value.strip() for k in store.SECRETS}
        self.dismiss(data)


class AutomationFlowDesk(App):
    CSS_PATH = "app.tcss"
    TITLE = "Turnkey Flows · Automation-Flow Desk"
    BINDINGS = [
        Binding("n", "new", "New order"),
        Binding("r", "run", "Run next step"),
        Binding("a", "accept", "Accept & continue"),
        Binding("k", "recheck", "Recheck DNS · HTTPS · checks"),
        Binding("e", "edit", "Edit order"),
        Binding("c", "copy", "Copy message"),
        Binding("right_square_bracket", "next_msg", "Next message", show=False),
        Binding("left_square_bracket", "prev_msg", "Previous message", show=False),
        Binding("o", "open", "Open folder"),
        Binding("s", "sync", "Sync"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self):
        super().__init__()
        self.order = None
        self.msgs = []
        self.msg_i = 0
        self.busy = False
        self.master = None          # the vault's key, once this laptop is unlocked
        self.sync_note = "local only"

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        with Horizontal(id="brand"):
            yield Static(LOGO + "TURNKEY FLOWS", id="brand-mark")
            yield Static("[#9aa3ad]Automation-Flow Desk · n8n servers built by Ansible, Fiverr & Upwork[/]", id="brand-name")
            yield Static("", id="brand-stats")
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                yield Static("ORDERS", id="sidebar-title")
                yield ListView(id="orders")
                yield Button("+ New order", variant="primary", id="new-order")
            with Vertical(id="main"):
                yield Static("No order yet. Press [b]n[/] (or + New order) and paste the client's answers.", id="empty")
                yield Static("", id="order-title")
                yield Static("", id="order-sub")
                with Horizontal(id="stepper"):
                    for i, s in enumerate(store.STEPS, 1):
                        with Vertical(classes="step", id=f"step-{s}"):
                            yield Static("", classes="dot")
                            yield Static(store.STEP_TITLES[s], classes="step-label")
                            yield Static("", classes="step-state")
                with Horizontal(id="actions"):
                    yield Button("▶ Run", variant="primary", id="run")
                    yield Button("Recheck", id="recheck")
                    yield Button("Accept & continue", id="accept")
                    yield Button("Edit order", id="edit")
                    yield Button("Open folder", id="open")
                with Horizontal(id="lower"):
                    with Vertical(id="left-col"):
                        yield Static("", id="findings")
                        with Vertical(id="messages-box"):
                            with Horizontal(id="msg-bar"):
                                yield Static("Messages for the client", id="msg-title")
                                yield Static("", id="msg-count")
                                yield Button("◀", id="prev")
                                yield Button("▶", id="next")
                                yield Button("Copy", variant="primary", id="copy")
                            yield TextArea("", read_only=True, id="message")
                    with Vertical(id="log-box"):
                        yield RichLog(markup=True, wrap=True, id="log")
        yield Footer()

    def on_mount(self):
        self.reload_orders()
        if not os.environ.get("AUTOMATION_FLOW_DESK_NO_SYNC"):
            self.startup()

    # ------------------------------------------------------------------ sign-in, vault, sync
    @work(exclusive=True, group="startup")
    async def startup(self):
        """Once per laptop: GitHub, then the vault; every start: fetch, unlock by itself, sync, update."""
        log = lambda l: self.write_log(l)
        try:
            if not github.signed_in():
                await self.push_screen_wait(SignInScreen())
            await asyncio.to_thread(github.ensure_gig, log)
            await asyncio.to_thread(github.ensure_data, log)
        except Exception as e:  # noqa: BLE001 — offline, or GitHub refused: work locally and say so
            self.sync_note = "offline"
            self.write_log(f"! Can't reach GitHub ({e}). Working locally; press s to sync later.")
            self.reload_orders()
            if not vault.exists():
                return
        if not vault.exists():
            self.master = await self.push_screen_wait(CreateVaultScreen())
        else:
            try:
                self.master = vault.unlock_device(github.settings()["device_id"])
            except vault.Locked:
                self.master = await self.push_screen_wait(UnlockScreen())
        self.announce_devices()
        await asyncio.to_thread(system.ensure_ssh_key)
        await self.sync_now()
        await asyncio.to_thread(github.self_update, log)

    def announce_devices(self):
        """Every laptop in the vault; the ones this laptop hasn't seen yet are announced (so you'd notice a stranger)."""
        s = github.settings()
        seen, devices = set(s.get("seen_devices", [])), vault.devices()
        for did, d in devices.items():
            if did not in seen and did != s["device_id"]:
                self.notify(f"New laptop added: {d.get('name')} ({d.get('added')}). Not yours? Change your passphrase "
                            "and GitHub token now.", severity="warning", timeout=30)
        s["seen_devices"] = sorted(devices)
        github.save_settings(s)

    async def sync_now(self):
        if not self.master:
            return
        try:
            r = await asyncio.to_thread(sync.run, self.master, lambda l: self.call_from_thread(self.write_log, l))
            from datetime import datetime
            self.sync_note = f"synced {datetime.now():%H:%M}"
            if r["got"]:
                self.reload_orders()
        except Exception as e:  # noqa: BLE001
            self.sync_note = "sync failed"
            self.write_log(f"! Sync failed: {e}")
        self.refresh_stats()

    @work(exclusive=True, group="sync")
    async def action_sync(self):
        if self.master:
            self.write_log("━━ Sync", bold=True)
            await self.sync_now()
        else:
            self.notify("Not unlocked yet", severity="warning")

    # ------------------------------------------------------------------ orders
    def reload_orders(self, select: str = None):
        lv = self.query_one("#orders", ListView)
        lv.clear()
        orders = store.all_orders()
        for o in orders:
            meta = f"{o.get('platform').title()} · {o.get('tier').title()} ${o.price}"
            item = ListItem(Static(escape(o.title), classes="order-name"),
                            Static(f"[#9aa3ad]{meta}[/]", classes="order-meta"),
                            Static(mini(o), classes="order-steps"))
            item.slug = o.slug
            lv.append(item)
        self.orders_cache = orders
        self.refresh_stats()
        target = select or (self.order.slug if self.order else (orders[0].slug if orders else None))
        if target:
            for i, o in enumerate(orders):
                if o.slug == target:
                    lv.index = i
                    self.show(o)
        else:
            self.show(None)

    def refresh_stats(self):
        orders = getattr(self, "orders_cache", [])
        waiting = sum(1 for o in orders if o.step(o.current_step)["state"] in ("waiting", "blocked", "failed"))
        parts = [f"{len(orders)} order{'s' if len(orders) != 1 else ''}"] if orders else []
        if waiting:
            parts.append(f"[#e8b04a]{waiting} need you[/]")
        color = "#43b581" if self.sync_note.startswith("synced") else "#9aa3ad"
        parts.append(f"[{color}]● {self.sync_note}[/]")
        try:
            self.query_one("#brand-stats", Static).update(" · ".join(parts))
        except NoMatches:  # a sync that finished while the app was closing
            pass

    @on(ListView.Highlighted, "#orders")
    def picked(self, event):
        if event.item is not None:
            self.show(store.load(event.item.slug))

    def show(self, order):
        self.order = order
        empty = order is None
        self.query_one("#empty").display = empty
        for wid in ("#order-title", "#order-sub", "#stepper", "#actions", "#lower"):
            self.query_one(wid).display = not empty
        if empty:
            return
        o = order
        self.query_one("#order-title", Static).update(f"[b]{escape(o.title)}[/]  [#9aa3ad]{escape(o.get('client'))}[/]")
        wf = len(o.workflow_files())
        sub = (f"{o.get('platform').title()} · {o.get('tier').title()} (${o.price}) · "
               f"{('https://' + o.host) if o.host else 'no address yet'} · server {o.get('server_ip') or '—'} · "
               f"{wf} workflow file{'s' if wf != 1 else ''}" + ("  [#e8b04a]LAB[/]" if o.lab else ""))
        self.query_one("#order-sub", Static).update(sub)
        cur = o.current_step
        for i, s in enumerate(store.STEPS, 1):
            st = o.step(s)["state"]
            color, mark, word = STATE_STYLE.get(st, STATE_STYLE["todo"])
            if st == "todo" and s == cur:
                color, word = "#f2a93b", "up next"
            prev_done = i > 1 and o.step(store.STEPS[i - 2])["state"] == "done"
            left = "" if i == 1 else (f"[#43b581]━━━━[/]" if prev_done else "[#3a414b]╌╌╌╌[/]")
            right = "" if i == 5 else ("[#43b581]━━━━[/]" if st == "done" else "[#3a414b]╌╌╌╌[/]")
            sym = mark or str(i)
            box = (f"{'    ' if i > 1 else ''}[{color}]╭───╮[/]{'    ' if i < 5 else ''}\n"
                   f"{left}[{color}]│ [b]{sym}[/b] │[/]{right}\n"
                   f"{'    ' if i > 1 else ''}[{color}]╰───╯[/]{'    ' if i < 5 else ''}")
            step = self.query_one(f"#step-{s}")
            step.query_one(".dot", Static).update(box)
            step.query_one(".step-state", Static).update(f"[{color}]{word}[/]")
        run = self.query_one("#run", Button)
        # A step that ran but didn't finish carries on where it stopped (order.json here, the tool's markers on the server).
        all_done = all(o.step(s)["state"] == "done" for s in store.STEPS)
        verb = "Run again" if all_done else "Run" if o.step(cur)["state"] == "todo" else "Continue"
        run.label = f"▶ {verb}: {store.STEP_TITLES[cur]}"
        run.disabled = self.busy
        res = o.data.get("results", {}).get(cur) or {}
        if not res and cur != store.STEPS[0]:
            prev = store.STEPS[store.STEPS.index(cur) - 1]
            res = o.data.get("results", {}).get(prev) or {}
        lines = []
        for level, text in res.get("findings", []):
            icon = {"ok": "[#43b581]✓[/]", "warn": "[#e8b04a]![/]", "stop": "[#e5534b]✗[/]"}[level]
            lines.append(f"{icon} {escape(text)}")
        self.query_one("#findings", Static).update("\n".join(lines) or "[#9aa3ad]Run the step to see what it finds.[/]")
        self.msgs = res.get("messages", [])
        self.msg_i = 0
        self.show_msg()

    def show_msg(self):
        title = self.query_one("#msg-title", Static)
        count = self.query_one("#msg-count", Static)
        area = self.query_one("#message", TextArea)
        if not self.msgs:
            title.update("Messages for the client")
            count.update("")
            area.text = "Nothing to send for this step."
            return
        t, body = self.msgs[self.msg_i]
        title.update(escape(t))
        count.update(f"{self.msg_i + 1}/{len(self.msgs)}")
        area.text = body

    # ------------------------------------------------------------------ actions
    def write_log(self, line: str, bold: bool = False):
        """A line in the log pane (escaped: tool output may hold [brackets]) and in the order's log.txt (plain)."""
        self.query_one("#log", RichLog).write(f"[b]{escape(line)}[/b]" if bold else escape(line))
        if self.order:
            self.order.log(line)

    def action_new(self):
        self.push_screen(OrderForm(), self.saved_new)

    def saved_new(self, data):
        if not data:
            return
        secrets = data.pop("_secrets", {})
        o = store.new_order(data)
        for k, v in secrets.items():
            if v:
                o.set_secret(k, v)
        o.workflows_dir.mkdir(parents=True, exist_ok=True)
        self.notify(f"Order {o.slug} created. Workflow files from the client go in its workflows folder (o).")
        self.reload_orders(o.slug)
        self.action_sync()

    def action_edit(self):
        if self.order:
            self.push_screen(OrderForm(self.order), self.saved_edit)

    def saved_edit(self, data):
        if not data or not self.order:
            return
        secrets = data.pop("_secrets", {})
        self.order.data.update(data)
        self.order.save()
        for k, v in secrets.items():
            if v:
                self.order.set_secret(k, v)
        self.notify("Saved")
        self.reload_orders(self.order.slug)
        self.action_sync()

    def action_run(self):
        if self.order and not self.busy:
            self.busy = True
            self.query_one("#run", Button).disabled = True
            step = self.order.current_step
            self.write_log(f"━━ {store.STEP_TITLES[step]} · {self.order.title}", bold=True)
            self.run_step(self.order.slug, step)

    def action_recheck(self):
        """Any time: the DNS record, n8n from the internet, and every check on the server."""
        if self.order and not self.busy:
            if not self.order.get("server_ip"):
                self.notify("Add the server's IP first (Edit order)", severity="warning")
                return
            self.busy = True
            self.query_one("#run", Button).disabled = True
            self.write_log(f"━━ Recheck · {self.order.title}", bold=True)
            self.run_step(self.order.slug, "recheck")

    @work(thread=True, exclusive=True)
    def run_step(self, slug: str, step: str):
        order = store.load(slug)
        try:
            steps.RUN[step](order, log=lambda l: self.call_from_thread(self.write_log, l))
        except Exception as e:  # noqa: BLE001 — shown to you, never swallowed
            order.set_step(step, "failed", str(e))
            order.save()
            self.call_from_thread(self.write_log, f"✗ {e}")
        self.call_from_thread(self.step_finished, slug, step)

    def step_finished(self, slug, step):
        self.busy = False
        self.reload_orders(slug)
        self.action_sync()
        if step == "recheck" and self.order:
            self.show_result(self.order.data.get("results", {}).get("recheck") or {})

    def show_result(self, res):
        lines = []
        for level, text in res.get("findings", []):
            icon = {"ok": "[#43b581]✓[/]", "warn": "[#e8b04a]![/]", "stop": "[#e5534b]✗[/]"}[level]
            lines.append(f"{icon} {escape(text)}")
        self.query_one("#findings", Static).update("[b #f2a93b]Recheck[/]\n" + "\n".join(lines))
        self.msgs = res.get("messages", [])
        self.msg_i = 0
        self.show_msg()

    def action_accept(self):
        """You decide to go on (e.g. a screening question answered by message): mark this step done."""
        if self.order:
            s = self.order.current_step
            self.order.set_step(s, "done", "accepted by you")
            self.order.save()
            self.write_log(f"✓ {store.STEP_TITLES[s]}: accepted by you")
            self.reload_orders(self.order.slug)

    def action_copy(self):
        if self.msgs:
            text = self.msgs[self.msg_i][1]
            if not system.clip(text):
                self.copy_to_clipboard(text)
            self.notify("Copied — paste it to the client")

    def action_next_msg(self):
        if self.msgs:
            self.msg_i = (self.msg_i + 1) % len(self.msgs)
            self.show_msg()

    def action_prev_msg(self):
        if self.msgs:
            self.msg_i = (self.msg_i - 1) % len(self.msgs)
            self.show_msg()

    def action_open(self):
        if self.order:
            system.open_folder(self.order.dir)

    @on(Button.Pressed)
    def buttons(self, event):
        actions = {"new-order": self.action_new, "run": self.action_run, "accept": self.action_accept,
                   "recheck": self.action_recheck,
                   "edit": self.action_edit, "open": self.action_open, "copy": self.action_copy,
                   "next": self.action_next_msg, "prev": self.action_prev_msg}
        if event.button.id in actions:
            actions[event.button.id]()


def main():
    AutomationFlowDesk().run()
