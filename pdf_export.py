"""Build a print-ready PDF for a pay period report, grouped by house.

Mirrors `excel_export.build_workbook` so the PDF download contains the same
data the spreadsheet does — employees grouped FOH / BOH / Unclassified,
per-group subtotals, grand total at the bottom, open-shift rows tinted.
"""
import io
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
)


# Korean BBQ-leaning palette to keep the PDF visually consistent with the app.
PRIMARY = colors.HexColor("#9A1B1B")
PRIMARY_DARK = colors.HexColor("#6E1010")
ACCENT = colors.HexColor("#D4A15C")
ACCENT_DARK = colors.HexColor("#A87A3C")
TEXT = colors.HexColor("#1F1510")
MUTED = colors.HexColor("#7B6D63")
SUBTOTAL_BG = colors.HexColor("#F5E5C8")
TOTAL_BG = colors.HexColor("#FCEFD8")
GROUP_BG = colors.HexColor("#9A1B1B")
HEADER_BG = colors.HexColor("#3A2A20")
OPEN_BG = colors.HexColor("#FFE5DC")
ROW_ALT = colors.HexColor("#FBF5EB")
BORDER = colors.HexColor("#E8DFD2")

HOUSE_LABELS = {
    "FOH": "Front of House",
    "BOH": "Back of House",
    "Unclassified": "Unclassified (new hires)",
}


def _money(v) -> str:
    try:
        return f"${float(v):,.2f}"
    except (TypeError, ValueError):
        return "$0.00"


def _hours(v) -> str:
    try:
        return f"{float(v):.2f}"
    except (TypeError, ValueError):
        return "0.00"


