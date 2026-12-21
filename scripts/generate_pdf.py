"""Generate an organized, submission-ready PDF report for SCM-4166 (Student ID: 2124165)."""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm, mm
from reportlab.platypus import (
    HRFlowable,
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.graphics.shapes import Drawing, Line, Rect, String, Polygon

REPO_ROOT = Path(__file__).resolve().parent.parent
SHOTS_DIR = REPO_ROOT / "evidence" / "screenshots"
OUT_PDF = REPO_ROOT / "SCM-4166_Report_2124165.pdf"

NAVY = colors.HexColor("#0F172A")
BLUE = colors.HexColor("#1D4ED8")
SLATE = colors.HexColor("#334155")
MUTED = colors.HexColor("#64748B")
LIGHT_BG = colors.HexColor("#F1F5F9")
BORDER = colors.HexColor("#CBD5E1")
GREEN = colors.HexColor("#15803D")
AMBER = colors.HexColor("#B45309")
AMBER_BG = colors.HexColor("#FFFBEB")


def add_header_footer(canvas, doc):
    canvas.saveState()
    w, h = A4
    if doc.page > 1:
        # Subtle header bar
        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.6)
        canvas.line(18 * mm, h - 14 * mm, w - 18 * mm, h - 14 * mm)
        canvas.setFont("Helvetica-Bold", 8.5)
        canvas.setFillColor(BLUE)
        canvas.drawString(18 * mm, h - 11.5 * mm, "SCM-4166 | Library: Loan / Copy Availability")
        canvas.setFont("Helvetica", 8.5)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(w - 18 * mm, h - 11.5 * mm, "Student ID: 2124165  |  Python 3.12")
    # Footer
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.5)
    canvas.line(18 * mm, 13 * mm, w - 18 * mm, 13 * mm)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 8.5 * mm, "Software Configuration Management — Practical Assignment Evidence Report")
    canvas.drawRightString(w - 18 * mm, 8.5 * mm, f"Page {doc.page}")
    canvas.restoreState()


