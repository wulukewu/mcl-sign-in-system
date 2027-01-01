"""Planning and execution with a controllable clock and no browser."""

import asyncio
import json
from datetime import date, datetime
from unittest.mock import AsyncMock

import pytest

from app import db as db_module
from app import scheduler as scheduler_module
from app.bot import Bot, SkipButton, bind, skip_from_discord, today_summary
from app.db import Database
from app.notify import Notifier, valid_webhook
from app.punch import Puncher, Result
from app.scheduler import Scheduler
from app.security import Vault

from .mock_site import ACCOUNT, PASSWORD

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

    async def send(user, title, body, kind="failed", skip_job=None, *, private_note=""):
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


async def manual(sched, action, project=None, content=None):
    job_id = sched.start_manual(1, action, project, content)
    assert job_id
    await sched.drain()
    return sched.db.one("SELECT * FROM jobs WHERE id = ?", job_id)


def scheduled(sched, action, shift_id=1):
    return sched.db.one(
        "SELECT * FROM jobs WHERE shift_id = ? AND date = ? AND action = ?", shift_id, MONDAY, action
    )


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
    assert not sched.skip(job["id"], 1)
    assert sched.skip(scheduled(sched, "signin")["id"], 1)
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
    # A queued v2 dispatch has a rule and zero attempts. It can be resumed safely.
    sched.db.update(
        "jobs", scheduled(sched, "signin")["id"], status="running", project_mode="exact", project="原計畫", content="舊"
    )
    sched.db.update("users", 1, project_mode="first", project="", content="新")
    sched.recover()
    await at(sched, clock, f"{MONDAY} 09:02")
    assert status(sched, "signin") == "success"
    assert puncher.requests == [dict(action="signin", project_mode="exact", project="原計畫", content="舊")]


@pytest.mark.parametrize("action", ["signin", "signout"])
async def test_unstarted_manual_job_does_not_erase_active_shift_on_restart(sched, clock, puncher, action):
    sched.plan(1)
    await at(sched, clock, f"{MONDAY} 09:00")
    clock.set(f"{MONDAY} 10:00")
    queued = sched.start_manual(1, action, "p")
    sched.recover()
    await sched.drain()
    assert sched.db.one("SELECT code FROM jobs WHERE id = ?", queued)["code"] == "not_started"
    assert sched.open_projects(1) == ["p"] and status(sched, "signout") == "pending"
    await at(sched, clock, f"{MONDAY} 17:00")
    assert puncher.calls == ["signin", "signout"]
    assert sched.worked_by_project(1) == {"p": 8 * 3600}


async def test_legacy_running_signin_cannot_be_replayed_even_without_an_attempt_counter(sched, clock, puncher):
    sched.plan(1)
    sched.db.update("jobs", scheduled(sched, "signin")["id"], status="running")
    sched.db.update("users", 1, project="新計畫")
    sched.recover()
    await at(sched, clock, f"{MONDAY} 09:01")
    await at(sched, clock, f"{MONDAY} 17:00")
    assert scheduled(sched, "signin")["code"] == "restart"
    assert not puncher.calls and not scheduled(sched, "signout")


async def test_live_list_reordered_between_punches(sched, clock, site):
    """Exercise the real browser against the local mock through the scheduler."""
    sched.puncher = Puncher(sched.config)
    creds = dict(mode="password", account=ACCOUNT, password=PASSWORD, otp="")
    sched.db.update("users", 1, cred_blob=sched.vault.seal(creds), project_mode="first", project="")
    sched.db.update("shifts", 1, content="值班")
    first = site.projects[0]
    sched.plan(1)
    await at(sched, clock, f"{MONDAY} 09:00")
    assert site.submissions == [("signin", first, "值班")]
    assert sched.open_projects(1) == [first]
    site.projects.reverse()
    sched.db.update("users", 1, project_mode="exact", project=site.projects[0])
    sched.db.update("shifts", 1, project=site.projects[0], end="18:00")
    sched.rebuild(1)
    assert sched.job_rule(scheduled(sched, "signout")) == dict(project_mode="exact", project=first, content="值班")
    await at(sched, clock, f"{MONDAY} 18:00")
    assert [entry[:2] for entry in site.submissions] == [("signin", first), ("signout", first)]
    assert json.loads(sched.db.user(1)["projects_json"]) == site.projects
    assert sched.worked_by_project(1) == {first: 9 * 3600}


