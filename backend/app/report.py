"""Builds the one-click PDF report (A4) with the college logo."""
import base64
import io
from datetime import timedelta

from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Circle, Drawing, Ellipse, Line, Polygon, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .report_logo import LOGO_B64

INK = colors.HexColor("#0d2b36")
SEA = colors.HexColor("#127c8c")
MUTED = colors.HexColor("#5b7580")
LINE = colors.HexColor("#c9d9de")
STATUS_COLOR = {"Normal": "#1f8a5b", "Warning": "#b97a00", "Critical": "#c8372d", "No signal": "#5b7580"}

H1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=20, textColor=INK, leading=22)
SUB = ParagraphStyle("sub", fontName="Helvetica", fontSize=10, textColor=MUTED, leading=13)
H2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=12, textColor=SEA, spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=9, textColor=INK, leading=12)
SMALL = ParagraphStyle("small", fontName="Helvetica", fontSize=8, textColor=MUTED, leading=10)
CELL = ParagraphStyle("cell", fontName="Helvetica", fontSize=8.5, textColor=INK, leading=10)


def _ist(dt, seconds=False):
    fmt = "%d %b %Y, %H:%M:%S" if seconds else "%d %b %Y, %H:%M"
    return (dt + timedelta(hours=5, minutes=30)).strftime(fmt)


def _num(v, nd=1, unit=""):
    return "-" if v is None else f"{v:.{nd}f}{unit}"


def _mark():
    d = Drawing(36, 36)
    d.add(Circle(18, 18, 17, fillColor=colors.HexColor("#1aa5b8"), strokeColor=None))
    d.add(Ellipse(16, 15, 8, 4.6, fillColor=colors.white, strokeColor=None))
    d.add(Polygon([24, 15, 31, 20, 31, 10], fillColor=colors.white, strokeColor=None))
    d.add(Circle(11.5, 16, 1.2, fillColor=colors.HexColor("#0d5f6b"), strokeColor=None))
    d.add(Line(18, 31, 18, 25, strokeColor=colors.white, strokeWidth=1.2))
    d.add(Line(14.5, 29, 21.5, 27, strokeColor=colors.white, strokeWidth=1.2))
    d.add(Line(21.5, 29, 14.5, 27, strokeColor=colors.white, strokeWidth=1.2))
    return d


def _table(rows, widths, header=True, extra=None):
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    style = [
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE), ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e4f1f4")),
                  ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
    t.setStyle(TableStyle(style + (extra or [])))
    return t


def _chart(series, width):
    names = [n for n, v in series.items() if len(v) > 1]
    if not names:
        return Paragraph("Not enough readings in the last hour to draw a graph.", BODY)
    h = 46 * mm
    d = Drawing(width, h)
    lp = LinePlot()
    lp.x, lp.y, lp.width, lp.height = 28, 20, width - 40, h - 36
    lp.data = [[(i, v) for i, v in enumerate(series[n])] for n in names]
    palette = ["#127c8c", "#d98a00", "#6b4fbb"]
    for i in range(len(names)):
        lp.lines[i].strokeColor = colors.HexColor(palette[i % 3])
        lp.lines[i].strokeWidth = 1.2
        lp.lines[i].symbol = None
    lp.xValueAxis.labelTextFormat = lambda v: ""
    lp.xValueAxis.visibleTicks = 0
    lp.yValueAxis.labels.fontSize = 7
    lp.yValueAxis.labels.fontName = "Helvetica"
    lp.yValueAxis.labelTextFormat = "%.0f"
    lp.yValueAxis.gridStrokeColor = LINE
    lp.yValueAxis.visibleGrid = 1
    d.add(lp)
    x = 30
    for i, n in enumerate(names):
        d.add(Line(x, h - 8, x + 12, h - 8, strokeColor=colors.HexColor(palette[i % 3]), strokeWidth=2))
        d.add(String(x + 16, h - 11, n, fontName="Helvetica", fontSize=8, fillColor=INK))
        x += 70
    d.add(String(28, 6, "Temperature in \u00b0C, readings of the last hour (oldest to newest)", fontName="Helvetica",
                 fontSize=7, fillColor=MUTED))
    return d


