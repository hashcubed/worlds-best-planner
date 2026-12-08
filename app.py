#!/usr/bin/env python3
"""Small self-hosted task list and month planner. Standard library only."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DB_PATH = Path(os.environ.get("PLANNER_DB_PATH", str(ROOT / "data" / "planner.db")))
MAX_BODY = 128 * 1024
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TASK_PATH_RE = re.compile(r"^/api/tasks/(\d+)(?:/(complete))?$")
PROJECT_PATH_RE = re.compile(r"^/api/projects/(\d+)$")
PROJECT_CARDS_PATH_RE = re.compile(r"^/api/projects/(\d+)/cards$")
PROJECT_CARD_PATH_RE = re.compile(r"^/api/project-cards/(\d+)$")
DUMP_TASK_PATH_RE = re.compile(r"^/api/dump/(\d+)$")
DEFAULT_TIME_ZONE = "Etc/GMT"


class APIError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_date(value, field: str, required: bool = False):
    if value in (None, ""):
        if required:
            raise APIError(400, f"{field} is required")
        return None
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        raise APIError(400, f"{field} must be a date in YYYY-MM-DD format")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise APIError(400, f"{field} is not a valid date")
    return value


def intensity_value(value) -> int:
    """Return an integer revision intensity from 1 (low) to 10 (high).

    Accept legacy labels so databases created by v0.1 remain compatible.
    """
    legacy = {"low": 1, "medium": 5, "high": 10}
    if isinstance(value, str) and value in legacy:
        return legacy[value]
    if isinstance(value, bool) or not (type(value) is int or (isinstance(value, str) and value.isdigit())):
        raise APIError(400, "Revision intensity must be between 1 and 10")
    try:
        level = int(value)
    except (TypeError, ValueError):
        raise APIError(400, "Revision intensity must be between 1 and 10")
    if not 1 <= level <= 10:
        raise APIError(400, "Revision intensity must be between 1 and 10")
    return level


def distribution_value(value) -> int:
    """Static (0) evenly spaces sessions; dynamic (10) clusters toward deadline."""
    if value in (None, ""):
        return 0
    if isinstance(value, bool) or not (type(value) is int or (isinstance(value, str) and value.isdigit())):
        raise APIError(400, "Schedule distribution must be between 0 and 10")
    level = int(value)
    if not 0 <= level <= 10:
        raise APIError(400, "Schedule distribution must be between 0 and 10")
    return level


def _fit_unique_indices(desired: list[int], available: int) -> list[int]:
    """Keep rounded positions ordered and distinct when a gradient packs dates together."""
    count = len(desired)
    result = []
    previous = -1
    for index, value in enumerate(desired):
        minimum = previous + 1
        maximum = available - (count - index)
        selected = min(maximum, max(minimum, int(value)))
        result.append(selected)
        previous = selected
    return result


def revision_session_dates(start_iso: str, end_iso: str, intensity, distribution=0) -> list[str]:
    """Return study-session dates before the deadline.

    Intensity controls the number of sessions. Distribution controls their
    placement: 0 uses the original even spacing; 10 pushes more sessions into
    the final days. The deadline itself is kept for the goal event.
    """
    start = date.fromisoformat(start_iso)
    end = date.fromisoformat(end_iso)
    available = (end - start).days
    if available <= 0:
        return []
    level = intensity_value(intensity)
    spread = distribution_value(distribution)
    if available == 1:
        count = 1
    elif available == 2:
        count = 2
    else:
        count = 2 + int(((level - 1) * (available - 2) / 9) + 0.5)
        count = min(available, count)

    if count == 1:
        indices = [0]
    else:
        evenly_spaced = [int((i * (available - 1) / (count - 1)) + 0.5) for i in range(count)]
        if spread == 0 or count == available:
            indices = evenly_spaced
        else:
            curve = 1.0 + 2.5 * (spread / 10.0)
            packed_late = [int((1 - (1 - ((i + 1) / (count + 1))) ** curve) * (available - 1) + 0.5)
                           for i in range(count)]
            blend = spread / 10.0
            blended = [int(evenly_spaced[i] * (1 - blend) + packed_late[i] * blend + 0.5)
                       for i in range(count)]
            indices = _fit_unique_indices(blended, available)
    return [(start + timedelta(days=i)).isoformat() for i in indices]


def validate_payload(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise APIError(400, "Expected a JSON object")
    title = payload.get("title")
    if not isinstance(title, str):
        raise APIError(400, "Task name is required")
    title = title.strip()
    if not title:
        raise APIError(400, "Task name is required")
    if len(title) > 120:
        raise APIError(400, "Task name must be 120 characters or fewer")

    kind = payload.get("kind", "simple")
    if kind not in {"simple", "recurring", "revision"}:
        raise APIError(400, "Task type must be simple, recurring, or revision")

    result = {
        "title": title,
        "kind": kind,
        "due_date": None,
        "start_date": None,
        "end_date": None,
        "recurrence": None,
        "weekdays": [],
        "every_n_days": None,
        "intensity": None,
        "distribution": 0,
        "show_in_todo": True,
        "revision_session_title": None,
    }

    if kind == "simple":
        result["due_date"] = parse_date(payload.get("due_date"), "Due date")
        show_in_todo = payload.get("show_in_todo", True)
        if type(show_in_todo) is not bool:
            raise APIError(400, "The to-do list option must be true or false")
        result["show_in_todo"] = show_in_todo
    elif kind == "recurring":
        result["start_date"] = parse_date(payload.get("start_date"), "Start date", required=True)
        result["end_date"] = parse_date(payload.get("end_date"), "End date")
        if result["end_date"] and result["end_date"] < result["start_date"]:
            raise APIError(400, "End date must be on or after the start date")
        recurrence = payload.get("recurrence", "daily")
        if recurrence not in {"daily", "weekly", "custom"}:
            raise APIError(400, "Repeat pattern must be daily, weekly, or custom")
        result["recurrence"] = recurrence
        if recurrence == "weekly":
            weekdays = payload.get("weekdays", [])
            if not isinstance(weekdays, list) or any(type(d) is not int or d < 0 or d > 6 for d in weekdays):
                raise APIError(400, "Weekly repeat days must be a list of weekdays from 0 to 6")
            weekdays = sorted(set(weekdays))
            if not weekdays:
                parsed = date.fromisoformat(result["start_date"])
                weekdays = [(parsed.weekday() + 1) % 7]
            result["weekdays"] = weekdays
        if recurrence == "custom":
            try:
                every_n_days = int(payload.get("every_n_days", 2))
            except (ValueError, TypeError):
                raise APIError(400, "Custom interval must be a whole number")
            if not 1 <= every_n_days <= 365:
                raise APIError(400, "Custom interval must be between 1 and 365 days")
            result["every_n_days"] = every_n_days
    else:
        result["start_date"] = parse_date(payload.get("start_date"), "Start date", required=True)
        result["end_date"] = parse_date(payload.get("end_date"), "Deadline", required=True)
        if result["end_date"] < result["start_date"]:
            raise APIError(400, "Deadline must be on or after the start date")
        result["intensity"] = intensity_value(payload.get("intensity", 5))
        result["distribution"] = distribution_value(payload.get("distribution", 0))
        session_title = payload.get("revision_session_title")
        if session_title not in (None, ""):
            if not isinstance(session_title, str):
                raise APIError(400, "Custom revision session text must be text")
            session_title = session_title.strip()
            if not session_title:
                raise APIError(400, "Enter custom revision session text")
            if len(session_title) > 120:
                raise APIError(400, "Custom revision session text must be 120 characters or fewer")
        result["revision_session_title"] = session_title or None
    return result


def get_db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 15000")
    return connection


@contextmanager
def db_connection():
    connection = get_db()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db() -> None:
    with db_connection() as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 120),
                kind TEXT NOT NULL CHECK(kind IN ('simple', 'recurring', 'revision')),
                due_date TEXT,
                start_date TEXT,
                end_date TEXT,
                recurrence TEXT,
                weekdays TEXT NOT NULL DEFAULT '[]',
                every_n_days INTEGER,
                intensity TEXT,
                distribution INTEGER NOT NULL DEFAULT 0 CHECK(distribution BETWEEN 0 AND 10),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS completed_occurrences (
                task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                occurrence_date TEXT NOT NULL,
                completed_at TEXT NOT NULL,
                PRIMARY KEY(task_id, occurrence_date)
            );
            CREATE TABLE IF NOT EXISTS skipped_occurrences (
                task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                occurrence_date TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY(task_id, occurrence_date)
            );
            CREATE INDEX IF NOT EXISTS idx_tasks_due_date ON tasks(due_date);
            CREATE INDEX IF NOT EXISTS idx_tasks_kind ON tasks(kind);
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 120),
                due_date TEXT,
                source_task_id INTEGER UNIQUE REFERENCES tasks(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS project_cards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 160),
                status TEXT NOT NULL DEFAULT 'todo' CHECK(status IN ('todo', 'done')),
                position INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS dump_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 120),
                bucket TEXT NOT NULL CHECK(bucket IN ('today', 'tomorrow', 'overflow')),
                completed INTEGER NOT NULL DEFAULT 0 CHECK(completed IN (0, 1)),
                created_day TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS planner_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_project_cards_project_status ON project_cards(project_id, status, position, id);
            CREATE INDEX IF NOT EXISTS idx_dump_tasks_bucket ON dump_tasks(bucket, created_at, id);
            """
        )
        # Upgrade existing planner databases in place; all newly-added task fields
        # have defaults that preserve the visibility and behaviour of old records.
        task_columns = {row["name"] for row in db.execute("PRAGMA table_info(tasks)").fetchall()}
        if "distribution" not in task_columns:
            db.execute("ALTER TABLE tasks ADD COLUMN distribution INTEGER NOT NULL DEFAULT 0")
        if "show_in_todo" not in task_columns:
            db.execute("ALTER TABLE tasks ADD COLUMN show_in_todo INTEGER NOT NULL DEFAULT 1")
        if "revision_session_title" not in task_columns:
            db.execute("ALTER TABLE tasks ADD COLUMN revision_session_title TEXT")
        # Revision tasks created by earlier releases also receive their own project board.
        db.execute(
            """INSERT INTO projects (title, due_date, source_task_id, created_at, updated_at)
               SELECT t.title, t.end_date, t.id, t.created_at, t.created_at
               FROM tasks t WHERE t.kind='revision' AND NOT EXISTS
               (SELECT 1 FROM projects p WHERE p.source_task_id=t.id)"""
        )


