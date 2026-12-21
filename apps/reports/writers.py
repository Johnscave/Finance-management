
import csv
import io

from django.http import HttpResponse

from apps.accounts.currencies import format_amount

from .data import ReportData

CT = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain; charset=utf-8",
    "pdf": "application/pdf",
}


def _money(r: ReportData, v) -> str:
    return "—" if v is None else format_amount(v, r.currency)


def _code_money(r: ReportData, v) -> str:
    if v is None:
        return "-"
    from decimal import Decimal
    from apps.accounts.currencies import symbol_for
    txt = format_amount(Decimal(v), r.currency)
    sign = txt[0] if txt[0] in "+-" else ""
    return f"{sign}{r.currency} {txt[len(sign) + len(symbol_for(r.currency)):]}"


def _summary_rows(r: ReportData, money):
    return [("Period", f"{r.start:%d %b %Y} – {r.end:%d %b %Y}"), ("Finance profile", r.profile_name),
            ("Income", money(r, r.income)), ("Expenses", money(r, r.expenses)), ("Savings", money(r, r.savings)),
            ("Profit / Loss", money(r, r.profit_loss)), ("Budget", money(r, r.budget)),
            ("Remaining budget", money(r, r.remaining))]


def to_csv(r: ReportData) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"Finsight report — {r.profile_name}"])
    w.writerow(["Generated", r.generated_on.isoformat(), "Currency", r.currency]); w.writerow([])
    w.writerow(["SUMMARY"])
    for k, v in [("Period start", r.start), ("Period end", r.end), ("Income", r.income), ("Expenses", r.expenses),
                 ("Savings", r.savings), ("Profit/Loss", r.profit_loss), ("Budget", r.budget),
                 ("Remaining budget", r.remaining)]:
        w.writerow([k, v])
    w.writerow([]); w.writerow(["CATEGORY BREAKDOWN"]); w.writerow(["Category", "Total", "Share %"])
    for c in r.categories:
        w.writerow([c["name"], c["total"], c["share"]])
    w.writerow([]); w.writerow(["MAJOR EXPENSES"]); w.writerow(["Date", "Category", "Note", "Amount"])
    for m in r.major_expenses:
        w.writerow([m["date"], m["category"], m["note"], m["amount"]])
    w.writerow([]); w.writerow(["SPENDING INSIGHTS"])
    for i in r.insights:
        w.writerow([i])
    w.writerow([]); w.writerow(["UPCOMING RECURRING PAYMENTS (next 30 days)"]); w.writerow(["Payment", "Due", "Amount", "Status"])
    for u in r.upcoming:
        w.writerow([u["title"], u["due"], u["amount"] if u["amount"] is not None else "", u["risk"]])
    w.writerow([]); w.writerow(["ALL TRANSACTIONS"]); w.writerow(["Date", "Type", "Category", "Note", "Amount"])
    for t in r.transactions:
        w.writerow([t["date"], t["type"], t["category"], t["note"], t["amount"]])
    text = buf.getvalue()
    return ("\ufeff" + _neutralise(text)).encode("utf-8")


def _neutralise(text: str) -> str:
    out = []
    for row in csv.reader(io.StringIO(text)):
        out.append(["'" + c if c and c[0] in "=+@" or (c and c[0] == "-" and not _is_number(c)) else c for c in row])
    b = io.StringIO()
    csv.writer(b).writerows(out)
    return b.getvalue()


def _is_number(c: str) -> bool:
    try:
        float(c)
        return True
    except ValueError:
        return False


def to_txt(r: ReportData) -> bytes:
    L = [f"FINSIGHT REPORT — {r.profile_name}", "=" * 60, f"Prepared for {r.user_name} on {r.generated_on:%d %b %Y}", ""]
    L += [f"{k:<18}{v}" for k, v in _summary_rows(r, _money)]
    L += ["", "CATEGORY BREAKDOWN", "-" * 60]
    L += [f"{c['name']:<24}{_money(r, c['total']):>16}  {c['share']}%" for c in r.categories] or ["No expenses."]
    L += ["", "MAJOR EXPENSES", "-" * 60]
    L += [f"{m['date']:%d %b %Y}  {m['category']:<18}{_money(r, m['amount']):>14}  {m['note']}" for m in r.major_expenses] or ["None."]
    L += ["", "SPENDING INSIGHTS", "-" * 60] + [f"* {i}" for i in r.insights] or ["None."]
    L += ["", "UPCOMING RECURRING PAYMENTS (next 30 days)", "-" * 60]
    L += [f"{u['due']:%d %b %Y}  {u['title']:<24}{_money(r, u['amount']):>14}  {u['risk']}" for u in r.upcoming] or ["None."]
    return "\n".join(L).encode("utf-8")


