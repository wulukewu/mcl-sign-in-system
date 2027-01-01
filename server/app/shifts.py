"""Apply a whole set of shift changes and its resulting jobs in one transaction."""

from datetime import date as Date
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StringConstraints, model_validator

from .attendance import attendance
from .db import Database, now
from .dependencies import Clock, User, fail, owned
from .projects import ProjectError, cached_projects, resolve_project

router = APIRouter()
ShiftId = Annotated[int, Field(gt=0, le=2**63 - 1)]
Project = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Content = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
MAX_BATCH = 100


class Shift(BaseModel):
    weekday: int | None = Field(None, ge=0, le=6)
    date: Date | None = None
    start: Clock | None = None
    end: Clock | None = None
    project: Project | None = None
    content: Content | None = None

    def values(self, original: dict | None, projects: list[str], today: str) -> dict:
        fields = self.model_fields_set
        values = self.model_dump(mode="json", exclude={"id", "expected"})
        if original:
            if not fields - {"id", "expected"}:
                fail(422, "請選擇要調整的欄位")
            # Missing means preserve, while explicit null restores the account default.
            for key in ("start", "end", "project", "content"):
                if key not in fields:
                    values[key] = original[key]
            if fields.isdisjoint({"weekday", "date"}):
                values.update(weekday=original["weekday"], date=original["date"])
        if (values["weekday"] is None) == (values["date"] is None):
            fail(422, "請選每週固定或單一日期")
        if values["date"] and values["date"] < today:
            fail(422, "日期已經過了")
        if not values["start"] or not values["end"] or values["start"] >= values["end"]:
            fail(422, "簽退時間必須晚於簽到，同一班不能跨日")
        if self.project is not None and (not original or self.project != original["project"]):
            try:
                name = resolve_project(projects, "exact", self.project)
            except ProjectError as exc:
                fail(422, exc.message)
            if len(name) > 500:
                fail(422, "計畫名稱最多 500 字")
            values["project"] = name
        return values


class BatchItem(Shift, extra="forbid"):
    id: ShiftId | None = Field(None, strict=True)
    expected: Shift | None = None


class Batch(BaseModel):
    shifts: list[BatchItem] = Field(min_length=1, max_length=MAX_BATCH)

    @model_validator(mode="after")
    def distinct_ids(self):
        ids = [item.id for item in self.shifts if item.id is not None]
        if len(ids) != len(set(ids)):
            raise ValueError("同一班次只能調整一次")
        return self


class DeleteShift(BaseModel):
    expected: Shift | None = None


def _check_original(expected: Shift | None, row: dict) -> None:
    if expected and any(row[k] != v for k, v in expected.model_dump(mode="json").items()):
        fail(409, "班次已在其他分頁或裝置變更，請關閉視窗，重新核對班表後再操作")


def _weekday(shift: dict) -> int:
    return Date.fromisoformat(shift["date"]).weekday() if shift["date"] else shift["weekday"]


def _label(shift: dict) -> str:
    day = shift["date"] or "每週" + "一二三四五六日"[shift["weekday"]]
    return f"{day} {shift['start']}–{shift['end']}"


def _check_overlap(shift: dict, others: list[dict]) -> None:
    for other in others:
        if shift["date"] and other["date"] and shift["date"] != other["date"]:
            continue
        if (
            shift["start"] < other["end"] and other["start"] < shift["end"]
            and _weekday(shift) == _weekday(other)
        ):
            fail(409, f"{_label(shift)} 和{_label(other)} 重疊，請調整時段")


def _open_jobs(state, user_id: int, day: Date) -> list[dict]:
    # Share the scheduler's pairing rules: a manual sign-out for the same
    # project may already have closed a scheduled sign-in.
    _, opened = attendance(state.db, user_id, day, day + timedelta(days=1), state.config.tz)
    # Without a completion time there is no way to pair a sign-in reliably;
    # keep its sign-out protected until the end of the day.
    unsettled = state.db.all(
        "SELECT shift_id, date, action FROM jobs WHERE user_id = ? AND shift_id IS NOT NULL"
        " AND (status = 'running' OR (date = ? AND action = 'signin'"
        " AND status IN ('success', 'already') AND finished_at IS NULL))",
        user_id, day.isoformat(),
    )
    return [j for j in opened if j["shift_id"] is not None] + unsettled


def _pending_signout(db: Database, job: dict) -> bool:
    return db.one(
        "SELECT 1 FROM jobs WHERE shift_id = ? AND date = ? AND action = 'signout' AND status = 'pending'",
        job["shift_id"], job["date"],
    ) is not None