def build_pdf(data: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=16 * mm, title="KARE ColdCare report", author="KARE ColdCare")
    width = A4[0] - 32 * mm
    story = []

    logo = Image(io.BytesIO(base64.b64decode(LOGO_B64)), width=20 * mm, height=20 * mm)
    head = Table([[logo, _mark(), [Paragraph("KARE ColdCare", H1),
                                   Paragraph("Fish quality and smart cold storage report", SUB),
                                   Paragraph(f"Generated: {_ist(data['generated'])} IST", SUB)]]],
                 colWidths=[24 * mm, 14 * mm, width - 38 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, 0), 1.2, SEA),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [head, Spacer(1, 4)]

    # 1. rooms
    story.append(Paragraph("1. Cold rooms now", H2))
    rows = [["Room", "Status", "Now \u00b0C", "Humidity %", "Highest 24 h", "Average 24 h", "Lowest 24 h", "Fish batches"]]
    extra = []
    for i, r in enumerate(data["rooms"], start=1):
        rows.append([r["room"], r["status"], _num(r["temp"]), _num(r["hum"], 0), _num(r["max24"]),
                     _num(r["avg24"]), _num(r["min24"]), str(r["batches"])])
        extra += [("TEXTCOLOR", (1, i), (1, i), colors.HexColor(STATUS_COLOR[r["status"]])),
                  ("FONTNAME", (1, i), (1, i), "Helvetica-Bold")]
    story.append(_table(rows, [20 * mm, 22 * mm, 19 * mm, 22 * mm, 24 * mm, 24 * mm, 24 * mm, 21 * mm], extra=extra))

    # 2. chart
    story.append(Paragraph("2. Temperature trend", H2))
    story.append(_chart(data["series"], width))

    # 3. alerts
    story.append(Paragraph("3. Alerts in the last 24 hours", H2))
    sm = data["alert_summary"]
    rows = [["Room", "Critical", "Warning"]] + [[n, str(c["critical"]), str(c["warning"])] for n, c in sm.items()]
    story.append(_table(rows, [30 * mm, 25 * mm, 25 * mm]))
    story.append(Spacer(1, 4))
    if data["recent_alerts"]:
        rows = [["Time (IST)", "Level", "Message"]] + [
            [_ist(a["time"], True), a["level"].capitalize(), Paragraph(a["message"], CELL)] for a in data["recent_alerts"]]
        story.append(_table(rows, [34 * mm, 20 * mm, width - 54 * mm]))
    else:
        story.append(Paragraph("No alerts in the last 24 hours.", BODY))

    # 4. batches
    story.append(Paragraph("4. Fish batches", H2))
    if data["batches"]:
        rows = [["Batch", "Species", "Weight", "Room", "Freshness (AI)", "Confidence", "Arrived (IST)"]]
        for b in data["batches"]:
            conf = "-" if b["confidence"] is None else f"{b['confidence'] * 100:.0f}%"
            rows.append([b["code"], Paragraph(b["species"], CELL), f"{b['weight']:g} kg", b["room"],
                         b["label"] or "Not checked", conf, _ist(b["arrived"])])
        story.append(_table(rows, [28 * mm, 30 * mm, 18 * mm, 18 * mm, 32 * mm, 20 * mm, width - 146 * mm]))
        if data["batch_total"] > len(data["batches"]):
            story.append(Paragraph(f"Showing the newest {len(data['batches'])} of {data['batch_total']} batches.", SMALL))
    else:
        story.append(Paragraph("No fish batches stored yet.", BODY))

    # 5. limits
    lim = data["limits"]
    story.append(Paragraph("5. Alert limits in use", H2))
    story.append(Paragraph(
        f"Warning from {lim['warn_temp']:g} \u00b0C. Critical from {lim['crit_temp']:g} \u00b0C. "
        f"Humidity allowed between {lim['min_hum']:g}% and {lim['max_hum']:g}%.", BODY))

    story.append(Spacer(1, 10))
    story.append(Paragraph(
        "Notes: Sensor readings in this prototype are simulated. The freshness result comes from an AI model "
        "that looks at a fish eye photo. It is a visual screening tool and not a food safety certificate. "
        "The shelf-life number on the website is a simple estimate.", SMALL))

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(16 * mm, 9 * mm, "KARE ColdCare - Final-year project - Kalasalingam Academy of Research and Education")
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"Page {doc_.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()