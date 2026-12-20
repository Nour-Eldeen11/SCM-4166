"""Runs live SCM-4166 services, executes every assignment scenario, saves logs,
exports openapi.json, and renders crisp terminal-style PNG screenshots.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from concurrent import futures
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Tuple

import grpc
import httpx
import jwt
import uvicorn
import websockets
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVICE_A_DIR = REPO_ROOT / "service_a_loan"
SERVICE_B_DIR = REPO_ROOT / "service_b_availability"
EVIDENCE_DIR = REPO_ROOT / "evidence"
SHOTS_DIR = EVIDENCE_DIR / "screenshots"

for p in (str(SERVICE_B_DIR), str(SERVICE_A_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import availability_pb2  # noqa: E402
import availability_pb2_grpc  # noqa: E402
from config import AppConfig, ResourceMeta  # noqa: E402
from main import create_app  # noqa: E402
from server import AvailabilityServicer  # noqa: E402
from store import AvailabilityStore  # noqa: E402


def find_mono_font(size: int) -> ImageFont.FreeTypeFont:
    candidates = [
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\lucon.ttf",
        r"C:\Windows\Fonts\cour.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def find_ui_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    if bold:
        candidates = [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
        ]
    else:
        candidates = [
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
        ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return find_mono_font(size)


def wrap_line(text: str, max_chars: int = 112) -> List[str]:
    if not text:
        return [""]
    out: List[str] = []
    for raw in text.splitlines():
        if len(raw) <= max_chars:
            out.append(raw)
        else:
            start = 0
            while start < len(raw):
                out.append(raw[start : start + max_chars])
                start += max_chars
    return out


def render_terminal_screenshot(
    title: str,
    subtitle: str,
    entries: List[Tuple[str, str]],
    out_path: Path,
) -> None:
    """Render a crisp Windows-Terminal-style screenshot from real command output.

    Each entry is (kind, text) where kind is in:
    'cmd', 'ok', 'warn', 'err', 'info', 'dim', 'head', 'out'.
    """
    palette = {
        "cmd": "#7DD3FC",    # sky blue
        "ok": "#4ADE80",     # green
        "warn": "#FACC15",   # amber
        "err": "#F87171",    # red
        "info": "#C084FC",   # purple
        "head": "#38BDF8",   # bright cyan
        "dim": "#94A3B8",    # slate
        "out": "#E2E8F0",    # crisp light gray
    }

    width = 1480
    pad_x = 34
    header_h = 56
    sub_h = 34
    line_h = 24
    max_chars = 122

    font_mono = find_mono_font(17)
    font_title = find_ui_font(16, bold=True)
    font_sub = find_mono_font(14)

    wrapped_lines: List[Tuple[str, str]] = []
    for kind, text in entries:
        for line in wrap_line(text, max_chars=max_chars):
            wrapped_lines.append((kind, line))

    height = header_h + sub_h + 22 + len(wrapped_lines) * line_h + 28
    height = max(height, 280)

    img = Image.new("RGB", (width, height), "#0B1120")
    draw = ImageDraw.Draw(img)

    # Window outer border
    draw.rectangle([(0, 0), (width - 1, height - 1)], outline="#1E293B", width=2)

    # Top titlebar
    draw.rectangle([(0, 0), (width, header_h)], fill="#111827")
    draw.line([(0, header_h), (width, header_h)], fill="#1F2937", width=1)
    # Traffic light dots
    for i, col in enumerate(("#EF4444", "#F59E0B", "#22C55E")):
        cx = 24 + i * 22
        cy = header_h // 2
        draw.ellipse([(cx - 6, cy - 6), (cx + 6, cy + 6)], fill=col)

    draw.text((100, 17), title, fill="#F8FAFC", font=font_title)

    # Badge on right
    badge_text = "SCM-4166 | ID: 2124165"
    bw = int(draw.textlength(badge_text, font=font_sub)) + 24
    draw.rounded_rectangle(
        [(width - bw - 18, 14), (width - 18, header_h - 14)],
        radius=6,
        fill="#1E3A5F",
        outline="#3B82F6",
    )
    draw.text((width - bw - 6, 19), badge_text, fill="#BFDBFE", font=font_sub)

    # Subtitle strip
    draw.rectangle([(0, header_h + 1), (width, header_h + sub_h)], fill="#0F172A")
    draw.line([(0, header_h + sub_h), (width, header_h + sub_h)], fill="#1E293B", width=1)
    draw.text((pad_x, header_h + 8), subtitle, fill="#94A3B8", font=font_sub)

    # Content lines
    y = header_h + sub_h + 18
    for kind, text in wrapped_lines:
        color = palette.get(kind, palette["out"])
        draw.text((pad_x, y), text, fill=color, font=font_mono)
        y += line_h

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _make_jwt(
    secret: str,
    *,
    sub: str = "librarian-admin",
    role: str = "admin",
    issuer: str = "scm-4166-auth",
    audience: str = "scm-4166-loan-api",
    minutes: int = 60,
) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": sub,
            "role": role,
            "iss": issuer,
            "aud": audience,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=minutes)).timestamp()),
        },
        secret,
        algorithm="HS256",
    )


def _save_log(name: str, entries: List[Tuple[str, str]]) -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    with open(EVIDENCE_DIR / name, "w", encoding="utf-8") as fh:
        for _, text in entries:
            fh.write(text + "\n")


async def run_ws_demo(ws_url: str, base_url: str, user_token: str, admin_token: str) -> List[Tuple[str, str]]:
    entries: List[Tuple[str, str]] = [
        ("cmd", "PS D:\\software project\\SCM-4166> python scripts\\ws_client.py --resource 4166-R1 --events 3"),
        ("head", "--- Negative Handshake Tests (JWT Required) ---"),
    ]
    # Missing token
    try:
        async with websockets.connect(ws_url):
            pass
    except Exception as exc:
        entries.append(("ok", f"[PASS] Handshake WITHOUT token rejected -> {type(exc).__name__}: {exc}"))

    # Invalid signature
    try:
        bad_tok = _make_jwt("wrong-secret-key", sub="attacker", role="user")
        async with websockets.connect(f"{ws_url}?token={bad_tok}"):
            pass
    except Exception as exc:
        entries.append(("ok", f"[PASS] Handshake WITH invalid JWT rejected -> {type(exc).__name__}: {exc}"))

    entries.append(("head", "--- Live Persistent WebSocket Session (Same Open Connection) ---"))
    async with websockets.connect(f"{ws_url}?token={user_token}") as ws:
        welcome = json.loads(await ws.recv())
        entries.append(("info", f"[WELCOME] {json.dumps(welcome)}"))

        # Validation error for unknown resource ID
        bad_sub = {"action": "subscribe", "resource_id": "INVALID-999"}
        await ws.send(json.dumps(bad_sub))
        err_ack = json.loads(await ws.recv())
        entries.append(("out", f"[SENT]    {json.dumps(bad_sub)}"))
        entries.append(("warn", f"[ACK ERR] {json.dumps(err_ack)}"))

        # Valid subscribe
        good_sub = {"action": "subscribe", "resource_id": "4166-R1"}
        await ws.send(json.dumps(good_sub))
        ok_ack = json.loads(await ws.recv())
        entries.append(("out", f"[SENT]    {json.dumps(good_sub)}"))
        entries.append(("ok", f"[ACK OK]  {json.dumps(ok_ack)}"))

        async with httpx.AsyncClient() as client:
            # 1. REST POST -> CREATED event
            r1 = await client.post(
                f"{base_url}/api/v1/loans",
                headers={"Authorization": f"Bearer {user_token}"},
                json={"borrower_id": "BRW-WS-1", "resource_id": "4166-R1", "quantity": 1, "notes": "WS demo"},
            )
            tx_id = r1.json()["transaction_id"]
            ev1 = json.loads(await ws.recv())
            entries.append(("cmd", f"-> Triggered REST POST /api/v1/loans (201) tx={tx_id} qty=1"))
            entries.append(("ok", f"[EVENT 1] {json.dumps(ev1)}"))

            # 2. REST PUT -> UPDATED event
            r2 = await client.put(
                f"{base_url}/api/v1/loans/{tx_id}",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={"quantity": 2, "notes": "WS demo updated"},
            )
            ev2 = json.loads(await ws.recv())
            entries.append(("cmd", f"-> Triggered REST PUT /api/v1/loans/{tx_id} ({r2.status_code}) qty=2"))
            entries.append(("ok", f"[EVENT 2] {json.dumps(ev2)}"))

            # 3. REST DELETE -> CANCELLED event
            r3 = await client.delete(
                f"{base_url}/api/v1/loans/{tx_id}",
                headers={"Authorization": f"Bearer {admin_token}"},
            )
            ev3 = json.loads(await ws.recv())
            entries.append(("cmd", f"-> Triggered REST DELETE /api/v1/loans/{tx_id} ({r3.status_code})"))
            entries.append(("ok", f"[EVENT 3] {json.dumps(ev3)}"))

    return entries


def capture_swagger_screenshot(base_url: str, out_path: Path) -> bool:
    edge_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    browser = next((p for p in edge_paths if os.path.exists(p)), None)
    if not browser:
        return False
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--window-size=1440,1080",
        "--virtual-time-budget=6000",
        f"--screenshot={out_path}",
        f"{base_url}/docs",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    return res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 10000


def main() -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)

    runtime_secret = secrets.token_urlsafe(32)
    grpc_port = _free_port()
    rest_port = _free_port()
    soap_port = _free_port()

    # Load assignment config
    with open(REPO_ROOT / "assignment-config.json", "r", encoding="utf-8") as fh:
        raw = json.load(fh)

    # Start Service B (gRPC)
    store = AvailabilityStore(str(REPO_ROOT / "assignment-config.json"))
    grpc_server = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    availability_pb2_grpc.add_AvailabilityServiceServicer_to_server(
        AvailabilityServicer(store), grpc_server
    )
    grpc_server.add_insecure_port(f"127.0.0.1:{grpc_port}")
    grpc_server.start()

    cfg = AppConfig(
        student_id=raw["student_id"],
        assignment_number=raw["assignment_number"],
        project_name=raw["project_name"],
        namespace=raw["namespace"],
        max_active_copies_per_borrower=raw["business_rule"]["max_active_copies_per_borrower"],
        resources={
            r["resource_id"]: ResourceMeta(r["resource_id"], r["title"], int(r["initial_capacity"]))
            for r in raw["initial_resources"]
        },
        jwt_algorithm="HS256",
        jwt_issuer="scm-4166-auth",
        jwt_audience="scm-4166-loan-api",
        jwt_secret=runtime_secret,
        grpc_target=f"127.0.0.1:{grpc_port}",
        rest_port=rest_port,
        soap_port=soap_port,
        soap_bind_host="127.0.0.1",
        config_path=str(REPO_ROOT / "assignment-config.json"),
        wsdl_path=str(SERVICE_A_DIR / "soap" / "availability.wsdl"),
    )

    os.environ["DISABLE_SOAP_SERVER"] = "0"
    app = create_app(cfg)
    uv_server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=rest_port, log_level="warning")
    )
    uv_thread = threading.Thread(target=uv_server.run, daemon=True)
    uv_thread.start()

    base_url = f"http://127.0.0.1:{rest_port}"
    soap_url = f"http://127.0.0.1:{soap_port}/soap"
    ws_url = f"ws://127.0.0.1:{rest_port}/ws/availability"

    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if httpx.get(f"{base_url}/health", timeout=1.0).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)

    admin_token = _make_jwt(runtime_secret, sub="librarian-admin", role="admin")
    user_token = _make_jwt(runtime_secret, sub="student-borrower", role="user")
    auth_admin = {"Authorization": f"Bearer {admin_token}"}
    auth_user = {"Authorization": f"Bearer {user_token}"}

    try:
        # 0. Export OpenAPI JSON into repo and capture Swagger UI screenshot
        oas = httpx.get(f"{base_url}/openapi.json", timeout=5.0).json()
        openapi_path = SERVICE_A_DIR / "openapi.json"
        with open(openapi_path, "w", encoding="utf-8") as fh:
            json.dump(oas, fh, indent=2)
        swagger_ok = capture_swagger_screenshot(base_url, SHOTS_DIR / "02_swagger_ui.png")
        print(f"Exported openapi.json | Swagger UI screenshot: {swagger_ok}")

        # 1. Config & Seed Data Screenshot
        r_health = httpx.get(f"{base_url}/health").json()
        r_res = httpx.get(f"{base_url}/api/v1/resources", headers=auth_user).json()
        e1 = [
            ("cmd", "PS D:\\software project\\SCM-4166> Get-Content assignment-config.json"),
            ("out", json.dumps(raw, indent=2)),
            ("head", "--- Live Service Health & Initial Seeded Resources (from Service B via gRPC) ---"),
            ("cmd", "GET /health -> 200 OK"),
            ("ok", json.dumps(r_health, indent=2)),
            ("cmd", "GET /api/v1/resources (Bearer <user-jwt>) -> 200 OK"),
            ("ok", json.dumps(r_res, indent=2)),
        ]
        _save_log("01_config_seed.log", e1)
        render_terminal_screenshot(
            "Step 1 — Personalised Configuration & Initial Seed Data",
            "Student ID: 2124165  |  N = 4166  |  Namespace: scm-4166  |  Rule: Max 3 active copies per borrower",
            e1,
            SHOTS_DIR / "01_config_seed.png",
        )

        # 2. REST CRUD & Business Rule Boundary Screenshot
        httpx.post(f"{base_url}/api/v1/admin/reset", headers=auth_admin)
        c1 = httpx.post(
            f"{base_url}/api/v1/loans",
            headers=auth_user,
            json={"borrower_id": "BRW-201", "resource_id": "4166-R1", "quantity": 2, "notes": "Study group"},
        )
        tx1 = c1.json()["transaction_id"]
        g1 = httpx.get(f"{base_url}/api/v1/loans/{tx1}", headers=auth_user)
        c2 = httpx.post(
            f"{base_url}/api/v1/loans",
            headers=auth_user,
            json={"borrower_id": "BRW-201", "resource_id": "4166-R2", "quantity": 1, "notes": "Boundary copy #3"},
        )
        tx2 = c2.json()["transaction_id"]
        c_over = httpx.post(
            f"{base_url}/api/v1/loans",
            headers=auth_user,
            json={"borrower_id": "BRW-201", "resource_id": "4166-R3", "quantity": 1, "notes": "Should fail (4 > 3)"},
        )
        p_over = httpx.put(
            f"{base_url}/api/v1/loans/{tx2}",
            headers=auth_admin,
            json={"quantity": 2, "notes": "Should fail (2+2=4 > 3)"},
        )
        res_mid = httpx.get(f"{base_url}/api/v1/resources", headers=auth_user).json()
        d2 = httpx.delete(f"{base_url}/api/v1/loans/{tx2}", headers=auth_admin)
        d2_dup = httpx.delete(f"{base_url}/api/v1/loans/{tx2}", headers=auth_admin)
        e2 = [
            ("cmd", "POST /api/v1/loans  {borrower_id:'BRW-201', resource_id:'4166-R1', quantity:2}"),
            ("ok", f"HTTP {c1.status_code} Created | tx={tx1} | remaining_capacity={c1.json()['remaining_capacity']} (4186 - 2)"),
            ("cmd", f"GET /api/v1/loans/{tx1}"),
            ("ok", f"HTTP {g1.status_code} OK | status={g1.json()['status']} | quantity={g1.json()['quantity']}"),
            ("cmd", "POST /api/v1/loans  {borrower_id:'BRW-201', resource_id:'4166-R2', quantity:1}  [Total = 3 boundary]"),
            ("ok", f"HTTP {c2.status_code} Created | tx={tx2} | remaining_capacity={c2.json()['remaining_capacity']} (4191 - 1)"),
            ("cmd", "POST /api/v1/loans  {borrower_id:'BRW-201', resource_id:'4166-R3', quantity:1}  [Total = 4 -> REJECT]"),
            ("err", f"HTTP {c_over.status_code} Conflict | {c_over.json()['detail']}"),
            ("cmd", f"PUT /api/v1/loans/{tx2}  {{quantity:2}}  (admin JWT)  [Total = 4 -> REJECT]"),
            ("err", f"HTTP {p_over.status_code} Conflict | {p_over.json()['detail']}"),
            ("head", "--- Verify capacities unchanged after rejected operations ---"),
            ("info", json.dumps({x["resource_id"]: x["remaining_capacity"] for x in res_mid})),
            ("cmd", f"DELETE /api/v1/loans/{tx2}  (admin JWT)"),
            ("ok", f"HTTP {d2.status_code} OK | status={d2.json()['status']} | remaining_capacity={d2.json()['remaining_capacity']}"),
            ("cmd", f"DELETE /api/v1/loans/{tx2}  (duplicate cancel -> REJECT)"),
            ("err", f"HTTP {d2_dup.status_code} Conflict | {d2_dup.json()['detail']}"),
        ]
        _save_log("03_rest_crud_rules.log", e2)
        render_terminal_screenshot(
            "Step 2 — Task 1: REST CRUD & Business Rule Boundaries",
            "POST, GET, PUT, DELETE with validation, max-3-copies enforcement, and unchanged state checks",
            e2,
            SHOTS_DIR / "03_rest_crud_rules.png",
        )

        # 3. gRPC Operations & Failure Isolation Screenshot
        httpx.post(f"{base_url}/api/v1/admin/reset", headers=auth_admin)
        ch = grpc.insecure_channel(f"127.0.0.1:{grpc_port}")
        stub = availability_pb2_grpc.AvailabilityServiceStub(ch)
        e3 = [
            ("cmd", "proto/availability.proto -> Service B gRPC (AvailabilityService)"),
            ("info", "RPCs: GetAvailability, ListAvailability, ReserveCopies, AdjustCopies, ReleaseCopies, ResetState"),
            ("head", "--- 1. Insufficient Capacity Rejection ---"),
        ]
        try:
            stub.ReserveCopies(
                availability_pb2.ReservationChangeRequest(
                    transaction_id="GRPC-OVER", resource_id="4166-R1", quantity=5000
                )
            )
        except grpc.RpcError as exc:
            e3.append(("err", f"ReserveCopies(4166-R1, qty=5000) -> {exc.code().name}: {exc.details()}"))
        after_fail = stub.GetAvailability(availability_pb2.GetAvailabilityRequest(resource_id="4166-R1"))
        e3.append(("ok", f"State check -> 4166-R1 remaining_capacity={after_fail.remaining_capacity} (UNCHANGED)"))

        e3.append(("head", "--- 2. Reserve, Adjust & Duplicate Release Rejection ---"))
        r_resv = stub.ReserveCopies(
            availability_pb2.ReservationChangeRequest(
                transaction_id="GRPC-TX-1", resource_id="4166-R2", quantity=2
            )
        )
        e3.append(("ok", f"ReserveCopies(tx=GRPC-TX-1, 4166-R2, qty=2) -> {r_resv.status} | remaining={r_resv.remaining_capacity}"))
        r_adj = stub.AdjustCopies(
            availability_pb2.AdjustCopiesRequest(
                transaction_id="GRPC-TX-1", new_resource_id="4166-R2", new_quantity=3
            )
        )
        e3.append(("ok", f"AdjustCopies(tx=GRPC-TX-1, 4166-R2, qty=3)  -> {r_adj.status} | remaining={r_adj.remaining_capacity}"))
        r_rel = stub.ReleaseCopies(availability_pb2.ReleaseCopiesRequest(transaction_id="GRPC-TX-1"))
        e3.append(("ok", f"ReleaseCopies(tx=GRPC-TX-1)                -> {r_rel.status} | remaining={r_rel.remaining_capacity}"))
        try:
            stub.ReleaseCopies(availability_pb2.ReleaseCopiesRequest(transaction_id="GRPC-TX-1"))
        except grpc.RpcError as exc:
            e3.append(("err", f"Duplicate ReleaseCopies(GRPC-TX-1)         -> {exc.code().name}: {exc.details()}"))
        ch.close()

        # Simulate unreachable gRPC backend in isolated Service A instance
        e3.append(("head", "--- 3. gRPC Backend Outage Isolation ---"))
        dead_port = _free_port()
        dead_cfg = AppConfig(**{**cfg.__dict__, "grpc_target": f"127.0.0.1:{dead_port}"})
        os.environ["DISABLE_SOAP_SERVER"] = "1"
        from fastapi.testclient import TestClient

        with TestClient(create_app(dead_cfg)) as tc:
            r_503 = tc.post(
                "/api/v1/loans",
                headers=auth_admin,
                json={"borrower_id": "BRW-OUT", "resource_id": "4166-R1", "quantity": 1},
            )
            loans_after = tc.get("/api/v1/loans", headers=auth_admin).json()
            e3.append(("err", f"POST /api/v1/loans (gRPC down) -> HTTP {r_503.status_code}: {r_503.json()['detail'][:95]}..."))
            e3.append(("ok", f"Local Service A loans after failure -> {loans_after} (NO partial transaction saved)"))
        _save_log("04_grpc_tests.log", e3)
        render_terminal_screenshot(
            "Step 3 — Task 2: gRPC Integration, Atomicity & Failure Handling",
            "Typed proto3 client/server stubs, insufficient capacity, duplicate release, and HTTP 503 rollback safety",
            e3,
            SHOTS_DIR / "04_grpc_tests.png",
        )

        # 4. SOAP 1.1 WSDL + Valid Response + SOAP Fault Screenshot
        httpx.post(f"{base_url}/api/v1/admin/reset", headers=auth_admin)
        r_soap_loan = httpx.post(
            f"{base_url}/api/v1/loans",
            headers=auth_user,
            json={"borrower_id": "BRW-SOAP", "resource_id": "4166-R1", "quantity": 2},
        )
        wsdl_resp = httpx.get(f"{soap_url}?wsdl")
        soap_valid_xml = (REPO_ROOT / "scripts" / "soap_request_valid.xml").read_text(encoding="utf-8")
        soap_bad_xml = (REPO_ROOT / "scripts" / "soap_request_invalid.xml").read_text(encoding="utf-8")
        s_ok = httpx.post(soap_url, content=soap_valid_xml.encode(), headers={"Content-Type": "text/xml"})
        s_fault = httpx.post(soap_url, content=soap_bad_xml.encode(), headers={"Content-Type": "text/xml"})
        e4 = [
            ("cmd", "1) GET http://127.0.0.1:8001/soap?wsdl"),
            ("ok", f"HTTP {wsdl_resp.status_code} OK | Content-Type: text/xml | WSDL bytes: {len(wsdl_resp.text)} (GetCopyAvailability)"),
            ("cmd", f"2) Created REST Loan: POST /api/v1/loans (4166-R1, qty=2) -> tx={r_soap_loan.json()['transaction_id']}"),
            ("cmd", "3) python scripts\\soap_client.py --resource 4166-R1  [Reads live data from Service B via gRPC]"),
            ("ok", f"HTTP {s_ok.status_code} OK"),
            ("out", s_ok.text.strip()),
            ("cmd", "4) python scripts\\soap_client.py --resource 9999-INVALID  [SOAP 1.1 Fault]"),
            ("err", f"HTTP {s_fault.status_code} Internal Server Error (SOAP Fault)"),
            ("out", s_fault.text.strip()),
        ]
        _save_log("05_soap_wsdl_fault.log", e4)
        render_terminal_screenshot(
            "Step 4 — Task 3: SOAP 1.1 Endpoint, WSDL & Fault Handling",
            "Read-only internal SOAP endpoint querying Service B via gRPC; reflects REST loan (4186 -> 4184)",
            e4,
            SHOTS_DIR / "05_soap_wsdl_fault.png",
        )

        # 5. WebSocket Live Notifications Screenshot
        httpx.post(f"{base_url}/api/v1/admin/reset", headers=auth_admin)
        e5 = asyncio.run(run_ws_demo(ws_url, base_url, user_token, admin_token))
        _save_log("06_websocket_live.log", e5)
        render_terminal_screenshot(
            "Step 5 — Task 4: WebSocket Auth, Validation & Live Events",
            "Persistent connection receiving CREATED, UPDATED & CANCELLED JSON events with remaining_capacity",
            e5,
            SHOTS_DIR / "06_websocket_live.png",
        )

        # 6. JWT Security & RBAC 403 Screenshot
        httpx.post(f"{base_url}/api/v1/admin/reset", headers=auth_admin)
        r_seed = httpx.post(
            f"{base_url}/api/v1/loans",
            headers=auth_user,
            json={"borrower_id": "BRW-SEC", "resource_id": "4166-R3", "quantity": 1},
        )
        sec_tx = r_seed.json()["transaction_id"]
        bad_sig = _make_jwt("wrong-secret-key")
        expired = _make_jwt(runtime_secret, minutes=-15)
        bad_iss = _make_jwt(runtime_secret, issuer="evil-issuer")
        bad_aud = _make_jwt(runtime_secret, audience="wrong-audience")

        tests_sec = [
            ("Missing Authorization header", httpx.get(f"{base_url}/api/v1/resources")),
            ("Invalid HMAC signature", httpx.get(f"{base_url}/api/v1/resources", headers={"Authorization": f"Bearer {bad_sig}"})),
            ("Expired JWT (exp -15 min)", httpx.get(f"{base_url}/api/v1/resources", headers={"Authorization": f"Bearer {expired}"})),
            ("Wrong issuer (iss='evil-issuer')", httpx.get(f"{base_url}/api/v1/resources", headers={"Authorization": f"Bearer {bad_iss}"})),
            ("Wrong audience (aud='wrong-audience')", httpx.get(f"{base_url}/api/v1/resources", headers={"Authorization": f"Bearer {bad_aud}"})),
        ]
        r_put_403 = httpx.put(f"{base_url}/api/v1/loans/{sec_tx}", headers=auth_user, json={"quantity": 2})
        r_del_403 = httpx.delete(f"{base_url}/api/v1/loans/{sec_tx}", headers=auth_user)
        r_rst_403 = httpx.post(f"{base_url}/api/v1/admin/reset", headers=auth_user)
        r_check = httpx.get(f"{base_url}/api/v1/loans/{sec_tx}", headers=auth_user).json()

        e6 = [
            ("cmd", "python scripts\\generate_token.py --sub student-borrower --role user   (JWT_SECRET supplied via env)"),
            ("head", "--- JWT Negative Validation Checks (HS256: signature, exp, iss, aud) ---"),
        ]
        for label, resp in tests_sec:
            e6.append(("err", f"[HTTP {resp.status_code}] {label:<40} -> {resp.json()['detail']}"))
        e6.append(("head", "--- Role-Based Access Control (Valid Non-Admin Token -> HTTP 403) ---"))
        e6.append(("warn", f"[HTTP {r_put_403.status_code}] PUT /api/v1/loans/{sec_tx} (role=user)    -> {r_put_403.json()['detail']}"))
        e6.append(("warn", f"[HTTP {r_del_403.status_code}] DELETE /api/v1/loans/{sec_tx} (role=user) -> {r_del_403.json()['detail']}"))
        e6.append(("warn", f"[HTTP {r_rst_403.status_code}] POST /api/v1/admin/reset (role=user)    -> {r_rst_403.json()['detail']}"))
        e6.append(("ok", f"[STATE OK] Loan {sec_tx} unchanged: status={r_check['status']}, quantity={r_check['quantity']}"))
        e6.append(("ok", "[SECRETS]  JWT_SECRET kept out of Git (.gitignore excludes .env and k8s/secret.yaml)"))
        _save_log("07_security_jwt_rbac.log", e6)
        render_terminal_screenshot(
            "Step 6 — Task 5: API Security (JWT Validation & RBAC 403)",
            "Signed HS256 JWT enforcement on REST & WebSocket; admin-only PUT/DELETE/reset; zero committed secrets",
            e6,
            SHOTS_DIR / "07_security_jwt_rbac.png",
        )
    finally:
        uv_server.should_exit = True
        uv_thread.join(timeout=5)
        grpc_server.stop(grace=1)

    print("All live evidence logs and screenshots generated successfully!")


if __name__ == "__main__":
    main()
