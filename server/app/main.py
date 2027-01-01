"""Application wiring: configuration, background loop, optional Discord bot, static panel."""

import asyncio
import contextlib
import logging
import secrets
from pathlib import Path

import discord
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import router
from .bot import Bot
from .config import Config
from .db import Database, now
from .dependencies import COOKIE
from .notify import Notifier
from .punch import Puncher
from .scheduler import TICK_SECONDS, Scheduler
from .security import Throttle, Vault, session_tag

log = logging.getLogger("app")
STATIC = Path(__file__).parent / "static"
FIELD_ERRORS = {
    "username": "帳號要 3 到 32 個字，只能用英文、數字和 _ . -",
    "password": "密碼至少要 10 個字",
    "new": "新密碼至少要 10 個字",
    "project": "計畫名稱最多 500 字",
    "project_mode": "請選擇計畫使用方式",
    "content": "工作內容不能空白，最多 200 字",
    "monthly_cap": "每月上限要在 1 到 300 小時之間",
    "lead_minutes": "提前通知要在 0 到 120 分鐘之間",
    "start": "開始時間或日期的格式不正確",
    "end": "結束時間或日期的格式不正確",
}
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline';"
    " frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def first_invite(db: Database) -> str | None:
    """While nobody has registered, keep one admin invite and show it in the server log."""
    if db.one("SELECT 1 FROM users"):
        return None
    db.run("DELETE FROM invites")
    code = secrets.token_urlsafe(12)
    db.run("INSERT INTO invites VALUES (?, 1, '第一位管理員', ?)", code, now() + 7 * 86400)
    return code


async def _run_bot(bot: Bot, token: str) -> None:
    try:
        await bot.start(token)
    except discord.LoginFailure:
        log.error("DISCORD_BOT_TOKEN was rejected by Discord; the bot is off")
    except Exception:
        log.exception("the Discord bot stopped")


def create_app(config: Config | None = None, puncher: Puncher | None = None, run_loop: bool = True) -> FastAPI:
    config = config or Config()
    vault = Vault(config.secret_key)
    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.shots_dir.mkdir(exist_ok=True)
    db = Database(config.data_dir / "app.db")
    notifier = Notifier(config, db, vault)
    scheduler = Scheduler(config, db, vault, notifier, puncher or Puncher(config))

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        tasks = []
        code = first_invite(db)
        if code:
            log.warning("No account yet. Register the admin at %s/?invite=%s", config.public_url, code)
        if config.discord_bot_token:
            notifier.bot = Bot(scheduler)
            tasks.append(asyncio.create_task(_run_bot(notifier.bot, config.discord_bot_token)))
        if run_loop:
            tasks.append(asyncio.create_task(scheduler.loop()))
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(scheduler.drain(), 60)
        if notifier.bot:
            await notifier.bot.close()

    app = FastAPI(title="工讀打卡", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config, app.state.db, app.state.vault = config, db, vault
    app.state.scheduler, app.state.notifier = scheduler, notifier
    app.state.throttle = Throttle()

    @app.middleware("http")
    async def protect(request: Request, call_next):
        # Requiring JSON on writes, together with SameSite cookies, blocks cross-site form posts.
        if request.method in ("POST", "PUT", "DELETE") and not request.headers.get(
            "content-type", ""
        ).startswith("application/json"):
            return JSONResponse({"detail": "只接受 JSON"}, 415)
        expected = request.headers.get("X-Panel-Session")
        if expected is not None and expected != session_tag(request.cookies.get(COOKIE, "")):
            return JSONResponse({"detail": "此分頁的登入已變更，請重新登入"}, 401)
        # 升級前的分頁沒有識別值，不能用別的分頁的 Cookie 輪詢私人資料或寫入。
        # 直接開啟截圖仍由該路由核對登入者與工作擁有者。
        if (
            expected is None and request.headers.get("sec-fetch-site")
            and (request.method in ("POST", "PUT", "DELETE") or request.headers.get("sec-fetch-dest") == "empty")
            and request.url.path.startswith("/api/")
            and request.url.path not in ("/api/login", "/api/register", "/api/session", "/api/health")
        ):
            return JSONResponse({"detail": "面板已更新，請重新整理頁面再操作"}, 409)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        # The default handler echoes the input, which could contain a password.
        error = exc.errors()[0]
        if error["type"] == "value_error":
            message = error["msg"].removeprefix("Value error, ")
        else:
            field = str(error["loc"][-1])
            message = FIELD_ERRORS.get(field, f"欄位 {field} 的格式不正確")
        return JSONResponse({"detail": message}, 422)

    @app.get("/api/health")
    async def health():
        alive = not run_loop or now() - scheduler.last_tick < TICK_SECONDS * 6
        return JSONResponse({"ok": alive}, 200 if alive else 503)

    app.include_router(router, prefix="/api")
    if STATIC.is_dir():
        app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app


def run() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines contain webhook URLs
    uvicorn.run(create_app(), host="0.0.0.0", port=8080, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    run()
