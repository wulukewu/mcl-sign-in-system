"""HTTP API used by the panel. Secrets go in, but are never returned.

Every endpoint is `async` on purpose: they share one event loop with the scheduler, so
"skip" and "start this job" can never interleave.
"""

import secrets
import sqlite3
from datetime import date as Date
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from . import security
from .db import now
from .notify import valid_webhook
from .punch import otp_secret, parse_cookies

router = APIRouter()
COOKIE = "mcl_session"
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Password = Annotated[str, Field(min_length=10, max_length=200)]


def fail(status: int, message: str):
    raise HTTPException(status, message)


async def current_user(request: Request, mcl_session: Annotated[str | None, Cookie()] = None) -> dict:
    user = security.session_user(request.app.state.db, mcl_session)
    if not user:
        fail(401, "請先登入")
    return user


async def current_admin(user: Annotated[dict, Depends(current_user)]) -> dict:
    if not user["is_admin"]:
        fail(403, "只有管理員可以使用")
    return user


User = Annotated[dict, Depends(current_user)]
Admin = Annotated[dict, Depends(current_admin)]


def start_session(request: Request, response: Response, user_id: int) -> None:
    state = request.app.state
    response.set_cookie(
        COOKIE,
        security.create_session(state.db, user_id),
        max_age=security.SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=state.config.secure_cookie,
    )


# -- accounts -----------------------------------------------------------


class Login(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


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
            "INSERT INTO users (username, password_hash, is_admin, created_at, project, content)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            body.username, security.hash_password(body.password), invite["is_admin"], now(),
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
    worked = state.scheduler.worked_seconds(user["id"])
    fields = (
        "id", "username", "is_admin", "enabled", "project", "content", "monthly_cap", "cred_mode",
        "cred_error", "lead_minutes", "notify_success", "discord_name", "notify_error",
    )  # fmt: skip
    return {
        **{name: user[name] for name in fields},
        "has_webhook": bool(user["webhook_blob"]),
        "has_discord": bool(user["discord_id"]),
        "bot_enabled": state.notifier.bot is not None,
        "worked_hours": round(worked / 3600, 1),
        "worked_seconds": worked,
        "server_time": now(),
        "last_tick": state.scheduler.last_tick,
        "today": state.scheduler.today().isoformat(),
        "grace_minutes": state.config.grace_minutes,
        "tz": str(state.config.tz),
    }


# -- settings -----------------------------------------------------------


class Settings(BaseModel):
    project: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=200)
    monthly_cap: int | None = Field(None, ge=1, le=300)
    lead_minutes: int = Field(ge=0, le=120)
    notify_success: bool

    @field_validator("project", "content")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("不能是空白")
        return value.strip()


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
    request.app.state.db.update("users", user["id"], **body.model_dump())
    return {"ok": True}


@router.put("/enabled")
async def save_enabled(body: Enabled, user: User, request: Request):
    state = request.app.state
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
    state.db.update("users", user["id"], cred_mode=body.mode, cred_blob=state.vault.seal(value), cred_error=None)
    return {"ok": True}


@router.delete("/credentials")
async def delete_credentials(user: User, request: Request):
    request.app.state.db.update("users", user["id"], cred_mode=None, cred_blob=None, cred_error=None)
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
    request.app.state.db.update("users", user["id"], discord_id=None, discord_name=None, notify_error=None)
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


class Shift(BaseModel):
    weekday: int | None = Field(None, ge=0, le=6)
    date: Date | None = None
    start: Clock
    end: Clock

    @model_validator(mode="after")
    def check(self):
        if (self.weekday is None) == (self.date is None):
            raise ValueError("請選每週固定或單一日期")
        if self.start >= self.end:
            raise ValueError("下班時間要晚於上班時間")
        return self


class DayOff(BaseModel):
    start: Date
    end: Date
    note: str = Field("", max_length=50)

    @model_validator(mode="after")
    def check(self):
        if self.end < self.start:
            raise ValueError("結束日期不能早於開始日期")
        return self


def _weekday(shift: dict) -> int:
    return shift["weekday"] if shift["weekday"] is not None else Date.fromisoformat(shift["date"]).weekday()


