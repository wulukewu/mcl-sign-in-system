"""管理面板只回傳帳號摘要和固定代碼，不回傳校方資料或原始錯誤。"""

from collections import defaultdict
from datetime import datetime

from .db import now
from .projects import ProjectError, cached_projects, resolve_project

PUBLIC_FIELDS = (
    "id", "username", "is_admin", "disabled", "enabled", "created_at",
    "cred_mode", "cred_broken", "notify_broken", "last_success",
)
HELP_WINDOW = 7 * 86400
LOGIN_FAILURES = (
    "no_credentials", "credentials", "bad_credentials", "cookie_expired", "otp_required", "otp_rejected",
)


def _matches(names: list[str], mode: str, project: str) -> bool:
    try:
        resolve_project(names, mode, project)
    except ProjectError:
        return False
    return True


def _last_issue(user: dict) -> str | None:
    if user["result"] == "missed":
        return "missed"
    if user["result"] == "failed":
        return "unverified" if user["code"] == "unverified" else "failed"
    return None


def _repaired(user: dict, names: list[str] | None, issues: list[str]) -> bool:
    # 舊清單不能推翻較新的失敗；重新讀到清單也不能證明打卡成功。
    if names is None or user["projects_at"] < user["finished_at"]:
        return False
    if user["code"] in ("project_not_found", "project_ambiguous"):
        return "rule" not in issues and "shift" not in issues
    return user["code"] in LOGIN_FAILURES and not user["cred_broken"]


def _status(user: dict, shifts: set[str | None], current: int) -> dict:
    issues = []
    status = {
        "schedule": "disabled",
        "pending": None,
        "issues": issues,
        "last_issue": None,
        "running": bool(user["running"]),
    }
    if user["disabled"]:
        return status

    if not user["enabled"]:
        status["schedule"] = "paused"
    else:
        status["schedule"] = "scheduled" if shifts else "unscheduled"
    names = cached_projects(user) if user["cred_mode"] else None
    if user["cred_broken"]:
        issues.append("login")
    elif not user["cred_mode"]:
        if status["schedule"] == "scheduled":
            issues.append("missing_login")
        else:
            status["pending"] = "setup"
    elif names is None:
        status["pending"] = "unread"

    if names is not None:
        if not _matches(names, user["project_mode"], user["project"]):
            issues.append("rule")
        if any(not _matches(names, "exact", project) for project in shifts if project is not None):
            issues.append("shift")
    if user["notify_broken"]:
        issues.append("notify")

    # 上次打卡仍是歷史事實，但已修正的設定或一週前的事件不再列入需協助。
    last = _last_issue(user)
    status["last_issue"] = last
    if last and user["finished_at"] >= current - HELP_WINDOW and not _repaired(user, names, issues):
        issues.append(last)
    return status


def member_status(state) -> list[dict]:
    current = now()
    local = datetime.fromtimestamp(current, state.config.tz)
    today = local.date().isoformat()
    shifts = defaultdict(set)
    for row in state.db.all(
        "SELECT DISTINCT user_id, project FROM shifts"
        " WHERE date IS NULL OR date > ? OR (date = ? AND end > ?)",
        today, today, local.strftime("%H:%M"),
    ):
        shifts[row["user_id"]].add(row["project"])

    users = state.db.all(
        """
        SELECT u.id, u.username, u.is_admin, u.disabled, u.enabled, u.created_at, u.cred_mode,
               u.cred_error IS NOT NULL AS cred_broken, u.notify_error IS NOT NULL AS notify_broken,
               (SELECT MAX(finished_at) FROM jobs WHERE user_id = u.id
                AND action IN ('signin', 'signout') AND status IN ('success', 'already')) AS last_success,
               EXISTS (SELECT 1 FROM jobs WHERE user_id = u.id AND status = 'running') AS running,
               u.project_mode, u.project, u.projects_json, u.projects_at,
               j.status AS result, j.code, j.finished_at
        FROM users u LEFT JOIN jobs j ON j.id = (
            SELECT id FROM jobs WHERE user_id = u.id AND action IN ('signin', 'signout')
            AND finished_at IS NOT NULL AND status IN ('failed', 'missed', 'success', 'already', 'capped')
            AND NOT (status = 'capped' AND action = 'signout')
            ORDER BY finished_at DESC, id DESC LIMIT 1
        )
        ORDER BY u.id
        """
    )
    members = []
    for user in users:
        member = {key: user[key] for key in PUBLIC_FIELDS}
        member["status"] = _status(user, shifts[user["id"]], current)
        members.append(member)
    return members