def build_pdf(period_label: str, report: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.55 * inch,
        rightMargin=0.55 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.55 * inch,
        title=f"Pay Period — {period_label}",
        author="FixMyShift",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "Title", parent=styles["Title"],
        fontName="Helvetica-Bold", fontSize=18,
        textColor=TEXT, leading=22, spaceAfter=2,
    )
    sub_style = ParagraphStyle(
        "Sub", parent=styles["Normal"],
        fontName="Helvetica", fontSize=11,
        textColor=MUTED, leading=14, spaceAfter=14,
    )

    story = [
        Paragraph("Pay Period Report", title_style),
        Paragraph(period_label, sub_style),
    ]

    col_widths = [2.0 * inch, 1.05 * inch, 0.85 * inch, 1.0 * inch, 0.85 * inch, 1.05 * inch]

    header_row = [
        "Employee", "Role", "Raw Hrs", "Rounded Hrs", "Wage", "Est. Pay",
    ]

    for group in report.get("groups", []):
        house_label = HOUSE_LABELS.get(group["house"], group["house"])
        subtotal = group["subtotal"]

        # Group header row spanning all columns
        data = [[
            f"{house_label}  —  {subtotal['employee_count']} employees",
            "", "", "", "", "",
        ], header_row]

        open_row_indices = []
        for row in group["rows"]:
            data.append([
                row.get("name", ""),
                row.get("role", "") or "—",
                _hours(row.get("raw_hours")),
                _hours(row.get("rounded_hours")),
                _money(row.get("wage_rate")),
                _money(row.get("estimated_pay")),
            ])
            if row.get("has_open_shift"):
                open_row_indices.append(len(data) - 1)

        # Subtotal
        subtotal_idx = len(data)
        data.append([
            f"{house_label} subtotal",
            "", "",
            _hours(subtotal.get("rounded_hours")),
            "",
            _money(subtotal.get("estimated_pay")),
        ])

        table = Table(data, colWidths=col_widths, repeatRows=2)

        style_cmds = [
            # Group banner (row 0)
            ("SPAN", (0, 0), (-1, 0)),
            ("BACKGROUND", (0, 0), (-1, 0), GROUP_BG),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 11),
            ("LEFTPADDING", (0, 0), (-1, 0), 8),
            ("TOPPADDING", (0, 0), (-1, 0), 7),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 7),

            # Column header (row 1)
            ("BACKGROUND", (0, 1), (-1, 1), HEADER_BG),
            ("TEXTCOLOR", (0, 1), (-1, 1), colors.white),
            ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
            ("FONTSIZE", (0, 1), (-1, 1), 9),
            ("ALIGN", (0, 1), (1, 1), "LEFT"),
            ("ALIGN", (2, 1), (-1, 1), "RIGHT"),
            ("LEFTPADDING", (0, 1), (-1, 1), 6),
            ("RIGHTPADDING", (0, 1), (-1, 1), 6),
            ("TOPPADDING", (0, 1), (-1, 1), 6),
            ("BOTTOMPADDING", (0, 1), (-1, 1), 6),

            # Body rows
            ("FONTNAME", (0, 2), (-1, -2), "Helvetica"),
            ("FONTSIZE", (0, 2), (-1, -2), 9.5),
            ("TEXTCOLOR", (0, 2), (-1, -2), TEXT),
            ("ALIGN", (0, 2), (1, -2), "LEFT"),
            ("ALIGN", (2, 2), (-1, -2), "RIGHT"),
            ("LEFTPADDING", (0, 2), (-1, -2), 6),
            ("RIGHTPADDING", (0, 2), (-1, -2), 6),
            ("TOPPADDING", (0, 2), (-1, -2), 5),
            ("BOTTOMPADDING", (0, 2), (-1, -2), 5),

            # Subtotal row
            ("BACKGROUND", (0, subtotal_idx), (-1, subtotal_idx), SUBTOTAL_BG),
            ("FONTNAME", (0, subtotal_idx), (-1, subtotal_idx), "Helvetica-Bold"),
            ("FONTSIZE", (0, subtotal_idx), (-1, subtotal_idx), 10),
            ("TEXTCOLOR", (0, subtotal_idx), (-1, subtotal_idx), TEXT),
            ("ALIGN", (0, subtotal_idx), (1, subtotal_idx), "LEFT"),
            ("ALIGN", (2, subtotal_idx), (-1, subtotal_idx), "RIGHT"),
            ("TOPPADDING", (0, subtotal_idx), (-1, subtotal_idx), 6),
            ("BOTTOMPADDING", (0, subtotal_idx), (-1, subtotal_idx), 6),

            # Borders
            ("LINEBELOW", (0, 1), (-1, 1), 0.5, BORDER),
            ("LINEBELOW", (0, 2), (-1, -2), 0.25, BORDER),
            ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ]
        # Zebra-stripe employee rows for readability
        for i in range(2, subtotal_idx):
            if (i - 2) % 2 == 1:
                style_cmds.append(("BACKGROUND", (0, i), (-1, i), ROW_ALT))
        # Open-shift rows tinted danger
        for i in open_row_indices:
            style_cmds.append(("BACKGROUND", (0, i), (-1, i), OPEN_BG))
            style_cmds.append(("TEXTCOLOR", (0, i), (-1, i), PRIMARY_DARK))
            style_cmds.append(("FONTNAME", (0, i), (-1, i), "Helvetica-Bold"))

        table.setStyle(TableStyle(style_cmds))
        story.append(table)
        story.append(Spacer(1, 0.18 * inch))

    # Grand total
    totals = report.get("totals", {})
    grand = [[
        "GRAND TOTAL",
        "", "",
        _hours(totals.get("total_rounded_hours")),
        "",
        _money(totals.get("total_estimated_pay")),
    ]]
    grand_table = Table(grand, colWidths=col_widths)
    grand_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), TOTAL_BG),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 12),
        ("TEXTCOLOR", (0, 0), (-1, 0), PRIMARY_DARK),
        ("ALIGN", (0, 0), (1, 0), "LEFT"),
        ("ALIGN", (2, 0), (-1, 0), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, 0), 8),
        ("RIGHTPADDING", (0, 0), (-1, 0), 8),
        ("TOPPADDING", (0, 0), (-1, 0), 9),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 9),
        ("BOX", (0, 0), (-1, 0), 0.7, ACCENT_DARK),
    ]))
    story.append(grand_table)

    # Footer note
    footer_style = ParagraphStyle(
        "Footer", parent=styles["Normal"],
        fontName="Helvetica-Oblique", fontSize=8.5,
        textColor=MUTED, leading=11, spaceBefore=16,
    )
    story.append(Spacer(1, 0.1 * inch))
    story.append(Paragraph(
        "Generated by FixMyShift · Chris' Korean BBQ. "
        "Hours rounded per company policy. Open-shift rows highlighted "
        "indicate employees who did not clock out — confirm before paying.",
        footer_style,
    ))

    doc.build(story)
    return buf.getvalue()


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    from homebase_client import HomebaseClient
    from pay_period import current_period
    from report import build_report

    p = current_period()
    client = HomebaseClient()
    tcs = client.list_timecards(p.start, p.end)
    rep = build_report(tcs)
    data = build_pdf(p.label, rep)
    out = f"pay_period_{p.start_iso}_to_{p.end_iso}.pdf"
    with open(out, "wb") as f:
        f.write(data)
    print(f"Wrote {out} ({len(data)} bytes)")
