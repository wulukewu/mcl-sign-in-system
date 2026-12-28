"""Browser automation for one sign-in / sign-out on NCU HumanSys.

Rules this module keeps:
- Read the current state first, so running it twice never toggles a record.
- After pressing the button, reload and read the state back. Only that counts as success.
- Once the button has been pressed nothing is retried automatically.
- A CAPTCHA stops the run. It is never solved here.
"""

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pyotp
from playwright.async_api import Error as BrowserError
from playwright.async_api import Page, async_playwright

from .config import Config

log = logging.getLogger("punch")

CAPTCHA = "iframe[src*='recaptcha'], .g-recaptcha, iframe[src*='hcaptcha'], .cf-turnstile"
ACTION_NAMES = {"signin": "簽到", "signout": "簽退", "check": "測試登入"}


class PunchError(Exception):
    def __init__(self, code: str, message: str, *, retry: bool = False, credentials: bool = False):
        super().__init__(message)
        self.code, self.message = code, message
        self.retry = retry
        self.credentials = credentials  # stop using these credentials until the user updates them


@dataclass
class Result:
    status: str  # success | already | failed
    code: str = ""
    message: str = ""
    retry: bool = False
    credentials: bool = False
    projects: list[str] = field(default_factory=list)
    cookies: str | None = None  # refreshed Portal cookies, only in cookie mode


def parse_cookies(raw: str) -> dict[str, str]:
    raw = re.sub(r"^\s*cookie:\s*", "", raw, flags=re.I)
    pairs = (part.split("=", 1) for part in raw.replace("\n", " ").split(";") if "=" in part)
    return {name.strip(): value.strip() for name, value in pairs if name.strip()}


def otp_secret(value: str) -> str:
    """Accepts a full otpauth:// URL or a bare secret, and validates it."""
    value = value.strip()
    if value.lower().startswith("otpauth://"):
        value = parse_qs(urlparse(value).query).get("secret", [""])[0]
    value = value.replace(" ", "").upper()
    try:
        pyotp.TOTP(value).now()
    except Exception as exc:
        raise ValueError("OTP 金鑰格式不正確") from exc
    if not value:
        raise ValueError("OTP 金鑰格式不正確")
    return value


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


class Puncher:
    def __init__(self, config: Config):
        self.config = config

    async def run(
        self, action: str, creds: dict, project: str, content: str, screenshot: Path | None = None
    ) -> Result:
        cfg = self.config
        options: dict = {"proxy": {"server": cfg.browser_proxy}} if cfg.browser_proxy else {}
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(**options)
            try:
                context = await browser.new_context(
                    viewport={"width": 1280, "height": 900}, timezone_id=str(cfg.tz)
                )
                context.set_default_timeout(cfg.step_timeout * 1000)
                page = await context.new_page()
                run = _Run(cfg, page, creds, project, content)
                try:
                    result = await run.execute(action)
                except PunchError as exc:
                    result = Result("failed", exc.code, exc.message, exc.retry, exc.credentials)
                except BrowserError as exc:
                    log.warning("browser error during %s: %s", action, exc)
                    result = run.browser_failure(exc)
                if result.status == "failed" and screenshot:
                    try:
                        await page.screenshot(path=screenshot)
                    except BrowserError:
                        log.warning("could not take a screenshot")
                if creds["mode"] == "cookies" and run.logged_in:
                    # Remember-me cookies may rotate on use, so keep the latest ones.
                    jar = await context.cookies(cfg.portal_base)
                    result.cookies = "; ".join(f"{c['name']}={c['value']}" for c in jar)
                result.projects = run.projects
                return result
            finally:
                await browser.close()


