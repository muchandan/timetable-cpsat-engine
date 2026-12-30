"""CSV/JSON data I/O and non-destructive weekly substitution overlay persistence."""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Any

from .models import Course


def load_courses(path: str | Path) -> list[Course]:
    """Load course workload rows from a CSV file."""
    courses: list[Course] = []
    with open(path, mode="r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            courses.append(
                Course(
                    teacher=row["Teacher"].strip(),
                    semester=int(row["Semester"]),
                    subject=row["Subject"].strip(),
                    course_type=row["Type"].strip(),
                    hours=int(row["WeeklyHours"]),
                )
            )
    return courses


def save_courses(path: str | Path, courses: list[Course]) -> None:
    """Persist course workload definitions to CSV."""
    with open(path, mode="w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=["Teacher", "Semester", "Subject", "Type", "WeeklyHours"]
        )
        writer.writeheader()
        for course in courses:
            writer.writerow(
                {
                    "Teacher": course.teacher,
                    "Semester": course.semester,
                    "Subject": course.subject,
                    "Type": course.course_type,
                    "WeeklyHours": course.hours,
                }
            )


def load_priorities(path: str | Path | None) -> dict[tuple[int, str], int]:
    """Load optional subject priority weights keyed by (semester, subject)."""
    if path is None:
        return {}
    file_path = Path(path)
    if not file_path.exists():
        return {}

    priorities: dict[tuple[int, str], int] = {}
    with open(file_path, mode="r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            priorities[(int(row["Semester"]), row["Subject"].strip())] = int(row["Priority"])
    return priorities


def save_schedule(path: str | Path, schedule: dict[str, Any]) -> None:
    """Write a timetable schedule dictionary cleanly to JSON."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8") as fh:
        json.dump(schedule, fh, indent=2)


def load_schedule(path: str | Path) -> dict[str, dict[str, dict[str, dict[str, Any]]]]:
    """Load a timetable JSON dictionary."""
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def get_current_week_id(ref_date: date | None = None) -> str:
    """Return ISO calendar week identifier formatted as YYYY-Www."""
    target = ref_date or date.today()
    year, week, _ = target.isocalendar()
    return f"{year}-W{week:02d}"


def get_override_path(overlay_dir: str | Path, week_id: str | None = None) -> Path:
    """Resolve weekly substitution overlay file path."""
    wid = week_id or get_current_week_id()
    return Path(overlay_dir) / f"OVERRIDE_{wid}.json"


def load_active_schedule(
    master_path: str | Path,
    overlay_dir: str | Path = "archive",
    week_id: str | None = None,
) -> dict[str, dict[str, dict[str, dict[str, Any]]]]:
    """Load the master timetable and layer active weekly substitution overrides non-destructively."""
    schedule = load_schedule(master_path)
    override_file = get_override_path(overlay_dir, week_id=week_id)
    if not override_file.exists():
        return schedule

    with open(override_file, "r", encoding="utf-8") as fh:
        overrides = json.load(fh)

    for d_idx, periods in overrides.items():
        day_key = str(d_idx)
        if day_key not in schedule:
            continue
        for p_idx, sems in periods.items():
            period_key = str(p_idx)
            if period_key not in schedule[day_key]:
                continue
            for sem, info in sems.items():
                schedule[day_key][period_key][str(sem)] = info

    return schedule


def save_substitution(
    day_idx: int | str,
    period_idx: int | str,
    semester: int | str,
    new_info: dict[str, Any],
    overlay_dir: str | Path = "archive",
    week_id: str | None = None,
) -> Path:
    """Persist a single substitution slot override to the current week's overlay."""
    overlay_path = Path(overlay_dir)
    overlay_path.mkdir(parents=True, exist_ok=True)
    override_file = get_override_path(overlay_path, week_id=week_id)

    overrides: dict[str, Any] = {}
    if override_file.exists():
        with open(override_file, "r", encoding="utf-8") as fh:
            overrides = json.load(fh)

    d_key, p_key, s_key = str(day_idx), str(period_idx), str(semester)
    overrides.setdefault(d_key, {}).setdefault(p_key, {})[s_key] = new_info

    with open(override_file, "w", encoding="utf-8") as fh:
        json.dump(overrides, fh, indent=2)
    return override_file


def clear_weekly_substitutions(
    overlay_dir: str | Path = "archive", week_id: str | None = None
) -> bool:
    """Delete the active week's substitution overlay if present."""
    override_file = get_override_path(overlay_dir, week_id=week_id)
    if override_file.exists():
        override_file.unlink()
        return True
    return False
