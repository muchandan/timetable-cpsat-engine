"""Configurable Rich terminal timetable renderer."""

from __future__ import annotations

from typing import Any

from .config import TimetableConfig


def _format_semester_cell(info: dict[str, Any] | None) -> str:
    if not info:
        return "[dim]FREE[/dim]"
    if info.get("is_sub"):
        if info.get("teacher") == "Self-Study":
            return "[bold magenta]Self-Study[/bold magenta]"
        return f"[bold magenta]{info['subject'][:10]}\n(SUB: {info['teacher']})[/bold magenta]"
    is_lab = "lab" in info.get("type", "").lower() or "proj" in info.get("subject", "").lower()
    color = "cyan" if is_lab else "white"
    return f"[{color}]{info['subject'][:10]}\n({info['teacher']})[/{color}]"


def _format_teacher_cell(
    period_slots: dict[str, dict[str, Any]], target_teacher: str
) -> str:
    for sem in sorted(period_slots.keys()):
        info = period_slots[sem]
        if info.get("teacher") == target_teacher or info.get("orig_teacher") == target_teacher:
            if info.get("is_sub"):
                if info.get("orig_teacher") == target_teacher:
                    return "[bold red]ABSENT[/bold red]\n[dim](Covered)[/dim]"
                return f"[bold magenta]S{sem} (SUB)[/bold magenta]\n[magenta]{info['subject'][:10]}[/magenta]"
            is_lab = "lab" in info.get("type", "").lower() or "proj" in info.get("subject", "").lower()
            color = "cyan" if is_lab else "green"
            return f"[{color}]S{sem}[/{color}]\n[{color}]{info['subject'][:10]}[/{color}]"
    return "[dim]FREE[/dim]"


def draw_terminal_grid(
    schedule: dict[str, dict[str, dict[str, dict[str, Any]]]],
    title: str,
    view_type: str = "semester",
    target: str | None = None,
    config: TimetableConfig | None = None,
    console: Any = None,
) -> None:
    """Render a semester or instructor timetable grid in the terminal using Rich."""
    from rich import box
    from rich.console import Console
    from rich.table import Table

    cfg = config or TimetableConfig()
    out = console or Console()
    resolved_target = target if target is not None else title.split()[-1]
    blackout_set = set(cfg.blackout_slots)
    break_set = set(cfg.breaks_after_period)

    table = Table(
        title=f"\n[bold yellow]{title}[/bold yellow]",
        box=box.ROUNDED,
        show_lines=True,
        header_style="bold cyan",
        title_justify="center",
    )
    table.add_column("DAY", style="bold white", justify="center", vertical="middle")

    for p_idx, label in enumerate(cfg.period_labels):
        short_time = label.split("-")[0]
        table.add_column(f"P{p_idx + 1}\n{short_time}", justify="center", vertical="middle")
        if p_idx in break_set:
            sep_label = "L" if p_idx == cfg.breaks_after_period[-1] and len(break_set) > 1 else "B"
            table.add_column(sep_label, style="bold red", justify="center", vertical="middle")

    for d_idx, day_name in enumerate(cfg.days):
        row = [day_name[:3].upper()]
        for p_idx in range(cfg.num_periods):
            period_slots = schedule.get(str(d_idx), {}).get(str(p_idx), {})
            if (d_idx, p_idx) in blackout_set:
                row.append("[dim]-[/dim]")
            elif view_type == "semester":
                row.append(_format_semester_cell(period_slots.get(str(resolved_target))))
            else:
                row.append(_format_teacher_cell(period_slots, str(resolved_target)))

            if p_idx in break_set:
                is_last = p_idx == cfg.breaks_after_period[-1] and len(break_set) > 1
                row.append("L\nU\nN\nC\nH" if is_last else "B\nR\nE\nA\nK")
        table.add_row(*row)

    out.print(table)


def draw_all_semesters_overview(
    schedule: dict[str, dict[str, dict[str, dict[str, Any]]]],
    config: TimetableConfig | None = None,
    console: Any = None,
) -> None:
    """Print grid tables for every semester present in schedule."""
    cfg = config or TimetableConfig()
    sems = sorted({sem for d in schedule.values() for p in d.values() for sem in p.keys()})
    for sem in sems:
        draw_terminal_grid(
            schedule,
            title=f"SEMESTER {sem}",
            view_type="semester",
            target=sem,
            config=cfg,
            console=console,
        )
