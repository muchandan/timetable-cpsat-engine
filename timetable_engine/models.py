"""Core domain dataclasses for timetable scheduling, verification, and substitutions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Course:
    """Represents a schedulable subject workload entry for a semester."""

    teacher: str
    semester: int
    subject: str
    course_type: str  # 'Theory' | 'Lab' | 'Activity'
    hours: int

    @property
    def is_lab(self) -> bool:
        return self.course_type.lower() == "lab"

    @property
    def is_theory(self) -> bool:
        return self.course_type.lower() == "theory"

    @property
    def is_activity(self) -> bool:
        return self.course_type.lower() == "activity"

    @property
    def is_project(self) -> bool:
        return "project" in self.subject.lower()


@dataclass
class SolveResult:
    """Outcome of a timetable optimization run."""

    status: str  # 'OPTIMAL' | 'FEASIBLE' | 'INFEASIBLE' | 'UNSOLVED'
    backend: str
    solve_time_ms: float
    objective_value: float | None = None
    schedule: dict[str, dict[str, dict[str, dict[str, Any]]]] | None = None


@dataclass
class VerificationReport:
    """Result of independent hard-constraint validation on a schedule matrix."""

    valid: bool
    violations: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
