"""Pair confirmed punches by local day and project, independently of today's settings."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .db import Database
from .projects import project_key

DONE = ("success", "already")


def attendance(
    db: Database, user_id: int, first: date, until: date, tz: ZoneInfo
) -> tuple[dict[str, int], list[dict]]:
    """Return completed intervals in [first, until) and sign-ins still open on the last day."""
    rows = db.all(
        "SELECT id, shift_id, date, action, status, code, finished_at, project_mode, project,"
        " content, resolved_project FROM jobs"
        " WHERE user_id = ? AND date >= ? AND date < ? AND finished_at IS NOT NULL"
        " AND action IN ('signin', 'signout') AND (status IN ('success', 'already')"
        " OR code IN ('not_signed_in', 'unverified', 'restart', 'internal'))"
        # Adjacent shifts can finish in the same second in reverse insertion order.
        " ORDER BY date, finished_at, due_at, CASE WHEN shift_id IS NOT NULL AND action = 'signout'"
        " THEN 0 ELSE 1 END, id",
        user_id, first.isoformat(), until.isoformat(),
    )  # fmt: skip
    labels: dict[str, str] = {}
    totals: dict[str, int] = {}
    opened: dict[str, dict] = {}
    day = None
    for row in rows:
        local_day = datetime.fromtimestamp(row["finished_at"], tz).date()
        if day != (row["date"], local_day):
            opened.clear()
            day = (row["date"], local_day)

        key = project_key(row["resolved_project"] or "")
        if not key and row["status"] not in DONE and row["project_mode"] == "exact":
            # Interrupted before the browser returned the selected name.
            key = project_key(row["project"] or "")

        if row["status"] not in DONE:
            opened.pop(key, None)
            continue

        if row["action"] == "signin":
            previous = opened.get(key)
            if previous and row["status"] == "already":
                # A manual recheck must not steal the scheduled sign-out.
                if row["shift_id"] is None:
                    continue
                row["finished_at"] = previous["finished_at"]
            opened[key] = row
            continue

        start = opened.pop(key, None)
        if start and row["shift_id"] in (None, start["shift_id"]):
            label = labels.setdefault(key, start["resolved_project"] or "")
            totals[label] = totals.get(label, 0) + row["finished_at"] - start["finished_at"]

    if not day or day[0] != (until - timedelta(days=1)).isoformat():
        opened.clear()
    return totals, list(opened.values())
