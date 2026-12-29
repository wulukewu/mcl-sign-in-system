"""Discord notifications: a per-user webhook, a direct message from the shared bot, or both."""

import logging
import re
from datetime import datetime

import httpx

from .config import Config
from .db import Database, now
from .job_rules import upcoming_jobs
from .security import Vault

log = logging.getLogger("notify")

ACTIONS = {"signin": "簽到", "signout": "簽退", "check": "測試登入"}
STATUS_NAMES = {
    "success": "成功",
    "already": "已經打過卡",
    "skipped": "已跳過",
    "missed": "錯過時間",
    "capped": "時數已達上限",
    "failed": "失敗",
}
COLORS = {"success": 0x7BD88F, "already": 0x7BD88F, "remind": 0x9D7BFF, "failed": 0xFF6B6B}

# Only real Discord webhooks, so the server cannot be used to reach other hosts.
WEBHOOK = re.compile(
    r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]+"
)


def valid_webhook(url: str) -> bool:
    return WEBHOOK.fullmatch(url) is not None


class Notifier:
    def __init__(self, config: Config, db: Database, vault: Vault):
        self.config, self.db, self.vault = config, db, vault
        self.bot = None  # set by main when a bot token is configured

    def _current(self, user: dict) -> bool:
        return bool(self.db.one(
            "SELECT 1 FROM users WHERE id = ? AND disabled = 0 AND discord_id IS ? AND webhook_blob IS ?",
            user["id"], user["discord_id"], user["webhook_blob"],
        ))

    async def send(
        self, user: dict, title: str, body: str, kind: str = "failed", skip_job: int | None = None,
        *, private_note: str = "",
    ) -> list[str]:
        """Delivers to every configured channel and returns the errors, if any."""
        errors: list[str] = []
        if not self._current(user):
            return ["通知設定已變更，請重新確認"]
        embed = {"title": title, "description": body, "color": COLORS.get(kind, 0xFFB454)}

        if user["webhook_blob"]:
            try:
                link = f"\n[打開面板]({self.config.public_url})" + ("就能跳過這次" if skip_job else "")
                payload = {
                    "embeds": [{**embed, "description": body + link}],
                    "allowed_mentions": {"parse": []},
                }
                async with httpx.AsyncClient(timeout=10) as client:
                    response = await client.post(self.vault.open(user["webhook_blob"]), json=payload)
                    response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                errors.append(f"webhook 回應 {exc.response.status_code}")
            except (httpx.HTTPError, ValueError) as exc:
                errors.append(f"webhook 送不出去（{type(exc).__name__}）")

        if user["discord_id"]:
            if not self._current(user):
                return [*errors, "私訊綁定已變更，請重新確認"]
            if self.bot is None:
                errors.append("Discord bot 沒有啟用")
            else:
                if private_note:
                    # A webhook may point to a shared channel. Keep project details in the DM.
                    embed["description"] = f"{body}\n{private_note}"[:4096]
                error = await self.bot.direct_message(int(user["discord_id"]), embed, skip_job, owner_id=user["id"])
                if error:
                    errors.append(error)

        if (user["webhook_blob"] or user["discord_id"]) and self._current(user):
            self.db.update("users", user["id"], notify_error="、".join(errors) or None)
        for error in errors:
            log.warning("notification for user %s: %s", user["id"], error)
        return errors

    def clock(self, epoch: int) -> str:
        return datetime.fromtimestamp(epoch, self.config.tz).strftime("%m/%d %H:%M")

    async def remind(self, user: dict, job: dict) -> None:
        action = ACTIONS[job["action"]]
        note = ""
        if user["discord_id"]:
            upcoming = upcoming_jobs(self.db, user, job["date"], now())
            planned = next((j for j in upcoming if j["id"] == job["id"]), None)
            if planned and planned["project_preview"]:
                note = f"預計使用：{planned['project_preview']}"
            elif planned and planned["project_error"]:
                note = "上次讀取的清單無法選定計畫，請先到面板確認。"
        await self.send(
            user,
            f"即將{action}：{self.clock(job['due_at'])}",
            f"時間到會自動{action}。如果這次不該打卡，請先跳過。",
            "remind",
            skip_job=job["id"],
            private_note=note,
        )

    async def result(self, user: dict, job: dict) -> None:
        if job["status"] in ("success", "already") and not user["notify_success"]:
            return
        # The button was pressed but the outcome is unknown: calling it a failure invites a second punch.
        unsure = job["code"] in ("unverified", "restart", "internal")
        guidance = "請先到人事系統核對，勿重複送出。" if unsure else "請到面板查看紀錄。"
        details = [job["message"]]
        if job["resolved_project"]:
            details.insert(0, f"使用計畫：{job['resolved_project']}")
        await self.send(
            user,
            f"{ACTIONS[job['action']]}{'無法確認' if unsure else STATUS_NAMES[job['status']]}",
            f"排定時間：{self.clock(job['due_at'])}\n{guidance}",
            "unsure" if unsure else job["status"],
            private_note="\n".join(details),
        )
