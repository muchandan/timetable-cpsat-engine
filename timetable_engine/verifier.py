"""Independent hard-constraint verifier for academic timetable schedules."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .config import TimetableConfig
from .models import Course, VerificationReport


def verify_schedule(
    schedule: dict[str, dict[str, dict[str, dict[str, Any]]]],
    courses: list[Course],
    config: TimetableConfig,
) -> VerificationReport:
    """Validate a schedule dictionary against all hard constraints in TimetableConfig."""
    violations: list[str] = []
    semesters = sorted({str(c.semester) for c in courses})
    course_lookup = {(str(c.semester), c.subject, c.teacher): c for c in courses}

    scheduled_hours: dict[tuple[str, str, str], int] = defaultdict(int)
    teacher_first_periods: dict[str, int] = defaultdict(int)
    consec_lab_days = 0

    for d in range(config.num_days):
        d_key = str(d)
        day_slots = schedule.get(d_key, {})

        sem_lab_hours: dict[str, int] = defaultdict(int)
        teacher_daily_hours: dict[str, int] = defaultdict(int)
        course_daily_hours: dict[tuple[str, str, str], int] = defaultdict(int)
        sem_slots_by_period: dict[str, set[int]] = defaultdict(set)

        for p in range(config.num_periods):
            p_key = str(p)
            period_slots = day_slots.get(p_key, {})

            if (d, p) in config.blackout_slots and period_slots:
                violations.append(
                    f"Blackout slot violation at day={d} period={p}: {list(period_slots.keys())}"
                )

            teachers_busy: dict[str, list[str]] = defaultdict(list)
            theory_count = 0

            for sem_key, info in period_slots.items():
                subject = info.get("subject", "")
                teacher = info.get("teacher", "")
                ctype = info.get("type", "")
                key = (str(sem_key), subject, teacher)
                scheduled_hours[key] += 1
                course_daily_hours[key] += 1

                if teacher and not config.is_shared_staff(teacher):
                    teachers_busy[teacher].append(str(sem_key))
                    teacher_daily_hours[teacher] += 1
                    if p == 0:
                        teacher_first_periods[teacher] += 1

                if ctype.lower() == "theory":
                    theory_count += 1
                elif ctype.lower() == "lab":
                    sem_lab_hours[str(sem_key)] += 1
                    sem_slots_by_period[f"{sem_key}:{subject}:{teacher}"].add(p)
                    if p in config.lab_excluded_periods:
                        violations.append(
                            f"Lab scheduled in excluded period {p} at day={d}: {subject} (Sem {sem_key})"
                        )
                elif ctype.lower() == "activity":
                    if p in config.activity_excluded_periods:
                        violations.append(
                            f"Activity scheduled in excluded period {p} at day={d}: {subject} (Sem {sem_key})"
                        )

            for teacher, assigned_sems in teachers_busy.items():
                if len(assigned_sems) > 1:
                    violations.append(
                        f"Teacher double-booked at day={d} period={p}: {teacher} -> Sems {assigned_sems}"
                    )

            if (
                config.max_concurrent_theory_rooms is not None
                and theory_count > config.max_concurrent_theory_rooms
            ):
                violations.append(
                    f"Classroom capacity exceeded at day={d} period={p}: "
                    f"{theory_count} theory classes > max {config.max_concurrent_theory_rooms}"
                )

            if p == 0 and config.require_first_period and (d, 0) not in config.blackout_slots:
                for sem_key in semesters:
                    if sem_key not in period_slots:
                        violations.append(f"Empty first period at day={d} for Sem {sem_key}")

        # Validate paired 2-hour lab blocks per day
        for lab_key, periods_used in sem_slots_by_period.items():
            for p_a, p_b in config.lab_block_pairs:
                if (p_a in periods_used) != (p_b in periods_used):
                    violations.append(
                        f"Unpaired lab block on day={d} for {lab_key}: periods {sorted(periods_used)}"
                    )

        if config.max_daily_lab_hours_per_semester is not None:
            for sem_key, hrs in sem_lab_hours.items():
                if hrs > config.max_daily_lab_hours_per_semester:
                    violations.append(
                        f"Daily lab cap exceeded on day={d} Sem {sem_key}: {hrs}h > {config.max_daily_lab_hours_per_semester}h"
                    )

        if config.max_daily_teacher_hours is not None:
            for teacher, hrs in teacher_daily_hours.items():
                if hrs > config.max_daily_teacher_hours:
                    violations.append(
                        f"Teacher daily hour cap exceeded on day={d}: {teacher} ({hrs}h > {config.max_daily_teacher_hours}h)"
                    )

        for key, hrs in course_daily_hours.items():
            course = course_lookup.get(key)
            if course is None:
                continue
            if course.is_theory and hrs > 1:
                violations.append(f"Theory spread exceeded on day={d} for {key}: {hrs}h > 1h")
            elif course.is_activity and hrs > 2:
                violations.append(f"Activity spread exceeded on day={d} for {key}: {hrs}h > 2h")

    for course in courses:
        key = (str(course.semester), course.subject, course.teacher)
        actual = scheduled_hours.get(key, 0)
        if actual != course.hours:
            violations.append(
                f"Weekly hour mismatch for Sem {course.semester} {course.subject} ({course.teacher}): "
                f"scheduled {actual}h != required {course.hours}h"
            )

    if config.max_teacher_first_periods_per_week is not None:
        for teacher, cnt in teacher_first_periods.items():
            if cnt > config.max_teacher_first_periods_per_week:
                violations.append(
                    f"Teacher weekly first-period cap exceeded: {teacher} ({cnt} > {config.max_teacher_first_periods_per_week})"
                )

    # Count soft metric: consecutive lab days
    for course in courses:
        if not course.is_lab:
            continue
        active = []
        for d in range(config.num_days):
            day_has_lab = any(
                slot.get("subject") == course.subject and slot.get("teacher") == course.teacher
                for p in range(config.num_periods)
                for slot in [schedule.get(str(d), {}).get(str(p), {}).get(str(course.semester), {})]
                if slot
            )
            active.append(day_has_lab)
        for d in range(config.num_days - 1):
            if active[d] and active[d + 1]:
                consec_lab_days += 1

    return VerificationReport(
        valid=len(violations) == 0,
        violations=violations,
        stats={
            "total_courses": len(courses),
            "total_scheduled_hours": sum(scheduled_hours.values()),
            "consecutive_lab_day_pairs": consec_lab_days,
            "violation_count": len(violations),
        },
    )
