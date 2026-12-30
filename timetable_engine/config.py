"""Configurable academic timetable parameters (institution-independent)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class TimetableConfig:
    """Scheduling topology, capacity limits, blackout rules, and export labels."""

    institution_title: str = "DEPARTMENT OF COMPUTER SCIENCE & ENGINEERING"
    academic_term: str = "ACADEMIC TIMETABLE"
    department_short: str = "CSE"
    days: list[str] = field(
        default_factory=lambda: [
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
        ]
    )
    period_labels: list[str] = field(
        default_factory=lambda: [
            "09:00-09:55",
            "09:55-10:50",
            "11:10-12:05",
            "12:05-13:00",
            "13:55-14:50",
            "14:50-15:45",
            "15:45-16:40",
        ]
    )
    breaks_after_period: list[int] = field(default_factory=lambda: [1, 3])
    max_concurrent_theory_rooms: int | None = 2
    max_daily_lab_hours_per_semester: int | None = 4
    max_daily_teacher_hours: int | None = 5
    max_teacher_first_periods_per_week: int | None = 3
    require_first_period: bool = True
    lab_block_pairs: list[tuple[int, int]] = field(
        default_factory=lambda: [(0, 1), (2, 3), (4, 5)]
    )
    lab_excluded_periods: list[int] = field(default_factory=lambda: [6])
    activity_excluded_periods: list[int] = field(default_factory=lambda: [0])
    blackout_slots: list[tuple[int, int]] = field(
        default_factory=lambda: [(5, 4), (5, 5), (5, 6)]
    )
    shared_staff_prefixes: tuple[str, ...] = ("Staff_",)

    @property
    def num_days(self) -> int:
        return len(self.days)

    @property
    def num_periods(self) -> int:
        return len(self.period_labels)

    def is_shared_staff(self, teacher: str) -> bool:
        return any(teacher.startswith(prefix) for prefix in self.shared_staff_prefixes)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TimetableConfig":
        """Build a TimetableConfig from a parsed JSON dictionary."""
        return cls(
            institution_title=data.get("institution_title", cls.institution_title),
            academic_term=data.get("academic_term", cls.academic_term),
            department_short=data.get("department_short", cls.department_short),
            days=list(data.get("days", cls().days)),
            period_labels=list(data.get("period_labels", cls().period_labels)),
            breaks_after_period=list(data.get("breaks_after_period", [1, 3])),
            max_concurrent_theory_rooms=data.get("max_concurrent_theory_rooms", 2),
            max_daily_lab_hours_per_semester=data.get("max_daily_lab_hours_per_semester", 4),
            max_daily_teacher_hours=data.get("max_daily_teacher_hours", 5),
            max_teacher_first_periods_per_week=data.get("max_teacher_first_periods_per_week", 3),
            require_first_period=bool(data.get("require_first_period", True)),
            lab_block_pairs=[tuple(pair) for pair in data.get("lab_block_pairs", [[0, 1], [2, 3], [4, 5]])],
            lab_excluded_periods=list(data.get("lab_excluded_periods", [6])),
            activity_excluded_periods=list(data.get("activity_excluded_periods", [0])),
            blackout_slots=[tuple(slot) for slot in data.get("blackout_slots", [[5, 4], [5, 5], [5, 6]])],
            shared_staff_prefixes=tuple(data.get("shared_staff_prefixes", ["Staff_"])),
        )

    @classmethod
    def from_json(cls, path: str | Path) -> "TimetableConfig":
        """Load configuration from a JSON file path."""
        with open(path, "r", encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))
