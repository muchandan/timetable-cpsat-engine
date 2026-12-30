"""Cross-platform PDF timetable exporter driven by TimetableConfig."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import TimetableConfig


def export_to_pdf(
    schedule: dict[str, dict[str, dict[str, dict[str, Any]]]],
    output_path: str | Path,
    export_type: str = "semester",
    target: str = "ALL",
    config: TimetableConfig | None = None,
) -> Path:
    """Render semester or instructor timetables to a formatted landscape A4 PDF."""
    try:
        from fpdf import FPDF
    except ImportError as exc:
        raise ImportError("fpdf2 is required for PDF export (`pip install fpdf2`).") from exc

    cfg = config or TimetableConfig()
    blackout_set = set(cfg.blackout_slots)
    break_after = list(cfg.breaks_after_period)

    class _TimetablePDF(FPDF):
        def header(self) -> None:
            self.set_font("helvetica", "B", 13)
            self.cell(0, 8, cfg.institution_title, align="C", new_x="LMARGIN", new_y="NEXT")
            self.set_font("helvetica", "B", 10)
            self.cell(0, 6, cfg.academic_term, align="C", new_x="LMARGIN", new_y="NEXT")
            self.ln(4)

    pdf = _TimetablePDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)

    if target == "ALL":
        if export_type == "semester":
            pages = sorted({sem for d in schedule.values() for p in d.values() for sem in p.keys()})
        else:
            pages = sorted(
                {
                    info["teacher"]
                    for d in schedule.values()
                    for p in d.values()
                    for info in p.values()
                    if info.get("teacher") and not cfg.is_shared_staff(info["teacher"])
                }
            )
    else:
        pages = [str(target)]

    for page_target in pages:
        pdf.add_page()
        pdf.set_font("helvetica", "B", 10)
        label = (
            f"Instructor: {page_target} | Dept: {cfg.department_short}"
            if export_type == "teacher"
            else f"Semester: {page_target} | Dept: {cfg.department_short}"
        )
        pdf.cell(120, 6, label, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
        start_y = pdf.get_y()

        legend: dict[str, int] = {}
        grid_data: dict[int, dict[int, str]] = {d: {} for d in range(cfg.num_days)}

        for d_idx in range(cfg.num_days):
            for p_idx in range(cfg.num_periods):
                legend_key = ""
                period_slots = schedule.get(str(d_idx), {}).get(str(p_idx), {})
                if export_type == "semester":
                    sem_data = period_slots.get(str(page_target))
                    if sem_data:
                        if sem_data.get("is_sub"):
                            legend_key = f"{sem_data['subject']} - [SUB: {sem_data['teacher']}]"
                        else:
                            legend_key = f"{sem_data['subject']} - {sem_data['teacher']}"
                else:
                    for sem, info in period_slots.items():
                        if info.get("teacher") == page_target:
                            tag = " [COVERING]" if info.get("is_sub") else ""
                            legend_key = f"Sem {sem} - {info['subject']}{tag}"
                            break

                if legend_key:
                    if legend_key not in legend:
                        legend[legend_key] = len(legend) + 1
                    grid_data[d_idx][p_idx] = str(legend[legend_key])
                else:
                    grid_data[d_idx][p_idx] = "-"

        # Header columns
        day_w = 15
        period_w = 20
        break_w = 5
        col_widths = [day_w]
        headers = ["DAY"]
        for p_idx, p_label in enumerate(cfg.period_labels):
            col_widths.append(period_w)
            headers.append(p_label.replace("-", "-\n"))
            if p_idx in break_after:
                col_widths.append(break_w)
                headers.append("L" if p_idx == break_after[-1] and len(break_after) > 1 else "B")

        pdf.set_font("helvetica", "B", 8)
        for idx, hdr in enumerate(headers):
            if hdr in ("B", "L"):
                pdf.set_fill_color(220, 220, 220)
                pdf.cell(col_widths[idx], 10, hdr, border=1, align="C", fill=True)
            else:
                x, y = pdf.get_x(), pdf.get_y()
                pdf.multi_cell(col_widths[idx], 5 if "\n" in hdr else 10, hdr, border=1, align="C")
                pdf.set_xy(x + col_widths[idx], y)
        pdf.ln(10)

        row_h = 10
        for d_idx, day_name in enumerate(cfg.days):
            pdf.set_font("helvetica", "B", 10)
            pdf.cell(day_w, row_h, day_name[:3].upper(), border=1, align="C")
            for p_idx in range(cfg.num_periods):
                text = "-" if (d_idx, p_idx) in blackout_set else grid_data[d_idx][p_idx]
                pdf.cell(period_w, row_h, text, border=1, align="C")
                if p_idx in break_after:
                    pdf.set_fill_color(220, 220, 220)
                    pdf.cell(break_w, row_h, "", border=1, align="C", fill=True)
            pdf.ln(row_h)

        # Legend box
        x_offset = 10 + sum(col_widths) + 5
        legend_w = max(60, 275 - sum(col_widths))
        pdf.set_y(start_y)
        pdf.set_x(x_offset)
        pdf.set_font("helvetica", "B", 9)
        pdf.cell(legend_w, 10, "Subjects & Faculty", border=1, align="C", new_x="LEFT", new_y="NEXT")

        for text, num in sorted(legend.items(), key=lambda item: item[1]):
            pdf.set_x(x_offset)
            is_sub = "[SUB" in text or "[COVERING]" in text
            pdf.set_font("helvetica", "B" if is_sub else "", 8)
            pdf.cell(legend_w, 6, f"{num}. {text}"[:60], border="LRB", align="L", new_x="LEFT", new_y="NEXT")

    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(out_file))
    return out_file