async def test_already_and_shift_override_survive_move_and_restart(sched, clock, puncher):
    sched.db.update("shifts", 1, project="計畫甲")
    sched.plan(1)
    assert scheduled(sched, "signin")["project_mode"] is None
    puncher.results = [Result("already", resolved_project="計畫 甲")]
    await at(sched, clock, f"{MONDAY} 09:00")
    assert puncher.requests[0] == dict(action="signin", project_mode="exact", project="計畫甲", content="c")
    sched.db.update("users", 1, project_mode="auto", project="", content="new")
    sched.db.update("shifts", 1, project="乙", weekday=1, end="15:00")
    sched.rebuild(1)
    restarted = Scheduler(sched.config, Database(sched.config.data_dir / "t.db"), sched.vault, sched.notifier, puncher)
    restarted.recover()
    await at(restarted, clock, f"{MONDAY} 17:00")
    assert puncher.requests[1] == dict(action="signout", project_mode="exact", project="計畫 甲", content="c")
    assert restarted.worked_by_project(1) == {"計畫 甲": 8 * 3600}


@pytest.mark.parametrize("status,snapshot", [("success", None), ("already", "舊名稱")])
async def test_legacy_in_progress_stops_and_notifies_without_guessing(sched, clock, puncher, status, snapshot):
    sched.plan(1)
    clock.set(f"{MONDAY} 09:00")
    sched.db.update(
        "jobs", scheduled(sched, "signin")["id"], status=status, finished_at=clock(),
        project_mode="keyword" if snapshot else None, project=snapshot, content="old",
    )
    sched.db.update("users", 1, project_mode="exact", project="新計畫")
    sched.rebuild(1)
    assert sched.job_rule(scheduled(sched, "signout"))["project"] is None
    with pytest.raises(ValueError, match="請指定要簽退的計畫"):
        sched.start_manual(1, "signout")
    await at(sched, clock, f"{MONDAY} 16:50")
    signout = scheduled(sched, "signout")
    assert (signout["status"], signout["code"], signout["attempts"]) == ("failed", "project_unknown", 0)
    assert "核對" in signout["message"] and "計畫" in signout["message"]
    await at(sched, clock, f"{MONDAY} 17:00")
    assert not puncher.calls and sched.sent == [("簽退失敗", None)]
    assert (await manual(sched, "signout", "確認過的計畫"))["project_mode"] == "exact"
    assert not sched.worked_by_project(1)  # never pair an unnamed punch with a named one


def test_historical_unnamed_pairs_keep_their_own_hours(sched, clock):
    sched.plan(1)
    for action, time in (("signin", "09:00"), ("signout", "17:00")):
        clock.set(f"{MONDAY} {time}")
        sched.db.update("jobs", scheduled(sched, action)["id"], status="success", finished_at=clock())
    assert sched.worked_by_project(1) == {"": 8 * 3600}


@pytest.mark.parametrize("mode", ["first", "auto", "keyword", "exact"])
async def test_manual_signout_requires_a_unique_target(sched, clock, puncher, mode):
    sched.db.update("users", 1, project_mode=mode, project="舊預設" if mode in ("keyword", "exact") else "")
    with pytest.raises(ValueError, match="請指定要簽退的計畫"):
        sched.start_manual(1, "signout")
    assert not puncher.calls
    a = await manual(sched, "signin", "甲", "臨時")
    assert (a["project_mode"], a["project"], a["content"]) == ("exact", "甲", "臨時")
    clock.set(f"{MONDAY} 08:00")
    await manual(sched, "signin", "乙")
    assert sched.open_projects(1) == ["甲", "乙"]
    sched.db.update("users", 1, project_mode="exact", project="丙")
    with pytest.raises(ValueError, match="請指定要簽退的計畫"):
        sched.start_manual(1, "signout")
    clock.set(f"{MONDAY} 09:00")
    await manual(sched, "signout", "甲")
    assert sched.open_projects(1) == ["乙"]
    clock.set(f"{MONDAY} 10:00")
    assert (await manual(sched, "signout"))["project"] == "乙"
    assert sched.open_projects(1) == []
    assert sched.worked_by_project(1) == {"甲": 7200, "乙": 7200}
    sched.db.update("users", 1, monthly_cap=4)
    assert (await manual(sched, "signin"))["status"] == "capped"
    assert puncher.calls == ["signin", "signin", "signout", "signout"]