def store_shift(request: Request, user: dict, body: Shift, shift_id: int | None = None) -> None:
    state = request.app.state
    values = {**body.model_dump(), "date": body.date and body.date.isoformat()}
    if body.date and body.date < state.scheduler.today():
        fail(422, "日期已經過了")
    for other in state.db.all("SELECT * FROM shifts WHERE user_id = ?", user["id"]):
        if other["id"] == shift_id or (other["date"] and values["date"] and other["date"] != values["date"]):
            continue
        same_day = _weekday(other) == _weekday(values)
        if same_day and other["start"] < body.end and body.start < other["end"]:
            fail(409, f"和已有的時段 {other['start']}–{other['end']} 重疊")
    if shift_id:
        state.db.update("shifts", shift_id, **values)
    else:
        state.db.run(
            "INSERT INTO shifts (user_id, weekday, date, start, end) VALUES (?, ?, ?, ?, ?)",
            user["id"], values["weekday"], values["date"], body.start, body.end,
        )  # fmt: skip
    state.scheduler.rebuild(user["id"])


def owned(request: Request, table: str, row_id: int, user: dict) -> dict:
    row = request.app.state.db.one(f"SELECT * FROM {table} WHERE id = ? AND user_id = ?", row_id, user["id"])
    return row or fail(404, "找不到這筆資料")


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


@router.post("/shifts")
async def add_shift(body: Shift, user: User, request: Request):
    store_shift(request, user, body)
    return {"ok": True}


@router.put("/shifts/{shift_id}")
async def edit_shift(shift_id: int, body: Shift, user: User, request: Request):
    owned(request, "shifts", shift_id, user)
    store_shift(request, user, body, shift_id)
    return {"ok": True}


@router.delete("/shifts/{shift_id}")
async def delete_shift(shift_id: int, user: User, request: Request):
    owned(request, "shifts", shift_id, user)
    request.app.state.db.run("DELETE FROM shifts WHERE id = ?", shift_id)
    request.app.state.scheduler.rebuild(user["id"])
    return {"ok": True}


@router.post("/days-off")
async def add_day_off(body: DayOff, user: User, request: Request):
    state = request.app.state
    if body.end < state.scheduler.today():
        fail(422, "日期已經過了")
    state.db.run(
        "INSERT INTO days_off (user_id, start, end, note) VALUES (?, ?, ?, ?)",
        user["id"], body.start.isoformat(), body.end.isoformat(), body.note.strip(),
    )  # fmt: skip
    state.scheduler.rebuild(user["id"])
    return {"ok": True}


@router.delete("/days-off/{row_id}")
async def delete_day_off(row_id: int, user: User, request: Request):
    owned(request, "days_off", row_id, user)
    request.app.state.db.run("DELETE FROM days_off WHERE id = ?", row_id)
    request.app.state.scheduler.rebuild(user["id"])
    return {"ok": True}


# -- jobs ---------------------------------------------------------------


class Punch(BaseModel):
    action: Literal["signin", "signout", "check"]


@router.get("/jobs")
async def jobs(user: User, request: Request):
    state = request.app.state
    today = state.scheduler.today()
    return {
        # A login test, a skipped job or a pre-submit failure says nothing about
        # attendance. A possibly submitted punch invalidates the previous evidence.
        "attendance": state.db.one(
            "SELECT action, status, code, date, finished_at FROM jobs"
            " WHERE user_id = ? AND action <> 'check' AND finished_at IS NOT NULL"
            " AND (status IN ('success', 'already')"
            " OR code IN ('not_signed_in', 'unverified', 'restart', 'internal'))"
            " ORDER BY finished_at DESC, id DESC LIMIT 1",
            user["id"],
        ),
        "last_punch": state.db.one(
            "SELECT * FROM jobs WHERE user_id = ? AND action <> 'check'"
            " AND status IN ('success', 'already', 'missed', 'failed', 'capped')"
            " AND NOT (status = 'capped' AND action = 'signout')"
            " ORDER BY finished_at DESC, id DESC LIMIT 1",
            user["id"],
        ),
        "upcoming": state.db.all(
            "SELECT * FROM jobs WHERE user_id = ? AND date >= ? AND action <> 'check'"
            " AND (status IN ('pending', 'running') OR (status = 'skipped' AND due_at > ?)) ORDER BY due_at",
            user["id"], today.isoformat(), now(),
        ),
        "history": state.db.all(
            "SELECT * FROM jobs WHERE user_id = ? AND date >= ?"
            " AND status NOT IN ('pending', 'running') AND NOT (status = 'skipped' AND due_at > ?)"
            " ORDER BY due_at DESC, id DESC LIMIT 300",
            user["id"], (today - timedelta(days=92)).isoformat(), now(),
        ),
    }  # fmt: skip