def build_architecture_diagram() -> Drawing:
    d = Drawing(490, 175)
    # Client box
    d.add(Rect(10, 62, 110, 56, rx=6, ry=6, fillColor=LIGHT_BG, strokeColor=BLUE, strokeWidth=1.2))
    d.add(String(65, 96, "Client / Tests", fontName="Helvetica-Bold", fontSize=9.5, textAnchor="middle", fillColor=NAVY))
    d.add(String(65, 82, "curl / Swagger /", fontName="Helvetica", fontSize=7.5, textAnchor="middle", fillColor=SLATE))
    d.add(String(65, 71, "WS / SOAP Client", fontName="Helvetica", fontSize=7.5, textAnchor="middle", fillColor=SLATE))

    # Service A box
    d.add(Rect(175, 22, 145, 135, rx=6, ry=6, fillColor=colors.HexColor("#EFF6FF"), strokeColor=BLUE, strokeWidth=1.4))
    d.add(String(247.5, 140, "Service A: Loan Service", fontName="Helvetica-Bold", fontSize=9.5, textAnchor="middle", fillColor=BLUE))
    d.add(String(247.5, 126, "scm-4166-loan-service:v1.0.0", fontName="Helvetica", fontSize=7, textAnchor="middle", fillColor=MUTED))
    d.add(Rect(187, 94, 121, 24, rx=3, ry=3, fillColor=colors.white, strokeColor=BORDER, strokeWidth=0.7))
    d.add(String(247.5, 103, "REST + OpenAPI (:8000)", fontName="Helvetica-Bold", fontSize=7.5, textAnchor="middle", fillColor=NAVY))
    d.add(Rect(187, 64, 121, 24, rx=3, ry=3, fillColor=colors.white, strokeColor=BORDER, strokeWidth=0.7))
    d.add(String(247.5, 73, "WebSocket + JWT (:8000)", fontName="Helvetica-Bold", fontSize=7.5, textAnchor="middle", fillColor=NAVY))
    d.add(Rect(187, 34, 121, 24, rx=3, ry=3, fillColor=colors.HexColor("#FEF3C7"), strokeColor=AMBER, strokeWidth=0.7))
    d.add(String(247.5, 43, "SOAP 1.1 + WSDL (:8001)*", fontName="Helvetica-Bold", fontSize=7.5, textAnchor="middle", fillColor=AMBER))

    # Service B box
    d.add(Rect(368, 42, 114, 96, rx=6, ry=6, fillColor=colors.HexColor("#ECFDF5"), strokeColor=GREEN, strokeWidth=1.4))
    d.add(String(425, 120, "Service B", fontName="Helvetica-Bold", fontSize=9.5, textAnchor="middle", fillColor=GREEN))
    d.add(String(425, 107, "Availability Service", fontName="Helvetica-Bold", fontSize=8, textAnchor="middle", fillColor=GREEN))
    d.add(String(425, 93, "gRPC / proto3 (:50051)*", fontName="Helvetica", fontSize=7.2, textAnchor="middle", fillColor=NAVY))
    d.add(Rect(378, 52, 94, 30, rx=3, ry=3, fillColor=colors.white, strokeColor=BORDER, strokeWidth=0.7))
    d.add(String(425, 68, "Atomic In-Memory", fontName="Helvetica", fontSize=7.2, textAnchor="middle", fillColor=SLATE))
    d.add(String(425, 57, "4186 / 4191 / 4196", fontName="Helvetica-Bold", fontSize=7.2, textAnchor="middle", fillColor=NAVY))

    # Arrows Client -> Service A
    d.add(Line(120, 90, 173, 90, strokeColor=BLUE, strokeWidth=1.3))
    d.add(Polygon([173, 90, 166, 93.5, 166, 86.5], fillColor=BLUE, strokeColor=BLUE))
    d.add(String(146.5, 96, "HTTP / WS", fontName="Helvetica-Bold", fontSize=7, textAnchor="middle", fillColor=BLUE))
    d.add(String(146.5, 79, "+ HS256 JWT", fontName="Helvetica", fontSize=6.8, textAnchor="middle", fillColor=SLATE))

    # Arrows Service A -> Service B
    d.add(Line(320, 90, 366, 90, strokeColor=GREEN, strokeWidth=1.3))
    d.add(Polygon([366, 90, 359, 93.5, 359, 86.5], fillColor=GREEN, strokeColor=GREEN))
    d.add(String(343, 96, "gRPC", fontName="Helvetica-Bold", fontSize=7.2, textAnchor="middle", fillColor=GREEN))
    d.add(String(343, 79, "internal h2c", fontName="Helvetica", fontSize=6.5, textAnchor="middle", fillColor=SLATE))

    d.add(String(245, 7, "* Internal ClusterIP services in Kubernetes namespace scm-4166 (accessed via local port-forwarding for testing).", fontName="Helvetica-Oblique", fontSize=7.2, textAnchor="middle", fillColor=MUTED))
    return d


def scaled_image(img_path: Path, max_w: float, max_h: float) -> Image:
    with PILImage.open(img_path) as im:
        iw, ih = im.size
    ratio = min(max_w / iw, max_h / ih)
    return Image(str(img_path), width=iw * ratio, height=ih * ratio)


def boxed_screenshot(img_path: Path, caption: str, styles, max_w: float = 17.2 * cm, max_h: float = 12.2 * cm):
    img = scaled_image(img_path, max_w=max_w, max_h=max_h)
    tbl = Table([[img]], colWidths=[max_w + 4])
    tbl.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ]
        )
    )
    return [tbl, Spacer(1, 3), Paragraph(caption, styles["Caption"]), Spacer(1, 10)]


