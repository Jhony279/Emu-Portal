"""Connecting DS players, with a stand-in for the helper that runs inside melonDS."""

import os
import subprocess
import time

import pytest
from app import lan
from app.lan import LanLink
from app.seeder import TEMPLATES


class Helper:
    """Answers instructions the way melonds-link does."""

    def __init__(self, settings):
        self.settings = settings
        self.silent, self.failing = set(), set()

    def file(self, user, name="lan"):
        return self.settings.users_dir / user / "config/.emu-portal" / name

    def line(self, user):
        return self.file(user).read_text().strip() if self.file(user).exists() else ""

    def wants(self, user):
        return lan.order(self.line(user))

    def say(self, user, state):
        self.file(user, "lan-status").write_text(f"{self.line(user)}\n{state}\n")

    def answer(self, *users):
        for user in users:
            kind, _ = self.wants(user)
            if kind and user not in self.silent:
                state = {"host": "host 2", "join": "joined 2", "off": "off 0"}[kind]
                self.say(user, "failed 0" if user in self.failing else state)


@pytest.fixture
async def game(portal, settings):
    settings.max_concurrent_containers = 6
    clients = {n: await portal.player(n) for n in ("ana", "bob", "cat")}
    for name in ("ana", "bob"):
        await portal.play(clients[name], name)
    return clients, Helper(settings), LanLink(portal.sessions), portal.sessions.sessions


async def party(client, friend):
    assert (await client.post("/api/sessions/party", json={"join": friend})).status_code < 300


async def test_players_are_connected(portal, game):
    clients, helper, link, live = game
    await link.step()
    assert not helper.line("ana") and live["ana"].link is None  # nobody asked for it

    await party(clients["bob"], "ana")
    await link.step()
    assert helper.wants("ana") == ("host", "") and not helper.line("bob")  # not before the host is ready
    assert live["ana"].link == live["bob"].link == "connecting"
    helper.say("ana", "host 1")
    await link.step()
    assert helper.wants("bob") == ("join", "emu-portal-user-ana")
    helper.answer("ana", "bob")
    before = helper.line("ana"), helper.line("bob")
    for _ in range(3):
        await link.step()
    assert (helper.line("ana"), helper.line("bob")) == before  # told once
    seen = (await clients["ana"].get("/api/sessions")).json()["sessions"]
    assert [s["link"] for s in seen] == ["connected", "connected"]

    # A third player only affects themselves.
    r = await clients["cat"].post("/api/sessions/play", json={"game_id": 1, "join": "bob"})
    assert r.status_code == 202
    await portal.until(lambda: live["cat"].status == "running")
    await link.step()
    assert helper.wants("cat") == ("join", "emu-portal-user-ana")
    assert (helper.line("ana"), helper.line("bob")) == before

    # The host leaves: the next player hosts, and the other one follows.
    helper.answer("cat")
    await clients["ana"].post("/api/sessions/stop")
    await link.step()
    assert helper.wants("bob") == ("host", "") and helper.wants("cat") == ("join", "emu-portal-user-ana")
    helper.answer("bob")
    await link.step()
    assert helper.wants("cat") == ("join", "emu-portal-user-bob")

    # A guest who leaves the party is disconnected. The host just stays open.
    await party(clients["cat"], None)
    await link.step()
    assert helper.wants("cat") == ("off", "") and helper.wants("bob") == ("host", "")
    assert live["bob"].link is None and live["cat"].link is None


async def test_other_games_are_not_connected(portal, game, settings):
    clients, helper, link, live = game
    await portal.play(clients["bob"], "bob", 2)
    r = await clients["bob"].post("/api/sessions/party", json={"join": "ana"})
    assert r.status_code == 409
    await link.step()
    assert not helper.line("ana") and not helper.line("bob")


async def test_retries_then_shows_the_steps(portal, game, monkeypatch):
    clients, helper, link, live = game
    await party(clients["bob"], "ana")
    await link.step()
    helper.answer("ana")
    helper.failing.add("bob")
    tried = set()
    monkeypatch.setattr(lan, "RETRY", 0)
    for _ in range(8):
        await link.step()
        tried.add(helper.line("bob"))
        helper.answer("bob")
    assert len(tried) == lan.ATTEMPTS and live["bob"].link == "manual"
    helper.say("bob", "joined 2")  # connected by hand
    await link.step()
    assert live["bob"].link == "connected"
    helper.say("bob", "lost 0")
    old = helper.line("bob")
    await link.step()
    assert helper.line("bob") != old and helper.wants("bob")[0] == "join" and live["bob"].link == "connecting"


