"""The shared Discord bot: account binding, direct messages and the skip button."""

import logging
import re
from datetime import datetime

import discord
from discord import app_commands

from .db import Database, now
from .notify import ACTIONS, STATUS_NAMES
from .scheduler import Scheduler

log = logging.getLogger("bot")


def bind(db: Database, code: str, discord_id: int, name: str) -> str:
    row = db.one("SELECT * FROM bind_codes WHERE code = ? AND expires_at > ?", code.strip().upper(), now())
    if not row:
        return "綁定碼不正確或已過期，請到面板重新產生。"
    db.run("UPDATE users SET discord_id = NULL, discord_name = NULL WHERE discord_id = ?", str(discord_id))
    db.update("users", row["user_id"], discord_id=str(discord_id), discord_name=name, notify_error=None)
    db.run("DELETE FROM bind_codes WHERE code = ?", row["code"])
    return "綁定完成，之後的打卡通知會私訊給你。"


def skip_from_discord(scheduler: Scheduler, job_id: int, discord_id: int) -> str:
    user = scheduler.db.one("SELECT id FROM users WHERE discord_id = ?", str(discord_id))
    if not user:
        return "這個 Discord 帳號沒有綁定。"
    job = scheduler.skip(job_id, user["id"])
    if not job:
        return "這次打卡已經執行或已經處理過，沒有變更。"
    extra = "，同一班的簽退也會跳過" if job["action"] == "signin" and job["shift_id"] else ""
    return f"已跳過這次{ACTIONS[job['action']]}{extra}。"


def today_summary(scheduler: Scheduler, discord_id: int) -> str:
    user = scheduler.db.one("SELECT id FROM users WHERE discord_id = ?", str(discord_id))
    if not user:
        return "這個 Discord 帳號沒有綁定，請先用 /bind。"
    jobs = scheduler.db.all(
        "SELECT * FROM jobs WHERE user_id = ? AND date = ? AND action <> 'check' ORDER BY due_at",
        user["id"], scheduler.today().isoformat(),
    )  # fmt: skip
    names = {**STATUS_NAMES, "pending": "等待中", "running": "執行中"}
    lines = [
        f"{datetime.fromtimestamp(j['due_at'], scheduler.config.tz):%H:%M} "
        f"{ACTIONS[j['action']]}：{names[j['status']]}"
        for j in jobs
    ]
    return "\n".join(lines) or "今天沒有排定的打卡。"


class SkipButton(discord.ui.DynamicItem[discord.ui.Button], template=r"skip:(?P<job>\d+)"):
    """The job id is in the button itself, so old messages still work after a restart."""

    def __init__(self, job_id: int):
        self.job_id = job_id
        super().__init__(
            discord.ui.Button(
                label="這次跳過", style=discord.ButtonStyle.secondary, custom_id=f"skip:{job_id}"
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match: re.Match[str]):
        return cls(int(match["job"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        text = skip_from_discord(interaction.client.scheduler, self.job_id, interaction.user.id)
        await interaction.response.send_message(text, ephemeral=True)


class Bot(discord.Client):
    def __init__(self, scheduler: Scheduler):
        super().__init__(intents=discord.Intents.default(), allowed_mentions=discord.AllowedMentions.none())
        self.scheduler = scheduler
        self.tree = app_commands.CommandTree(self)

        @self.tree.command(name="bind", description="綁定打卡系統帳號")
        @app_commands.describe(code="面板上產生的綁定碼")
        async def bind_command(interaction: discord.Interaction, code: str):
            text = bind(scheduler.db, code, interaction.user.id, interaction.user.name)
            await interaction.response.send_message(text, ephemeral=True)

        @self.tree.command(name="today", description="查看今天的打卡")
        async def today_command(interaction: discord.Interaction):
            await interaction.response.send_message(
                today_summary(scheduler, interaction.user.id), ephemeral=True
            )

    async def setup_hook(self) -> None:
        self.add_dynamic_items(SkipButton)
        await self.tree.sync()

    async def on_ready(self) -> None:
        log.info("Discord bot connected as %s", self.user)

    async def direct_message(self, discord_id: int, embed: dict, skip_job: int | None) -> str | None:
        """Returns an error text, or None when delivered."""
        if not self.is_ready():
            return "Discord bot 還沒連上"
        view = None
        if skip_job:
            view = discord.ui.View(timeout=None)
            view.add_item(SkipButton(skip_job))
        try:
            user = self.get_user(discord_id) or await self.fetch_user(discord_id)
            await user.send(embed=discord.Embed.from_dict(embed), view=view)
        except discord.Forbidden:
            return "Discord 不允許私訊，請確認你和 bot 在同一個伺服器，並允許成員私訊"
        except (discord.HTTPException, OSError) as exc:
            return f"Discord 私訊送不出去（{type(exc).__name__}）"
        return None
