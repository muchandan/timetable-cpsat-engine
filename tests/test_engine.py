import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from timetable_engine import Course, HAS_ORTOOLS, TimetableConfig, solve_timetable, verify_schedule
from timetable_engine.editor import check_conflict, update_schedule_slot
from timetable_engine.storage import (
    clear_weekly_substitutions,
    load_active_schedule,
    load_courses,
    load_priorities,
    save_schedule,
)
from timetable_engine.substitution import apply_substitution, find_substitute_candidates

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_CFG = ROOT / "sample_data" / "institutional_config.json"
SAMPLE_WORKLOAD = ROOT / "sample_data" / "workload.csv"
SAMPLE_PRIORITY = ROOT / "sample_data" / "priority.csv"


class TimetableEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = TimetableConfig.from_json(SAMPLE_CFG)
        cls.courses = load_courses(SAMPLE_WORKLOAD)
        cls.priorities = load_priorities(SAMPLE_PRIORITY)

    def test_milp_solves_sample_workload_and_passes_verifier(self) -> None:
        result = solve_timetable(
            self.courses, self.priorities, self.cfg, backend="milp", time_limit_sec=30.0
        )
        self.assertEqual(result.status, "OPTIMAL")
        self.assertIsNotNone(result.schedule)
        report = verify_schedule(result.schedule, self.courses, self.cfg)
        self.assertTrue(report.valid, msg=f"Violations: {report.violations}")
        self.assertEqual(report.stats["total_courses"], len(self.courses))

    @unittest.skipUnless(HAS_ORTOOLS, "ortools not installed in this environment")
    def test_cpsat_solves_sample_workload_and_passes_verifier(self) -> None:
        result = solve_timetable(
            self.courses, self.priorities, self.cfg, backend="cpsat", time_limit_sec=30.0
        )
        self.assertIn(result.status, ("OPTIMAL", "FEASIBLE"))
        self.assertIsNotNone(result.schedule)
        report = verify_schedule(result.schedule, self.courses, self.cfg)
        self.assertTrue(report.valid, msg=f"Violations: {report.violations}")

    def test_infeasible_workload_reports_infeasible(self) -> None:
        tiny_cfg = TimetableConfig(days=["Mon"], period_labels=["P1", "P2"], lab_block_pairs=[], blackout_slots=[])
        impossible = [
            Course("FAC_01", 3, "TheoryA", "Theory", 3),  # More hours than slots
        ]
        res = solve_timetable(impossible, {}, tiny_cfg, backend="milp", time_limit_sec=10.0)
        self.assertEqual(res.status, "INFEASIBLE")
        self.assertIsNone(res.schedule)

    def test_verifier_catches_teacher_conflict_and_unpaired_lab(self) -> None:
        cfg = TimetableConfig(
            days=["Mon", "Tue"],
            period_labels=["P1", "P2", "P3"],
            lab_block_pairs=[(0, 1)],
            lab_excluded_periods=[2],
            activity_excluded_periods=[],
            blackout_slots=[],
            require_first_period=False,
        )
        courses = [
            Course("FAC_01", 3, "Algo", "Theory", 1),
            Course("FAC_01", 5, "ML", "Theory", 1),
            Course("FAC_02", 3, "LabA", "Lab", 2),
        ]
        bad_schedule = {
            "0": {
                "0": {
                    "3": {"subject": "Algo", "teacher": "FAC_01", "type": "Theory"},
                    "5": {"subject": "ML", "teacher": "FAC_01", "type": "Theory"},  # double-booked
                },
                "1": {
                    "3": {"subject": "LabA", "teacher": "FAC_02", "type": "Lab"},  # unpaired lab (missing p=0)
                },
                "2": {},
            },
            "1": {"0": {}, "1": {}, "2": {}},
        }
        report = verify_schedule(bad_schedule, courses, cfg)
        self.assertFalse(report.valid)
        joined = "\n".join(report.violations)
        self.assertIn("Teacher double-booked", joined)
        self.assertIn("Unpaired lab block", joined)

    def test_substitution_ranking_and_overlay_rollback(self) -> None:
        cfg = TimetableConfig(days=["Mon"], period_labels=["P1", "P2", "P3"], blackout_slots=[])
        master = {
            "0": {
                "0": {
                    "3": {"subject": "OS", "teacher": "FAC_01", "type": "Theory"},
                    "5": {"subject": "Algo", "teacher": "FAC_02", "type": "Theory"},
                },
                "1": {
                    "3": {"subject": "CN", "teacher": "FAC_02", "type": "Theory"},
                    "5": {"subject": "DB", "teacher": "FAC_03", "type": "Theory"},
                },
                "2": {
                    "3": {"subject": "AI", "teacher": "FAC_04", "type": "Theory"},
                },
            }
        }
        # At day=0, period=0: FAC_02 is busy. FAC_03 (load 1) and FAC_04 (load 1) are free.
        candidates = find_substitute_candidates(master, "FAC_01", 0, 0, cfg)
        candidate_names = [name for name, _ in candidates]
        self.assertNotIn("FAC_01", candidate_names)
        self.assertNotIn("FAC_02", candidate_names)
        self.assertEqual(candidate_names[0], "FAC_03")

        with tempfile.TemporaryDirectory() as tmp:
            master_path = Path(tmp) / "MASTER.json"
            overlay_dir = Path(tmp) / "archive"
            save_schedule(master_path, master)

            apply_substitution(
                day_idx=0,
                period_idx=0,
                semester=3,
                orig_slot=master["0"]["0"]["3"],
                substitute_teacher="FAC_03",
                absent_teacher="FAC_01",
                overlay_dir=overlay_dir,
                week_id="2026-W51",
            )
            active = load_active_schedule(master_path, overlay_dir=overlay_dir, week_id="2026-W51")
            self.assertEqual(active["0"]["0"]["3"]["teacher"], "FAC_03")
            self.assertTrue(active["0"]["0"]["3"]["is_sub"])

            self.assertTrue(clear_weekly_substitutions(overlay_dir=overlay_dir, week_id="2026-W51"))
            restored = load_active_schedule(master_path, overlay_dir=overlay_dir, week_id="2026-W51")
            self.assertEqual(restored["0"]["0"]["3"]["teacher"], "FAC_01")

    def test_editor_allows_period_3_and_5_and_blocks_conflicts(self) -> None:
        cfg = TimetableConfig()
        sched = {str(d): {str(p): {} for p in range(cfg.num_periods)} for d in range(cfg.num_days)}
        ok1, err1 = update_schedule_slot(
            sched, 0, 2, 3, {"subject": "Algo", "teacher": "FAC_01", "type": "Theory"}, cfg
        )
        ok2, err2 = update_schedule_slot(
            sched, 0, 4, 3, {"subject": "ML", "teacher": "FAC_02", "type": "Theory"}, cfg
        )
        self.assertTrue(ok1, msg=err1)
        self.assertTrue(ok2, msg=err2)

        # Conflict in another semester at day=0, period=2
        self.assertEqual(check_conflict(sched, 0, 2, "FAC_01", 5, cfg), "3")
        ok_bad, err_bad = update_schedule_slot(
            sched, 0, 2, 5, {"subject": "OS", "teacher": "FAC_01", "type": "Theory"}, cfg
        )
        self.assertFalse(ok_bad)
        self.assertIn("FAC_01", err_bad or "")

        # Shared staff exempt from cross-semester conflicts
        self.assertIsNone(check_conflict(sched, 0, 2, "Staff_S5", 5, cfg))

    def test_cli_solve_verify_and_substitute_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "master.json"
            overlay_dir = Path(tmp) / "archive"

            solve_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "timetable_engine",
                    "solve",
                    "--workload",
                    str(SAMPLE_WORKLOAD),
                    "--priority",
                    str(SAMPLE_PRIORITY),
                    "--config",
                    str(SAMPLE_CFG),
                    "--out",
                    str(out_json),
                    "--backend",
                    "milp",
                    "--json",
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=True,
            )
            solve_payload = json.loads(solve_proc.stdout)
            self.assertTrue(solve_payload["verified"])

            verify_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "timetable_engine",
                    "verify",
                    "--schedule",
                    str(out_json),
                    "--workload",
                    str(SAMPLE_WORKLOAD),
                    "--config",
                    str(SAMPLE_CFG),
                    "--json",
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=True,
            )
            verify_payload = json.loads(verify_proc.stdout)
            self.assertTrue(verify_payload["valid"])

            sub_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "timetable_engine",
                    "substitute",
                    "--schedule",
                    str(out_json),
                    "--config",
                    str(SAMPLE_CFG),
                    "--overlay-dir",
                    str(overlay_dir),
                    "--teacher",
                    "FAC_01",
                    "--day",
                    "0",
                    "--auto",
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("Assigned ", sub_proc.stdout)


if __name__ == "__main__":
    unittest.main()