async def test_melonds_without_the_helper(portal, game, settings, monkeypatch):
    clients, helper, link, live = game
    await party(clients["bob"], "ana")
    await link.step()
    live["ana"].link_since -= lan.SILENCE + 1
    await link.step()
    assert live["ana"].link == live["bob"].link == "manual" and not helper.line("bob")
    helper.answer("ana")  # it was only slow
    await link.step()
    assert live["ana"].link == "connected" and helper.wants("bob")[0] == "join"
    settings.melonds_auto_lan = False
    await link.step()
    assert live["bob"].link == "manual"


async def test_portal_restart_keeps_players_connected(portal, game):
    clients, helper, link, live = game
    await party(clients["bob"], "ana")
    for _ in range(2):
        await link.step()
        helper.answer("ana", "bob")
    before = helper.line("ana"), helper.line("bob")
    live.clear()
    portal.sessions.reconciled = False
    await link.step()
    await portal.sessions.reconcile()
    await link.step()
    assert (helper.line("ana"), helper.line("bob")) == before
    assert live["ana"].party == live["bob"].party and live["bob"].link == "connected"
    assert portal.sessions.party_hosts()[live["bob"].party] == "ana"


async def test_new_launch_forgets_the_old_link(portal, game):
    clients, helper, link, live = game
    helper.file("bob").write_text("join 1 emu-portal-user-ana\n")
    await clients["bob"].post("/api/sessions/stop")
    await portal.play(clients["bob"], "bob")
    assert not helper.file("bob").exists()


def test_links_are_not_followed(tmp_path):
    control, secret = tmp_path / "ctl", tmp_path / "secret"
    control.mkdir()
    secret.write_text("keep")
    for name in ("lan", "lan.tmp", "lan-status"):
        (control / name).symlink_to(secret)
    assert lan.read(control, "lan-status") == ""
    lan.write(control, "host 1")
    assert secret.read_text() == "keep" and lan.read(control, "lan") == "host 1"
    os.mkfifo(control / "pipe")
    assert lan.read(control, "pipe") == ""
    (tmp_path / "alias").symlink_to(control)
    with pytest.raises(OSError):
        lan.write(tmp_path / "alias", "host 2")


@pytest.mark.parametrize("shell", [s for s in (os.environ.get("TEST_DASH"), "/bin/sh") if s])
@pytest.mark.parametrize(("setting", "breaks"), [("true", False), ("false", False), ("true", True)])
def test_helper_is_loaded(tmp_path, shell, setting, breaks):
    ctl, melon, ran, link = tmp_path / "ctl", tmp_path / "melonDS", tmp_path / "ran", tmp_path / "link.so"
    ctl.mkdir()
    link.write_bytes(b"")
    (ctl / "lan-status").write_text("old")
    # A melonDS the helper does not fit exits at once.
    stop = f'case "$LD_PRELOAD" in *link.so*) exit 1;; esac; touch "{ctl}/stop"' if breaks else f'touch "{ctl}/stop"'
    melon.write_text(f'#!/bin/sh\necho "$LD_PRELOAD" >> "{ran}"\n{stop}\n')
    melon.chmod(0o755)
    env = os.environ | {"EMU_PORTAL_CTL": str(ctl), "MELONDS_BIN": str(melon), "MELONDS_LINK": str(link),
                        "MELONDS_AUTO_LAN": setting, "MELONDS_LAN_FIX": "false", "LD_PRELOAD": ""}
    began = time.monotonic()
    subprocess.run([shell, str(TEMPLATES / "autostart.sh")], env=env, timeout=15, check=True, stderr=subprocess.DEVNULL)
    lines = ran.read_text().splitlines()
    assert lines == ([str(link)] * 2 + [""] if breaks else [str(link) if setting == "true" else ""])
    assert not (ctl / "lan-status").exists() and time.monotonic() - began < 10