@router.post("/jobs/{job_id}/skip")
async def skip_job(job_id: int, user: User, request: Request):
    if not request.app.state.scheduler.skip(job_id, user["id"]):
        fail(409, "這次打卡已經執行或處理過了")
    return {"ok": True}


@router.post("/jobs/{job_id}/unskip")
async def unskip_job(job_id: int, user: User, request: Request):
    if not request.app.state.scheduler.unskip(job_id, user["id"]):
        fail(409, "時間已過，無法恢復")
    return {"ok": True}


@router.post("/punch")
async def punch(body: Punch, user: User, request: Request):
    if not user["cred_blob"]:
        fail(409, "請先到設定填 Portal 登入資料")
    job_id = request.app.state.scheduler.start_manual(user["id"], body.action)
    if job_id is None:
        fail(409, "上一個動作還在執行，請稍候")
    return {"id": job_id}


@router.get("/jobs/{job_id}")
async def job(job_id: int, user: User, request: Request):
    return owned(request, "jobs", job_id, user)


@router.get("/jobs/{job_id}/screenshot")
async def screenshot(job_id: int, user: User, request: Request):
    owned(request, "jobs", job_id, user)
    path = request.app.state.config.shots_dir / f"{job_id}.png"
    if not path.is_file():
        fail(404, "沒有截圖")
    return FileResponse(path, media_type="image/png")


# -- administration -----------------------------------------------------


class Invite(BaseModel):
    note: str = Field("", max_length=50)


class Disabled(BaseModel):
    disabled: bool


@router.get("/admin")
async def admin_overview(_: Admin, request: Request):
    state = request.app.state
    bot = state.notifier.bot
    return {
        "users": state.db.all(
            "SELECT id, username, is_admin, disabled, enabled, created_at, cred_mode,"
            " cred_error IS NOT NULL AS cred_broken, notify_error IS NOT NULL AS notify_broken,"
            " (SELECT MAX(finished_at) FROM jobs WHERE user_id = users.id"
            "  AND status IN ('success', 'already') AND action <> 'check') AS last_success"
            " FROM users ORDER BY id"
        ),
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


def other_user(request: Request, user_id: int, admin: dict) -> dict:
    if user_id == admin["id"]:
        fail(409, "不能對自己的帳號做這個動作")
    return request.app.state.db.user(user_id) or fail(404, "找不到這個人")


@router.put("/admin/users/{user_id}/disabled")
async def disable_user(user_id: int, body: Disabled, admin: Admin, request: Request):
    state = request.app.state
    other_user(request, user_id, admin)
    state.db.update("users", user_id, disabled=body.disabled)
    state.scheduler.rebuild(user_id)
    return {"ok": True}


@router.post("/admin/users/{user_id}/reset-password")
async def reset_password(user_id: int, admin: Admin, request: Request):
    db = request.app.state.db
    other_user(request, user_id, admin)
    password = secrets.token_urlsafe(12)
    db.update("users", user_id, password_hash=security.hash_password(password))
    db.run("DELETE FROM sessions WHERE user_id = ?", user_id)
    return {"password": password}


@router.delete("/admin/users/{user_id}")
async def delete_user(user_id: int, admin: Admin, request: Request):
    state = request.app.state
    other_user(request, user_id, admin)
    for row in state.db.all("SELECT id FROM jobs WHERE user_id = ?", user_id):
        (state.config.shots_dir / f"{row['id']}.png").unlink(missing_ok=True)
    state.db.run("DELETE FROM users WHERE id = ?", user_id)
    return {"ok": True}
