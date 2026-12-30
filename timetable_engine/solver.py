"""Dual-backend constraint optimization engine (OR-Tools CP-SAT + SciPy HiGHS MILP)."""

from __future__ import annotations

import time
from typing import Any

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import csc_matrix, lil_matrix

from .config import TimetableConfig
from .models import Course, SolveResult

try:
    from ortools.sat.python import cp_model  # type: ignore

    HAS_ORTOOLS = True
except ImportError:
    cp_model = None
    HAS_ORTOOLS = False


def _course_slot_weight(
    course: Course,
    period: int,
    priority_data: dict[tuple[int, str], int],
    config: TimetableConfig,
) -> int:
    """Compute unified soft-objective reward/penalty weight for assigning course to period."""
    base_priority = priority_data.get((course.semester, course.subject), 2)
    priority_bonus = 20 if course.is_lab else base_priority * 10

    weight = 0
    if course.is_theory:
        weight += priority_bonus * (config.num_periods - period)

    if period >= max(0, config.num_periods - 2):
        weight -= priority_bonus * 5

    if course.is_lab and period in (4, 5):
        weight += 20

    if course.is_project and period >= 4:
        weight += 80

    return weight


def _build_empty_schedule(config: TimetableConfig) -> dict[str, dict[str, dict[str, dict[str, Any]]]]:
    return {
        str(d): {str(p): {} for p in range(config.num_periods)}
        for d in range(config.num_days)
    }