def to_xlsx(r: ReportData) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    head = Font(bold=True, color="FFFFFF"); fill = PatternFill("solid", fgColor="4F46E5")
    num = "#,##0.00"

    def sheet(title, header, rows, widths, money_cols=()):
        ws = wb.create_sheet(title)
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = head, fill
        for row in rows:
            ws.append(row)
        for col in money_cols:
            for cell in ws[col][1:]:
                cell.number_format = num
        for i, wd in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = wd
        return ws

    ws = wb.active; ws.title = "Summary"
    ws.append(["Finsight report", r.profile_name]); ws["A1"].font = Font(bold=True, size=14)
    ws.append(["Period", f"{r.start:%d %b %Y} – {r.end:%d %b %Y}"]); ws.append(["Currency", r.currency]); ws.append([])
    for k, v in [("Income", r.income), ("Expenses", r.expenses), ("Savings", r.savings), ("Profit / Loss", r.profit_loss),
                 ("Budget", r.budget), ("Remaining budget", r.remaining)]:
        ws.append([k, float(v)]); ws.cell(ws.max_row, 2).number_format = num
    ws.column_dimensions["A"].width = 22; ws.column_dimensions["B"].width = 30
    sheet("Categories", ["Category", "Total", "Share %"], [[c["name"], float(c["total"]), float(c["share"])] for c in r.categories], [26, 16, 10], "B")
    sheet("Major expenses", ["Date", "Category", "Note", "Amount"], [[m["date"], m["category"], m["note"], float(m["amount"])] for m in r.major_expenses], [14, 20, 36, 16], "D")
    sheet("Insights", ["Insight"], [[i] for i in r.insights], [120])
    sheet("Upcoming payments", ["Payment", "Due", "Amount", "Status"], [[u["title"], u["due"], float(u["amount"]) if u["amount"] is not None else None, u["risk"]] for u in r.upcoming], [26, 14, 16, 16], "C")
    sheet("Transactions", ["Date", "Type", "Category", "Note", "Amount"], [[t["date"], t["type"], t["category"], t["note"], float(t["amount"])] for t in r.transactions], [14, 12, 20, 36, 16], "E")
    out = io.BytesIO(); wb.save(out)
    return out.getvalue()


def to_docx(r: ReportData) -> bytes:
    from docx import Document
    doc = Document()
    doc.add_heading(f"Finsight report — {r.profile_name}", 0)
    doc.add_paragraph(f"Prepared for {r.user_name} · {r.start:%d %b %Y} – {r.end:%d %b %Y} · generated {r.generated_on:%d %b %Y}")

    def table(header, rows):
        t = doc.add_table(rows=1, cols=len(header)); t.style = "Light Grid Accent 1"
        for i, h in enumerate(header):
            t.rows[0].cells[i].text = h
        for row in rows:
            cells = t.add_row().cells
            for i, v in enumerate(row):
                cells[i].text = str(v)
    doc.add_heading("Summary", 1); table(["Item", "Value"], _summary_rows(r, _money)[2:])
    doc.add_heading("Category breakdown", 1)
    table(["Category", "Total", "Share"], [[c["name"], _money(r, c["total"]), f"{c['share']}%"] for c in r.categories] or [["No expenses", "", ""]])
    doc.add_heading("Major expenses", 1)
    table(["Date", "Category", "Note", "Amount"], [[f"{m['date']:%d %b %Y}", m["category"], m["note"], _money(r, m["amount"])] for m in r.major_expenses] or [["None", "", "", ""]])
    doc.add_heading("Spending insights", 1)
    for i in r.insights or ["No insights yet — add more transactions."]:
        doc.add_paragraph(i, style="List Bullet")
    doc.add_heading("Upcoming recurring payments (next 30 days)", 1)
    table(["Payment", "Due", "Amount", "Status"], [[u["title"], f"{u['due']:%d %b %Y}", _money(r, u["amount"]), u["risk"]] for u in r.upcoming] or [["None", "", "", ""]])
    out = io.BytesIO(); doc.save(out)
    return out.getvalue()


def to_pdf(r: ReportData) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    st = getSampleStyleSheet()
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Finsight report — {r.profile_name}")
    money = _code_money

    def tbl(header, rows, widths=None):
        data = [header] + (rows or [["None"] + [""] * (len(header) - 1)])
        t = Table([[Paragraph(escape(str(c)), st["BodyText"]) for c in row] for row in data], colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E0E7FF")),
                               ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t

    S = [Paragraph(f"Finsight report — {escape(r.profile_name)}", st["Title"]),
         Paragraph(f"{escape(r.user_name)} · {r.start:%d %b %Y} – {r.end:%d %b %Y} · generated {r.generated_on:%d %b %Y}", st["Normal"]),
         Spacer(1, 8), Paragraph("Summary", st["Heading2"]),
         tbl(["Item", "Value"], [[k, v] for k, v in _summary_rows(r, money)[2:]], [60 * mm, 60 * mm]),
         Paragraph("Category breakdown", st["Heading2"]),
         tbl(["Category", "Total", "Share"], [[c["name"], money(r, c["total"]), f"{c['share']}%"] for c in r.categories]),
         Paragraph("Major expenses", st["Heading2"]),
         tbl(["Date", "Category", "Note", "Amount"], [[f"{m['date']:%d %b %Y}", m["category"], m["note"], money(r, m["amount"])] for m in r.major_expenses]),
         Paragraph("Spending insights", st["Heading2"])]
    S += [Paragraph("• " + escape(i), st["BodyText"]) for i in r.insights] or [Paragraph("None yet.", st["BodyText"])]
    S += [Paragraph("Upcoming recurring payments (next 30 days)", st["Heading2"]),
          tbl(["Payment", "Due", "Amount", "Status"], [[u["title"], f"{u['due']:%d %b %Y}", money(r, u["amount"]), u["risk"]] for u in r.upcoming])]
    doc.build(S)
    return out.getvalue()


WRITERS = {"csv": to_csv, "xlsx": to_xlsx, "docx": to_docx, "txt": to_txt, "pdf": to_pdf}


def render_response(fmt: str, r: ReportData) -> HttpResponse:
    body = WRITERS[fmt](r)
    resp = HttpResponse(body, content_type=CT[fmt])
    safe = "".join(ch if ch.isalnum() else "-" for ch in r.profile_name).strip("-").lower() or "report"
    resp["Content-Disposition"] = f'attachment; filename="finsight-{safe}-{r.start}-to-{r.end}.{fmt}"'
    resp["Cache-Control"] = "no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