@pytest.mark.parametrize("code", ["ok", "not_signed_in", "unverified"])
async def test_manual_intervention_does_not_sign_out_a_later_session(sched, clock, puncher, code):
    sched.plan(1)
    await at(sched, clock, f"{MONDAY} 09:00")
    clock.set(f"{MONDAY} 10:00")
    puncher.results = [Result("success" if code == "ok" else "failed", code, resolved_project="p")]
    await manual(sched, "signout")
    assert not scheduled(sched, "signout") and not sched.open_projects(1)
    clock.set(f"{MONDAY} 10:30")
    await manual(sched, "signin", "p")
    sched.rebuild(1)
    await at(sched, clock, f"{MONDAY} 17:00")
    assert puncher.calls == ["signin", "signout", "signin"]
    assert sched.worked_seconds(1) == (3600 if code == "ok" else 0)


async def test_adjacent_shifts_sign_out_first_and_cap_across_projects(sched, clock, puncher):
    sched.db.update("users", 1, monthly_cap=8)
    sched.db.update("shifts", 1, project="乙", start="12:00")
    sched.db.run("INSERT INTO shifts (user_id, weekday, start, end, project) VALUES (1, 0, '09:00', '12:00', '甲')")
    sched.plan(1)
    for text in ("09:00", "12:00", "17:00"):
        await at(sched, clock, f"{MONDAY} {text}")
    assert [(r["action"], r["project"]) for r in puncher.requests] == [
        ("signin", "甲"), ("signout", "甲"), ("signin", "乙"), ("signout", "乙")
    ]
    assert sched.worked_by_project(1) == {"甲": 3 * 3600, "乙": 5 * 3600}
    await at(sched, clock, "2026-03-09 08:00")
    await at(sched, clock, "2026-03-09 09:00")
    assert sched.db.one(
        "SELECT status FROM jobs WHERE shift_id = 2 AND action = 'signin' AND date = '2026-03-09'"
    )["status"] == "capped"


@pytest.mark.parametrize("code,attempts", [("unverified", 1), ("timeout", 3), ("project_not_found", 1)])
async def test_unconfirmed_signin_has_no_automatic_signout(sched, clock, puncher, code, attempts):
    puncher.results = [Result("failed", code, retry=code != "project_not_found", resolved_project="p")] * attempts
    sched.plan(1)
    await at(sched, clock, f"{MONDAY} 09:00")
    assert scheduled(sched, "signin")["code"] == code and not scheduled(sched, "signout")
    sched.db.update("shifts", 1, start="10:00", project="乙")
    sched.rebuild(1)
    await at(sched, clock, f"{MONDAY} 10:00")
    await at(sched, clock, f"{MONDAY} 17:00")
    assert puncher.calls == ["signin"] * attempts
    assert scheduled(sched, "signin")["code"] == code
    assert not sched.open_projects(1)


@pytest.mark.parametrize("action", ["signin", "signout"])
async def test_attempted_job_is_not_replayed_after_restart(sched, clock, puncher, action):
    sched.plan(1)
    if action == "signout":
        await at(sched, clock, f"{MONDAY} 09:00")
    sched.db.update(
        "jobs", scheduled(sched, action)["id"], status="running", attempts=1, project_mode="exact", project="p"
    )
    sched.recover()
    await at(sched, clock, f"{MONDAY} 09:01")
    await at(sched, clock, f"{MONDAY} 17:00")
    assert scheduled(sched, action)["code"] == "restart"
    assert puncher.calls == ([] if action == "signin" else ["signin"])
    assert sched.sent.count((("簽到" if action == "signin" else "簽退") + "無法確認", None)) == 1