def _solve_cpsat(
    courses: list[Course],
    priority_data: dict[tuple[int, str], int],
    config: TimetableConfig,
    time_limit_sec: float,
) -> SolveResult:
    if not HAS_ORTOOLS:
        raise ImportError("ortools is not installed; install with `pip install ortools` or use backend='milp'.")

    t0 = time.perf_counter()
    model = cp_model.CpModel()
    D, P = config.num_days, config.num_periods
    real_teachers = sorted({c.teacher for c in courses if not config.is_shared_staff(c.teacher)})
    semesters = sorted({c.semester for c in courses})
    blackout_set = set(config.blackout_slots)

    x = {
        (idx, d, p): model.NewBoolVar(f"x_{idx}_{d}_{p}")
        for idx in range(len(courses))
        for d in range(D)
        for p in range(P)
    }

    # Weekly demand
    for idx, course in enumerate(courses):
        model.Add(sum(x[idx, d, p] for d in range(D) for p in range(P)) == course.hours)

    for d in range(D):
        for p in range(P):
            if (d, p) in blackout_set:
                for idx in range(len(courses)):
                    model.Add(x[idx, d, p] == 0)
                continue

            for t in real_teachers:
                t_vars = [x[idx, d, p] for idx, c in enumerate(courses) if c.teacher == t]
                if t_vars:
                    model.Add(sum(t_vars) <= 1)

            for s in semesters:
                s_vars = [x[idx, d, p] for idx, c in enumerate(courses) if c.semester == s]
                if s_vars:
                    model.Add(sum(s_vars) <= 1)

            if config.max_concurrent_theory_rooms is not None:
                th_vars = [x[idx, d, p] for idx, c in enumerate(courses) if c.is_theory]
                if th_vars:
                    model.Add(sum(th_vars) <= config.max_concurrent_theory_rooms)

    if config.require_first_period:
        for s in semesters:
            for d in range(D):
                if (d, 0) in blackout_set:
                    continue
                morning_vars = [x[idx, d, 0] for idx, c in enumerate(courses) if c.semester == s]
                if morning_vars:
                    model.Add(sum(morning_vars) == 1)

    for idx, course in enumerate(courses):
        if course.is_lab:
            for d in range(D):
                for p in config.lab_excluded_periods:
                    if 0 <= p < P:
                        model.Add(x[idx, d, p] == 0)
                for p_a, p_b in config.lab_block_pairs:
                    if 0 <= p_a < P and 0 <= p_b < P:
                        model.Add(x[idx, d, p_a] == x[idx, d, p_b])

        if course.is_activity:
            for d in range(D):
                for p in config.activity_excluded_periods:
                    if 0 <= p < P:
                        model.Add(x[idx, d, p] == 0)

        for d in range(D):
            daily = [x[idx, d, p] for p in range(P)]
            if course.is_theory:
                model.Add(sum(daily) <= 1)
            elif course.is_activity:
                model.Add(sum(daily) <= 2)

    if config.max_daily_lab_hours_per_semester is not None:
        for s in semesters:
            for d in range(D):
                lab_vars = [
                    x[idx, d, p]
                    for idx, c in enumerate(courses)
                    if c.semester == s and c.is_lab
                    for p in range(P)
                ]
                if lab_vars:
                    model.Add(sum(lab_vars) <= config.max_daily_lab_hours_per_semester)

    for t in real_teachers:
        if config.max_daily_teacher_hours is not None:
            for d in range(D):
                t_day = [x[idx, d, p] for idx, c in enumerate(courses) if c.teacher == t for p in range(P)]
                if t_day:
                    model.Add(sum(t_day) <= config.max_daily_teacher_hours)
        if config.max_teacher_first_periods_per_week is not None:
            t_first = [x[idx, d, 0] for idx, c in enumerate(courses) if c.teacher == t for d in range(D)]
            if t_first:
                model.Add(sum(t_first) <= config.max_teacher_first_periods_per_week)

    objective_terms = []
    for idx, course in enumerate(courses):
        for d in range(D):
            for p in range(P):
                w = _course_slot_weight(course, p, priority_data, config)
                if w:
                    objective_terms.append(x[idx, d, p] * w)

        if course.is_lab:
            active_days = []
            for d in range(D):
                is_active = model.NewBoolVar(f"act_{idx}_{d}")
                daily_vars = [x[idx, d, p] for p in range(P)]
                model.Add(sum(daily_vars) >= 1).OnlyEnforceIf(is_active)
                model.Add(sum(daily_vars) == 0).OnlyEnforceIf(is_active.Not())
                active_days.append(is_active)
            for d in range(D - 1):
                consec = model.NewBoolVar(f"consec_{idx}_{d}")
                model.AddBoolAnd([active_days[d], active_days[d + 1]]).OnlyEnforceIf(consec)
                model.AddBoolOr([active_days[d].Not(), active_days[d + 1].Not()]).OnlyEnforceIf(consec.Not())
                objective_terms.append(consec * -100)

    model.Maximize(sum(objective_terms))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit_sec)
    status_code = solver.Solve(model)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    if status_code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        status_label = "INFEASIBLE" if status_code == cp_model.INFEASIBLE else "UNSOLVED"
        return SolveResult(status=status_label, backend="cpsat", solve_time_ms=elapsed_ms)

    sched = _build_empty_schedule(config)
    for idx, course in enumerate(courses):
        for d in range(D):
            for p in range(P):
                if solver.Value(x[idx, d, p]) == 1:
                    sched[str(d)][str(p)][str(course.semester)] = {
                        "subject": course.subject,
                        "teacher": course.teacher,
                        "type": course.course_type,
                    }

    return SolveResult(
        status="OPTIMAL" if status_code == cp_model.OPTIMAL else "FEASIBLE",
        backend="cpsat",
        solve_time_ms=elapsed_ms,
        objective_value=float(solver.ObjectiveValue()),
        schedule=sched,
    )


