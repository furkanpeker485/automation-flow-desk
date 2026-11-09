"""The vault and the sync: two laptops sharing one encrypted data branch through a real git remote."""
import json
import os
import subprocess

import pytest

from automation_flow_desk import config, github, store, sync, vault


def _laptop(monkeypatch, root, name):
    """Point every path at this laptop's own folders (its home, its ~/.ssh)."""
    home = root / name
    monkeypatch.setattr(config, "HOME", home)
    monkeypatch.setattr(config, "ORDERS", home / "orders")
    monkeypatch.setattr(config, "DATA", home / "data")
    monkeypatch.setattr(config, "SETTINGS", home / "settings.json")
    monkeypatch.setattr(config, "SSH_DIR", home / "ssh")
    monkeypatch.setattr(config, "SSH_KEY", home / "ssh" / "id_ed25519")
    return home


@pytest.fixture
def remote(tmp_path):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    return bare.as_uri()


def test_vault_opens_with_the_passphrase_the_recovery_key_or_an_enrolled_laptop(tmp_path, monkeypatch):
    _laptop(monkeypatch, tmp_path, "a")
    master, recovery = vault.create("correct horse battery staple")
    assert vault.unlock_passphrase("correct horse battery staple") == master
    assert vault.unlock_recovery(recovery.lower()) == master
    with pytest.raises(vault.Locked):
        vault.unlock_passphrase("wrong passphrase!!")
    with pytest.raises(vault.Locked):
        vault.unlock_device("not-enrolled")
    assert vault.enroll(master, "dev1", "Mac") is True
    assert vault.unlock_device("dev1") == master
    vault.change_passphrase(master, "a brand new long passphrase")
    assert vault.unlock_passphrase("a brand new long passphrase") == master
    with pytest.raises(ValueError):
        vault.create("short")


def test_the_vault_file_holds_no_key_in_clear(tmp_path, monkeypatch):
    _laptop(monkeypatch, tmp_path, "a")
    master, recovery = vault.create("correct horse battery staple")
    text = vault.path().read_text(encoding="utf-8")
    for secret in (master.hex(), recovery, recovery.replace("-", ""), "correct horse"):
        assert secret not in text


def test_two_laptops_share_orders_and_the_ssh_key_through_the_remote(tmp_path, monkeypatch, remote):
    # laptop A: first run — makes the branch and the vault, creates an order, syncs
    _laptop(monkeypatch, tmp_path, "a")
    github.ensure_data(remote=remote)
    master, _ = vault.create("correct horse battery staple")
    o = store.new_order(dict(platform="upwork", tier="standard", client="Ana", company="Kestrel", zone="k.example",
                             domains="k.example"))
    o.set_secret("cf_api_token", "cf-secret-123")
    config.SSH_DIR.mkdir(parents=True)
    config.SSH_KEY.write_text("PRIVATE-KEY-A\n", encoding="utf-8")
    (config.SSH_DIR / "id_ed25519.pub").write_text("ssh-ed25519 AAAA automation-flow-desk@a\n", encoding="utf-8")
    r = sync.run(master)
    assert r["sent"] == 2
    # nothing readable on the remote
    pushed = subprocess.run(["git", "--git-dir", remote.replace("file://", ""), "log", "-p", config.DATA_BRANCH],
                            capture_output=True, text=True, errors="replace").stdout
    assert "cf-secret-123" not in pushed and "PRIVATE-KEY-A" not in pushed and "Kestrel" not in pushed

    # laptop B: a new laptop — fetches the branch, proves it's you with the passphrase, gets everything back
    _laptop(monkeypatch, tmp_path, "b")
    github.ensure_data(remote=remote)
    master_b = vault.unlock_passphrase("correct horse battery staple")
    r = sync.run(master_b)
    assert r["got"] == 2
    ob = store.load(o.slug)
    assert ob.get("company") == "Kestrel" and ob.secrets()["cf_api_token"] == "cf-secret-123"
    assert config.SSH_KEY.read_text(encoding="utf-8") == "PRIVATE-KEY-A\n"
    if os.name != "nt":
        assert oct(config.SSH_KEY.stat().st_mode)[-3:] == "600"

    # B changes the order; A gets the newer copy
    ob.data["client"] = "Ana B."
    ob.save()
    sync.run(master_b)
    _laptop(monkeypatch, tmp_path, "a")
    sync.run(master)
    assert store.load(o.slug).get("client") == "Ana B."


