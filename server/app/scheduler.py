"""Turns shifts into jobs, runs them on time and survives restarts.

Jobs live in SQLite, so nothing depends on in-memory timers. A tick does four things:
plan the coming week, send reminders, mark late jobs as missed, start due jobs.
"""

import asyncio
import json
import logging
from collections import defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from .attendance import DONE, attendance
from .config import Config
from .db import Database, now
from .job_rules import effective_rule, locked_rule
from .notify import Notifier
from .projects import ProjectError, project_key, resolve_project
from .punch import Puncher, Result
from .security import Vault

log = logging.getLogger("scheduler")

PLAN_DAYS = 7
TICK_SECONDS = 10
READ_ONLY = ("check", "inspect")


def _waiting(job: dict | None) -> bool:
    """A queued task can still be rescheduled until it enters the browser."""
    return bool(job and (job["status"] == "pending" or (job["status"] == "running" and not job["attempts"])))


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
        self.plan(user_id)

    @contextmanager
    def editing_rules(self, user: dict):
        """同一時段換計畫時，已發出的通知也不能控制新班。須在班表交易內使用。"""
        reminders = self.db.all(
            "SELECT * FROM jobs WHERE user_id = ? AND status = 'pending' AND reminded = 1",
            user["id"],
        )
        before = {job["id"]: self.job_rule(job, user) for job in reminders}
        yield
        for job in reminders:
            if before[job["id"]] == self.job_rule(job):
                continue
            # 改時間或刪班時，重排可能已經撤掉舊任務。
            if self.db.run("DELETE FROM jobs WHERE id = ? AND status = 'pending'", job["id"]).rowcount:
                self._schedule(user["id"], job["shift_id"], job["date"], job["action"], job["due_at"], None)

    def plan(self, user_id: int) -> None:
        user = self.db.user(user_id)
        if not user:
            return
        today, current = self.today(), now()
        enabled = user["enabled"] and not user["disabled"]
        shifts = self.db.all(
            "SELECT * FROM shifts WHERE user_id = ? AND (date IS NULL OR date >= ?)", user_id, today.isoformat()
        )
        days_off = self.db.all("SELECT start, end FROM days_off WHERE user_id = ? AND end >= ?", user_id, today.isoformat())
        pairs = defaultdict(dict)
        for job in self.db.all(
            "SELECT * FROM jobs WHERE user_id = ? AND date >= ? AND shift_id IS NOT NULL",
            user_id, today.isoformat(),
        ):
            pairs[job["shift_id"], job["date"]][job["action"]] = job
        active = {row["id"] for row in self._open_signins(user_id)}
        for offset in range(PLAN_DAYS):
            day = today + timedelta(days=offset)
            iso = day.isoformat()
            off = any(d["start"] <= iso <= d["end"] for d in days_off)
            for shift in shifts:
                if shift["date"] != iso and shift["weekday"] != day.weekday():
                    continue
                pair = pairs.pop((shift["id"], iso), {})
                signin, signout = pair.get("signin"), pair.get("signout")
                start, end = self.epoch(day, shift["start"]), self.epoch(day, shift["end"])
                for job, due in ((signin, start), (signout, end)):
                    if job and job["status"] == "skipped" and job["due_at"] != due:
                        self.db.update("jobs", job["id"], due_at=due, reminded=0)

                # Keep a previously scheduled due job for the grace-period check.
                # Never backdate a new shift or revive a completed occurrence.
                planned = (
                    enabled and not off
                    and (not signin or _waiting(signin))
                    and (not signout or _waiting(signout) or signout["status"] == "skipped")
                    and (start > current or (signin and signin["due_at"] == start))
                )
                if planned:
                    self._schedule(user_id, shift["id"], iso, "signin", start, signin)
                else:
                    self._discard(signin)
                in_progress = self._started(signin, active)
                due_or_upcoming = end >= current or (signout and signout["due_at"] == end)
                if planned or (enabled and in_progress and due_or_upcoming):
                    self._schedule(user_id, shift["id"], iso, "signout", end, signout)
                else:
                    orphan = signin and signin["status"] not in ("pending", "skipped") and not in_progress
                    self._discard(signout, include_skips=bool(orphan))

        # Deleted/moved occurrences have no future skips. Keep the original
        # sign-out time if this particular occurrence is already in progress.
        for pair in pairs.values():
            self._discard(pair.get("signin"), include_skips=True)
            signout = pair.get("signout")
            keep = enabled and self._started(pair.get("signin"), active)
            if not keep or (signout and signout["status"] == "skipped"):
                self._discard(signout, include_skips=True)

    @staticmethod
    def _started(signin: dict | None, active: set[int]) -> bool:
        if not signin:
            return False
        if signin["status"] == "running":
            return signin["attempts"] > 0
        return signin["id"] in active

    def _discard(self, job: dict | None, *, include_skips: bool = False) -> None:
        if _waiting(job) or (include_skips and job and job["status"] == "skipped" and job["due_at"] > now()):
            self.db.run("DELETE FROM jobs WHERE id = ?", job["id"])

    def _schedule(self, user_id: int, shift_id: int, day: str, action: str, due: int, job: dict | None) -> None:
        if job:
            if _waiting(job) and job["due_at"] != due:
                # 新時段使用新編號，舊通知的跳過按鈕不能操作移動後的班次。
                self._discard(job)
            else:
                return
        self.db.run(
            "INSERT OR IGNORE INTO jobs (user_id, shift_id, date, action, due_at, status)"
            " VALUES (?, ?, ?, ?, ?, 'pending')",
            user_id, shift_id, day, action, due,
        )  # fmt: skip

    def _signin(self, job: dict) -> dict | None:
        return self.db.one(
            "SELECT * FROM jobs WHERE user_id = ? AND shift_id = ? AND date = ? AND action = 'signin'",
            job["user_id"], job["shift_id"], job["date"],
        )

    def _shift_times(self, job: dict) -> tuple[int, int] | None:
        """Current times for this occurrence, excluding removed shifts and days off."""
        day = date.fromisoformat(job["date"])
        shift = self.db.one(
            "SELECT start, end FROM shifts WHERE user_id = ? AND id = ? AND (date = ? OR weekday = ?)"
            " AND NOT EXISTS (SELECT 1 FROM days_off WHERE user_id = ? AND start <= ? AND end >= ?)",
            job["user_id"], job["shift_id"], job["date"], day.weekday(),
            job["user_id"], job["date"], job["date"],
        )
        if shift:
            return self.epoch(day, shift["start"]), self.epoch(day, shift["end"])
        return None

    def job_rule(self, job: dict, user: dict | None = None) -> dict:
        user = user or self.db.user(job["user_id"])
        shift, signin = None, None
        if job["shift_id"] is not None:
            shift = self.db.one("SELECT * FROM shifts WHERE id = ? AND user_id = ?", job["shift_id"], user["id"])
            if job["action"] == "signout":
                signin = self._signin(job)
        return effective_rule(job, user, shift, signin)

    # -- user actions ---------------------------------------------------

    def skip(self, job_id: int, user_id: int) -> dict | None:
        """Skips a pending job. Skipping a sign-in also skips that shift's sign-out."""
        job = self.db.one(
            "SELECT * FROM jobs WHERE id = ? AND user_id = ? AND status = 'pending'", job_id, user_id
        )
        if not job:
            return None
        self.db.update("jobs", job_id, status="skipped", message="你選擇跳過", finished_at=now(), **self.job_rule(job))
        if job["action"] == "signin":
            self._close_signout(job, "skipped", "同一班的簽到已跳過")
        return job

    def unskip(self, job_id: int, user_id: int) -> bool:
        user = self.db.user(user_id)
        if not user or user["disabled"] or not user["enabled"]:
            return False
        job = self.db.one(
            "SELECT * FROM jobs WHERE id = ? AND user_id = ? AND status = 'skipped' AND due_at > ?",
            job_id, user_id, now(),
        )  # fmt: skip
        if not job or job["date"] < self.today().isoformat():
            return False
        times = self._shift_times(job)
        signin = self._signin(job)
        if not times or times[1] <= now() or not signin:
            return False
        if signin["status"] in ("pending", "skipped"):
            if times[0] <= now() or signin["due_at"] <= now():
                return False  # restoring only the sign-out would leave it orphaned
        elif (
            signin["status"] not in DONE or not locked_rule(signin)["project_mode"]
            or not self._started(signin, {row["id"] for row in self._open_signins(user_id)})
        ):
            return False
        # 恢復時改用新編號和最新規則，以免先前的按鈕再次跳過已恢復的班次。
        with self.db.transaction():
            self.db.run(
                "DELETE FROM jobs WHERE user_id = ? AND shift_id = ? AND date = ?"
                " AND status = 'skipped' AND due_at > ?",
                user_id, job["shift_id"], job["date"], now(),
            )
            self.plan(user_id)
            return bool(self.db.one(
                "SELECT 1 FROM jobs WHERE shift_id = ? AND date = ? AND action = ? AND status = 'pending'",
                job["shift_id"], job["date"], job["action"],
            ))

    def _close_signout(self, signin: dict, status: str, message: str) -> None:
        if signin["shift_id"] is None:
            return
        rule = self.job_rule(signin)
        self.db.run(
            "UPDATE jobs SET status = ?, message = ?, finished_at = ?, project_mode = ?, project = ?, content = ?"
            " WHERE user_id = ? AND shift_id = ? AND date = ? AND action = 'signout' AND status = 'pending'",
            status, message, now(), rule["project_mode"], rule["project"], rule["content"],
            signin["user_id"], signin["shift_id"], signin["date"],
        )  # fmt: skip

    def start_manual(
        self, user_id: int, action: str, project: str | None = None, content: str | None = None
    ) -> int | None:
        """Starts a job right away. Returns None while another one is still running."""
        if self.db.one("SELECT 1 FROM jobs WHERE user_id = ? AND status = 'running'", user_id):
            return None
        user = self.db.user(user_id)
        mode = "exact" if project is not None else user["project_mode"]
        if action == "signout" and project is None:
            opened = self._open_signins(user_id)
            if len(opened) != 1 or not locked_rule(opened[0])["project_mode"]:
                raise ValueError("無法判斷目前的簽到紀錄，請指定要簽退的計畫")
            mode, project = "exact", opened[0]["resolved_project"]
        cursor = self.db.run(
            "INSERT INTO jobs (user_id, date, action, due_at, status, project_mode, project, content)"
            " VALUES (?, ?, ?, ?, 'running', ?, ?, ?)",
            user_id, self.today().isoformat(), action, now(),
            mode, user["project"] if project is None else project,
            user["content"] if content is None else content,
        )  # fmt: skip
        self._spawn(self._run_job(cursor.lastrowid))
        return cursor.lastrowid

    # -- hours ----------------------------------------------------------

    def _open_signins(self, user_id: int) -> list[dict]:
        today = self.today()
        return attendance(self.db, user_id, today, today + timedelta(days=1), self.config.tz)[1]

    def open_projects(self, user_id: int) -> list[str]:
        return [row["resolved_project"] for row in self._open_signins(user_id) if row["resolved_project"]]

    def has_open_signin(self, user_id: int) -> bool:
        # 舊版班次可能沒有計畫名稱，仍要保護原本的登入身分。
        return bool(self._open_signins(user_id))

    def worked_by_project(self, user_id: int, day: date | None = None) -> dict[str, int]:
        """Seconds this month, from completed pairs made by this system only."""
        first = (day or self.today()).replace(day=1)
        following = (first + timedelta(days=32)).replace(day=1)
        return attendance(self.db, user_id, first, following, self.config.tz)[0]

    def worked_seconds(self, user_id: int, day: date | None = None) -> int:
        return sum(self.worked_by_project(user_id, day).values())

    def open_seconds(self, user_id: int, current: int | None = None) -> int:
        if current is None:
            current = now()
        return sum(max(0, current - row["finished_at"]) for row in self._open_signins(user_id))

    def _over_cap(self, user: dict, job: dict) -> str | None:
        if job["action"] != "signin" or not user["monthly_cap"]:
            return None
        shift = self.db.one("SELECT * FROM shifts WHERE id = ? AND user_id = ?", job["shift_id"], user["id"])
        current = now()
        planned = 0
        if shift:
            day = date.fromisoformat(job["date"])
            # 已手動簽到、排程稍晚才執行時，不能再把班次開始至今的時間算一次。
            planned = max(0, self.epoch(day, shift["end"]) - max(current, job["due_at"]))
        used = self.worked_seconds(user["id"]) + self.open_seconds(user["id"], current)
        if used + planned > user["monthly_cap"] * 3600 or used >= user["monthly_cap"] * 3600:
            return (
                f"本月含未簽退時段已累計 {used / 3600:.1f} 小時，加上這一班 {planned / 3600:.1f} 小時"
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
        """Only queued, unattempted scheduled jobs are safe to resume."""
        # v2 手動操作在排隊時就有計畫規則。還沒進入瀏覽器就重啟，
        # 不重送，也不能用這次取消作廢先前已確認的簽到。
        cancelled = self.db.all(
            "UPDATE jobs SET status = 'failed', code = 'not_started', finished_at = ?,"
            " message = '等候執行時伺服器重啟，這次操作未送出'"
            " WHERE status IN ('pending', 'running') AND shift_id IS NULL"
            " AND attempts = 0 AND project_mode IS NOT NULL RETURNING *",
            now(),
        )
        interrupted = self.db.all(
            "UPDATE jobs SET status = 'failed', code = 'restart', finished_at = ?,"
            " message = '執行到一半時伺服器重啟，請到人事系統確認'"
            " WHERE status IN ('pending', 'running') AND (shift_id IS NULL OR attempts > 0"
            " OR (status = 'running' AND action = 'signin' AND project_mode IS NULL)) RETURNING *",
            now(),
        )
        self.db.run("UPDATE jobs SET status = 'pending' WHERE status = 'running'")
        for row in self.db.all("SELECT DISTINCT user_id FROM jobs WHERE status = 'pending'"):
            self.plan(row["user_id"])
        for job in cancelled + interrupted:
            if job["action"] not in READ_ONLY:
                self._spawn(self.notifier.result(self.db.user(job["user_id"]), job))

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
            " WHERE j.status = 'pending' AND u.enabled = 1 AND u.disabled = 0"
            " AND j.due_at <= ? + u.lead_minutes * 60"
            " ORDER BY j.due_at, CASE WHEN j.action = 'signout' THEN 0 ELSE 1 END, j.id",
            current,
        )
        for job in pending:
            # An earlier row in this batch may already have closed its partner.
            if not self.db.one("SELECT 1 FROM jobs WHERE id = ? AND status = 'pending'", job["id"]):
                continue
            if job["action"] == "signout" and self._unknown_project(job, self._signin(job)):
                continue
            if job["due_at"] > current:
                if not job["reminded"] and job["action"] not in READ_ONLY:
                    self.db.update("jobs", job["id"], reminded=1)
                    self._spawn(self.notifier.remind(self.db.user(job["user_id"]), job))
            elif not self._missed(job):
                # A queued sign-out must re-read the paired result after the user lock.
                rule = self.job_rule(job) if job["action"] == "signin" else {}
                self.db.update("jobs", job["id"], status="running", **rule)
                self._spawn(self._run_job(job["id"]))

        if current // 3600 != self.last_tick // 3600:
            self._remove_old_screenshots(current)
        self.last_tick = current

    def _unknown_project(self, job: dict, signin: dict | None) -> bool:
        """Stop at reminder time if possible, so the user can still sign out on time."""
        if not signin or signin["status"] not in DONE or locked_rule(signin)["project_mode"]:
            return False
        self._finish(
            job, "failed", "project_unknown",
            "這一班的簽到紀錄沒有完整計畫名稱，已停止自動簽退。請到人事系統核對，並自行選擇正確的計畫簽退。",
        )
        return True

    def _missed(self, job: dict) -> bool:
        late = now() - job["due_at"]
        if job["date"] == self.today().isoformat() and late <= self.config.grace_minutes * 60:
            return False
        self._finish(job, "missed", "late", f"已晚了 {late // 60} 分鐘或跨日，沒有補打，請自行處理")
        return True

    def _finish(self, job: dict, status: str, code: str, message: str, **extra) -> None:
        if job["status"] not in ("pending", "running") or not self.db.one(
            "SELECT 1 FROM jobs WHERE id = ? AND status = ?", job["id"], job["status"]
        ):
            return  # deleted, rescheduled or already closed while waiting
        finished = now()
        if job["action"] not in READ_ONLY and status in DONE and (
            datetime.fromtimestamp(finished, self.config.tz).date().isoformat() != job["date"]
        ):
            status, code = "failed", "unverified"
            message = "人事系統回讀時已跨日，無法確認工時歸屬，請核對兩天的紀錄，勿重複打卡"
        self.db.update("jobs", job["id"], status=status, code=code, message=message, finished_at=finished, **extra)
        if job["action"] not in READ_ONLY:
            # Includes failed sign-ins and early manual sign-outs. Reconcile
            # immediately so the panel and queued tasks cannot see an orphan.
            self.plan(job["user_id"])
            fresh = self.db.one("SELECT * FROM jobs WHERE id = ?", job["id"])
            self._spawn(self.notifier.result(self.db.user(job["user_id"]), fresh))

    async def _run_job(self, job_id: int) -> None:
        job = self.db.one("SELECT user_id FROM jobs WHERE id = ?", job_id)
        if not job:
            return
        async with self._user_locks[job["user_id"]], self._slots:
            job = self.db.one("SELECT * FROM jobs WHERE id = ? AND status = 'running' AND attempts = 0", job_id)
            if not job:
                return
            try:
                await self._attempt(job)
            except Exception:
                log.exception("job %s crashed", job_id)
                if self.db.one("SELECT 1 FROM jobs WHERE id = ? AND status = 'running'", job_id):
                    self._finish(job, "failed", "internal", "系統內部錯誤，請管理員看伺服器紀錄，並到人事系統確認")

    async def _attempt(self, job: dict) -> None:
        user = self.db.user(job["user_id"])
        if not user or user["disabled"] or (job["shift_id"] is not None and not user["enabled"]):
            return self.db.update("jobs", job["id"], status="skipped", message="帳號已停用", finished_at=now())
        if job["shift_id"] is not None:
            if self._missed(job):
                return
            if job["action"] == "signout":
                signin = self._signin(job)
                if self._unknown_project(job, signin):
                    return
                active = {row["id"] for row in self._open_signins(user["id"])}
                if not signin or signin["status"] not in DONE or not self._started(signin, active):
                    return self._discard(job)
            elif not self._current_shift(job):
                return self._finish(job, "missed", "late", "這一班已結束或變更，沒有補打，請自行處理")
        elif job["action"] not in READ_ONLY and job["date"] != self.today().isoformat():
            return self._finish(job, "missed", "late", "等待執行時已跨日，沒有補打，請自行處理")
        rule = self.job_rule(job, user)
        self.db.update("jobs", job["id"], **rule)
        if not user["cred_blob"]:
            return self._finish(job, "failed", "no_credentials", "還沒有填 Portal 登入資料")
        if user["cred_error"] and job["action"] != "check":
            return self._finish(job, "failed", "credentials", f"登入資料待更新：{user['cred_error']}")
        try:
            creds = self.vault.open(user["cred_blob"])
        except ValueError as exc:
            return self._finish(job, "failed", "credentials", str(exc))
        await self._submit(job, user, creds, rule)

    async def _submit(self, job: dict, user: dict, creds: dict, rule: dict) -> None:
        shot = self.config.shots_dir / f"{job['id']}.png"
        mode, project = rule["project_mode"], rule["project"]
        resolved = None
        for attempt in range(1, self.config.max_attempts + 1):
            # 等待重試期間可以改班或降低上限，每次開始前都要重算。
            capped = self._over_cap(user if attempt == 1 else self.db.user(user["id"]), job)
            if capped:
                self._close_signout(job, "capped", "同一班沒有簽到")
                return self._finish(job, "capped", "capped", capped)
            log.info("job %s: %s, attempt %s", job["id"], job["action"], attempt)
            # Persist the attempt *before* entering the browser: after a crash
            # we cannot know whether the remote system accepted a submission.
            self.db.update("jobs", job["id"], attempts=attempt, resolved_project=resolved)
            result = await self.puncher.run(
                job["action"], creds, project, rule["content"] or "", shot, project_mode=mode
            )
            if not self.db.one("SELECT 1 FROM jobs WHERE id = ? AND status = 'running'", job["id"]):
                return
            same_creds = self._store(job, user, creds, result)
            if result.resolved_project:
                resolved = result.resolved_project
            if job["action"] in READ_ONLY:
                break
            if (result.status in DONE and not project_key(result.resolved_project or "")) or (
                mode == "exact" and resolved and project_key(project) != project_key(resolved)
            ):
                result = Result("failed", "unverified", "無法確認實際打卡的計畫，請到人事系統查看")
                break
            if (
                not same_creds or not result.retry or result.credentials or result.status != "failed"
                or result.code in ("unverified", "not_signed_in", "restart", "internal")
                or attempt == self.config.max_attempts
            ):
                break
            # Network failures before submission may be retried, but never
            # resolve a previously selected first/auto/keyword to a new name.
            if result.projects_loaded and not resolved:
                try:
                    resolved = resolve_project(result.projects, mode, project)
                except ProjectError as exc:
                    result = Result("failed", exc.code, exc.message)
                    break
            if resolved:
                mode, project = "exact", resolved
                self.db.update("jobs", job["id"], resolved_project=resolved)
            await asyncio.sleep(self.config.retry_seconds * attempt)
            if not self._can_retry(job, user):
                break
        self._finish(
            job, result.status, result.code, result.message, screenshot=int(result.screenshot_saved),
            resolved_project=resolved, observed_state=result.observed_state,
        )

    def _current_shift(self, job: dict) -> bool:
        times = self._shift_times(job)
        return bool(times and times[0] == job["due_at"] and times[1] > now())

    def _can_retry(self, job: dict, user: dict) -> bool:
        current = self.db.user(user["id"])
        if not current or current["disabled"] or current["cred_blob"] != user["cred_blob"]:
            return False
        if job["date"] != self.today().isoformat() or not self.db.one(
            "SELECT 1 FROM jobs WHERE id = ? AND status = 'running'", job["id"]
        ):
            return False
        if job["shift_id"] is None:
            return True
        if not current["enabled"] or now() - job["due_at"] > self.config.grace_minutes * 60:
            return False
        if job["action"] == "signin":
            return self._current_shift(job)
        return any(row["shift_id"] == job["shift_id"] for row in self._open_signins(user["id"]))

    def _store(self, job: dict, user: dict, creds: dict, result: Result) -> bool:
        # Skip if the user saved new credentials while this job was running.
        current = self.db.user(user["id"])
        if not current or current["cred_blob"] != user["cred_blob"]:
            return False
        values = {}
        if result.projects_loaded:
            values.update(projects_json=json.dumps(result.projects, ensure_ascii=False), projects_at=now())
        if result.credentials and not result.projects_loaded:
            values["cred_error"] = result.message
        elif user["cred_error"] and (result.projects_loaded or result.status in DONE):
            values["cred_error"] = None
        if result.cookies:
            creds["cookies"] = result.cookies
            values["cred_blob"] = self.vault.seal(creds)
        if values:
            self.db.update("users", user["id"], **values)
            user.update(values)
        return True

    def _remove_old_screenshots(self, current: int) -> None:
        cutoff = current - self.config.keep_screenshot_days * 86400
        for path in self.config.shots_dir.glob("*.png"):
            if path.stat().st_mtime < cutoff:
                path.unlink()
                self.db.update("jobs", int(path.stem), screenshot=0)
