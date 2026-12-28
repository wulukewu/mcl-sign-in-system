"""Turns shifts into jobs, runs them on time and survives restarts.

Jobs live in SQLite, so nothing depends on in-memory timers. A tick does four things:
plan the coming week, send reminders, mark late jobs as missed, start due jobs.
"""

import asyncio
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta

from .config import Config
from .db import Database, now
from .notify import Notifier
from .punch import Puncher, Result
from .security import Vault

log = logging.getLogger("scheduler")

PLAN_DAYS = 7
TICK_SECONDS = 10
DONE = ("success", "already")


class Scheduler:
    def __init__(self, config: Config, db: Database, vault: Vault, notifier: Notifier, puncher: Puncher):
        self.config, self.db, self.vault = config, db, vault
        self.notifier, self.puncher = notifier, puncher
        self.last_tick = 0
        self._slots = asyncio.Semaphore(config.max_browsers)
        self._user_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._tasks: set[asyncio.Task] = set()

    # -- time helpers ---------------------------------------------------

    def today(self) -> date:
        return datetime.now(self.config.tz).date()

    def epoch(self, day: date, clock: str) -> int:
        hour, minute = map(int, clock.split(":"))
        return int(datetime(day.year, day.month, day.day, hour, minute, tzinfo=self.config.tz).timestamp())

    # -- planning -------------------------------------------------------

    def rebuild(self, user_id: int) -> None:
        """Call after a user changes shifts, days off or the main switch."""
        self.db.run("DELETE FROM jobs WHERE user_id = ? AND status = 'pending' AND shift_id IS NOT NULL", user_id)
        self.plan(user_id)

    def plan(self, user_id: int) -> None:
        user = self.db.user(user_id)
        if not user or user["disabled"] or not user["enabled"]:
            return
        shifts = self.db.all("SELECT * FROM shifts WHERE user_id = ?", user_id)
        days_off = self.db.all("SELECT * FROM days_off WHERE user_id = ?", user_id)
        for offset in range(PLAN_DAYS):
            day = self.today() + timedelta(days=offset)
            iso = day.isoformat()
            off = any(d["start"] <= iso <= d["end"] for d in days_off)
            for shift in shifts:
                if shift["date"] != iso and shift["weekday"] != day.weekday():
                    continue
                self._plan_shift(user_id, shift, day, off)

    def _plan_shift(self, user_id: int, shift: dict, day: date, off: bool) -> None:
        iso = day.isoformat()
        start, end = self.epoch(day, shift["start"]), self.epoch(day, shift["end"])
        if start > now() and not off:
            self._insert(user_id, shift["id"], iso, "signin", start)
            self._insert(user_id, shift["id"], iso, "signout", end)
        elif end > now() and self.db.one(
            # Already signed in for this shift: the sign-out must stay, even on a new day off.
            "SELECT 1 FROM jobs WHERE shift_id = ? AND date = ? AND action = 'signin'"
            " AND status IN ('running', 'success', 'already')",
            shift["id"],
            iso,
        ):
            self._insert(user_id, shift["id"], iso, "signout", end)

    def _insert(self, user_id: int, shift_id: int, day: str, action: str, due: int) -> None:
        self.db.run(
            "INSERT OR IGNORE INTO jobs (user_id, shift_id, date, action, due_at, status)"
            " VALUES (?, ?, ?, ?, ?, 'pending')",
            user_id, shift_id, day, action, due,
        )  # fmt: skip

    # -- user actions ---------------------------------------------------

    def skip(self, job_id: int, user_id: int) -> dict | None:
        """Skips a pending job. Skipping a sign-in also skips that shift's sign-out."""
        job = self.db.one(
            "SELECT * FROM jobs WHERE id = ? AND user_id = ? AND status = 'pending'", job_id, user_id
        )
        if not job:
            return None
        self.db.update("jobs", job_id, status="skipped", message="你選擇跳過", finished_at=now())
        if job["action"] == "signin":
            self._close_signout(job, "skipped", "同一班的簽到已跳過")
        return job

    def unskip(self, job_id: int, user_id: int) -> bool:
        job = self.db.one(
            "SELECT * FROM jobs WHERE id = ? AND user_id = ? AND status = 'skipped' AND due_at > ?",
            job_id, user_id, now(),
        )  # fmt: skip
        if not job:
            return False
        reset = "UPDATE jobs SET status = 'pending', message = '', finished_at = NULL WHERE "
        self.db.run(reset + "id = ?", job_id)
        # A sign-in and its sign-out belong together, so restore whichever is still ahead.
        self.db.run(
            reset + "shift_id = ? AND date = ? AND status = 'skipped' AND due_at > ?",
            job["shift_id"], job["date"], now(),
        )  # fmt: skip
        return True

    def _close_signout(self, signin: dict, status: str, message: str) -> None:
        if signin["shift_id"] is None:
            return
        self.db.run(
            "UPDATE jobs SET status = ?, message = ?, finished_at = ?"
            " WHERE shift_id = ? AND date = ? AND action = 'signout' AND status = 'pending'",
            status, message, now(), signin["shift_id"], signin["date"],
        )  # fmt: skip

    def start_manual(self, user_id: int, action: str) -> int | None:
        """Starts a job right away. Returns None while another one is still running."""
        if self.db.one("SELECT 1 FROM jobs WHERE user_id = ? AND status = 'running'", user_id):
            return None
        cursor = self.db.run(
            "INSERT INTO jobs (user_id, date, action, due_at, status) VALUES (?, ?, ?, ?, 'running')",
            user_id, self.today().isoformat(), action, now(),
        )  # fmt: skip
        self._spawn(self._run_job(cursor.lastrowid))
        return cursor.lastrowid

    # -- hours ----------------------------------------------------------

    def worked_seconds(self, user_id: int, day: date | None = None) -> int:
        """Hours this month, from punches made by this system only."""
        first = (day or self.today()).replace(day=1)
        following = (first + timedelta(days=32)).replace(day=1)
        rows = self.db.all(
            "SELECT action, finished_at FROM jobs WHERE user_id = ? AND status IN ('success', 'already')"
            " AND action <> 'check' AND date >= ? AND date < ? ORDER BY finished_at",
            user_id, first.isoformat(), following.isoformat(),
        )  # fmt: skip
        total, started = 0, None
        for row in rows:
            if row["action"] == "signin":
                started = started or row["finished_at"]
            elif started:
                total += row["finished_at"] - started
                started = None
        return total

    def _over_cap(self, user: dict, job: dict) -> str | None:
        if job["action"] != "signin" or not user["monthly_cap"]:
            return None
        shift = self.db.one("SELECT * FROM shifts WHERE id = ?", job["shift_id"])
        planned = 0
        if shift:
            day = date.fromisoformat(job["date"])
            planned = self.epoch(day, shift["end"]) - self.epoch(day, shift["start"])
        used = self.worked_seconds(user["id"])
        if used + planned > user["monthly_cap"] * 3600 or used >= user["monthly_cap"] * 3600:
            return (
                f"本月已記錄 {used / 3600:.1f} 小時，加上這一班 {planned / 3600:.1f} 小時"
                f"會超過上限 {user['monthly_cap']} 小時，所以沒有簽到"
            )
        return None

    # -- running --------------------------------------------------------

    def _spawn(self, coroutine) -> None:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception():
            log.error("background task failed", exc_info=task.exception())

    async def drain(self) -> None:
        """Waits for running jobs and notifications (tests and shutdown)."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    def recover(self) -> None:
        """After a restart: scheduled jobs run again (a run checks the state first), manual ones do not."""
        self.db.run(
            "UPDATE jobs SET status = 'failed', code = 'restart', finished_at = ?,"
            " message = '執行到一半時伺服器重啟，請到人事系統確認'"
            " WHERE status = 'running' AND shift_id IS NULL",
            now(),
        )
        self.db.run("UPDATE jobs SET status = 'pending' WHERE status = 'running'")

    async def loop(self) -> None:
        self.recover()
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("tick failed")
            await asyncio.sleep(TICK_SECONDS)

    def tick(self) -> None:
        current = now()
        for user in self.db.all("SELECT id FROM users WHERE enabled = 1 AND disabled = 0"):
            self.plan(user["id"])

        pending = self.db.all(
            "SELECT j.*, u.lead_minutes FROM jobs j JOIN users u ON u.id = j.user_id"
            " WHERE j.status = 'pending' AND j.due_at <= ? + u.lead_minutes * 60 ORDER BY j.due_at",
            current,
        )
        for job in pending:
            if job["due_at"] > current:
                if not job["reminded"]:
                    self.db.update("jobs", job["id"], reminded=1)
                    self._spawn(self.notifier.remind(self.db.user(job["user_id"]), job))
            elif current - job["due_at"] > self.config.grace_minutes * 60:
                late = (current - job["due_at"]) // 60
                self._finish(job, "missed", "late", f"系統晚了 {late} 分鐘才醒來，沒有補打，請自行處理")
            else:
                self.db.update("jobs", job["id"], status="running")
                self._spawn(self._run_job(job["id"]))

        if current // 3600 != self.last_tick // 3600:
            self._remove_old_screenshots(current)
        self.last_tick = current

    def _finish(self, job: dict, status: str, code: str, message: str, **extra) -> None:
        self.db.update(
            "jobs", job["id"], status=status, code=code, message=message, finished_at=now(), **extra
        )
        fresh = self.db.one("SELECT * FROM jobs WHERE id = ?", job["id"])
        if fresh is None:
            return  # the account was deleted while this ran
        if job["action"] != "check":  # the user is watching a check on screen
            self._spawn(self.notifier.result(self.db.user(job["user_id"]), fresh))

    async def _run_job(self, job_id: int) -> None:
        job = self.db.one("SELECT * FROM jobs WHERE id = ?", job_id)
        async with self._user_locks[job["user_id"]], self._slots:
            try:
                await self._attempt(job)
            except Exception:
                log.exception("job %s crashed", job_id)
                if self.db.one("SELECT 1 FROM jobs WHERE id = ? AND status = 'running'", job_id):
                    self._finish(job, "failed", "internal", "系統內部錯誤，請管理員看伺服器紀錄，並到人事系統確認")

    async def _attempt(self, job: dict) -> None:
        user = self.db.user(job["user_id"])
        if not user or user["disabled"]:
            return self.db.update("jobs", job["id"], status="skipped", message="帳號已停用", finished_at=now())
        if not user["cred_blob"]:
            return self._finish(job, "failed", "no_credentials", "還沒有填 Portal 登入資料")
        if user["cred_error"] and job["action"] != "check":
            return self._finish(job, "failed", "credentials", f"登入資料待更新：{user['cred_error']}")
        capped = self._over_cap(user, job)
        if capped:
            self._close_signout(job, "capped", "同一班沒有簽到")
            return self._finish(job, "capped", "capped", capped)
        try:
            creds = self.vault.open(user["cred_blob"])
        except ValueError as exc:
            return self._finish(job, "failed", "credentials", str(exc))

        shot = self.config.shots_dir / f"{job['id']}.png"
        for attempt in range(1, self.config.max_attempts + 1):
            log.info("job %s: %s, attempt %s", job["id"], job["action"], attempt)
            self.db.update("jobs", job["id"], attempts=attempt)
            result = await self.puncher.run(job["action"], creds, user["project"], user["content"], shot)
            if not result.retry or job["action"] == "check" or attempt == self.config.max_attempts:
                break
            await asyncio.sleep(self.config.retry_seconds * attempt)
        self._store(job, user, creds, result)
        has_shot = result.status == "failed" and shot.exists()
        self._finish(job, result.status, result.code, result.message, screenshot=int(has_shot))

    def _store(self, job: dict, user: dict, creds: dict, result: Result) -> None:
        # Skip if the user saved new credentials while this job was running.
        current = self.db.user(user["id"])
        if not current or current["cred_blob"] != user["cred_blob"]:
            return
        if result.credentials:
            self.db.update("users", user["id"], cred_error=result.message)
        elif user["cred_error"] and result.status in DONE:
            self.db.update("users", user["id"], cred_error=None)
        if result.cookies:
            self.db.update("users", user["id"], cred_blob=self.vault.seal({**creds, "cookies": result.cookies}))

    def _remove_old_screenshots(self, current: int) -> None:
        cutoff = current - self.config.keep_screenshot_days * 86400
        for path in self.config.shots_dir.glob("*.png"):
            if path.stat().st_mtime < cutoff:
                path.unlink()
                self.db.update("jobs", int(path.stem), screenshot=0)