def test_a_wrong_passphrase_gets_nothing(tmp_path, monkeypatch, remote):
    _laptop(monkeypatch, tmp_path, "a")
    github.ensure_data(remote=remote)
    vault.create("correct horse battery staple")
    github.push_data("vault")
    _laptop(monkeypatch, tmp_path, "b")
    github.ensure_data(remote=remote)
    with pytest.raises(vault.Locked):
        vault.unlock_passphrase("guess guess guess")
    assert not config.ORDERS.exists() or not any(config.ORDERS.iterdir())


def test_settings_never_hold_the_token(tmp_path, monkeypatch):
    _laptop(monkeypatch, tmp_path, "a")
    github.save_token("furkan", "github_pat_SECRET")
    assert "github_pat_SECRET" not in config.SETTINGS.read_text(encoding="utf-8")
    assert github.token() == "github_pat_SECRET"
    assert json.loads(config.SETTINGS.read_text(encoding="utf-8"))["github_user"] == "furkan"


def test_first_run_then_a_restart_opens_by_itself(tmp_path, monkeypatch, remote):
    """The real screens: sign in, passphrase, recovery key; then a restart on the same laptop asks nothing."""
    import asyncio

    from automation_flow_desk import system
    from automation_flow_desk.app import AutomationFlowDesk
    from automation_flow_desk.setup_screens import CreateVaultScreen, RecoveryScreen, SignInScreen

    _laptop(monkeypatch, tmp_path, "a")
    monkeypatch.delenv("AUTOMATION_FLOW_DESK_NO_SYNC", raising=False)
    monkeypatch.setattr(github, "verify", lambda user, tok: [])
    real_ensure = github.ensure_data
    monkeypatch.setattr(github, "ensure_data", lambda log=print: real_ensure(log, remote=remote))
    monkeypatch.setattr(github, "self_update", lambda log=print: False)
    monkeypatch.setattr(system, "ensure_ssh_key", lambda: "")

    async def wait_for(app, pilot, kind, tries=600):
        for _ in range(tries):
            await pilot.pause(0.05)
            if isinstance(app.screen, kind) and app.screen.query("Button"):  # pushed and drawn
                return app.screen
        errors = [str(w.render()) for w in app.screen.query(".setup-error")]
        raise AssertionError(f"never reached {kind.__name__}; on {type(app.screen).__name__}: {errors}")

    async def first_run():
        app = AutomationFlowDesk()
        async with app.run_test(size=(160, 50)) as pilot:
            s = await wait_for(app, pilot, SignInScreen)
            s.query_one("#token").value = "github_pat_TEST"
            s.query_one("#connect").press()
            s = await wait_for(app, pilot, CreateVaultScreen)
            s.query_one("#p1").value = s.query_one("#p2").value = "correct horse battery staple"
            s.query_one("#create").press()
            await wait_for(app, pilot, RecoveryScreen)
            app.screen.query_one("#saved").press()
            for _ in range(600):
                await pilot.pause(0.05)
                if app.master and app.sync_note != "local only":  # unlocked, and the first sync finished
                    break
            assert app.master and github.token() == "github_pat_TEST"
            assert github.settings()["device_id"] in vault.devices()

    async def restart():
        app = AutomationFlowDesk()
        async with app.run_test(size=(160, 50)) as pilot:
            for _ in range(600):
                await pilot.pause(0.05)
                if app.master and app.sync_note != "local only":
                    break
            assert app.master, "an enrolled laptop opens by itself"
            assert not isinstance(app.screen, (SignInScreen, CreateVaultScreen))

    asyncio.run(first_run())
    asyncio.run(restart())
