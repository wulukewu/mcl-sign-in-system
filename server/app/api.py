"""HTTP API used by the panel. Secrets go in, but are never returned.

Every endpoint is `async` on purpose: they share one event loop with the scheduler, so
"skip" and "start this job" can never interleave.
"""

import secrets
import sqlite3
from datetime import date as Date
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from . import security
from .admin_status import member_status
from .db import now
from .dependencies import COOKIE, Admin, User, fail, owned
from .job_rules import project_preview, upcoming_jobs
from .notify import valid_webhook
from .projects import ProjectError, ProjectMode, cached_projects, resolve_project
from .punch import otp_secret, parse_cookies
from .shifts import router as shifts_router

router = APIRouter()
router.include_router(shifts_router)
Password = Annotated[str, Field(min_length=10, max_length=200)]


def start_session(request: Request, response: Response, user_id: int) -> None:
    state = request.app.state
    token = security.create_session(state.db, user_id)
    response.headers["X-Panel-Session"] = security.session_tag(token)
    response.set_cookie(
        COOKIE,
        token,
        max_age=security.SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=state.config.secure_cookie,
    )


# -- accounts -----------------------------------------------------------


class Login(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)
    new: Password | None = None


class Register(BaseModel):
    invite: str
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,32}$")
    password: Password


class ChangePassword(BaseModel):
    current: str = Field(max_length=200)
    new: Password


def throttled(request: Request, *keys: str) -> tuple[security.Throttle, list[str]]:
    throttle = request.app.state.throttle
    if any(throttle.blocked(key) for key in keys):
        fail(429, "嘗試太多次，請 10 分鐘後再試")
    return throttle, list(keys)


@router.get("/session")
async def session(request: Request):
    token = request.cookies.get(COOKIE)
    if not security.session_user(request.app.state.db, token):
        return {"tag": None}
    return {"tag": security.session_tag(token)}


@router.post("/login")
async def login(body: Login, request: Request, response: Response):
    # Keyed by account only: behind a tunnel every visitor can share one address.
    throttle, keys = throttled(request, f"login:{body.username.lower()}")
    db = request.app.state.db
    user = db.one("SELECT * FROM users WHERE username = ?", body.username)
    if not security.verify_password(user and user["password_hash"], body.password) or user["disabled"]:
        throttle.fail(keys[0])
        fail(401, "帳號或密碼不正確")
    throttle.clear(keys[0])
    if user["reset_expires_at"] is not None:
        if user["reset_expires_at"] <= now():
            fail(401, "臨時密碼已過期，請聯絡管理員重新設定")
        if body.new is None:
            return {"change_required": True}
        if body.new == body.password:
            fail(422, "新密碼不能與臨時密碼相同")
        db.update("users", user["id"], password_hash=security.hash_password(body.new), reset_expires_at=None)
    start_session(request, response, user["id"])
    return {"ok": True}


@router.post("/register")
async def register(body: Register, request: Request, response: Response):
    state = request.app.state
    invite = state.db.one("SELECT * FROM invites WHERE code = ? AND expires_at > ?", body.invite.strip(), now())
    if not invite:
        fail(400, "邀請碼不正確或已過期")
    try:
        user_id = state.db.run(
            "INSERT INTO users (username, password_hash, is_admin, created_at, project_mode, project, content)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            body.username, security.hash_password(body.password), invite["is_admin"], now(),
            "keyword" if state.config.default_project else "auto",
            state.config.default_project, state.config.default_content,
        ).lastrowid  # fmt: skip
    except sqlite3.IntegrityError:
        fail(409, "這個帳號名稱已經有人用了")
    state.db.run("DELETE FROM invites WHERE code = ?", invite["code"])
    start_session(request, response, user_id)
    return {"ok": True}


