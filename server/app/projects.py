"""HumanSys project selection shared by the browser, API and scheduler."""

import json
from typing import Literal

ProjectMode = Literal["auto", "exact", "keyword", "first"]


class ProjectError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def project_key(name: str) -> str:
    return "".join(name.split())


def cached_projects(user: dict) -> list[str] | None:
    """None means unread or invalid; [] is an authoritative empty list at last refresh."""
    if user["projects_at"] is None:
        return None
    try:
        names = json.loads(user["projects_json"])
    except (TypeError, ValueError):
        return None
    if isinstance(names, list) and all(isinstance(name, str) for name in names):
        return names
    return None


def resolve_project(projects: list[str], mode: ProjectMode, project: str) -> str:
    """Return the original name of one identifiable row. Never deduplicate names."""
    names = [name for name in projects if project_key(name)]
    if not names:
        raise ProjectError("project_not_found", "人事系統目前沒有可打卡的計畫")

    if mode == "first":
        # The first row must still be distinguishable on a subsequent visit.
        mode, project = "exact", names[0]

    key = project_key(project)
    if mode == "auto":
        matches = names
    elif mode == "exact":
        matches = [name for name in names if project_key(name) == key]
    elif mode == "keyword" and key:
        matches = [name for name in names if key in project_key(name)]
    else:
        matches = []

    if not matches:
        raise ProjectError("project_not_found", "找不到符合設定的計畫，請重新選擇計畫")
    if len(matches) > 1:
        if len({project_key(name) for name in matches}) == 1:
            raise ProjectError("project_ambiguous", "人事系統有同名計畫，無法區分，請到人事系統確認")
        raise ProjectError("project_ambiguous", "有多個計畫符合條件，請指定完整計畫名稱")
    return matches[0]
