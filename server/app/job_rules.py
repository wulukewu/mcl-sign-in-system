"""Resolve the same rule for the scheduler, panel and notifications.

Cached project names can preview a punch, never authorize one.
"""

from .attendance import DONE
from .db import Database
from .projects import ProjectError, ProjectMode, cached_projects, project_key, resolve_project


def locked_rule(signin: dict) -> dict:
    """Neither an old keyword nor today's defaults prove where a punch was made."""
    if project_key(signin["resolved_project"] or ""):
        return dict(project_mode="exact", project=signin["resolved_project"], content=signin["content"])
    return dict(project_mode=None, project=None, content=None)


def effective_rule(job: dict, user: dict, shift: dict | None, signin: dict | None) -> dict:
    if signin:
        if signin["status"] in DONE or signin["resolved_project"]:
            return locked_rule(signin)
        if not job["project_mode"] and signin["project_mode"] and signin["status"] != "skipped":
            job = signin
    # 跳過的歷史保存當時設定，預覽恢復時則依最新班表。
    if job["project_mode"] and job["status"] != "skipped":
        return {k: job[k] for k in ("project_mode", "project", "content")}
    project = shift and shift["project"]
    return dict(
        project_mode="exact" if project else user["project_mode"],
        project=project or user["project"],
        content=(shift and shift["content"]) or user["content"],
    )


def project_preview(
    names: list[str] | None, mode: ProjectMode, project: str
) -> tuple[str | None, str | None]:
    if names is None:
        return None, None
    try:
        return resolve_project(names, mode, project), None
    except ProjectError as exc:
        return None, exc.message


def upcoming_jobs(db: Database, user: dict, today: str, current: int) -> list[dict]:
    rows = db.all(
        """
        SELECT j.*, s.project AS shift_project, s.content AS shift_content
        FROM jobs j
        LEFT JOIN shifts s ON s.id = j.shift_id AND s.user_id = j.user_id
        WHERE j.user_id = ? AND j.date >= ? AND j.action IN ('signin', 'signout')
            AND (j.status IN ('pending', 'running') OR (j.status = 'skipped' AND j.due_at > ?))
        ORDER BY j.due_at, j.action = 'signin', j.id
        """,
        user["id"], today, current,
    )
    if not rows:
        return []
    signins = {
        (row["shift_id"], row["date"]): row for row in db.all(
            "SELECT shift_id, date, status, project, project_mode, content, resolved_project FROM jobs"
            " WHERE user_id = ? AND date >= ? AND shift_id IS NOT NULL AND action = 'signin'"
            " AND (project_mode IS NOT NULL OR status IN ('success', 'already'))",
            user["id"], today,
        )
    }
    names = cached_projects(user)
    for job in rows:
        shift = {"project": job.pop("shift_project"), "content": job.pop("shift_content")}
        signin = signins.get((job["shift_id"], job["date"])) if job["action"] == "signout" else None
        job.update(effective_rule(job, user, shift, signin))
        if not job["project_mode"]:
            job.update(project_preview=None, project_error="簽到時未記錄計畫，請自行到人事系統核對並簽退")
            continue
        job["project_preview"], job["project_error"] = project_preview(
            names, job["project_mode"], job["project"]
        )
    return rows