class _Run:
    def __init__(self, cfg: Config, page: Page, creds: dict, project: str, content: str):
        self.cfg, self.page, self.creds = cfg, page, creds
        self.project, self.content = project, content
        self.projects: list[str] = []
        self.logged_in = False
        self.submitted = False
        self.dialogs: list[str] = []
        page.on("dialog", self._accept_dialog)

    async def _accept_dialog(self, dialog) -> None:
        self.dialogs.append(dialog.message)
        await dialog.accept()

    def browser_failure(self, exc: Exception) -> Result:
        if self.submitted:
            return self._unverified("按下按鈕後連線中斷")
        text = str(exc)
        if "ERR_PROXY" in text or "ERR_SOCKS" in text or "ERR_TUNNEL" in text:
            return Result("failed", "network", "WireGuard 通道連不上，請管理員檢查設定", retry=True)
        if "net::ERR" in text:
            return Result("failed", "network", "連不上學校網站", retry=True)
        cause = "WireGuard 沒連上、學校網站太慢" if self.cfg.browser_proxy else "學校網站太慢"
        return Result("failed", "timeout", f"等待學校網頁逾時，可能是{cause}，或網頁結構已改變", retry=True)

    def _unverified(self, reason: str) -> Result:
        extra = f"（網頁訊息：{'；'.join(self.dialogs)}）" if self.dialogs else ""
        return Result("failed", "unverified", f"{reason}，無法確認是否成功，請到人事系統查看{extra}")

    async def execute(self, action: str) -> Result:
        await self._login()
        await self._enter_humansys()

        if action == "check":
            await self._open_list()
            self.projects = await self._list_projects()
            if not self._matching(self.projects):
                raise PunchError("project_not_found", self._project_hint())
            return Result("success", "ok", "登入正常，找得到你設定的計畫")

        wanted = "in" if action == "signin" else "out"
        await self._open_list()
        await self._open_project()
        state = await self._state()
        if state == wanted:
            if action == "signin":
                return Result("already", "already", "人事系統上已經是簽到狀態，沒有重複送出")
            return Result("failed", "not_signed_in", "人事系統上沒有簽到中的紀錄，無法簽退")

        if action == "signin":
            await self.page.locator("#AttendWork").first.fill(self.content)
        self.submitted = True
        try:
            # Let the request finish before navigating away, or it could be cancelled.
            async with self.page.expect_event("requestfinished"):
                # A DOM click: the footer can cover this button (see issues #19 and #23).
                await self.page.locator(f"#{action}").first.dispatch_event("click")
            await self.page.wait_for_timeout(1000)
            await self.page.wait_for_load_state()
        except BrowserError:
            pass  # reading the state back below decides the outcome

        try:
            await self._open_list()
            await self._open_project()
            state = await self._state()
        except PunchError as exc:
            return self._unverified(f"已送出{ACTION_NAMES[action]}，但讀回紀錄時出現：{exc.message}")
        if state != wanted:
            return self._unverified(f"已送出{ACTION_NAMES[action]}，但人事系統的狀態沒有改變")
        return Result("success", "ok", f"{ACTION_NAMES[action]}完成，已從人事系統確認")

    # -- Portal ---------------------------------------------------------

    async def _visible(self, selector: str) -> bool:
        return await self.page.locator(selector).first.is_visible()

    async def _login(self) -> None:
        page, creds, base = self.page, self.creds, self.cfg.portal_base
        if creds["mode"] == "cookies":
            await page.context.add_cookies(
                [{"name": k, "value": v, "url": base} for k, v in parse_cookies(creds["cookies"]).items()]
            )
        await page.goto(f"{base}/login")

        if not await self._visible("#inputAccount"):
            # Remembered session: either already home, or one confirmation button away.
            if not await self._visible("#tab-home") and await self._visible("#submit"):
                async with page.expect_navigation():
                    await page.locator("#submit").click()
            if not await self._visible("#inputAccount"):
                self.logged_in = True
                return
        if creds["mode"] == "cookies":
            raise PunchError("cookie_expired", "Portal cookie 已失效，請重新貼上", credentials=True)

        await self._stop_on_captcha()
        await page.locator("#inputAccount").fill(creds["account"])
        await page.locator("#inputPassword").fill(creds["password"])
        async with page.expect_navigation():
            await page.locator("form:has(#inputPassword) button[type=submit]").click()

        if await self._visible("#totp-code"):
            if not creds.get("otp"):
                raise PunchError("otp_required", "這個帳號開了兩步驟驗證，請補上 OTP 金鑰", credentials=True)
            await page.locator("#totp-code").fill(pyotp.TOTP(creds["otp"]).now())
            async with page.expect_navigation():
                await page.locator("#totp-code").press("Enter")
            if await self._visible("#totp-code"):
                raise PunchError("otp_rejected", "OTP 驗證沒有通過，請檢查金鑰", credentials=True)

        await self._stop_on_captcha()
        if await self._visible("#inputPassword"):
            # Never retried: repeated wrong passwords could lock the Portal account.
            raise PunchError("bad_credentials", "Portal 沒有接受帳號或密碼，請更新登入資料", credentials=True)
        self.logged_in = True

    async def _stop_on_captcha(self) -> None:
        if await self.page.locator(CAPTCHA).count():
            raise PunchError(
                "captcha", "Portal 要求 CAPTCHA，系統不會代解。請讓伺服器走校內網路或 WireGuard"
            )

    # -- HumanSys -------------------------------------------------------

    def _on_humansys(self) -> bool:
        return self.page.url.startswith(self.cfg.humansys_base)

    async def _enter_humansys(self) -> None:
        page = self.page
        await page.goto(f"{self.cfg.humansys_base}/oauthLogin")
        if self._on_humansys():
            return
        consent = page.locator(".btn-primary").first
        if not await consent.is_visible():
            raise PunchError("humansys_denied", "Portal 沒有出現人事系統的授權按鈕，請看截圖")
        await consent.click()
        try:
            await page.wait_for_url(lambda url: url.startswith(self.cfg.humansys_base))
        except BrowserError as exc:
            raise PunchError("humansys_denied", "進不了人事系統，請看截圖", retry=True) from exc

    async def _open_list(self) -> None:
        await self.page.goto(f"{self.cfg.humansys_base}/student/stdSignIn")
        if not self._on_humansys():
            raise PunchError("humansys_denied", "人事系統的登入狀態沒有生效", retry=True)
        alert = self.page.locator("xpath=//*[@id='form1']/div").first
        if await alert.is_visible():
            text = " ".join((await alert.inner_text()).split())
            raise PunchError("alert", f"人事系統訊息：{text}")

    def _rows(self):
        return self.page.locator("table tr:has(td:nth-child(2)):has(a)")

    async def _list_projects(self) -> list[str]:
        cells = await self._rows().locator("td:nth-child(2)").all_inner_texts()
        return [" ".join(text.split()) for text in cells]

    def _matching(self, projects: list[str]) -> list[int]:
        return [i for i, name in enumerate(projects) if _squash(self.project) in _squash(name)]

    def _project_hint(self) -> str:
        found = "、".join(self.projects) or "（沒有任何計畫）"
        return f"找不到計畫「{self.project}」。人事系統上有：{found}"

    async def _open_project(self) -> None:
        self.projects = await self._list_projects()
        matches = self._matching(self.projects)
        if not matches:
            raise PunchError("project_not_found", self._project_hint())
        if len(matches) > 1:
            names = "、".join(self.projects[i] for i in matches)
            raise PunchError("project_ambiguous", f"有多個計畫符合「{self.project}」，請寫完整一點：{names}")
        row = self._rows().nth(matches[0])
        # The first a.btn-default is what main.py has used on the real site for both actions.
        button = row.locator("a.btn.btn-default")
        if not await button.count():
            button = row.locator("a", has_text="新增簽到")
        if not await button.count():
            raise PunchError("no_button", "這個計畫目前沒有簽到按鈕，請看截圖")
        await button.first.dispatch_event("click")

    async def _state(self) -> str:
        """'in' when the sign-out button is offered, 'out' when only sign-in is."""
        await self.page.locator("#signin:visible, #signout:visible").first.wait_for()
        return "in" if await self._visible("#signout") else "out"