def main() -> None:
    doc = SimpleDocTemplate(
        str(OUT_PDF),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="SCM-4166 Practical Assignment Report - Student 2124165",
        author="Student ID 2124165",
    )

    base = getSampleStyleSheet()
    styles = {
        "CoverEyebrow": ParagraphStyle("CoverEyebrow", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=10, textColor=colors.HexColor("#93C5FD"), alignment=TA_LEFT, spaceAfter=6),
        "CoverTitle": ParagraphStyle("CoverTitle", parent=base["Title"], fontName="Helvetica-Bold", fontSize=24, leading=30, textColor=colors.white, alignment=TA_LEFT, spaceAfter=8),
        "CoverSub": ParagraphStyle("CoverSub", parent=base["Normal"], fontName="Helvetica", fontSize=12, leading=16, textColor=colors.HexColor("#E2E8F0"), alignment=TA_LEFT),
        "H1": ParagraphStyle("H1", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=14.5, leading=18, textColor=NAVY, spaceBefore=10, spaceAfter=6),
        "H2": ParagraphStyle("H2", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=11.5, leading=15, textColor=BLUE, spaceBefore=8, spaceAfter=4),
        "Body": ParagraphStyle("Body", parent=base["Normal"], fontName="Helvetica", fontSize=9.4, leading=13.5, textColor=SLATE, spaceAfter=5),
        "Bullet": ParagraphStyle("Bullet", parent=base["Normal"], fontName="Helvetica", fontSize=9.2, leading=13, textColor=SLATE, leftIndent=12, spaceAfter=3),
        "Code": ParagraphStyle("Code", parent=base["Code"], fontName="Courier", fontSize=8.0, leading=10.5, textColor=NAVY, backColor=LIGHT_BG, borderPadding=6),
        "Caption": ParagraphStyle("Caption", parent=base["Normal"], fontName="Helvetica-Oblique", fontSize=8.2, textColor=MUTED, alignment=TA_CENTER, spaceAfter=4),
        "TableCell": ParagraphStyle("TableCell", parent=base["Normal"], fontName="Helvetica", fontSize=8.4, leading=11, textColor=SLATE),
        "TableHead": ParagraphStyle("TableHead", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=colors.white),
        "WarnBox": ParagraphStyle("WarnBox", parent=base["Normal"], fontName="Helvetica", fontSize=8.8, leading=12.5, textColor=colors.HexColor("#78350F")),
    }

    story = []

    # ---------------- COVER PAGE ----------------
    banner = Table(
        [
            [
                Paragraph("SOFTWARE CONFIGURATION MANAGEMENT  |  PRACTICAL ASSIGNMENT", styles["CoverEyebrow"]),
            ],
            [
                Paragraph("Microservices &amp; API Integration<br/>Library: Loan / Copy Availability", styles["CoverTitle"]),
            ],
            [
                Paragraph("REST &bull; OpenAPI/Swagger &bull; SOAP 1.1 &bull; gRPC (proto3) &bull; WebSocket &bull; JWT Security &bull; Docker, Kubernetes &amp; CI/CD", styles["CoverSub"]),
            ],
        ],
        colWidths=[17.4 * cm],
    )
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), NAVY),
                ("LEFTPADDING", (0, 0), (-1, -1), 22),
                ("RIGHTPADDING", (0, 0), (-1, -1), 22),
                ("TOPPADDING", (0, 0), (0, 0), 18),
                ("BOTTOMPADDING", (0, -1), (0, -1), 18),
                ("LINEBELOW", (0, -1), (-1, -1), 4, BLUE),
            ]
        )
    )
    story.append(banner)
    story.append(Spacer(1, 10))

    meta_rows = [
        [Paragraph("Parameter", styles["TableHead"]), Paragraph("Assigned Value", styles["TableHead"])],
        [Paragraph("<b>Student ID</b>", styles["TableCell"]), Paragraph("2124165", styles["TableCell"])],
        [Paragraph("<b>Last Digit &rarr; Project</b>", styles["TableCell"]), Paragraph("5 &rarr; <b>Library: Loan / Copy availability</b>", styles["TableCell"])],
        [Paragraph("<b>Assignment Number (N)</b>", styles["TableCell"]), Paragraph("Last 4 digits + 1 = 4165 + 1 = <b>4166</b>", styles["TableCell"])],
        [Paragraph("<b>Business Rule</b>", styles["TableCell"]), Paragraph("A borrower may hold no more than <b>3 active copies</b> across all titles.", styles["TableCell"])],
        [Paragraph("<b>Initial Resource Capacities</b>", styles["TableCell"]), Paragraph("<b>4166-R1:</b> 4186 (<i>Clean Architecture</i>) &bull; <b>4166-R2:</b> 4191 (<i>Software Configuration Management</i>) &bull; <b>4166-R3:</b> 4196 (<i>Designing Data-Intensive Applications</i>)", styles["TableCell"])],
        [Paragraph("<b>Kubernetes Namespace</b>", styles["TableCell"]), Paragraph("scm-4166", styles["TableCell"])],
        [Paragraph("<b>Container Images</b>", styles["TableCell"]), Paragraph("scm-4166-loan-service:v1.0.0 &nbsp;|&nbsp; scm-4166-availability-service:v1.0.0", styles["TableCell"])],
        [Paragraph("<b>Technology Stack</b>", styles["TableCell"]), Paragraph("Python 3.12, FastAPI, Uvicorn, gRPC / proto3, lxml (SOAP 1.1), WebSockets, PyJWT (HS256), pytest", styles["TableCell"])],
        [Paragraph("<b>Instructor</b>", styles["TableCell"]), Paragraph("Dr. Youssef Senousy &mdash; Lectures 4, 5, and 6 (Total marks: 15)", styles["TableCell"])],
        [Paragraph("<b>Repository Folder</b>", styles["TableCell"]), Paragraph("SCM-4166 (Git initialized on branch <i>main</i>, clean commit history, no secrets committed)", styles["TableCell"])],
    ]
    meta_tbl = Table(meta_rows, colWidths=[5.4 * cm, 12.0 * cm])
    meta_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), BLUE),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 4.2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.2),
            ]
        )
    )
    story.append(meta_tbl)
    story.append(Spacer(1, 10))

    story.append(Paragraph("System Architecture Overview", styles["H2"]))
    story.append(build_architecture_diagram())
    story.append(Spacer(1, 6))

    note_box = Table(
        [[Paragraph(
            "<b>Verification Summary:</b> Tasks 1–7(a) were executed and verified live on this workstation: Python 3.12 services "
            "(REST, OpenAPI/Swagger, SOAP 1.1, gRPC, WebSocket), HS256 JWT &amp; RBAC, pytest (8/8), Docker image builds &amp; "
            "inter-container communication, Kubernetes deployment in namespace <code>scm-4166</code> with Secret &amp; rolling update, "
            "port-forwarding, full CI/CD pipeline run, and clean Git history.",
            styles["WarnBox"],
        )]],
        colWidths=[17.4 * cm],
    )
    note_box.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ECFDF5")),
                ("BOX", (0, 0), (-1, -1), 0.8, GREEN),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(note_box)
    story.append(PageBreak())

    # ---------------- PAGE 2: TASK MATRIX + STEP 1 ----------------
    story.append(Paragraph("1. Requirement Checklist &amp; Verification Summary", styles["H1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=BLUE, spaceAfter=8))

    checklist_rows = [
        [Paragraph("Task", styles["TableHead"]), Paragraph("Requirement Summary", styles["TableHead"]), Paragraph("Evidence", styles["TableHead"]), Paragraph("Status", styles["TableHead"])],
        [Paragraph("<b>Task 1</b><br/>(3 marks)", styles["TableCell"]), Paragraph("Two services, personalised seed data (4186/4191/4196), REST CRUD (POST/GET/PUT/DELETE), validation, business rule (max 3 active copies), OpenAPI/Swagger with examples.", styles["TableCell"]), Paragraph("Figs 1, 2, 3<br/>openapi.json", styles["TableCell"]), Paragraph("<font color='#15803D'><b>PASS</b></font>", styles["TableCell"])],
        [Paragraph("<b>Task 2</b><br/>(2 marks)", styles["TableCell"]), Paragraph("proto3 contract, typed gRPC client &amp; server, Reserve/Adjust/Release, insufficient capacity &amp; duplicate release rejection, gRPC failure leaves state unchanged.", styles["TableCell"]), Paragraph("Fig 4<br/>availability.proto", styles["TableCell"]), Paragraph("<font color='#15803D'><b>PASS</b></font>", styles["TableCell"])],
        [Paragraph("<b>Task 3</b><br/>(2 marks)", styles["TableCell"]), Paragraph("Internal SOAP 1.1 endpoint + WSDL contract, read-only lookup via Service B gRPC, valid response reflecting REST state, SOAP Fault for invalid resource ID.", styles["TableCell"]), Paragraph("Fig 5<br/>availability.wsdl", styles["TableCell"]), Paragraph("<font color='#15803D'><b>PASS</b></font>", styles["TableCell"])],
        [Paragraph("<b>Task 4</b><br/>(2 marks)", styles["TableCell"]), Paragraph("Persistent WebSocket endpoint, JSON subscribe/validation ack, live CREATED/UPDATED/CANCELLED events on the same open connection with remaining_capacity.", styles["TableCell"]), Paragraph("Fig 6<br/>ws_client.py", styles["TableCell"]), Paragraph("<font color='#15803D'><b>PASS</b></font>", styles["TableCell"])],
        [Paragraph("<b>Task 5</b><br/>(2 marks)", styles["TableCell"]), Paragraph("Signed HS256 JWT on REST &amp; WebSocket (signature, exp, iss, aud), HTTP 403 for non-admin PUT/DELETE/reset, secrets excluded from Git.", styles["TableCell"]), Paragraph("Fig 7<br/>generate_token.py", styles["TableCell"]), Paragraph("<font color='#15803D'><b>PASS</b></font>", styles["TableCell"])],
        [Paragraph("<b>Task 6</b><br/>(3 marks)", styles["TableCell"]), Paragraph("Two Dockerfiles, version-tagged images, live container communication, Kubernetes Deployments/Services/Secret in scm-4166, rolling update, port-forward, and full CI/CD pipeline run.", styles["TableCell"]), Paragraph("Figs 8–12<br/>k8s/*.yaml, ci/*", styles["TableCell"]), Paragraph("<font color='#15803D'><b>PASS</b></font>", styles["TableCell"])],
        [Paragraph("<b>Task 7</b><br/>(1 mark)", styles["TableCell"]), Paragraph("Executable end-to-end pytest suite covering CRUD, rule boundaries, gRPC failures, SOAP response/fault, WebSocket events, JWT/RBAC, and unchanged state.", styles["TableCell"]), Paragraph("Fig 8<br/>test_suite.py", styles["TableCell"]), Paragraph("<font color='#15803D'><b>PASS (8/8)</b></font>", styles["TableCell"])],
    ]
    chk_tbl = Table(checklist_rows, colWidths=[2.0 * cm, 9.8 * cm, 3.2 * cm, 2.4 * cm])
    chk_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 3.2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
            ]
        )
    )
    story.append(chk_tbl)
    story.append(Spacer(1, 6))

    story.append(Paragraph("2. Personalised Configuration &amp; Initial Seed Data (Task 1a)", styles["H1"]))
    story.append(Paragraph(
        "The file <code>assignment-config.json</code> stores all personalised parameters for Student ID <b>2124165</b> (N = <b>4166</b>). "
        "Service B seeds capacities <b>4186</b> (N+20), <b>4191</b> (N+25), and <b>4196</b> (N+30) in memory and exposes a reset RPC for reproducible testing.",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "01_config_seed.png",
        "Figure 1: Output captured by script — assignment-config.json, live /health response, and initial seeded capacities from Service B via gRPC.",
        styles,
        max_h=8.0 * cm,
    ))
    story.append(PageBreak())

    # ---------------- PAGE 3: SWAGGER UI ----------------
    story.append(Paragraph("3. OpenAPI / Swagger Documentation (Task 1c)", styles["H1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=BLUE, spaceAfter=6))
    story.append(Paragraph(
        "Service A publishes interactive OpenAPI/Swagger documentation at <code>/docs</code> and exports the full schema to "
        "<code>service_a_loan/openapi.json</code>, complete with request and response JSON examples for loan creation, updates, availability queries, and admin reset.",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "02_swagger_ui.png",
        "Figure 2: Live browser screenshot of FastAPI Swagger UI (/docs) showing SCM-4166 REST endpoints and security notes.",
        styles,
        max_h=9.2 * cm,
    ))

    story.append(Spacer(1, 4))
    story.append(Paragraph("4. REST CRUD &amp; Business Rule Enforcement (Task 1b)", styles["H1"]))
    story.append(Paragraph(
        "Demonstrates POST (201), GET (200), PUT/DELETE (admin), boundary enforcement at 3 active copies across titles, "
        "HTTP 409 rejection when requesting a 4th copy or duplicate cancellation, and verification that rejected calls leave capacity unchanged.",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "03_rest_crud_rules.png",
        "Figure 3: Output captured by script — REST CRUD lifecycle, max-3-copies boundary enforcement, and unchanged capacities after rejections.",
        styles,
        max_h=8.2 * cm,
    ))
    story.append(PageBreak())

    # ---------------- PAGE 4: gRPC & SOAP ----------------
    story.append(Paragraph("5. gRPC Integration &amp; Failure Isolation (Task 2)", styles["H1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=BLUE, spaceAfter=6))
    story.append(Paragraph(
        "Service B implements the <code>proto3</code> contract (<code>proto/availability.proto</code>) using a thread-safe atomic store. "
        "Service A calls Service B via generated typed gRPC stubs before recording any local loan change. Insufficient capacity, duplicate releases, "
        "and unreachable gRPC backends return errors cleanly and leave all state unchanged.",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "04_grpc_tests.png",
        "Figure 4: Output captured by script — gRPC insufficient capacity, reserve/adjust/release lifecycle, duplicate release rejection, and HTTP 503 safety.",
        styles,
        max_h=8.5 * cm,
    ))

    story.append(Paragraph("6. SOAP 1.1 Endpoint, WSDL &amp; Fault Handling (Task 3)", styles["H1"]))
    story.append(Paragraph(
        "Service A exposes an internal SOAP 1.1 endpoint on port <code>8001</code> with a WSDL 1.1 contract at <code>/soap?wsdl</code>. "
        "The read-only <code>GetCopyAvailability</code> operation queries Service B over gRPC and accurately reflects the preceding REST loan (4186 &rarr; 4184). "
        "An invalid resource ID produces a valid SOAP 1.1 Fault envelope.",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "05_soap_wsdl_fault.png",
        "Figure 5: Output captured by script — WSDL check, valid SOAP 1.1 response reflecting REST state (4166-R1 = 4184), and SOAP Fault for 9999-INVALID.",
        styles,
        max_h=8.5 * cm,
    ))
    story.append(PageBreak())

    # ---------------- PAGE 5: WEBSOCKET & SECURITY ----------------
    story.append(Paragraph("7. WebSocket Real-Time Notifications (Task 4)", styles["H1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=BLUE, spaceAfter=6))
    story.append(Paragraph(
        "Service A exposes a persistent WebSocket endpoint at <code>/ws/availability</code> protected by JWT on handshake. "
        "Clients send JSON subscribe commands, receive validation errors for unknown IDs or acknowledgements for valid subscriptions, "
        "and receive <code>CREATED</code>, <code>UPDATED</code>, and <code>CANCELLED</code> JSON events containing <code>transaction_id</code>, "
        "<code>resource_id</code>, <code>event_type</code>, and <code>remaining_capacity</code> on the same open connection.",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "06_websocket_live.png",
        "Figure 6: Output captured by script — WebSocket JWT handshake rejections, validation error, subscribe ack, and 3 real-time events.",
        styles,
        max_h=8.5 * cm,
    ))

    story.append(Paragraph("8. API Security: JWT Validation &amp; RBAC (Task 5)", styles["H1"]))
    story.append(Paragraph(
        "All REST routes and WebSocket handshakes validate HS256 JWT signature, expiry (<code>exp</code>), issuer (<code>iss</code>), and audience (<code>aud</code>). "
        "Write/destructive operations (<code>PUT</code>, <code>DELETE</code>, <code>/api/v1/admin/reset</code>) require role <code>admin</code> and return HTTP 403 for valid non-admin tokens. "
        "No secrets are committed to Git; <code>JWT_SECRET</code> is supplied only at runtime.",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "07_security_jwt_rbac.png",
        "Figure 7: Output captured by script — negative JWT validation (missing, invalid signature, expired, wrong issuer/audience) and RBAC HTTP 403 checks.",
        styles,
        max_h=8.2 * cm,
    ))
    story.append(PageBreak())

    # ---------------- PAGE 6: CI/CD + DOCKER/K8S/GIT ----------------
    story.append(Paragraph("9. Automated Testing &amp; CI/CD Pipeline (Task 6c &amp; Task 7)", styles["H1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=BLUE, spaceAfter=6))
    story.append(Paragraph(
        "The PowerShell CI script <code>ci/build_test_deploy.ps1</code> was executed and verified locally on Docker Desktop's Kubernetes context "
        "(<code>docker-desktop</code>, which shares local Docker images directly). <code>ci/Jenkinsfile</code> and <code>ci/build_test_deploy.sh</code> "
        "are also provided for Jenkins and Linux/kind environments. Every pipeline run tags builds with the Git commit SHA, validates configuration, "
        "compiles <code>proto3</code> stubs, runs the complete <code>pytest</code> suite (stopping on failure), builds Docker images, and deploys.",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "08_pytest_ci_pipeline.png",
        "Figure 8: Output captured by script — ci/build_test_deploy.ps1 -Version v1.0.0 -SkipDockerDeploy (Stages 1–3 passed, 8/8 tests).",
        styles,
        max_h=8.0 * cm,
    ))

    story.append(Paragraph("10. Dockerfiles, Kubernetes Manifests &amp; Git History (Task 6a/6b)", styles["H1"]))
    story.append(Paragraph(
        "Both microservices include production-style <code>python:3.12-slim</code> Dockerfiles running as a non-root user (<code>appuser</code>). "
        "Kubernetes manifests under <code>k8s/</code> configure namespace <code>scm-4166</code>, ConfigMap, secret template (never committed with real secrets), "
        "Deployments with readiness/liveness probes, and internal ClusterIP Services for SOAP (8001) and gRPC (50051).",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "09_docker_k8s_git.png",
        "Figure 9: Output captured by script — Dockerfile &amp; Kubernetes YAML validation, active docker/kubectl/docker-desktop context, and Git history.",
        styles,
        max_h=7.0 * cm,
    ))
    story.append(PageBreak())

    # ---------------- PAGE 7: LIVE DOCKER & KUBERNETES ----------------
    story.append(Paragraph("11. Live Docker Containers &amp; Kubernetes Deployment (Task 6a &amp; 6b)", styles["H1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=BLUE, spaceAfter=6))
    story.append(Paragraph(
        "Both version-tagged images (<code>v1.0.0</code>) were built and started on an isolated Docker bridge network "
        "(<code>scm-4166-net</code>), verifying REST &rarr; gRPC &rarr; SOAP communication across containers. "
        "Next, all manifests and runtime Secret were deployed to Kubernetes namespace <code>scm-4166</code>, followed by a live "
        "rolling update (<code>rollout restart</code>) and <code>port-forward</code> verification of REST and internal SOAP.",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "10_docker_containers.png",
        "Figure 10: Output captured by script — Docker image builds, running containers (docker ps), and cross-container REST/gRPC/SOAP verification.",
        styles,
        max_h=8.2 * cm,
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "11_k8s_deploy_rolling.png",
        "Figure 11: Output captured by script — Kubernetes pods/services/secrets in scm-4166, rolling update, and REST+SOAP over kubectl port-forward.",
        styles,
        max_h=8.2 * cm,
    ))
    story.append(PageBreak())

    # ---------------- PAGE 8: FULL CI/CD RUN + DELIVERABLES ----------------
    story.append(Paragraph("12. Full End-to-End CI/CD Pipeline Execution (Task 6c)", styles["H1"]))
    story.append(HRFlowable(width="100%", thickness=1, color=BLUE, spaceAfter=6))
    story.append(Paragraph(
        "Executing <code>.\\ci\\build_test_deploy.ps1 -Version v1.0.0</code> end-to-end from Git commit <code>4b678a4</code>: "
        "config check &rarr; proto3 compilation &rarr; 8/8 pytest suite &rarr; Docker image builds &rarr; Kubernetes deployment &amp; rollout verification.",
        styles["Body"],
    ))
    story.extend(boxed_screenshot(
        SHOTS_DIR / "12_ci_full_pipeline.png",
        "Figure 12: Output captured by script — full CI/CD pipeline execution (Exit Code 0) deploying versioned images to scm-4166.",
        styles,
        max_h=7.2 * cm,
    ))

    story.append(Paragraph("13. GitHub Repository &amp; Deliverables Index", styles["H1"]))
    story.append(Paragraph(
        "Public Repository: <code>https://github.com/Nour-Eldeen11/SCM-4166</code> &nbsp;|&nbsp; "
        "Jenkinsfile: <code>https://github.com/Nour-Eldeen11/SCM-4166/blob/main/ci/Jenkinsfile</code>",
        styles["Body"],
    ))
    deliverables = [
        ("assignment-config.json", "Personalised assignment metadata (ID 2124165, N=4166, capacities 4186/4191/4196)"),
        ("proto/availability.proto", "proto3 gRPC contract for Service B (AvailabilityService)"),
        ("service_b_availability/", "gRPC server, thread-safe atomic store, generated stubs, Dockerfile, requirements"),
        ("service_a_loan/", "FastAPI REST + OpenAPI (openapi.json), WebSocket manager, JWT auth, SOAP 1.1 server &amp; WSDL, Dockerfile"),
        ("k8s/", "Namespace, ConfigMap, secret.yaml.example, Deployments &amp; ClusterIP Services for namespace scm-4166"),
        ("ci/", "Jenkinsfile, build_test_deploy.ps1 (Windows), build_test_deploy.sh (Linux/WSL)"),
        ("scripts/", "generate_token.py, soap_client.py, soap_request_*.xml, ws_client.py, evidence &amp; PDF generators"),
        ("tests/test_suite.py", "End-to-end automated pytest suite (8/8 tests passing)"),
        ("evidence/", "Labelled logs (01–11, pytest, CI), and screenshots (01–12)"),
        ("README.md", "Complete documentation with setup, versions, token generation, deployment &amp; testing commands"),
    ]
    del_rows = [[Paragraph("Path", styles["TableHead"]), Paragraph("Contents", styles["TableHead"])]]
    for path, desc in deliverables:
        del_rows.append([Paragraph(f"<code>{path}</code>", styles["TableCell"]), Paragraph(desc, styles["TableCell"])])
    del_tbl = Table(del_rows, colWidths=[5.2 * cm, 12.2 * cm])
    del_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), BLUE),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 3.2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
            ]
        )
    )
    story.append(del_tbl)
    story.append(Spacer(1, 8))
    story.append(Paragraph(
        "<b>Sources, Evidence &amp; AI Disclosure:</b> All application code, contracts, manifests, tests, and evidence were produced for "
        "Student ID 2124165 (SCM-4166) using standard open-source Python packages (FastAPI, Uvicorn, Pydantic, gRPC, PyJWT, lxml, websockets, httpx, pytest, ReportLab, Pillow). "
        "Figure 2 is a real headless browser screenshot of /docs; Figures 1 and 3–12 are terminal-style views rendered by script from real captured execution output in <code>evidence/*.log</code>. "
        "An AI coding assistant (Antigravity / Gemini) was used to help scaffold, test, and document the project, with all tests, containers, and Kubernetes deployments executed and verified locally.",
        styles["Body"],
    ))

    doc.build(story, onFirstPage=add_header_footer, onLaterPages=add_header_footer)
    print(f"PDF generated successfully: {OUT_PDF} ({OUT_PDF.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
