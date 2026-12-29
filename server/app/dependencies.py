"""Shared HTTP dependencies for the panel and schedule routers."""

from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Request
from pydantic import Field

from . import security

COOKIE = "mcl_session"
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


def fail(status: int, message: str):
    raise HTTPException(status, message)


async def current_user(request: Request, mcl_session: Annotated[str | None, Cookie()] = None) -> dict:
    user = security.session_user(request.app.state.db, mcl_session)
    if not user:
        fail(401, "請先登入")
    return user


User = Annotated[dict, Depends(current_user)]


async def current_admin(user: User) -> dict:
    if not user["is_admin"]:
        fail(403, "只有管理員可以使用")
    return user


Admin = Annotated[dict, Depends(current_admin)]


def owned(request: Request, table: str, row_id: int, user: dict) -> dict:
    row = request.app.state.db.one(f"SELECT * FROM {table} WHERE id = ? AND user_id = ?", row_id, user["id"])
    return row or fail(404, "找不到這筆資料")
