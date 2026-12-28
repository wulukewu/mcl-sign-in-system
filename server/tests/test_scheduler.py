"""Planning and execution with a controllable clock and no browser."""

from datetime import datetime

import pytest

from app import db as db_module
from app import scheduler as scheduler_module
from app.bot import Bot, SkipButton, bind, skip_from_discord, today_summary
from app.db import Database
from app.notify import Notifier, valid_webhook
from app.punch import Result
from app.scheduler import Scheduler
from app.security import Vault

MONDAY = "2026-03-02"


class Clock:
    def __init__(self, tz):
        self.tz, self.value = tz, 0

    def set(self, text):
        self.value = int(datetime.fromisoformat(text).replace(tzinfo=self.tz).timestamp())

    def __call__(self):
        return self.value


@pytest.fixture
def clock(config, monkeypatch):
    clock = Clock(config.tz)
    clock.set(f"{MONDAY} 07:00")
    monkeypatch.setattr(scheduler_module, "now", clock)
    monkeypatch.setattr("app.bot.now", clock)
    monkeypatch.setattr(
        Scheduler, "today", lambda self: datetime.fromtimestamp(clock.value, config.tz).date()
    )
    return clock


@pytest.fixture
def sched(config, clock, puncher):
    config.shots_dir.mkdir()
    db, vault = Database(config.data_dir / "t.db"), Vault(config.secret_key)
    notifier = Notifier(config, db, vault)
    sent = []

    async def send(user, title, body, kind="failed", skip_job=None):
        sent.append((title, skip_job))
        return []

    notifier.send = send
    scheduler = Scheduler(config, db, vault, notifier, puncher)
    scheduler.sent = sent
    db.run(
        "INSERT INTO users (id, username, password_hash, created_at, project, content, cred_mode, cred_blob)"
        " VALUES (1, 'a', '', 0, 'p', 'c', 'password', ?)",
        vault.seal({"mode": "password"}),
    )
    db.run("INSERT INTO shifts (user_id, weekday, start, end) VALUES (1, 0, '09:00', '17:00')")
    return scheduler


async def at(sched, clock, text):
    clock.set(text)
    sched.tick()
    await sched.drain()


def status(sched, action, day=MONDAY):
    row = sched.db.one("SELECT status FROM jobs WHERE action = ? AND date = ?", action, day)
    return row and row["status"]


async def test_a_full_day(sched, clock, puncher):
    await at(sched, clock, f"{MONDAY} 08:49")
    assert sched.sent == [] and puncher.calls == []
    await at(sched, clock, f"{MONDAY} 08:50")
    await at(sched, clock, f"{MONDAY} 08:51")
    assert len(sched.sent) == 1 and sched.sent[0][1]  # one reminder, with a skip button
    await at(sched, clock, f"{MONDAY} 09:00")
    await at(sched, clock, f"{MONDAY} 09:01")
    await at(sched, clock, f"{MONDAY} 17:00")
    assert puncher.calls == ["signin", "signout"]
    assert sched.worked_seconds(1) == 8 * 3600


async def test_skip_covers_the_whole_shift(sched, clock, puncher):
    await at(sched, clock, f"{MONDAY} 08:50")
    job = sched.db.one("SELECT id FROM jobs WHERE action = 'signin' AND date = ?", MONDAY)
    assert sched.skip(job["id"], user_id=2) is None  # someone else's job
    assert sched.skip(job["id"], 1)
    assert status(sched, "signout") == "skipped"
    assert sched.unskip(job["id"], 1) and status(sched, "signout") == "pending"
    sched.skip(job["id"], 1)
    sched.rebuild(1)  # editing the schedule must not revive it
    await at(sched, clock, f"{MONDAY} 09:00")
    await at(sched, clock, f"{MONDAY} 17:00")
    assert puncher.calls == []


async def test_late_wakeup(sched, clock, puncher):
    await at(sched, clock, f"{MONDAY} 08:00")
    await at(sched, clock, f"{MONDAY} 09:15")
    assert status(sched, "signin") == "success"
    await at(sched, clock, f"{MONDAY} 17:16")
    assert status(sched, "signout") == "missed" and puncher.calls == ["signin"]


async def test_days_off_and_pause(sched, clock, puncher):
    sched.tick()
    sched.db.run("INSERT INTO days_off (user_id, start, end) VALUES (1, ?, ?)", MONDAY, MONDAY)
    sched.rebuild(1)
    assert status(sched, "signin") is None
    sched.db.run("DELETE FROM days_off")
    sched.rebuild(1)
    assert status(sched, "signin") == "pending"
    sched.db.update("users", 1, enabled=0)
    sched.rebuild(1)
    await at(sched, clock, f"{MONDAY} 09:00")
    assert puncher.calls == []


