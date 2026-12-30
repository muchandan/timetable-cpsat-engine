"""Schedule conflict checking and optional interactive draft slot editing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import TimetableConfig
from .storage import load_schedule, save_schedule


def check_conflict(
    schedule: dict[str, dict[str, dict[str, dict[str, Any]]]],
    day_idx: int | str,
    period_idx: int | str,
    new_teacher: str,
    current_sem: int | str,
    config: TimetableConfig | None = None,
) -> str | None:
    """Return conflicting semester string if new_teacher is already scheduled at (day, period), else None."""
    cfg = config or TimetableConfig()
    if not new_teacher or new_teacher == "FREE" or cfg.is_shared_staff(new_teacher):
        return None

    slot_map = schedule.get(str(day_idx), {}).get(str(period_idx), {})
    for sem, info in slot_map.items():
        if str(sem) != str(current_sem) and info.get("teacher") == new_teacher:
            return str(sem)
    return None


def update_schedule_slot(
    schedule: dict[str, dict[str, dict[str, dict[str, Any]]]],
    day_idx: int | str,
    period_idx: int | str,
    semester: int | str,
    new_assignment: dict[str, Any] | None,
    config: TimetableConfig | None = None,
) -> tuple[bool, str | None]:
    """Apply or clear a single schedule slot after blackout and teacher conflict checks."""
    cfg = config or TimetableConfig()
    d_int, p_int = int(day_idx), int(period_idx)

    if not (0 <= d_int < cfg.num_days and 0 <= p_int < cfg.num_periods):
        return False, f"Slot ({d_int}, {p_int}) is outside configured grid bounds."
    if (d_int, p_int) in set(cfg.blackout_slots):
        return False, f"Slot ({d_int}, {p_int}) is a configured blackout slot."

    d_key, p_key, s_key = str(d_int), str(p_int), str(semester)
    day_map = schedule.setdefault(d_key, {})
    period_map = day_map.setdefault(p_key, {})

    if new_assignment is None:
        period_map.pop(s_key, None)
        return True, None

    conflict_sem = check_conflict(
        schedule, d_int, p_int, new_assignment.get("teacher", ""), s_key, cfg
    )
    if conflict_sem is not None:
        return False, f"{new_assignment['teacher']} already teaches Sem {conflict_sem} at ({d_int}, {p_int})."

    period_map[s_key] = dict(new_assignment)
    return True, None


def edit_draft_interactive(
    draft_path: str | Path,
    active_teachers: list[str],
    active_subjects: list[str],
    config: TimetableConfig | None = None,
) -> None:
    """Launch an interactive prompt-driven draft editor when questionary & rich are installed."""
    import questionary
    from rich.console import Console
    from .visualizer import draw_all_semesters_overview

    cfg = config or TimetableConfig()
    console = Console()
    schedule = load_schedule(draft_path)
    day_choices = list(cfg.days)
    period_choices = [f"P{idx + 1} ({label})" for idx, label in enumerate(cfg.period_labels)]
    semesters = sorted({sem for d in schedule.values() for p in d.values() for sem in p.keys()})

    while True:
        draw_all_semesters_overview(schedule, cfg, console=console)
        action = questionary.select(
            "Draft Editor Action:",
            choices=["Edit a Class Slot", "Save & Exit Editor", "Discard Edits & Exit"],
        ).ask()

        if action == "Save & Exit Editor":
            save_schedule(draft_path, schedule)
            console.print(f"[green]Saved edits to {draft_path}[/green]")
            return
        if action in (None, "Discard Edits & Exit"):
            console.print("[yellow]Edits discarded.[/yellow]")
            return

        day_str = questionary.select("Select Day:", choices=day_choices).ask()
        if not day_str:
            continue
        d_idx = day_choices.index(day_str)

        p_str = questionary.select("Select Period:", choices=period_choices).ask()
        if not p_str:
            continue
        p_idx = period_choices.index(p_str)

        sem = questionary.select("Select Semester:", choices=semesters).ask()
        if not sem:
            continue

        new_teacher = questionary.autocomplete(
            "New Teacher (or FREE to clear):", choices=active_teachers + ["FREE"]
        ).ask()
        if not new_teacher:
            continue
        if new_teacher.upper() == "FREE":
            ok, err = update_schedule_slot(schedule, d_idx, p_idx, sem, None, cfg)
            console.print("[green]Slot cleared.[/green]" if ok else f"[red]{err}[/red]")
            continue

        new_subject = questionary.autocomplete("New Subject:", choices=active_subjects).ask()
        if not new_subject:
            continue
        new_type = questionary.select("Type:", choices=["Theory", "Lab", "Activity"]).ask() or "Theory"

        ok, err = update_schedule_slot(
            schedule,
            d_idx,
            p_idx,
            sem,
            {"subject": new_subject, "teacher": new_teacher, "type": new_type},
            cfg,
        )
        console.print("[green]Slot updated.[/green]" if ok else f"[red]{err}[/red]")