def task_row_to_dict(row: sqlite3.Row) -> dict:
    item = dict(row)
    try:
        item["weekdays"] = json.loads(item.get("weekdays") or "[]")
    except (ValueError, TypeError):
        item["weekdays"] = []
    item["show_in_todo"] = bool(item.get("show_in_todo", 1))
    return item


def list_tasks() -> list[dict]:
    with db_connection() as db:
        rows = db.execute(
            "SELECT * FROM tasks ORDER BY "
            "CASE WHEN kind='simple' THEN 0 ELSE 1 END, "
            "CASE WHEN due_date IS NULL THEN 1 ELSE 0 END, due_date, created_at, id"
        ).fetchall()
        return [task_row_to_dict(row) for row in rows]


def _ensure_revision_project(db: sqlite3.Connection, task_id: int, title: str, end_date: str | None):
    now = utc_now()
    project = db.execute("SELECT id FROM projects WHERE source_task_id=?", (task_id,)).fetchone()
    if project:
        db.execute("UPDATE projects SET title=?, due_date=?, updated_at=? WHERE id=?",
                   (title, end_date, now, project["id"]))
    else:
        db.execute("INSERT INTO projects (title, due_date, source_task_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                   (title, end_date, task_id, now, now))


def create_task(payload: dict) -> dict:
    data = validate_payload(payload)
    with db_connection() as db:
        cursor = db.execute(
            """INSERT INTO tasks
               (title, kind, due_date, start_date, end_date, recurrence, weekdays,
                every_n_days, intensity, distribution, show_in_todo, revision_session_title, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (data["title"], data["kind"], data["due_date"], data["start_date"], data["end_date"],
             data["recurrence"], json.dumps(data["weekdays"]), data["every_n_days"],
             data["intensity"], data["distribution"], int(data["show_in_todo"]),
             data["revision_session_title"], utc_now()),
        )
        task_id = cursor.lastrowid
        if data["kind"] == "revision":
            _ensure_revision_project(db, task_id, data["title"], data["end_date"])
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return task_row_to_dict(row)


def update_task(task_id: int, payload: dict) -> dict:
    data = validate_payload(payload)
    with db_connection() as db:
        existing = db.execute("SELECT id, kind FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not existing:
            raise APIError(404, "Task not found")
        db.execute(
            """UPDATE tasks SET title=?, kind=?, due_date=?, start_date=?, end_date=?,
               recurrence=?, weekdays=?, every_n_days=?, intensity=?, distribution=?,
               show_in_todo=?, revision_session_title=? WHERE id=?""",
            (data["title"], data["kind"], data["due_date"], data["start_date"], data["end_date"],
             data["recurrence"], json.dumps(data["weekdays"]), data["every_n_days"],
             data["intensity"], data["distribution"], int(data["show_in_todo"]),
             data["revision_session_title"], task_id),
        )
        # Completion marks relate to the previous schedule; don't apply them to an edited plan.
        db.execute("DELETE FROM completed_occurrences WHERE task_id=?", (task_id,))
        db.execute("DELETE FROM skipped_occurrences WHERE task_id=?", (task_id,))
        if data["kind"] == "revision":
            linked_project = db.execute("SELECT id FROM projects WHERE source_task_id=?", (task_id,)).fetchone()
            # Updating a revision plan keeps an existing linked board in sync,
            # but does not resurrect a board that the user deliberately deleted.
            if linked_project or existing["kind"] != "revision":
                _ensure_revision_project(db, task_id, data["title"], data["end_date"])
        else:
            # Keep a formerly linked project and its Kanban cards, but make it independent.
            db.execute("UPDATE projects SET source_task_id=NULL, updated_at=? WHERE source_task_id=?",
                       (utc_now(), task_id))
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return task_row_to_dict(row)


def delete_task(task_id: int) -> None:
    with db_connection() as db:
        # A full revision-plan deletion also removes its linked project board.
        db.execute("DELETE FROM projects WHERE source_task_id=?", (task_id,))
        cursor = db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        if cursor.rowcount == 0:
            raise APIError(404, "Task not found")


def _occurrence_dates(task: dict, first: date, last: date) -> list[str]:
    """Return actual scheduled occurrences within an inclusive date range."""
    if last < first:
        return []
    result = []
    current = first
    while current <= last:
        due, _, _ = _is_occurrence(task, current)
        if due:
            result.append(current.isoformat())
        current += timedelta(days=1)
    return result


def delete_task_occurrences(task_id: int, scope: str, occurrence_date: str) -> dict:
    """Hide one or more occurrences, or fully delete the underlying schedule."""
    if scope not in {"this", "before", "after", "all"}:
        raise APIError(400, "Unknown deletion option")
    selected_iso = parse_date(occurrence_date, "event date", required=True)
    if scope == "all":
        delete_task(task_id)
        return {"deleted": True, "scope": "all"}

    with db_connection() as db:
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise APIError(404, "Task not found")
        task = task_row_to_dict(row)
        if task["kind"] == "simple":
            raise APIError(400, "One-off tasks must be deleted as a whole")
        selected = date.fromisoformat(selected_iso)
        is_due, _, _ = _is_occurrence(task, selected)
        if not is_due:
            raise APIError(400, "This date is not an event in the selected schedule")

        skipped: list[str] = []
        if scope == "this":
            skipped = [selected_iso]
        elif scope == "before":
            first = date.fromisoformat(task["start_date"])
            skipped = _occurrence_dates(task, first, selected - timedelta(days=1))
        elif scope == "after":
            if task["kind"] == "recurring" and not task.get("end_date"):
                # An open-ended repeat has no terminal occurrence to retain. Make
                # the selected event its final occurrence instead of inventing one.
                db.execute("UPDATE tasks SET end_date=? WHERE id=?", (selected_iso, task_id))
            else:
                terminal = date.fromisoformat(task["end_date"])
                if task["kind"] == "recurring":
                    # Keep the last real occurrence, which may be before end_date
                    # when a weekly/custom rule does not fall on the end date.
                    remaining = _occurrence_dates(task, selected + timedelta(days=1), terminal)
                    final_event = remaining[-1] if remaining else None
                else:
                    # Revision plans always have their main goal event on end_date.
                    final_event = task["end_date"] if terminal > selected else None
                end_for_skip = date.fromisoformat(final_event) - timedelta(days=1) if final_event else terminal
                skipped = _occurrence_dates(task, selected + timedelta(days=1), end_for_skip)

        for skipped_date in skipped:
            db.execute(
                "INSERT OR IGNORE INTO skipped_occurrences (task_id, occurrence_date, created_at) VALUES (?, ?, ?)",
                (task_id, skipped_date, utc_now()),
            )
        return {"deleted": False, "scope": scope, "skipped": len(skipped)}


def _is_occurrence(task: dict, day: date) -> tuple[bool, str, str]:
    """Return (is_due, display_title, event_kind) for one task on one day."""
    day_string = day.isoformat()
    kind = task["kind"]
    if kind == "simple":
        return (task.get("due_date") == day_string, task["title"], "task")
    if kind == "recurring":
        start = date.fromisoformat(task["start_date"])
        if day < start or (task.get("end_date") and day > date.fromisoformat(task["end_date"])):
            return (False, task["title"], "recurring")
        recurrence = task.get("recurrence")
        if recurrence == "daily":
            due = True
        elif recurrence == "weekly":
            weekdays = task.get("weekdays") or [(start.weekday() + 1) % 7]
            due = ((day.weekday() + 1) % 7) in weekdays
        elif recurrence == "custom":
            interval = int(task.get("every_n_days") or 2)
            due = (day - start).days % interval == 0
        else:
            due = False
        return (due, task["title"], "recurring")

    start = date.fromisoformat(task["start_date"])
    deadline = date.fromisoformat(task["end_date"])
    if day == deadline:
        return (True, task["title"], "revision-deadline")
    if day < start or day > deadline:
        return (False, f"work towards {task['title']}", "revision-session")
    sessions = set(revision_session_dates(task["start_date"], task["end_date"], task.get("intensity") or 5, task.get("distribution") or 0))
    due = day.isoformat() in sessions
    session_title = task.get("revision_session_title") or f"Revise for {task['title']}"
    return (due, session_title, "revision-session")


def get_calendar_events(month: str) -> list[dict]:
    if not isinstance(month, str) or not re.fullmatch(r"\d{4}-\d{2}", month):
        raise APIError(400, "month must be in YYYY-MM format")
    try:
        first = date.fromisoformat(month + "-01")
    except ValueError:
        raise APIError(400, "month is not valid")
    if first.month == 12:
        next_month = date(first.year + 1, 1, 1)
    else:
        next_month = date(first.year, first.month + 1, 1)
    last = next_month - timedelta(days=1)

    with db_connection() as db:
        rows = db.execute("SELECT * FROM tasks ORDER BY created_at, id").fetchall()
        tasks = [task_row_to_dict(row) for row in rows]
        completions = db.execute(
            "SELECT task_id, occurrence_date FROM completed_occurrences WHERE occurrence_date BETWEEN ? AND ?",
            (first.isoformat(), last.isoformat()),
        ).fetchall()
        skipped_rows = db.execute(
            "SELECT task_id, occurrence_date FROM skipped_occurrences WHERE occurrence_date BETWEEN ? AND ?",
            (first.isoformat(), last.isoformat()),
        ).fetchall()
    completed = {(row["task_id"], row["occurrence_date"]) for row in completions}
    skipped = {(row["task_id"], row["occurrence_date"]) for row in skipped_rows}

    events: list[dict] = []
    current = first
    while current <= last:
        for task in tasks:
            due, title, event_kind = _is_occurrence(task, current)
            if not due or (task["id"], current.isoformat()) in completed or (task["id"], current.isoformat()) in skipped:
                continue
            event = {
                "id": task["id"], "title": title, "date": current.isoformat(),
                "kind": task["kind"], "event_kind": event_kind,
            }
            events.append(event)
        current += timedelta(days=1)
    return events


def complete_occurrence(task_id: int, occurrence_date: str) -> dict:
    day_string = parse_date(occurrence_date, "date", required=True)
    with db_connection() as db:
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise APIError(404, "Task not found")
        task = task_row_to_dict(row)
        day = date.fromisoformat(day_string)
        due, _, event_kind = _is_occurrence(task, day)
        # Simple tasks can be completed from the list even when they have no scheduled date.
        if task["kind"] != "simple" and not due:
            raise APIError(400, "This task is not scheduled for that date")
        # A plain task disappears completely once completed. Completing the revision deadline
        # removes that revision plan; other recurring/revision occurrences are hidden only that day.
        if task["kind"] == "simple" or event_kind == "revision-deadline":
            db.execute("DELETE FROM projects WHERE source_task_id=?", (task_id,))
            db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
            return {"completed": True, "deleted": True}
        db.execute(
            "INSERT OR IGNORE INTO completed_occurrences (task_id, occurrence_date, completed_at) VALUES (?, ?, ?)",
            (task_id, day_string, utc_now()),
        )
        return {"completed": True, "deleted": False}


def _dump_date_for_zone(timezone_name: str, now: datetime | None = None) -> date:
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        raise APIError(400, "A valid time zone is required")
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise APIError(400, "Unknown time zone")
    instant = now or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(zone).date()


def rollover_dump(timezone_name: str = DEFAULT_TIME_ZONE, now: datetime | None = None) -> str:
    """Apply elapsed local midnights to Dump and return the selected zone's date.

    Completed Today items are cleared at midnight. Incomplete Today items move
    to Overflow; Tomorrow becomes Today. Overflow is a one-day holding area and
    is cleared at the following midnight. Multiple missed days are replayed so
    that sleeping/offline clients do not leave stale items indefinitely.
    """
    today = _dump_date_for_zone(timezone_name, now)
    today_iso = today.isoformat()
    # Each selected timezone has its own rollover clock. This matters when
    # switching between two fixed-offset zones with different local dates:
    # the new zone must not inherit the previous zone's date boundary.
    rollover_key = f"dump_rollover_date:{timezone_name}"
    with db_connection() as db:
        state = db.execute("SELECT value FROM planner_meta WHERE key=?", (rollover_key,)).fetchone()
        if state is None:
            db.execute("INSERT INTO planner_meta (key, value) VALUES (?, ?)", (rollover_key, today_iso))
            return today_iso

        try:
            last_date = date.fromisoformat(state["value"])
        except ValueError:
            last_date = today
        elapsed = (today - last_date).days
        # Three transitions are enough to flush any previous Overflow/Today/
        # Tomorrow items even after a long shutdown; later loops would be empty.
        for _ in range(min(max(elapsed, 0), 3)):
            db.execute("DELETE FROM dump_tasks WHERE bucket='overflow'")
            db.execute("DELETE FROM dump_tasks WHERE bucket='today' AND completed=1")
            db.execute("UPDATE dump_tasks SET bucket='overflow', completed=0, updated_at=? WHERE bucket='today'",
                       (utc_now(),))
            db.execute("UPDATE dump_tasks SET bucket='today', completed=0, updated_at=? WHERE bucket='tomorrow'",
                       (utc_now(),))
        if elapsed > 0:
            db.execute("UPDATE planner_meta SET value=? WHERE key=?", (today_iso, rollover_key))
        return today_iso


def list_dump_tasks(timezone_name: str = DEFAULT_TIME_ZONE) -> list[dict]:
    rollover_dump(timezone_name)
    with db_connection() as db:
        rows = db.execute(
            "SELECT * FROM dump_tasks ORDER BY CASE bucket WHEN 'today' THEN 0 WHEN 'tomorrow' THEN 1 ELSE 2 END, created_at, id"
        ).fetchall()
        return [dict(row) | {"completed": bool(row["completed"])} for row in rows]


def create_dump_task(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise APIError(400, "Expected a JSON object")
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        raise APIError(400, "Enter a Dump item")
    title = title.strip()
    if len(title) > 120:
        raise APIError(400, "Dump items must be 120 characters or fewer")
    bucket = payload.get("bucket", "today")
    if bucket not in {"today", "tomorrow"}:
        raise APIError(400, "Dump items can be added to Today or Tomorrow")
    timezone_name = payload.get("timezone", DEFAULT_TIME_ZONE)
    created_day = rollover_dump(timezone_name)
    now = utc_now()
    with db_connection() as db:
        cursor = db.execute(
            "INSERT INTO dump_tasks (title, bucket, completed, created_day, created_at, updated_at) VALUES (?, ?, 0, ?, ?, ?)",
            (title, bucket, created_day, now, now),
        )
        return dict(db.execute("SELECT * FROM dump_tasks WHERE id=?", (cursor.lastrowid,)).fetchone()) | {"completed": False}


def update_dump_task(task_id: int, payload: dict) -> dict:
    if not isinstance(payload, dict) or type(payload.get("completed")) is not bool:
        raise APIError(400, "Completed must be true or false")
    with db_connection() as db:
        cursor = db.execute("UPDATE dump_tasks SET completed=?, updated_at=? WHERE id=?",
                            (int(payload["completed"]), utc_now(), task_id))
        if cursor.rowcount == 0:
            raise APIError(404, "Dump item not found")
        row = db.execute("SELECT * FROM dump_tasks WHERE id=?", (task_id,)).fetchone()
        return dict(row) | {"completed": bool(row["completed"])}


def delete_dump_task(task_id: int) -> None:
    with db_connection() as db:
        cursor = db.execute("DELETE FROM dump_tasks WHERE id=?", (task_id,))
        if cursor.rowcount == 0:
            raise APIError(404, "Dump item not found")



def validate_project_title(value, maximum=120) -> str:
    if not isinstance(value, str) or not value.strip():
        raise APIError(400, "Project or card title is required")
    title = value.strip()
    if len(title) > maximum:
        raise APIError(400, f"Title must be {maximum} characters or fewer")
    return title


def create_project(payload: dict) -> dict:
    title = validate_project_title(payload.get("title"))
    due_date = parse_date(payload.get("due_date"), "Project due date")
    now = utc_now()
    with db_connection() as db:
        cursor = db.execute(
            "INSERT INTO projects (title, due_date, source_task_id, created_at, updated_at) VALUES (?, ?, NULL, ?, ?)",
            (title, due_date, now, now),
        )
        return project_dict(db, cursor.lastrowid)


def project_dict(db: sqlite3.Connection, project_id: int) -> dict:
    row = db.execute(
        """SELECT p.*, COUNT(c.id) AS card_count,
                  SUM(CASE WHEN c.status='done' THEN 1 ELSE 0 END) AS done_count
           FROM projects p LEFT JOIN project_cards c ON c.project_id=p.id
           WHERE p.id=? GROUP BY p.id""", (project_id,)
    ).fetchone()
    if row is None:
        raise APIError(404, "Project not found")
    item = dict(row)
    item["card_count"] = int(item.get("card_count") or 0)
    item["done_count"] = int(item.get("done_count") or 0)
    item["todo_count"] = item["card_count"] - item["done_count"]
    return item


def list_projects() -> list[dict]:
    with db_connection() as db:
        ids = db.execute("SELECT id FROM projects ORDER BY updated_at DESC, id DESC").fetchall()
        return [project_dict(db, row["id"]) for row in ids]


def get_project(project_id: int) -> dict:
    with db_connection() as db:
        project = project_dict(db, project_id)
        rows = db.execute(
            "SELECT * FROM project_cards WHERE project_id=? ORDER BY CASE status WHEN 'todo' THEN 0 ELSE 1 END, position, id",
            (project_id,),
        ).fetchall()
        return {"project": project, "cards": [dict(row) for row in rows]}


def update_project(project_id: int, payload: dict) -> dict:
    title = validate_project_title(payload.get("title"))
    due_date = parse_date(payload.get("due_date"), "Project due date")
    with db_connection() as db:
        existing = db.execute("SELECT id, source_task_id FROM projects WHERE id=?", (project_id,)).fetchone()
        if not existing:
            raise APIError(404, "Project not found")
        linked_task = None
        if existing["source_task_id"]:
            linked_task = db.execute("SELECT id, start_date, end_date FROM tasks WHERE id=?", (existing["source_task_id"],)).fetchone()
            if linked_task:
                if due_date is None:
                    raise APIError(400, "A project created from a revision plan must keep a deadline")
                if due_date < linked_task["start_date"]:
                    raise APIError(400, "The deadline must be on or after the revision start date")
        db.execute("UPDATE projects SET title=?, due_date=?, updated_at=? WHERE id=?",
                   (title, due_date, utc_now(), project_id))
        # Keep the linked revision name/deadline in sync if the project is auto-generated.
        if linked_task:
            if due_date != linked_task["end_date"]:
                db.execute("DELETE FROM completed_occurrences WHERE task_id=?", (linked_task["id"],))
            db.execute("UPDATE tasks SET title=?, end_date=? WHERE id=?",
                       (title, due_date, linked_task["id"]))
        return project_dict(db, project_id)


def delete_project(project_id: int) -> None:
    with db_connection() as db:
        cursor = db.execute("DELETE FROM projects WHERE id=?", (project_id,))
        if cursor.rowcount == 0:
            raise APIError(404, "Project not found")


def create_project_card(project_id: int, payload: dict) -> dict:
    title = validate_project_title(payload.get("title"), maximum=160)
    now = utc_now()
    with db_connection() as db:
        if not db.execute("SELECT id FROM projects WHERE id=?", (project_id,)).fetchone():
            raise APIError(404, "Project not found")
        position = db.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM project_cards WHERE project_id=? AND status='todo'", (project_id,)).fetchone()[0]
        cursor = db.execute(
            "INSERT INTO project_cards (project_id, title, status, position, created_at, updated_at) VALUES (?, ?, 'todo', ?, ?, ?)",
            (project_id, title, position, now, now),
        )
        return dict(db.execute("SELECT * FROM project_cards WHERE id=?", (cursor.lastrowid,)).fetchone())


def update_project_card(card_id: int, payload: dict) -> dict:
    with db_connection() as db:
        row = db.execute("SELECT * FROM project_cards WHERE id=?", (card_id,)).fetchone()
        if not row:
            raise APIError(404, "Project card not found")
        title = validate_project_title(payload.get("title", row["title"]), maximum=160)
        status = payload.get("status", row["status"])
        if status not in {"todo", "done"}:
            raise APIError(400, "Card status must be todo or done")
        position = db.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM project_cards WHERE project_id=? AND status=?",
                              (row["project_id"], status)).fetchone()[0]
        db.execute("UPDATE project_cards SET title=?, status=?, position=?, updated_at=? WHERE id=?",
                   (title, status, position, utc_now(), card_id))
        # Updating a card is deliberately isolated from tasks and calendar events.
        return dict(db.execute("SELECT * FROM project_cards WHERE id=?", (card_id,)).fetchone())


def delete_project_card(card_id: int) -> None:
    with db_connection() as db:
        cursor = db.execute("DELETE FROM project_cards WHERE id=?", (card_id,))
        if cursor.rowcount == 0:
            raise APIError(404, "Project card not found")


class PlannerHandler(BaseHTTPRequestHandler):
    server_version = "SelfHostedPlanner/0.4.1"

    def log_message(self, fmt, *args):
        # Avoid logging task names or API payloads. Basic request status is enough.
        print(f"{self.address_string()} - {fmt % args}", flush=True)

    def _headers(self, content_type: str, length: int | None = None):
        self.send_header("Content-Type", content_type)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")

    def _send_json(self, status: int, payload: dict | list):
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self._headers("application/json; charset=utf-8", len(raw))
        self.end_headers()
        self.wfile.write(raw)

    def _body_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise APIError(400, "Invalid Content-Length")
        if length <= 0 or length > MAX_BODY:
            raise APIError(400, "Request body is empty or too large")
        try:
            value = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise APIError(400, "Request body must be valid JSON")
        if not isinstance(value, dict):
            raise APIError(400, "Expected a JSON object")
        return value

    def _api_error(self, error: APIError):
        self._send_json(error.status, {"error": error.message})

    def do_GET(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path == "/api/health":
                with db_connection() as db:
                    db.execute("SELECT 1").fetchone()
                self._send_json(200, {"status": "ok"})
                return
            if path == "/api/tasks":
                self._send_json(200, {"tasks": list_tasks()})
                return
            if path == "/api/dump":
                query = parse_qs(parsed.query)
                timezone_name = query.get("timezone", [DEFAULT_TIME_ZONE])[0]
                self._send_json(200, {"items": list_dump_tasks(timezone_name), "date": rollover_dump(timezone_name)})
                return
            if path == "/api/calendar":
                query = parse_qs(parsed.query)
                month = query.get("month", [""])[0]
                self._send_json(200, {"events": get_calendar_events(month)})
                return
            if path == "/api/projects":
                self._send_json(200, {"projects": list_projects()})
                return
            project_match = PROJECT_PATH_RE.fullmatch(path)
            if project_match:
                self._send_json(200, get_project(int(project_match.group(1))))
                return
            if path == "/" or path == "/index.html":
                target = STATIC / "index.html"
            elif path.startswith("/static/"):
                relative = Path(path.removeprefix("/static/"))
                if relative.is_absolute() or ".." in relative.parts:
                    raise APIError(404, "Not found")
                target = (STATIC / relative).resolve()
                if STATIC.resolve() not in target.parents:
                    raise APIError(404, "Not found")
            else:
                raise APIError(404, "Not found")
            if not target.is_file():
                raise APIError(404, "Not found")
            raw = target.read_bytes()
            mime = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8"}.get(target.suffix, "application/octet-stream")
            self.send_response(200)
            self._headers(mime, len(raw))
            self.end_headers()
            self.wfile.write(raw)
        except APIError as exc:
            self._api_error(exc)
        except Exception as exc:
            print(f"Unhandled GET error: {exc}", flush=True)
            self._send_json(500, {"error": "Internal server error"})

    def do_HEAD(self):
        """Support lightweight health probes that use the HTTP HEAD method."""
        path = unquote(urlparse(self.path).path)
        if path != "/api/health":
            raw = json.dumps({"error": "Not found"}, separators=(",", ":")).encode("utf-8")
            self.send_response(404)
            self._headers("application/json; charset=utf-8", len(raw))
            self.end_headers()
            return
        try:
            with db_connection() as db:
                db.execute("SELECT 1").fetchone()
            raw = b'{"status":"ok"}'
            self.send_response(200)
            self._headers("application/json; charset=utf-8", len(raw))
            self.end_headers()
        except Exception as exc:
            print(f"Health check failed: {exc}", flush=True)
            raw = b'{"error":"Internal server error"}'
            self.send_response(500)
            self._headers("application/json; charset=utf-8", len(raw))
            self.end_headers()

    def do_POST(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path == "/api/tasks":
                self._send_json(201, {"task": create_task(self._body_json())})
                return
            if path == "/api/dump":
                self._send_json(201, {"item": create_dump_task(self._body_json())})
                return
            if path == "/api/projects":
                self._send_json(201, {"project": create_project(self._body_json())})
                return
            cards_match = PROJECT_CARDS_PATH_RE.fullmatch(path)
            if cards_match:
                self._send_json(201, {"card": create_project_card(int(cards_match.group(1)), self._body_json())})
                return
            match = TASK_PATH_RE.fullmatch(path)
            if match and match.group(2) == "complete":
                payload = self._body_json()
                self._send_json(200, complete_occurrence(int(match.group(1)), payload.get("date")))
                return
            raise APIError(404, "Not found")
        except APIError as exc:
            self._api_error(exc)
        except Exception as exc:
            print(f"Unhandled POST error: {exc}", flush=True)
            self._send_json(500, {"error": "Internal server error"})

    def do_PUT(self):
        path = unquote(urlparse(self.path).path)
        try:
            match = TASK_PATH_RE.fullmatch(path)
            if match and match.group(2) is None:
                self._send_json(200, {"task": update_task(int(match.group(1)), self._body_json())})
                return
            project_match = PROJECT_PATH_RE.fullmatch(path)
            if project_match:
                self._send_json(200, {"project": update_project(int(project_match.group(1)), self._body_json())})
                return
            card_match = PROJECT_CARD_PATH_RE.fullmatch(path)
            if card_match:
                self._send_json(200, {"card": update_project_card(int(card_match.group(1)), self._body_json())})
                return
            dump_match = DUMP_TASK_PATH_RE.fullmatch(path)
            if dump_match:
                self._send_json(200, {"item": update_dump_task(int(dump_match.group(1)), self._body_json())})
                return
            raise APIError(404, "Not found")
        except APIError as exc:
            self._api_error(exc)
        except Exception as exc:
            print(f"Unhandled PUT error: {exc}", flush=True)
            self._send_json(500, {"error": "Internal server error"})

    def do_DELETE(self):
        path = unquote(urlparse(self.path).path)
        try:
            match = TASK_PATH_RE.fullmatch(path)
            if match and match.group(2) is None:
                query = parse_qs(urlparse(self.path).query)
                scope = query.get("scope", ["all"])[0]
                event_date = query.get("date", [""])[0]
                if scope == "all":
                    delete_task(int(match.group(1)))
                    self._send_json(200, {"deleted": True, "scope": "all"})
                else:
                    self._send_json(200, delete_task_occurrences(int(match.group(1)), scope, event_date))
                return
            dump_match = DUMP_TASK_PATH_RE.fullmatch(path)
            if dump_match:
                delete_dump_task(int(dump_match.group(1)))
                self._send_json(200, {"deleted": True})
                return
            project_match = PROJECT_PATH_RE.fullmatch(path)
            if project_match:
                delete_project(int(project_match.group(1)))
                self._send_json(200, {"deleted": True})
                return
            card_match = PROJECT_CARD_PATH_RE.fullmatch(path)
            if card_match:
                delete_project_card(int(card_match.group(1)))
                self._send_json(200, {"deleted": True})
                return
            raise APIError(404, "Not found")
        except APIError as exc:
            self._api_error(exc)
        except Exception as exc:
            print(f"Unhandled DELETE error: {exc}", flush=True)
            self._send_json(500, {"error": "Internal server error"})

    def do_OPTIONS(self):
        self.send_response(405)
        self._headers("application/json; charset=utf-8", 0)
        self.end_headers()

    def log_error(self, fmt, *args):
        print(f"HTTP error: {fmt % args}", flush=True)


def main():
    init_db()
    host = os.environ.get("PLANNER_HOST", "0.0.0.0")
    port = int(os.environ.get("PLANNER_PORT", "8000"))
    server = ThreadingHTTPServer((host, port), PlannerHandler)
    server.daemon_threads = True
    print(f"Planner server listening on {host}:{port}; database: {DB_PATH}", flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