async def test_retry_uses_current_cap_and_end(sched, clock, puncher):
    sched.db.update("users", 1, monthly_cap=8)
    sched.plan(1)
    async def timeout(*args, **kwargs):
        puncher.calls.append(args[0])
        sched.db.update("shifts", 1, end="18:00")
        return Result("failed", "timeout", retry=True)

    puncher.run = timeout
    await at(sched, clock, f"{MONDAY} 09:00")
    assert puncher.calls == ["signin"]
    assert scheduled(sched, "signin")["status"] == scheduled(sched, "signout")["status"] == "capped"


async def test_cap_includes_elapsed_time_from_open_project_but_ledger_waits_for_signout(sched, clock, puncher):
    sched.db.update("users", 1, monthly_cap=8)
    sched.plan(1)
    clock.set(f"{MONDAY} 08:30")
    await manual(sched, "signin", "其他")
    await at(sched, clock, f"{MONDAY} 09:00")
    assert scheduled(sched, "signin")["status"] == "capped" and puncher.calls == ["signin"]
    assert sched.open_seconds(1) == 1800 and sched.worked_seconds(1) == 0
    await manual(sched, "signout")
    assert sched.open_seconds(1) == 0 and sched.worked_by_project(1) == {"其他": 1800}


async def test_cap_does_not_count_manual_signin_minutes_twice_on_late_dispatch(sched, clock, puncher):
    sched.db.update("users", 1, monthly_cap=8)
    sched.plan(1)
    clock.set(f"{MONDAY} 09:00")
    await manual(sched, "signin", "p")
    puncher.results = [Result("already", "already", resolved_project="p")]
    await at(sched, clock, f"{MONDAY} 09:01")
    assert scheduled(sched, "signin")["status"] == "already"
    await at(sched, clock, f"{MONDAY} 17:00")
    assert sched.worked_seconds(1) == 28800 and not sched.open_projects(1)


async def test_midnight_readback_requires_review_even_if_browser_reports_success(sched, clock, puncher):
    sched.db.update("shifts", 1, end="23:59")
    sched.plan(1)
    await at(sched, clock, f"{MONDAY} 09:00")
    async def signout(*args, **kwargs):
        clock.set("2026-03-03 00:00:01")
        return Result("success", "ok", resolved_project="p")

    puncher.run = signout
    await at(sched, clock, f"{MONDAY} 23:59:56")
    assert scheduled(sched, "signout")["code"] == "unverified"
    assert sched.sent[-1] == ("簽退無法確認", None)


def test_moving_shift_invalidates_old_reminder_and_skip_records_the_intended_project(sched):
    sched.db.update("shifts", 1, project="甲", content="原內容")
    sched.plan(1)
    old = scheduled(sched, "signin")
    sched.db.update("shifts", 1, start="11:00", project="乙", content="新內容")
    sched.rebuild(1)
    assert sched.skip(old["id"], 1) is None
    new = scheduled(sched, "signin")
    assert sched.skip(new["id"], 1)
    for action in ("signin", "signout"):
        job = scheduled(sched, action)
        assert job["project"] == "乙" and job["content"] == "新內容" and job["resolved_project"] is None
    sched.db.update("shifts", 1, project="丙")
    assert sched.unskip(new["id"], 1)
    assert sched.job_rule(scheduled(sched, "signin"))["project"] == "丙"


async def test_retry_pins_first_selection_and_preserves_refresh(sched, clock, puncher):
    sched.db.update("users", 1, project_mode="first", project="", cred_blob=sched.vault.seal({"mode": "cookies"}))
    puncher.results = [
        Result("failed", "timeout", retry=True, projects_loaded=True, projects=["甲", "乙"], cookies="new=1"),
        Result("success", resolved_project="甲"),
    ]
    sched.plan(1)
    await at(sched, clock, f"{MONDAY} 09:00")
    assert [(r["project_mode"], r["project"]) for r in puncher.requests] == [("first", ""), ("exact", "甲")]
    user = sched.db.user(1)
    assert user["projects_json"] == '["甲", "乙"]' and user["projects_at"] == clock()
    assert sched.vault.open(user["cred_blob"])["cookies"] == "new=1"
    assert scheduled(sched, "signin")["resolved_project"] == "甲"