@router.post("/logout")
async def logout(request: Request, response: Response, mcl_session: Annotated[str | None, Cookie()] = None):
    security.drop_session(request.app.state.db, mcl_session)
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.put("/password")
async def change_password(body: ChangePassword, user: User, request: Request, response: Response):
    throttle, keys = throttled(request, f"password:{user['id']}")
    if not security.verify_password(user["password_hash"], body.current):
        throttle.fail(keys[0])
        fail(400, "目前的密碼不正確")
    db = request.app.state.db
    db.update("users", user["id"], password_hash=security.hash_password(body.new))
    db.run("DELETE FROM sessions WHERE user_id = ?", user["id"])
    start_session(request, response, user["id"])
    return {"ok": True}


@router.get("/me")
async def me(user: User, request: Request):
    state = request.app.state
    breakdown = state.scheduler.worked_by_project(user["id"])
    worked = sum(breakdown.values())
    projects = cached_projects(user)
    preview, error = project_preview(projects, user["project_mode"], user["project"])
    fields = (
        "id", "username", "is_admin", "enabled", "project_mode", "project",
        "content", "monthly_cap", "cred_mode",
        "cred_error", "lead_minutes", "discord_name", "notify_error",
    )  # fmt: skip
    return {
        **{name: user[name] for name in fields},
        "notify_success": bool(user["notify_success"]),
        "has_webhook": bool(user["webhook_blob"]),
        "has_discord": bool(user["discord_id"]),
        "bot_enabled": state.notifier.bot is not None,
        "projects": projects or [],
        "projects_at": user["projects_at"] if projects is not None else None,
        "project_preview": preview,
        "project_error": error,
        "open_projects": state.scheduler.open_projects(user["id"]),
        "open_seconds": state.scheduler.open_seconds(user["id"]),
        "worked_by_project": breakdown,
        "worked_hours": round(worked / 3600, 1),
        "worked_seconds": worked,
        "server_time": now(),
        "last_tick": state.scheduler.last_tick,
        "today": state.scheduler.today().isoformat(),
        "grace_minutes": state.config.grace_minutes,
        "tz": str(state.config.tz),
    }


# -- settings -----------------------------------------------------------


class SettingValues(BaseModel, extra="forbid"):
    # Notification and work forms share an endpoint, but never need to write
    # each other's values. Empty project names are valid only for automatic rules.
    project_mode: ProjectMode | None = None
    project: str | None = Field(None, max_length=500)
    content: str | None = Field(None, min_length=1, max_length=200)
    monthly_cap: int | None = Field(None, ge=1, le=300)
    lead_minutes: int | None = Field(None, ge=0, le=120)
    notify_success: bool | None = None


class Settings(SettingValues):
    expected: SettingValues | None = None

    def changes(self, user: dict) -> dict:
        values = self.model_dump(exclude_unset=True, exclude={"expected"})
        if self.expected:
            original = self.expected.model_dump(exclude_unset=True)
            if any(user[key] != value for key, value in original.items()):
                fail(409, "設定已在其他分頁或裝置變更，請重新整理後再核對")
        if not values or any(v is None for k, v in values.items() if k != "monthly_cap"):
            fail(422, "請填寫要更新的設定")
        if "content" in values:
            values["content"] = self.content.strip()
            if not values["content"]:
                fail(422, "工作內容不能空白")
        if "project" in values or "project_mode" in values:
            project = (self.project or "").strip()
            # A v1 tab always sends the whole form, even for notification edits.
            # A stale keyword must not replace an explicitly selected rule.
            if not self.project_mode and any(
                key in values and values[key] != user[key] for key in ("project", "content", "monthly_cap")
            ):
                fail(409, "打卡設定已更新，請重新整理頁面後再儲存")
            mode = self.project_mode or user["project_mode"]
            if mode in ("keyword", "exact") and not project:
                fail(422, "請選擇計畫或填寫關鍵字")
            names = cached_projects(user)
            if mode == "exact" and names is not None and (
                user["project_mode"] != mode or user["project"] != project
            ):
                try:
                    project = resolve_project(names, mode, project)
                except ProjectError as exc:
                    fail(409, exc.message)
            values.update(project_mode=mode, project=project if mode in ("exact", "keyword") else "")
        return values


