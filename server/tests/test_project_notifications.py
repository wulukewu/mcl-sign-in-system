from unittest.mock import AsyncMock

import httpx

from app.db import Database
from app.notify import Notifier
from app.security import Vault


async def test_private_project_details_are_not_added_to_channel_messages(config, monkeypatch):
    db, vault = Database(":memory:"), Vault(config.secret_key)
    db.run(
        "INSERT INTO users (username, password_hash, created_at, discord_id, webhook_blob, project_mode,"
        " projects_at, projects_json) VALUES ('member', '', 0, '123', ?, 'auto', 10, ?)",
        vault.seal("https://discord.com/api/webhooks/1/unused"), '["個人計畫"]',
    )
    db.run(
        "INSERT INTO jobs (user_id, date, action, due_at, status)"
        " VALUES (1, '2026-12-29', 'signin', 123, 'pending')"
    )
    channel = []

    async def post(client, url, *, json):
        channel.append(json)
        return httpx.Response(204, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    notifier = Notifier(config, db, vault)
    notifier.bot = AsyncMock()
    notifier.bot.direct_message.return_value = None
    user = db.user(1)
    job = db.one("SELECT * FROM jobs")
    await notifier.remind(user, job)
    await notifier.result(user, {
        **job, "status": "failed", "code": "unverified", "resolved_project": "個人計畫", "message": "校方私人訊息",
    })
    dms = notifier.bot.direct_message.await_args_list
    assert len(channel) == len(dms) == 2
    assert "預計使用：個人計畫" in dms[0].args[1]["description"] and dms[0].args[2] == job["id"]
    assert "使用計畫：個人計畫" in dms[1].args[1]["description"]
    assert "校方私人訊息" in dms[1].args[1]["description"]
    assert "個人計畫" not in str(channel) and "校方私人訊息" not in str(channel)
    assert "無法確認" in str(channel) and "勿重複送出" in str(channel)

    async def change_owner(client, url, *, json):
        db.update("users", user["id"], discord_id=None)
        db.run("INSERT INTO users (username, password_hash, created_at, discord_id) VALUES ('other', '', 0, '123')")
        return httpx.Response(204, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", change_owner)
    await notifier.remind(user, job)
    assert notifier.bot.direct_message.await_count == 2