async def test_read_only_actions_cache_empty_and_failed_lists_without_attendance(sched, clock, puncher):
    sched.db.update("users", 1, cred_error="old")
    puncher.results = [
        Result("failed", "project_ambiguous", retry=True, projects_loaded=True, projects=["甲", "乙"]),
        Result("success", resolved_project="甲", observed_state="in", retry=True),
        Result("failed", "project_not_found", projects_loaded=True, retry=True),
    ]
    await manual(sched, "check")
    assert sched.db.user(1)["projects_json"] == '["甲", "乙"]' and not sched.db.user(1)["cred_error"]
    inspected = await manual(sched, "inspect", "甲")
    assert inspected["observed_state"] == "in" and inspected["project_mode"] == "exact"
    clock.set(f"{MONDAY} 08:00")
    await manual(sched, "inspect")
    assert puncher.calls == ["check", "inspect", "inspect"]
    assert sched.db.user(1)["projects_json"] == "[]" and sched.db.user(1)["projects_at"] == clock()
    assert not sched.sent and not sched.open_projects(1) and sched.worked_seconds(1) == 0


async def test_changed_credentials_reject_old_results_and_retries(sched, puncher):
    replacement = sched.vault.seal({"mode": "cookies", "cookies": "new=1"})

    async def changed(*args, **kwargs):
        puncher.calls.append(args[0])
        sched.db.update("users", 1, cred_blob=replacement)
        return Result("failed", "timeout", retry=True, projects_loaded=True, projects=["舊"], cookies="old=1")

    puncher.run = changed
    await manual(sched, "signin")
    user = sched.db.user(1)
    assert puncher.calls == ["signin"] and user["cred_blob"] == replacement and user["projects_at"] is None


async def test_signout_queued_behind_manual_completion_is_dropped(sched, clock, puncher):
    sched.plan(1)
    await at(sched, clock, f"{MONDAY} 09:00")
    entered, release = asyncio.Event(), asyncio.Event()
    run = puncher.run

    async def blocked(*args, **kwargs):
        entered.set()
        await release.wait()
        return await run(*args, **kwargs)

    puncher.run = blocked
    clock.set(f"{MONDAY} 16:59")
    assert sched.start_manual(1, "signout")
    assert sched.start_manual(1, "signin", "乙") is None
    await entered.wait()
    clock.set(f"{MONDAY} 17:00")
    sched.tick()
    sched.tick()
    release.set()
    await sched.drain()
    assert puncher.calls == ["signin", "signout"] and not scheduled(sched, "signout")


async def test_mid_attempt_leave_and_edit_keep_original_project_and_new_end(sched, clock, puncher):
    run = puncher.run

    async def edit_during_signin(*args, **kwargs):
        if args[0] == "signin":
            with sched.db.transaction():
                sched.db.update("users", 1, project="新預設")
                sched.db.update("shifts", 1, end="18:00", project="新班次")
                sched.db.run("INSERT INTO days_off (user_id, start, end) VALUES (1, ?, ?)", MONDAY, MONDAY)
                sched.rebuild(1)
        return await run(*args, **kwargs)

    puncher.run = edit_during_signin
    sched.plan(1)
    await at(sched, clock, f"{MONDAY} 09:00")
    await at(sched, clock, f"{MONDAY} 17:00")
    assert puncher.calls == ["signin"]
    await at(sched, clock, f"{MONDAY} 18:00")
    assert puncher.requests[-1] == dict(action="signout", project_mode="exact", project="p", content="c")


async def test_both_jobs_due_after_shift_end_cannot_resurrect_a_signout(sched, clock, puncher):
    sched.db.update("shifts", 1, end="09:05")
    sched.plan(1)
    await at(sched, clock, f"{MONDAY} 09:06")
    assert scheduled(sched, "signin")["status"] == "missed"
    assert not scheduled(sched, "signout") and not puncher.calls


