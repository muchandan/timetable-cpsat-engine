"""Workload-ranked teacher absence resolution and non-destructive substitution overlays."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import TimetableConfig
from .storage import save_substitution


def get_active_teachers(
    schedule: dict[str, dict[str, dict[str, dict[str, Any]]]],
    config: TimetableConfig | None = None,
) -> list[str]:
    """Return sorted non-shared instructors present in the active schedule."""
    cfg = config or TimetableConfig()
    teachers: set[str] = set()
    for day_slots in schedule.values():
        for period_slots in day_slots.values():
            for info in period_slots.values():
                teacher = info.get("teacher", "")
                if (
                    teacher
                    and not info.get("is_sub")
                    and teacher != "Self-Study"
                    and not cfg.is_shared_staff(teacher)
                ):
                    teachers.add(teacher)
    return sorted(teachers)


def find_teacher_slots(
    schedule: dict[str, dict[str, dict[str, dict[str, Any]]]],
    teacher: str,
    day_idx: int | str,
) -> list[tuple[str, str, dict[str, Any]]]:
    """Return list of (period_idx, semester, slot_info) taught by teacher on day_idx."""
    day_sched = schedule.get(str(day_idx), {})
    results: list[tuple[str, str, dict[str, Any]]] = []
    for p_idx in sorted(day_sched.keys(), key=int):
        for sem in sorted(day_sched[p_idx].keys()):
            info = day_sched[p_idx][sem]
            if info.get("teacher") == teacher:
                results.append((p_idx, sem, info))
    return results


def find_substitute_candidates(
    schedule: dict[str, dict[str, dict[str, dict[str, Any]]]],
    absent_teacher: str,
    day_idx: int | str,
    period_idx: int | str,
    config: TimetableConfig | None = None,
) -> list[tuple[str, int]]:
    """Rank free instructors for (day_idx, period_idx) by lowest daily teaching workload."""
    cfg = config or TimetableConfig()
    day_sched = schedule.get(str(day_idx), {})
    period_slots = day_sched.get(str(period_idx), {})

    active = get_active_teachers(schedule, cfg)
    busy_teachers = {info.get("teacher") for info in period_slots.values()}

    candidates: list[tuple[str, int]] = []
    for teacher in active:
        if teacher == absent_teacher or teacher in busy_teachers:
            continue
        daily_load = sum(
            1
            for p_slots in day_sched.values()
            for info in p_slots.values()
            if info.get("teacher") == teacher
        )
        candidates.append((teacher, daily_load))

    candidates.sort(key=lambda item: (item[1], item[0]))
    return candidates


def apply_substitution(
    day_idx: int | str,
    period_idx: int | str,
    semester: int | str,
    orig_slot: dict[str, Any],
    substitute_teacher: str,
    absent_teacher: str,
    overlay_dir: str | Path = "archive",
    week_id: str | None = None,
) -> Path:
    """Create and persist a weekly substitution override without mutating master timetable."""
    is_self_study = substitute_teacher == "Self-Study"
    new_info = {
        "subject": "Self-Study" if is_self_study else orig_slot["subject"],
        "teacher": substitute_teacher,
        "type": orig_slot.get("type", "Theory"),
        "is_sub": True,
        "orig_teacher": absent_teacher,
    }
    return save_substitution(
        day_idx=day_idx,
        period_idx=period_idx,
        semester=semester,
        new_info=new_info,
        overlay_dir=overlay_dir,
        week_id=week_id,
    )
