# Timetable CP-SAT & MILP Engine

**`timetable-cpsat-engine`** is a configurable academic timetable optimization and weekly substitution management engine. It formulates institutional scheduling as an integer constraint optimization problem solved via **Google OR-Tools CP-SAT** (`ortools`) or **SciPy HiGHS MILP** (`scipy.optimize.milp`), validates solutions against an independent hard-constraint verifier, and manages teacher absences through non-destructive weekly JSON overlays.

---

## Architecture

```mermaid
flowchart LR
  CSV["workload.csv + priority.csv"] --> Loader["storage.py"]
  Cfg["institutional_config.json"] --> Solver["solver.py (CP-SAT / HiGHS MILP)"]
  Loader --> Solver
  Solver --> Master["MASTER_TIMETABLE.json (Immutable)"]
  Solver --> Verifier["verifier.py (Hard Invariant Audit)"]
  Master --> Sub["substitution.py (Load-Ranked Cover)"]
  Sub --> Overlay["OVERRIDE_YYYY-Www.json"]
  Master --> Active["load_active_schedule()"]
  Overlay --> Active
  Active --> Views["visualizer.py / exporter.py (Rich TUI + PDF)"]
```

---

## Constraint Formulation

### Hard Constraints
- **Credit Hour Satisfaction:** Each course receives its exact weekly hour requirement across the configured week grid.
- **Zero Faculty & Cohort Collisions:** Real faculty members (`not is_shared_staff`) and semester cohorts teach/attend at most one slot per period.
- **Classroom Concurrency Cap:** Limits simultaneous `Theory` sessions across cohorts (`max_concurrent_theory_rooms`).
- **Paired Contiguous Lab Blocks:** Couples designated period pairs (e.g. `(0,1)`, `(2,3)`, `(4,5)`) and forbids labs during excluded slots (`lab_excluded_periods`).
- **Mandatory First Period & Blackouts:** Enforces non-empty opening periods across active days while keeping configured blackout cells (`blackout_slots`) empty.
- **Daily Spread & Burnout Limits:** Caps daily theory hours per subject (`<= 1`), daily activity hours (`<= 2`), daily instructor load (`max_daily_teacher_hours`), and weekly early-morning assignments (`max_teacher_first_periods_per_week`).

### Soft Objectives (Maximized)
- Priority-weighted preference for morning `Theory` slots and late-afternoon penalties (`p >= num_periods - 2`).
- Afternoon preference for `Lab` blocks and late-afternoon affinity for `Project` courses.
- Consecutive lab-day avoidance (`-100` penalty via reified `OnlyEnforceIf` boolean variables in CP-SAT and exact linearized indicator constraints in HiGHS MILP).

---

## Quickstart

### Install

Minimal core install (includes SciPy HiGHS MILP backend):
```bash
pip install -e .
```

Full install with Google OR-Tools CP-SAT, Rich terminal tables, interactive TUI, and PDF export:
```bash
pip install -e ".[all]"
```

### CLI Usage

1. **Generate and verify a master schedule** (`--backend auto` selects `cpsat` when `ortools` is installed, else `milp`):
   ```bash
   python3 -m timetable_engine solve \
     --workload sample_data/workload.csv \
     --priority sample_data/priority.csv \
     --config sample_data/institutional_config.json \
     --out MASTER_TIMETABLE.json
   ```

2. **Independently verify any schedule JSON:**
   ```bash
   python3 -m timetable_engine verify \
     --schedule MASTER_TIMETABLE.json \
     --workload sample_data/workload.csv \
     --config sample_data/institutional_config.json
   ```

3. **List workload-ranked substitutes or apply a weekly override:**
   ```bash
   # Inspect ranked candidates for FAC_02 on Day 0, Period 0
   python3 -m timetable_engine substitute \
     --schedule MASTER_TIMETABLE.json \
     --teacher FAC_02 --day 0 --period 0

   # Assign the lowest-load free instructor to this week's overlay
   python3 -m timetable_engine substitute \
     --schedule MASTER_TIMETABLE.json \
     --teacher FAC_02 --day 0 --period 0 --auto
   ```

4. **Render Rich terminal grids or export multi-page PDF:**
   ```bash
   python3 -m timetable_engine view --schedule MASTER_TIMETABLE.json --semester 3
   python3 -m timetable_engine export --schedule MASTER_TIMETABLE.json --type semester --target ALL --out exports/semesters.pdf
   ```

   ![Semester 3 Rich Terminal Timetable](assets/cli_view_semester3.png)

   ![Exported Semester PDF Timetable (Page 1)](assets/pdf_export_semester.png)

5. **Benchmark installed optimization backends:**
   ```bash
   python3 -m timetable_engine benchmark \
     --workload sample_data/workload.csv \
     --priority sample_data/priority.csv
   ```

### Sample CLI Output (`solve`, `verify`, `substitute`, `benchmark`)

![CLI Solve Verify Substitute Benchmark Output](assets/cli_solve_verify_bench.png)

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## License

Licensed under the [Apache License 2.0](LICENSE).