def test_rebuild_syncs_skips_and_refuses_ineligible_restore(sched, clock):
    sched.plan(1)
    start, end = scheduled(sched, "signin")["id"], scheduled(sched, "signout")["id"]
    sched.skip(start, 1)
    sched.db.update("shifts", 1, start="10:00", end="18:00")
    sched.rebuild(1)
    for action, time in (("signin", "10:00"), ("signout", "18:00")):
        job = scheduled(sched, action)
        assert job["status"] == "skipped" and job["due_at"] == sched.epoch(sched.today(), time)
    sched.db.run("INSERT INTO days_off (user_id, start, end) VALUES (1, ?, ?)", MONDAY, MONDAY)
    sched.rebuild(1)
    assert not sched.unskip(start, 1) and not sched.unskip(end, 1)
    sched.db.run("DELETE FROM days_off")
    sched.db.update("users", 1, enabled=0)
    sched.rebuild(1)
    assert not sched.unskip(start, 1)
    sched.db.update("users", 1, enabled=1)
    sched.rebuild(1)
    clock.set(f"{MONDAY} 10:01")
    assert not sched.unskip(end, 1) and scheduled(sched, "signout")["status"] == "skipped"


@pytest.mark.parametrize("change", ["DELETE FROM shifts", "UPDATE shifts SET weekday = 2"])
def test_removed_or_moved_shift_drops_future_skips(sched, change):
    sched.plan(1)
    job = scheduled(sched, "signin")
    sched.skip(job["id"], 1)
    sched.db.run(change)
    assert not sched.unskip(job["id"], 1)
    sched.rebuild(1)
    assert not scheduled(sched, "signin") and not scheduled(sched, "signout")


async def test_hours_ignore_unpaired_cross_day_and_other_users(sched, clock):
    sched.db.update("users", 1, enabled=0)
    sched.db.run("INSERT INTO users (id, username, password_hash, created_at) VALUES (2, 'b', '', 0)")
    await manual(sched, "signin", "計畫 甲")
    clock.set(f"{MONDAY} 08:00")
    await manual(sched, "signout", "乙")
    sched.db.run(
        "INSERT INTO jobs (user_id,date,action,due_at,status,finished_at,resolved_project)"
        " VALUES (2,?,'signout',?,'success',?,'計畫 甲')",
        MONDAY, clock(), clock(),
    )
    assert sched.open_projects(1) == ["計畫 甲"] and sched.open_projects(2) == []
    clock.set("2026-03-03 08:00")
    assert sched.open_projects(1) == []
    await manual(sched, "signout", "計畫 甲")
    await manual(sched, "signin", "計畫 甲")
    clock.set("2026-03-03 09:00")
    await manual(sched, "inspect", "計畫 甲")
    await manual(sched, "check")
    clock.set("2026-03-03 10:00")
    await manual(sched, "signout", "計畫甲")
    clock.set("2026-04-01 08:00")
    assert not sched.worked_by_project(1)
    assert sched.worked_by_project(1, date(2026, 3, 15)) == {"計畫 甲": 7200}
    assert sched.worked_seconds(1, date(2026, 3, 1)) == 7200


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


async def test_restart_notice_can_wait_for_discord_and_rechecks_owner(sched):
    bot = Bot(sched)
    recipient = AsyncMock()
    bot.fetch_user = AsyncMock(return_value=recipient)
    bot.wait_until_ready = AsyncMock()
    sched.db.update("users", 1, discord_id="42")
    assert await bot.direct_message(42, {"title": "簽退無法確認"}, None, owner_id=1) is None
    bot.wait_until_ready.assert_awaited_once()
    recipient.send.assert_awaited_once()
    bot.wait_until_ready.side_effect = lambda: sched.db.update("users", 1, discord_id=None)
    assert "綁定已變更" in await bot.direct_message(42, {"title": "簽退無法確認"}, None, owner_id=1)
    recipient.send.assert_awaited_once()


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
