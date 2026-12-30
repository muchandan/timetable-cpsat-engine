"""Command-line and interactive TUI entrypoints for timetable-cpsat-engine."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import TimetableConfig
from .solver import HAS_ORTOOLS, solve_timetable
from .storage import (
    clear_weekly_substitutions,
    load_active_schedule,
    load_courses,
    load_priorities,
    load_schedule,
    save_schedule,
)
from .substitution import apply_substitution, find_substitute_candidates, find_teacher_slots
from .verifier import verify_schedule


def _load_cfg(config_path: str | None) -> TimetableConfig:
    return TimetableConfig.from_json(config_path) if config_path else TimetableConfig()


def _cmd_solve(args: argparse.Namespace) -> int:
    cfg = _load_cfg(args.config)
    courses = load_courses(args.workload)
    priorities = load_priorities(args.priority)

    result = solve_timetable(
        courses=courses,
        priority_data=priorities,
        config=cfg,
        backend=args.backend,
        time_limit_sec=args.time_limit,
    )

    if result.schedule is None:
        payload = {
            "status": result.status,
            "backend": result.backend,
            "solve_time_ms": round(result.solve_time_ms, 2),
        }
        print(json.dumps(payload, indent=2) if args.json else f"Solve failed: {result.status} ({result.backend})")
        return 1

    report = verify_schedule(result.schedule, courses, cfg)
    if args.out:
        save_schedule(args.out, result.schedule)

    payload = {
        "status": result.status,
        "backend": result.backend,
        "solve_time_ms": round(result.solve_time_ms, 2),
        "objective_value": result.objective_value,
        "verified": report.valid,
        "stats": report.stats,
        "output": str(args.out) if args.out else None,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(
            f"[{result.status}] backend={result.backend} time={result.solve_time_ms:.1f}ms "
            f"obj={result.objective_value} valid={report.valid} hours={report.stats['total_scheduled_hours']} "
            f"consec_labs={report.stats['consecutive_lab_day_pairs']}"
        )
        if args.out:
            print(f"Saved schedule to {args.out}")
    return 0 if report.valid else 2


def _cmd_verify(args: argparse.Namespace) -> int:
    cfg = _load_cfg(args.config)
    courses = load_courses(args.workload)
    schedule = load_active_schedule(args.schedule, overlay_dir=args.overlay_dir) if args.with_overlays else load_schedule(args.schedule)
    report = verify_schedule(schedule, courses, cfg)

    if args.json:
        print(json.dumps({"valid": report.valid, "violations": report.violations, "stats": report.stats}, indent=2))
    else:
        print(f"Verification valid={report.valid} violations={len(report.violations)} stats={report.stats}")
        for item in report.violations:
            print(f" - {item}")
    return 0 if report.valid else 1


def _cmd_substitute(args: argparse.Namespace) -> int:
    cfg = _load_cfg(args.config)
    if args.clear_week:
        removed = clear_weekly_substitutions(overlay_dir=args.overlay_dir, week_id=args.week_id)
        print(f"Cleared weekly overlay: {removed}")
        return 0

    schedule = load_active_schedule(args.schedule, overlay_dir=args.overlay_dir, week_id=args.week_id)
    if args.day is None or not args.teacher:
        print("--teacher and --day are required unless --clear-week is specified.", file=sys.stderr)
        return 2

    slots = find_teacher_slots(schedule, args.teacher, args.day)
    if not slots:
        print(f"No classes found for {args.teacher} on day {args.day}.")
        return 0

    target_period = str(args.period) if args.period is not None else slots[0][0]
    matched = [s for s in slots if s[0] == target_period and (args.semester is None or s[1] == str(args.semester))]
    if not matched:
        print(f"No matching slot at day={args.day} period={target_period} for {args.teacher}.", file=sys.stderr)
        return 1

    p_idx, sem, orig_slot = matched[0]
    candidates = find_substitute_candidates(schedule, args.teacher, args.day, p_idx, cfg)

    if args.assign or args.auto or args.self_study:
        chosen = (
            "Self-Study"
            if args.self_study
            else (candidates[0][0] if args.auto and candidates else args.assign)
        )
        if not chosen:
            print("No substitute candidate available.", file=sys.stderr)
            return 1
        out_path = apply_substitution(
            day_idx=args.day,
            period_idx=p_idx,
            semester=sem,
            orig_slot=orig_slot,
            substitute_teacher=chosen,
            absent_teacher=args.teacher,
            overlay_dir=args.overlay_dir,
            week_id=args.week_id,
        )
        print(f"Assigned {chosen} for Sem {sem} ({orig_slot['subject']}) -> {out_path}")
        return 0

    print(
        json.dumps(
            {
                "slot": {"day": args.day, "period": p_idx, "semester": sem, "subject": orig_slot["subject"]},
                "candidates": [{"teacher": t, "daily_load": load} for t, load in candidates],
            },
            indent=2,
        )
    )
    return 0


def _cmd_view(args: argparse.Namespace) -> int:
    from .visualizer import draw_all_semesters_overview, draw_terminal_grid

    cfg = _load_cfg(args.config)
    schedule = load_active_schedule(args.schedule, overlay_dir=args.overlay_dir)
    if args.teacher:
        draw_terminal_grid(schedule, f"TEACHER {args.teacher}", view_type="teacher", target=args.teacher, config=cfg)
    elif args.semester:
        draw_terminal_grid(schedule, f"SEMESTER {args.semester}", view_type="semester", target=args.semester, config=cfg)
    else:
        draw_all_semesters_overview(schedule, config=cfg)
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    from .exporter import export_to_pdf

    cfg = _load_cfg(args.config)
    schedule = load_active_schedule(args.schedule, overlay_dir=args.overlay_dir)
    out_file = export_to_pdf(schedule, args.out, export_type=args.type, target=args.target, config=cfg)
    print(f"Exported PDF to {out_file}")
    return 0


def _cmd_benchmark(args: argparse.Namespace) -> int:
    cfg = _load_cfg(args.config)
    courses = load_courses(args.workload)
    priorities = load_priorities(args.priority)
    backends = ["cpsat", "milp"] if HAS_ORTOOLS else ["milp"]

    rows = []
    for backend in backends:
        res = solve_timetable(courses, priorities, cfg, backend=backend, time_limit_sec=args.time_limit)
        report = verify_schedule(res.schedule, courses, cfg) if res.schedule else None
        rows.append(
            {
                "backend": backend,
                "status": res.status,
                "solve_time_ms": round(res.solve_time_ms, 2),
                "objective_value": res.objective_value,
                "verified": report.valid if report else False,
            }
        )
    print(json.dumps({"ortools_available": HAS_ORTOOLS, "results": rows}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="timetable-solver",
        description="OR-Tools CP-SAT & SciPy HiGHS MILP Academic Timetable and Substitution Engine",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_solve = sub.add_parser("solve", help="Optimize a timetable from workload CSV")
    p_solve.add_argument("--workload", required=True, help="Path to workload CSV")
    p_solve.add_argument("--priority", default=None, help="Path to subject priority CSV")
    p_solve.add_argument("--config", default=None, help="Path to institutional config JSON")
    p_solve.add_argument("--out", default=None, help="Write resulting schedule JSON")
    p_solve.add_argument("--backend", default="auto", choices=["auto", "cpsat", "milp"])
    p_solve.add_argument("--time-limit", type=float, default=45.0)
    p_solve.add_argument("--json", action="store_true")
    p_solve.set_defaults(func=_cmd_solve)

    p_verify = sub.add_parser("verify", help="Verify all hard constraints on a schedule JSON")
    p_verify.add_argument("--schedule", required=True)
    p_verify.add_argument("--workload", required=True)
    p_verify.add_argument("--config", default=None)
    p_verify.add_argument("--overlay-dir", default="archive")
    p_verify.add_argument("--with-overlays", action="store_true")
    p_verify.add_argument("--json", action="store_true")
    p_verify.set_defaults(func=_cmd_verify)

    p_sub = sub.add_parser("substitute", help="Rank substitutes or apply weekly substitution overlay")
    p_sub.add_argument("--schedule", required=True)
    p_sub.add_argument("--config", default=None)
    p_sub.add_argument("--overlay-dir", default="archive")
    p_sub.add_argument("--week-id", default=None)
    p_sub.add_argument("--teacher", default=None)
    p_sub.add_argument("--day", type=int, default=None)
    p_sub.add_argument("--period", type=int, default=None)
    p_sub.add_argument("--semester", default=None)
    p_sub.add_argument("--assign", default=None)
    p_sub.add_argument("--auto", action="store_true", help="Assign lowest-workload free candidate")
    p_sub.add_argument("--self-study", action="store_true")
    p_sub.add_argument("--clear-week", action="store_true")
    p_sub.set_defaults(func=_cmd_substitute)

    p_view = sub.add_parser("view", help="Display Rich terminal timetable grid")
    p_view.add_argument("--schedule", required=True)
    p_view.add_argument("--config", default=None)
    p_view.add_argument("--overlay-dir", default="archive")
    p_view.add_argument("--semester", default=None)
    p_view.add_argument("--teacher", default=None)
    p_view.set_defaults(func=_cmd_view)

    p_exp = sub.add_parser("export", help="Export timetable PDF")
    p_exp.add_argument("--schedule", required=True)
    p_exp.add_argument("--config", default=None)
    p_exp.add_argument("--overlay-dir", default="archive")
    p_exp.add_argument("--type", default="semester", choices=["semester", "teacher"])
    p_exp.add_argument("--target", default="ALL")
    p_exp.add_argument("--out", required=True)
    p_exp.set_defaults(func=_cmd_export)

    p_bench = sub.add_parser("benchmark", help="Benchmark installed optimization backends")
    p_bench.add_argument("--workload", required=True)
    p_bench.add_argument("--priority", default=None)
    p_bench.add_argument("--config", default=None)
    p_bench.add_argument("--time-limit", type=float, default=45.0)
    p_bench.set_defaults(func=_cmd_benchmark)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