def _solve_milp(
    courses: list[Course],
    priority_data: dict[tuple[int, str], int],
    config: TimetableConfig,
    time_limit_sec: float,
) -> SolveResult:
    """Linearized binary MILP formulation solved via SciPy HiGHS."""
    t0 = time.perf_counter()
    D, P = config.num_days, config.num_periods
    n_courses = len(courses)
    n_x = n_courses * D * P

    lab_indices = [idx for idx, c in enumerate(courses) if c.is_lab]
    n_act = len(lab_indices) * D
    n_consec = len(lab_indices) * max(0, D - 1)
    n_vars = n_x + n_act + n_consec

    def x_col(idx: int, d: int, p: int) -> int:
        return (idx * D + d) * P + p

    lab_pos = {idx: pos for pos, idx in enumerate(lab_indices)}

    def act_col(idx: int, d: int) -> int:
        return n_x + lab_pos[idx] * D + d

    def consec_col(idx: int, d: int) -> int:
        return n_x + n_act + lab_pos[idx] * max(0, D - 1) + d

    # SciPy minimizes c @ v; negate maximization weights
    c_obj = np.zeros(n_vars, dtype=np.float64)
    for idx, course in enumerate(courses):
        for d in range(D):
            for p in range(P):
                c_obj[x_col(idx, d, p)] = -float(_course_slot_weight(course, p, priority_data, config))

    for idx in lab_indices:
        for d in range(max(0, D - 1)):
            c_obj[consec_col(idx, d)] = 100.0

    rows: list[list[tuple[int, float]]] = []
    lb: list[float] = []
    ub: list[float] = []

    def add_row(terms: list[tuple[int, float]], lower: float, upper: float) -> None:
        rows.append(terms)
        lb.append(lower)
        ub.append(upper)

    blackout_set = set(config.blackout_slots)
    real_teachers = sorted({c.teacher for c in courses if not config.is_shared_staff(c.teacher)})
    semesters = sorted({c.semester for c in courses})

    # Weekly hours equality
    for idx, course in enumerate(courses):
        add_row(
            [(x_col(idx, d, p), 1.0) for d in range(D) for p in range(P)],
            float(course.hours),
            float(course.hours),
        )

    # Blackout, teacher, semester, classroom capacity per (d, p)
    for d in range(D):
        for p in range(P):
            if (d, p) in blackout_set:
                for idx in range(n_courses):
                    add_row([(x_col(idx, d, p), 1.0)], 0.0, 0.0)
                continue

            for t in real_teachers:
                cols = [x_col(idx, d, p) for idx, course in enumerate(courses) if course.teacher == t]
                if len(cols) > 1:
                    add_row([(col, 1.0) for col in cols], -np.inf, 1.0)

            for s in semesters:
                cols = [x_col(idx, d, p) for idx, course in enumerate(courses) if course.semester == s]
                if len(cols) > 1:
                    add_row([(col, 1.0) for col in cols], -np.inf, 1.0)

            if config.max_concurrent_theory_rooms is not None:
                cols = [x_col(idx, d, p) for idx, course in enumerate(courses) if course.is_theory]
                if len(cols) > config.max_concurrent_theory_rooms:
                    add_row([(col, 1.0) for col in cols], -np.inf, float(config.max_concurrent_theory_rooms))

    # Mandatory first period
    if config.require_first_period:
        for s in semesters:
            for d in range(D):
                if (d, 0) in blackout_set:
                    continue
                cols = [x_col(idx, d, 0) for idx, course in enumerate(courses) if course.semester == s]
                if cols:
                    add_row([(col, 1.0) for col in cols], 1.0, 1.0)

    # Lab blocks, excluded periods, and daily course spread
    for idx, course in enumerate(courses):
        if course.is_lab:
            for d in range(D):
                for p in config.lab_excluded_periods:
                    if 0 <= p < P:
                        add_row([(x_col(idx, d, p), 1.0)], 0.0, 0.0)
                for p_a, p_b in config.lab_block_pairs:
                    if 0 <= p_a < P and 0 <= p_b < P:
                        add_row([(x_col(idx, d, p_a), 1.0), (x_col(idx, d, p_b), -1.0)], 0.0, 0.0)

                # Reification: sum_p x[idx,d,p] <= P * act[idx,d] and act[idx,d] <= sum_p x[idx,d,p]
                a_col = act_col(idx, d)
                daily_terms = [(x_col(idx, d, p), 1.0) for p in range(P)]
                add_row(daily_terms + [(a_col, -float(P))], -np.inf, 0.0)
                add_row([(a_col, 1.0)] + [(col, -1.0) for col, _ in daily_terms], -np.inf, 0.0)

            for d in range(D - 1):
                add_row(
                    [
                        (act_col(idx, d), 1.0),
                        (act_col(idx, d + 1), 1.0),
                        (consec_col(idx, d), -1.0),
                    ],
                    -np.inf,
                    1.0,
                )

        if course.is_activity:
            for d in range(D):
                for p in config.activity_excluded_periods:
                    if 0 <= p < P:
                        add_row([(x_col(idx, d, p), 1.0)], 0.0, 0.0)

        for d in range(D):
            daily = [(x_col(idx, d, p), 1.0) for p in range(P)]
            if course.is_theory:
                add_row(daily, -np.inf, 1.0)
            elif course.is_activity:
                add_row(daily, -np.inf, 2.0)

    # Semester daily lab cap
    if config.max_daily_lab_hours_per_semester is not None:
        for s in semesters:
            for d in range(D):
                cols = [
                    x_col(idx, d, p)
                    for idx, course in enumerate(courses)
                    if course.semester == s and course.is_lab
                    for p in range(P)
                ]
                if len(cols) > config.max_daily_lab_hours_per_semester:
                    add_row(
                        [(col, 1.0) for col in cols],
                        -np.inf,
                        float(config.max_daily_lab_hours_per_semester),
                    )

    # Teacher burnout and first-period caps
    for t in real_teachers:
        if config.max_daily_teacher_hours is not None:
            for d in range(D):
                cols = [
                    x_col(idx, d, p)
                    for idx, course in enumerate(courses)
                    if course.teacher == t
                    for p in range(P)
                ]
                if len(cols) > config.max_daily_teacher_hours:
                    add_row([(col, 1.0) for col in cols], -np.inf, float(config.max_daily_teacher_hours))

        if config.max_teacher_first_periods_per_week is not None:
            cols = [
                x_col(idx, d, 0)
                for idx, course in enumerate(courses)
                if course.teacher == t
                for d in range(D)
            ]
            if len(cols) > config.max_teacher_first_periods_per_week:
                add_row(
                    [(col, 1.0) for col in cols],
                    -np.inf,
                    float(config.max_teacher_first_periods_per_week),
                )

    A = lil_matrix((len(rows), n_vars), dtype=np.float64)
    for r_idx, row_terms in enumerate(rows):
        for col, coeff in row_terms:
            A[r_idx, col] += coeff

    res = milp(
        c=c_obj,
        integrality=np.ones(n_vars, dtype=int),
        bounds=Bounds(0.0, 1.0),
        constraints=LinearConstraint(csc_matrix(A), lb, ub),
        options={"time_limit": float(time_limit_sec), "mip_rel_gap": 0.0},
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    if not res.success or res.x is None:
        status_label = "INFEASIBLE" if res.status == 2 else "UNSOLVED"
        return SolveResult(status=status_label, backend="milp", solve_time_ms=elapsed_ms)

    sol = np.rint(res.x).astype(int)
    sched = _build_empty_schedule(config)
    for idx, course in enumerate(courses):
        for d in range(D):
            for p in range(P):
                if sol[x_col(idx, d, p)] == 1:
                    sched[str(d)][str(p)][str(course.semester)] = {
                        "subject": course.subject,
                        "teacher": course.teacher,
                        "type": course.course_type,
                    }

    return SolveResult(
        status="OPTIMAL",
        backend="milp",
        solve_time_ms=elapsed_ms,
        objective_value=float(-res.fun),
        schedule=sched,
    )


def solve_timetable(
    courses: list[Course],
    priority_data: dict[tuple[int, str], int] | None = None,
    config: TimetableConfig | None = None,
    backend: str = "auto",
    time_limit_sec: float = 45.0,
) -> SolveResult:
    """Solve the academic timetable using OR-Tools CP-SAT or SciPy HiGHS MILP."""
    cfg = config or TimetableConfig()
    prio = priority_data or {}
    chosen = backend.lower()

    if chosen == "auto":
        chosen = "cpsat" if HAS_ORTOOLS else "milp"

    if chosen == "cpsat":
        return _solve_cpsat(courses, prio, cfg, time_limit_sec)
    if chosen == "milp":
        return _solve_milp(courses, prio, cfg, time_limit_sec)
    raise ValueError(f"Unsupported backend '{backend}'. Choose 'auto', 'cpsat', or 'milp'.")