class Enabled(BaseModel):
    enabled: bool


class Credentials(BaseModel):
    mode: Literal["password", "cookies"]
    account: str = Field("", max_length=100)
    password: str = Field("", max_length=200)
    otp: str = Field("", max_length=500)
    cookies: str = Field("", max_length=16000)


class Webhook(BaseModel):
    url: str = Field(max_length=300)


@router.put("/settings")
async def save_settings(body: Settings, user: User, request: Request):
    state = request.app.state
    with state.db.transaction(), state.scheduler.editing_rules(user):
        state.db.update("users", user["id"], **body.changes(user))
    return {"ok": True}


@router.put("/enabled")
async def save_enabled(body: Enabled, user: User, request: Request):
    state = request.app.state
    with state.db.transaction():
        state.db.update("users", user["id"], enabled=body.enabled)
        state.scheduler.rebuild(user["id"])
    return {"ok": True}


@router.put("/credentials")
async def save_credentials(body: Credentials, user: User, request: Request):
    state = request.app.state
    if body.mode == "password":
        if not body.account.strip() or not body.password:
            fail(422, "請填 Portal 帳號和密碼")
        try:
            otp = otp_secret(body.otp) if body.otp.strip() else ""
        except ValueError as exc:
            fail(422, str(exc))
        value = {"mode": "password", "account": body.account.strip(), "password": body.password, "otp": otp}
    else:
        if not parse_cookies(body.cookies):
            fail(422, "看不懂這段 cookie，格式應該是 key1=value1; key2=value2")
        value = {"mode": "cookies", "cookies": body.cookies}
    if state.db.one("SELECT 1 FROM jobs WHERE user_id = ? AND status = 'running'", user["id"]):
        fail(409, "有操作正在執行，請等結束後再更新登入資料")
    if state.scheduler.has_open_signin(user["id"]):
        # 僅密碼模式能比對原帳號。換 Cookie 或先刪除再新增都無法證明是同一人。
        previous = {}
        if user["cred_mode"] == body.mode == "password" and user["cred_blob"]:
            try:
                previous = state.vault.open(user["cred_blob"])
            except ValueError:
                pass
        if not previous.get("account") or previous["account"] != value.get("account"):
            fail(409, "今天還有未簽退的紀錄，無法確認是原帳號。請先以原帳號簽退；若已在校方簽退，請明天再更新")
    state.db.update(
        "users", user["id"], cred_mode=body.mode, cred_blob=state.vault.seal(value), cred_error=None,
        projects_json="[]", projects_at=None,
    )
    return {"ok": True}


@router.delete("/credentials")
async def delete_credentials(user: User, request: Request):
    if request.app.state.db.one("SELECT 1 FROM jobs WHERE user_id = ? AND status = 'running'", user["id"]):
        fail(409, "有操作正在執行，請等結束後再移除登入資料")
    request.app.state.db.update(
        "users", user["id"], cred_mode=None, cred_blob=None, cred_error=None, projects_json="[]", projects_at=None,
    )
    return {"ok": True}


@router.put("/webhook")
async def save_webhook(body: Webhook, user: User, request: Request):
    state = request.app.state
    if not valid_webhook(body.url.strip()):
        fail(422, "這不是 Discord webhook 網址")
    state.db.update("users", user["id"], webhook_blob=state.vault.seal(body.url.strip()), notify_error=None)
    return {"ok": True}


@router.delete("/webhook")
async def delete_webhook(user: User, request: Request):
    request.app.state.db.update("users", user["id"], webhook_blob=None, notify_error=None)
    return {"ok": True}