async def test_schedule_edit_mid_shift_keeps_the_sign_out(sched, clock, puncher):
    await at(sched, clock, f"{MONDAY} 08:00")
    await at(sched, clock, f"{MONDAY} 09:00")
    sched.db.run("UPDATE shifts SET end = '18:00'")
    sched.db.run("INSERT INTO days_off (user_id, start, end) VALUES (1, ?, ?)", MONDAY, MONDAY)
    sched.rebuild(1)
    await at(sched, clock, f"{MONDAY} 17:00")
    assert puncher.calls == ["signin"]
    await at(sched, clock, f"{MONDAY} 18:00")
    assert puncher.calls == ["signin", "signout"]


async def test_monthly_cap(sched, clock, puncher):
    sched.db.update("users", 1, monthly_cap=10)
    for day in (MONDAY, "2026-03-09"):
        await at(sched, clock, f"{day} 08:00")
        await at(sched, clock, f"{day} 09:00")
        await at(sched, clock, f"{day} 17:00")
    assert puncher.calls == ["signin", "signout"]
    assert status(sched, "signin", "2026-03-09") == status(sched, "signout", "2026-03-09") == "capped"


async def test_retry_and_credential_errors(sched, clock, puncher):
    puncher.results = [Result("failed", "timeout", "x", retry=True), Result("success")]
    await at(sched, clock, f"{MONDAY} 08:00")
    await at(sched, clock, f"{MONDAY} 09:00")
    assert puncher.calls == ["signin"] * 2 and status(sched, "signin") == "success"
    puncher.results = [Result("failed", "bad_credentials", "密碼錯", credentials=True)]
    await at(sched, clock, f"{MONDAY} 17:00")
    await at(sched, clock, "2026-03-09 08:00")
    await at(sched, clock, "2026-03-09 09:00")
    assert len(puncher.calls) == 3  # the bad password was not tried again
    assert status(sched, "signin", "2026-03-09") == "failed"


async def test_unverified_is_not_announced_as_a_failure(sched, clock, puncher):
    puncher.results = [Result("failed", "unverified", "請查看")]
    await at(sched, clock, f"{MONDAY} 08:00")
    await at(sched, clock, f"{MONDAY} 09:00")
    assert sched.sent[-1][0] == "簽到無法確認" and puncher.calls == ["signin"]


async def test_restart_while_running(sched, clock, puncher):
    await at(sched, clock, f"{MONDAY} 08:00")
    sched.db.run("UPDATE jobs SET status = 'running' WHERE action = 'signin' AND date = ?", MONDAY)
    sched.recover()
    await at(sched, clock, f"{MONDAY} 09:02")
    assert status(sched, "signin") == "success"


async def test_discord_binding_and_skip(sched, clock):
    sched.tick()
    job = sched.db.one("SELECT id FROM jobs WHERE action = 'signin' AND date = ?", MONDAY)
    sched.db.run("INSERT INTO bind_codes VALUES ('ABC', 1, ?)", clock() + 600)
    assert "不正確" in bind(sched.db, "nope", 42, "x")
    assert "完成" in bind(sched.db, "abc", 42, "x")
    assert "不正確" in bind(sched.db, "abc", 43, "y")  # single use
    assert "沒有綁定" in skip_from_discord(sched, job["id"], 43)
    assert "已跳過" in skip_from_discord(sched, job["id"], 42)
    assert today_summary(sched, 42) == "09:00 簽到：已跳過\n17:00 簽退：已跳過"


async def test_bot_commands_and_button_survive_a_restart(sched):
    bot = Bot(sched)
    assert {c.name for c in bot.tree.get_commands()} == {"bind", "today"}
    button = SkipButton(17)
    assert SkipButton.__discord_ui_compiled_template__.fullmatch(button.item.custom_id)["job"] == "17"
    assert await bot.direct_message(1, {"title": "x"}, 17) == "Discord bot 還沒連上"


def test_webhook_only_reaches_discord():
    assert valid_webhook("https://discord.com/api/webhooks/123/abc_D-e")
    for bad in (
        "http://discord.com/api/webhooks/1/a",
        "https://discord.com.evil.tw/api/webhooks/1/a",
        "https://discord.com/api/webhooks/1/a/../../x",
        "http://169.254.169.254/",
    ):
        assert not valid_webhook(bad)


def test_database_reopens(tmp_path):
    db_module.Database(tmp_path / "x.db").run("INSERT INTO invites VALUES ('a', 0, '', 1)")
    assert db_module.Database(tmp_path / "x.db").one("SELECT code FROM invites")["code"] == "a"
