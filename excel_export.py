"""Build a nicely formatted Excel workbook for a pay period report, grouped by house."""
import io
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter


PRIMARY_FILL = PatternFill("solid", fgColor="2E4A6B")
PRIMARY_FONT = Font(bold=True, color="FFFFFF", size=12)
GROUP_FILL = PatternFill("solid", fgColor="4A6B8B")
GROUP_FONT = Font(bold=True, color="FFFFFF", size=11)
SUBTOTAL_FILL = PatternFill("solid", fgColor="C09B5C")
SUBTOTAL_FONT = Font(bold=True, color="FFFFFF", size=11)
TOTAL_FILL = PatternFill("solid", fgColor="F2E8D0")
TOTAL_FONT = Font(bold=True, size=13)
OPEN_FILL = PatternFill("solid", fgColor="FFD6D6")
THIN = Side(border_style="thin", color="D0D0D0")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

HOUSE_LABELS = {
    "FOH": "Front of House",
    "BOH": "Back of House",
    "Unclassified": "Unclassified (new hires)",
}


def build_workbook(period_label: str, report: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Pay Period"

    # Title block
    ws["A1"] = "Pay Period Report"
    ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = period_label
    ws["A2"].font = Font(italic=True, size=12, color="555555")

    # Column widths: Employee, Role, Raw Hrs, Rounded Hrs, Rate, Est. Pay
    widths = [28, 14, 12, 15, 11, 13]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    num_cols = 6
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)

    headers = ["Employee", "Role", "Raw Hours", "Rounded Hours", "Wage Rate", "Estimated Pay"]
    header_row = 4
    for col, label in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col, value=label)
        cell.fill = PRIMARY_FILL
        cell.font = PRIMARY_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER

    row_cursor = header_row + 1

    for group in report["groups"]:
        house_label = HOUSE_LABELS.get(group["house"], group["house"])
        subtotal = group["subtotal"]

        gh = ws.cell(row=row_cursor, column=1,
                     value=f"{house_label}  —  {subtotal['employee_count']} employees")
        gh.fill = GROUP_FILL
        gh.font = GROUP_FONT
        gh.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws.merge_cells(start_row=row_cursor, start_column=1,
                       end_row=row_cursor, end_column=num_cols)
        for c in range(1, num_cols + 1):
            ws.cell(row=row_cursor, column=c).border = BORDER
        row_cursor += 1

        for row in group["rows"]:
            ws.cell(row=row_cursor, column=1, value=row["name"])
            ws.cell(row=row_cursor, column=2, value=row["role"])
            ws.cell(row=row_cursor, column=3, value=row["raw_hours"])
            ws.cell(row=row_cursor, column=4, value=row["rounded_hours"])
            ws.cell(row=row_cursor, column=5, value=row["wage_rate"])
            ws.cell(row=row_cursor, column=6, value=row["estimated_pay"])
            ws.cell(row=row_cursor, column=3).number_format = "0.00"
            ws.cell(row=row_cursor, column=4).number_format = "0.00"
            ws.cell(row=row_cursor, column=5).number_format = '"$"#,##0.00'
            ws.cell(row=row_cursor, column=6).number_format = '"$"#,##0.00'
            for c in range(1, num_cols + 1):
                ws.cell(row=row_cursor, column=c).border = BORDER
            if row["has_open_shift"]:
                for c in range(1, num_cols + 1):
                    ws.cell(row=row_cursor, column=c).fill = OPEN_FILL
            row_cursor += 1

        ws.cell(row=row_cursor, column=1, value=f"{house_label} subtotal")
        ws.cell(row=row_cursor, column=4, value=subtotal["rounded_hours"])
        ws.cell(row=row_cursor, column=6, value=subtotal["estimated_pay"])
        ws.cell(row=row_cursor, column=4).number_format = "0.00"
        ws.cell(row=row_cursor, column=6).number_format = '"$"#,##0.00'
        for c in range(1, num_cols + 1):
            cell = ws.cell(row=row_cursor, column=c)
            cell.fill = SUBTOTAL_FILL
            cell.font = SUBTOTAL_FONT
            cell.border = BORDER
        row_cursor += 1
        row_cursor += 1  # spacer

    totals = report["totals"]
    ws.cell(row=row_cursor, column=1, value="GRAND TOTAL")
    ws.cell(row=row_cursor, column=4, value=totals["total_rounded_hours"])
    ws.cell(row=row_cursor, column=6, value=totals["total_estimated_pay"])
    ws.cell(row=row_cursor, column=4).number_format = "0.00"
    ws.cell(row=row_cursor, column=6).number_format = '"$"#,##0.00'
    for c in range(1, num_cols + 1):
        cell = ws.cell(row=row_cursor, column=c)
        cell.fill = TOTAL_FILL
        cell.font = TOTAL_FONT
        cell.border = BORDER

    ws.freeze_panes = "A5"

    buf = io.BytesIO()
    wb.save(buf)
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
    data = build_workbook(p.label, rep)
    out = f"pay_period_{p.start_iso}_to_{p.end_iso}.xlsx"
    with open(out, "wb") as f:
        f.write(data)
    print(f"Wrote {out} ({len(data)} bytes)")