@router.post("/discord/code")
async def discord_code(user: User, request: Request):
    state = request.app.state
    if state.notifier.bot is None:
        fail(409, "管理員還沒有啟用 Discord bot")
    code = secrets.token_hex(5).upper()
    state.db.run("DELETE FROM bind_codes WHERE user_id = ? OR expires_at < ?", user["id"], now())
    state.db.run("INSERT INTO bind_codes VALUES (?, ?, ?)", code, user["id"], now() + 600)
    return {"code": code}


@router.delete("/discord")
async def discord_unbind(user: User, request: Request):
    db = request.app.state.db
    with db.transaction():
        db.run("DELETE FROM bind_codes WHERE user_id = ?", user["id"])
        db.update("users", user["id"], discord_id=None, discord_name=None, notify_error=None)
    return {"ok": True}


@router.post("/notify/test")
async def notify_test(user: User, request: Request):
    if not user["webhook_blob"] and not user["discord_id"]:
        fail(409, "還沒有設定任何通知方式")
    throttle, keys = throttled(request, f"notify:{user['id']}")
    throttle.fail(keys[0])
    errors = await request.app.state.notifier.send(user, "測試通知", "看到這則訊息就代表通知設定好了。", "remind")
    if errors:
        fail(502, "、".join(errors))
    return {"ok": True}


# -- schedule -----------------------------------------------------------


class DayOff(BaseModel):
    start: Date
    end: Date
    note: str = Field("", max_length=50)

    @model_validator(mode="after")
    def check(self):
        if self.end < self.start:
            raise ValueError("結束日期不能早於開始日期")
        return self


@router.get("/schedule")
async def schedule(user: User, request: Request):
    state = request.app.state
    today = state.scheduler.today().isoformat()
    return {
        "shifts": state.db.all(
            "SELECT * FROM shifts WHERE user_id = ? AND (date IS NULL OR date >= ?)"
            " ORDER BY date IS NOT NULL, weekday, date, start",
            user["id"], today,
        ),
        "days_off": state.db.all(
            "SELECT * FROM days_off WHERE user_id = ? AND end >= ? ORDER BY start", user["id"], today
        ),
    }  # fmt: skip


@router.post("/days-off")
async def add_day_off(body: DayOff, user: User, request: Request):
    state = request.app.state
    if body.end < state.scheduler.today():
        fail(422, "日期已經過了")
    with state.db.transaction():
        state.db.run(
            "INSERT INTO days_off (user_id, start, end, note) VALUES (?, ?, ?, ?)",
            user["id"], body.start.isoformat(), body.end.isoformat(), body.note.strip(),
        )  # fmt: skip
        state.scheduler.rebuild(user["id"])
    return {"ok": True}


class CancelDayOff(BaseModel):
    expected: DayOff | None = None


@router.delete("/days-off/{row_id}")
async def delete_day_off(row_id: int, user: User, request: Request, body: CancelDayOff | None = None):
    with request.app.state.db.transaction():
        row = owned(request, "days_off", row_id, user)
        # SQLite 可能重用剛刪除的請假編號。
        if body and body.expected and any(row[k] != v for k, v in body.expected.model_dump(mode="json").items()):
            fail(409, "請假紀錄已變更，請核對日期後再取消")
        request.app.state.db.run("DELETE FROM days_off WHERE id = ?", row_id)
        request.app.state.scheduler.rebuild(user["id"])
    return {"ok": True}


# -- jobs ---------------------------------------------------------------


class Punch(BaseModel, extra="forbid"):
    action: Literal["signin", "signout", "check", "inspect"]
    project: str | None = Field(None, max_length=500)
    content: str | None = Field(None, max_length=200)

    @field_validator("project", "content")
    @classmethod
    def not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("計畫或工作內容不能是空白")
        return value.strip() if value else None

    @model_validator(mode="after")
    def check(self):
        if self.action == "check" and self.project:
            raise ValueError("測試登入會使用預設計畫")
        if self.content and self.action != "signin":
            raise ValueError("只有簽到可以指定工作內容")
        return self