def _protect(scheduler, job: dict, original: dict, updated: dict | None) -> None:
    label = _label(original)
    if job["action"] == "signout":
        fail(409, f"{label} 正在簽退，請稍後再調整")
    if not updated or any(updated[k] != original[k] for k in ("date", "weekday", "start")):
        fail(409, f"{label} 已簽到或正在打卡，請等簽退後再刪除或移動班次")
    day = Date.fromisoformat(job["date"])
    if updated["end"] != original["end"] and scheduler.epoch(day, updated["end"]) <= now():
        fail(409, f"{label} 已簽到或正在打卡，請選擇還沒到的簽退時間")
    if updated["end"] != original["end"] and scheduler.db.one(
        "SELECT 1 FROM jobs WHERE shift_id = ? AND date = ? AND action = 'signout'"
        " AND status NOT IN ('pending', 'skipped')", job["shift_id"], job["date"],
    ):
        fail(409, f"{label} 的簽退已處理或錯過，改時間不會重新打卡。請先到人事系統核對")


def _apply(request: Request, user: dict, changes: list[tuple[int | None, Shift | DeleteShift]]):
    state = request.app.state
    db, user_id = state.db, user["id"]
    with db.transaction(), state.scheduler.editing_rules(user):
        day = state.scheduler.today()
        today = day.isoformat()
        originals = {sid: owned(request, "shifts", sid, user) for sid, _ in changes if sid is not None}
        for sid, body in changes:
            if sid is not None and isinstance(body, (BatchItem, DeleteShift)):
                _check_original(body.expected, originals[sid])
        projects = cached_projects(user) or []
        staged = [
            (sid, body.values(originals.get(sid), projects, today) if isinstance(body, Shift) else None)
            for sid, body in changes
        ]
        # Remove all old versions before checking any replacements: two shifts
        # may exchange times without ever overlapping in the final schedule.
        existing = db.all(
            "SELECT * FROM shifts WHERE user_id = ? AND (date IS NULL OR date >= ?)", user_id, today
        )
        others = [s for s in existing if s["id"] not in originals]
        for _, values in staged:
            if values is not None:
                _check_overlap(values, others)
                others.append(values)

        open_jobs = _open_jobs(state, user_id, day)
        pending = [job for job in open_jobs if _pending_signout(db, job)]
        edits = {sid: values for sid, values in staged if sid is not None}
        for job in open_jobs:
            sid = job["shift_id"]
            if sid in edits:
                _protect(state.scheduler, job, originals[sid], edits[sid])

        for sid, values in staged:
            if not values:
                continue
            original = originals.get(sid)
            if original and today in (original["date"], values["date"]) and not any(
                job["shift_id"] == sid for job in open_jobs
            ) and db.one(
                "SELECT 1 FROM jobs WHERE shift_id = ? AND date = ? AND action = 'signin'"
                " AND status NOT IN ('pending', 'running', 'skipped')", sid, today,
            ):
                fail(409, "這一班今天已執行或結束，無法重新排程。若要再上班，請新增另一班")
            if values["date"] == today and (
                not original or original["date"] != today or values["start"] != original["start"]
            ) and state.scheduler.epoch(day, values["start"]) <= now():
                fail(422, "單次班的開始時間已到，請選擇未來的時間。已上班請先核對紀錄，再手動簽到")

        for sid, values in staged:
            if values is None:
                db.run("DELETE FROM shifts WHERE id = ?", sid)
            elif sid is not None:
                db.update("shifts", sid, **values)
            else:
                db.run(
                    "INSERT INTO shifts (user_id, weekday, date, start, end, project, content)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    user_id, values["weekday"], values["date"], values["start"], values["end"],
                    values["project"], values["content"],
                )
        state.scheduler.rebuild(user_id)
        # Replanning affects even untouched shifts.
        if any(not _pending_signout(db, job) for job in pending):
            fail(409, "有班次正在等待簽退，請在簽退完成後再調整班表")
    return {"ok": True}


@router.post("/shifts/batch")
async def batch_shifts(body: Batch, user: User, request: Request):
    return _apply(request, user, [(item.id, item) for item in body.shifts])


@router.post("/shifts")
async def add_shift(body: Shift, user: User, request: Request):
    return _apply(request, user, [(None, body)])


@router.put("/shifts/{shift_id}")
async def edit_shift(shift_id: ShiftId, body: Shift, user: User, request: Request):
    return _apply(request, user, [(shift_id, body)])


@router.delete("/shifts/{shift_id}")
async def delete_shift(shift_id: ShiftId, user: User, request: Request, body: DeleteShift | None = None):
    return _apply(request, user, [(shift_id, body or DeleteShift())])