@router.get("/jobs")
async def jobs(user: User, request: Request):
    state = request.app.state
    today = state.scheduler.today()
    return {
        # A login test, a skipped job or a pre-submit failure says nothing about
        # attendance. A possibly submitted punch invalidates the previous evidence.
        "attendance": state.db.one(
            "SELECT action, status, code, date, finished_at, resolved_project FROM jobs"
            " WHERE user_id = ? AND action IN ('signin','signout') AND finished_at IS NOT NULL"
            " AND (status IN ('success', 'already')"
            " OR code IN ('not_signed_in', 'unverified', 'restart', 'internal'))"
            " ORDER BY finished_at DESC, id DESC LIMIT 1",
            user["id"],
        ),
        "last_punch": state.db.one(
            "SELECT * FROM jobs WHERE user_id = ? AND action IN ('signin','signout')"
            " AND status IN ('success', 'already', 'missed', 'failed', 'capped')"
            " AND NOT (status = 'capped' AND action = 'signout')"
            " ORDER BY finished_at DESC, id DESC LIMIT 1",
            user["id"],
        ),
        "upcoming": upcoming_jobs(state.db, user, today.isoformat(), now()),
        "history": state.db.all(
            "SELECT * FROM jobs WHERE user_id = ? AND date >= ?"
            " AND status NOT IN ('pending', 'running') AND NOT (status = 'skipped' AND due_at > ?)"
            " ORDER BY due_at DESC, id DESC LIMIT 300",
            user["id"], (today - timedelta(days=92)).isoformat(), now(),
        ),
    }  # fmt: skip


class JobPreview(BaseModel):
    id: int
    status: str
    due_at: int
    project_mode: ProjectMode | None
    project: str | None
    project_preview: str | None
    content: str | None


class JobAction(BaseModel):
    expected: list[JobPreview] | None = Field(None, min_length=1, max_length=2)

    def check(self, state, user: dict, job_id: int) -> None:
        if self.expected is None:
            return
        # 跳過或恢復可能同時影響簽到、簽退。另一台裝置改班後，
        # 即使還沒發出提醒、編號相同，也不能依舊畫面操作。
        jobs = upcoming_jobs(state.db, user, state.scheduler.today().isoformat(), now())
        job = next((j for j in jobs if j["id"] == job_id), None)
        if not job or {j.id: j for j in self.expected} != {
            j["id"]: JobPreview.model_validate(j) for j in jobs
            if j["shift_id"] == job["shift_id"] and j["date"] == job["date"]
        }:
            fail(409, "這一班已變更或過期，請重新整理後再核對")


@router.post("/jobs/{job_id}/skip")
async def skip_job(job_id: int, user: User, request: Request, body: JobAction | None = None):
    if body:
        body.check(request.app.state, user, job_id)
    if not request.app.state.scheduler.skip(job_id, user["id"]):
        fail(409, "這次打卡已經執行或處理過了")
    return {"ok": True}


@router.post("/jobs/{job_id}/unskip")
async def unskip_job(job_id: int, user: User, request: Request, body: JobAction | None = None):
    if body:
        body.check(request.app.state, user, job_id)
    if not request.app.state.scheduler.unskip(job_id, user["id"]):
        fail(409, "已過期、請假中或班表已變動，無法恢復，請重新整理")
    return {"ok": True}


@router.post("/punch")
async def punch(body: Punch, user: User, request: Request):
    if not user["cred_blob"]:
        fail(409, "請先到設定填 Portal 登入資料")
    try:
        job_id = request.app.state.scheduler.start_manual(user["id"], body.action, body.project, body.content)
    except ValueError as exc:
        fail(409, str(exc))
    if job_id is None:
        fail(409, "上一個動作還在執行，請稍候")
    return {"id": job_id}


@router.get("/jobs/{job_id}")
async def job(job_id: int, user: User, request: Request):
    return owned(request, "jobs", job_id, user)


@router.get("/jobs/{job_id}/screenshot")
async def screenshot(job_id: int, user: User, request: Request):
    job = owned(request, "jobs", job_id, user)
    path = request.app.state.config.shots_dir / f"{job_id}.png"
    if not job["screenshot"] or not path.is_file():
        fail(404, "沒有截圖")
    return FileResponse(path, media_type="image/png")


# -- administration -----------------------------------------------------


class Invite(BaseModel):
    note: str = Field("", max_length=50)


class MemberState(BaseModel):
    username: str
    created_at: int
    disabled: bool


class MemberAction(BaseModel):
    expected: MemberState | None = None


class Disabled(MemberAction):
    disabled: bool


@router.get("/admin")
async def admin_overview(_: Admin, request: Request):
    state = request.app.state
    bot = state.notifier.bot
    return {
        "users": member_status(state),
        "invites": state.db.all("SELECT * FROM invites WHERE expires_at > ? ORDER BY expires_at", now()),
        "system": {
            "last_tick": state.scheduler.last_tick,
            "bot": "off" if bot is None else "ready" if bot.is_ready() else "offline",
            "proxy": bool(state.config.browser_proxy),
            "public_url": state.config.public_url,
        },
    }


@router.post("/admin/invites")
async def add_invite(body: Invite, _: Admin, request: Request):
    code = secrets.token_urlsafe(12)
    request.app.state.db.run("INSERT INTO invites VALUES (?, 0, ?, ?)", code, body.note.strip(), now() + 7 * 86400)
    return {"code": code}


@router.delete("/admin/invites/{code}")
async def delete_invite(code: str, _: Admin, request: Request):
    request.app.state.db.run("DELETE FROM invites WHERE code = ?", code)
    return {"ok": True}


def other_user(request: Request, user_id: int, admin: dict, body: MemberAction | None) -> dict:
    if user_id == admin["id"]:
        fail(409, "不能對自己的帳號做這個動作")
    user = request.app.state.db.user(user_id) or fail(404, "找不到這個人")
    if body and body.expected and body.expected != MemberState.model_validate(user):
        fail(409, "成員資料已變更，請關閉視窗，重新整理名單後再確認")
    return user


@router.put("/admin/users/{user_id}/disabled")
async def disable_user(user_id: int, body: Disabled, admin: Admin, request: Request):
    state = request.app.state
    other_user(request, user_id, admin, body)
    with state.db.transaction():
        state.db.update("users", user_id, disabled=body.disabled)
        if body.disabled:
            state.db.run("DELETE FROM sessions WHERE user_id = ?", user_id)
            state.db.run("DELETE FROM bind_codes WHERE user_id = ?", user_id)
        state.scheduler.rebuild(user_id)
    return {"ok": True}


@router.post("/admin/users/{user_id}/reset-password")
async def reset_password(user_id: int, admin: Admin, request: Request, body: MemberAction | None = None):
    db = request.app.state.db
    other_user(request, user_id, admin, body)
    password = secrets.token_urlsafe(12)
    with db.transaction():
        db.update("users", user_id, password_hash=security.hash_password(password), reset_expires_at=now() + 86400)
        db.run("DELETE FROM sessions WHERE user_id = ?", user_id)
    return {"password": password}


@router.delete("/admin/users/{user_id}")
async def delete_user(user_id: int, admin: Admin, request: Request, body: MemberAction | None = None):
    state = request.app.state
    other_user(request, user_id, admin, body)
    if state.db.one("SELECT 1 FROM jobs WHERE user_id = ? AND status = 'running'", user_id):
        fail(409, "這個帳號還有動作執行中，請稍後再試")
    for row in state.db.all("SELECT id FROM jobs WHERE user_id = ?", user_id):
        (state.config.shots_dir / f"{row['id']}.png").unlink(missing_ok=True)
    state.db.run("DELETE FROM users WHERE id = ?", user_id)
    return {"ok": True}
