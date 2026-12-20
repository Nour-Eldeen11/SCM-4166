"""Comprehensive end-to-end test suite for SCM-4166 (Student ID: 2124165).

Covers every requirement in Tasks 1, 2, 3, 4, 5, and 7:
- REST CRUD, validation, status codes, OpenAPI examples
- Library business rule boundaries (max 3 active copies across all titles)
- gRPC reservation/adjustment/release, insufficient capacity, duplicate release
- gRPC failure isolation (no partial state changes)
- SOAP 1.1 WSDL, valid response reflecting REST state, SOAP Fault on invalid ID
- WebSocket handshake JWT protection, subscribe ack/error, live events on same connection
- JWT signature, expiry, issuer, audience, missing token rejection
- RBAC 403 for valid non-admin token on PUT/DELETE/reset
- State remains unchanged after every rejected/failed operation
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from concurrent import futures
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET

import grpc
import httpx
import jwt
import pytest
import uvicorn
import websockets

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVICE_B_DIR = os.path.join(REPO_ROOT, "service_b_availability")
SERVICE_A_DIR = os.path.join(REPO_ROOT, "service_a_loan")
for p in (SERVICE_B_DIR, SERVICE_A_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import availability_pb2  # noqa: E402
import availability_pb2_grpc  # noqa: E402
from config import AppConfig  # noqa: E402
from main import create_app  # noqa: E402
from server import AvailabilityServicer  # noqa: E402
from soap_server import start_soap_server_background  # noqa: E402
from store import AvailabilityStore  # noqa: E402

TEST_SECRET = "ephemeral-pytest-runtime-secret-not-for-prod-4166"
ISSUER = "scm-4166-auth"
AUDIENCE = "scm-4166-loan-api"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _make_jwt(
    *,
    sub: str = "tester",
    role: str = "admin",
    secret: str = TEST_SECRET,
    issuer: str = ISSUER,
    audience: str = AUDIENCE,
    minutes: int = 30,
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


@pytest.fixture(scope="module")
def stack():
    grpc_port = _free_port()
    rest_port = _free_port()
    soap_port = _free_port()

    # Start Service B (gRPC)
    store = AvailabilityStore(os.path.join(REPO_ROOT, "assignment-config.json"))
    grpc_server = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    availability_pb2_grpc.add_AvailabilityServiceServicer_to_server(
        AvailabilityServicer(store), grpc_server
    )
    grpc_server.add_insecure_port(f"127.0.0.1:{grpc_port}")
    grpc_server.start()

    # Build Service A config pointing at Service B
    with open(os.path.join(REPO_ROOT, "assignment-config.json"), "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    from config import ResourceMeta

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
        jwt_issuer=ISSUER,
        jwt_audience=AUDIENCE,
        jwt_secret=TEST_SECRET,
        grpc_target=f"127.0.0.1:{grpc_port}",
        rest_port=rest_port,
        soap_port=soap_port,
        soap_bind_host="127.0.0.1",
        config_path=os.path.join(REPO_ROOT, "assignment-config.json"),
        wsdl_path=os.path.join(SERVICE_A_DIR, "soap", "availability.wsdl"),
    )

    os.environ["DISABLE_SOAP_SERVER"] = "0"
    app = create_app(cfg)

    uv_config = uvicorn.Config(app, host="127.0.0.1", port=rest_port, log_level="warning")
    uv_server = uvicorn.Server(uv_config)
    uv_thread = threading.Thread(target=uv_server.run, daemon=True)
    uv_thread.start()

    base_url = f"http://127.0.0.1:{rest_port}"
    soap_url = f"http://127.0.0.1:{soap_port}/soap"
    ws_url = f"ws://127.0.0.1:{rest_port}/ws/availability"

    # Wait until ready
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/health", timeout=1.0)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    else:
        raise RuntimeError("Service A did not start in time")

    info = {
        "base_url": base_url,
        "soap_url": soap_url,
        "ws_url": ws_url,
        "grpc_target": f"127.0.0.1:{grpc_port}",
        "admin_token": _make_jwt(sub="admin-user", role="admin"),
        "user_token": _make_jwt(sub="borrower-client", role="user"),
        "cfg": cfg,
    }
    yield info

    uv_server.should_exit = True
    uv_thread.join(timeout=5)
    grpc_server.stop(grace=1)


@pytest.fixture(autouse=True)
def reset_state(stack):
    headers = {"Authorization": f"Bearer {stack['admin_token']}"}
    resp = httpx.post(f"{stack['base_url']}/api/v1/admin/reset", headers=headers, timeout=5.0)
    assert resp.status_code == 200


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _soap_call(soap_url: str, resource_id: str) -> tuple[int, str]:
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"
               xmlns:tns="http://scm4166.library.local/soap/availability">
  <soap:Body>
    <tns:GetCopyAvailabilityRequest>
      <tns:resourceId>{resource_id}</tns:resourceId>
    </tns:GetCopyAvailabilityRequest>
  </soap:Body>
</soap:Envelope>"""
    r = httpx.post(
        soap_url,
        content=xml.encode("utf-8"),
        headers={"Content-Type": "text/xml; charset=utf-8"},
        timeout=5.0,
    )
    return r.status_code, r.text


def test_initial_seed_data_and_openapi_examples(stack):
    r = httpx.get(f"{stack['base_url']}/api/v1/resources", headers=_auth(stack["user_token"]))
    assert r.status_code == 200
    data = {item["resource_id"]: item["remaining_capacity"] for item in r.json()}
    assert data == {"4166-R1": 4186, "4166-R2": 4191, "4166-R3": 4196}

    oas = httpx.get(f"{stack['base_url']}/openapi.json").json()
    assert "/api/v1/loans" in oas["paths"]
    assert "examples" in oas["components"]["schemas"]["LoanCreateRequest"]
    assert "examples" in oas["components"]["schemas"]["LoanResponse"]


def test_rest_crud_lifecycle_and_validation(stack):
    base = stack["base_url"]
    # Create
    r_create = httpx.post(
        f"{base}/api/v1/loans",
        headers=_auth(stack["user_token"]),
        json={"borrower_id": "B-101", "resource_id": "4166-R1", "quantity": 2, "notes": "first"},
    )
    assert r_create.status_code == 201
    loan = r_create.json()
    tx_id = loan["transaction_id"]
    assert loan["remaining_capacity"] == 4184
    assert loan["status"] == "ACTIVE"

    # Read
    r_get = httpx.get(f"{base}/api/v1/loans/{tx_id}", headers=_auth(stack["user_token"]))
    assert r_get.status_code == 200
    assert r_get.json()["quantity"] == 2

    # Missing ID -> 404
    assert httpx.get(f"{base}/api/v1/loans/LN-DOESNOTEXIST", headers=_auth(stack["user_token"])).status_code == 404

    # Invalid quantity -> 422
    r_bad = httpx.post(
        f"{base}/api/v1/loans",
        headers=_auth(stack["user_token"]),
        json={"borrower_id": "B-101", "resource_id": "4166-R1", "quantity": 0},
    )
    assert r_bad.status_code == 422

    # Update (admin)
    r_put = httpx.put(
        f"{base}/api/v1/loans/{tx_id}",
        headers=_auth(stack["admin_token"]),
        json={"quantity": 3, "notes": "expanded"},
    )
    assert r_put.status_code == 200
    assert r_put.json()["remaining_capacity"] == 4183

    # Cancel (admin)
    r_del = httpx.delete(f"{base}/api/v1/loans/{tx_id}", headers=_auth(stack["admin_token"]))
    assert r_del.status_code == 200
    assert r_del.json()["status"] == "CANCELLED"
    assert r_del.json()["remaining_capacity"] == 4186

    # Duplicate cancel rejected (409) and capacity unchanged
    r_del2 = httpx.delete(f"{base}/api/v1/loans/{tx_id}", headers=_auth(stack["admin_token"]))
    assert r_del2.status_code == 409
    res_after = httpx.get(f"{base}/api/v1/resources", headers=_auth(stack["user_token"])).json()
    assert {x["resource_id"]: x["remaining_capacity"] for x in res_after}["4166-R1"] == 4186


def test_business_rule_boundaries_and_state_unchanged(stack):
    base = stack["base_url"]
    # 2 copies of R1 -> OK (total 2)
    r1 = httpx.post(
        f"{base}/api/v1/loans",
        headers=_auth(stack["user_token"]),
        json={"borrower_id": "B-RULE", "resource_id": "4166-R1", "quantity": 2},
    )
    assert r1.status_code == 201
    tx1 = r1.json()["transaction_id"]

    # +1 copy of R2 -> OK (total 3, exact boundary)
    r2 = httpx.post(
        f"{base}/api/v1/loans",
        headers=_auth(stack["user_token"]),
        json={"borrower_id": "B-RULE", "resource_id": "4166-R2", "quantity": 1},
    )
    assert r2.status_code == 201
    tx2 = r2.json()["transaction_id"]

    # +1 copy of R3 -> REJECTED (would be 4 > 3)
    r3 = httpx.post(
        f"{base}/api/v1/loans",
        headers=_auth(stack["user_token"]),
        json={"borrower_id": "B-RULE", "resource_id": "4166-R3", "quantity": 1},
    )
    assert r3.status_code == 409

    # PUT increasing tx2 to 2 -> REJECTED (2 + 2 = 4 > 3)
    r_put = httpx.put(
        f"{base}/api/v1/loans/{tx2}",
        headers=_auth(stack["admin_token"]),
        json={"quantity": 2},
    )
    assert r_put.status_code == 409

    # Verify state is completely unchanged!
    res = {x["resource_id"]: x["remaining_capacity"] for x in httpx.get(f"{base}/api/v1/resources", headers=_auth(stack["user_token"])).json()}
    assert res == {"4166-R1": 4184, "4166-R2": 4190, "4166-R3": 4196}
    assert httpx.get(f"{base}/api/v1/loans/{tx2}", headers=_auth(stack["user_token"])).json()["quantity"] == 1
    assert len(httpx.get(f"{base}/api/v1/loans", headers=_auth(stack["user_token"])).json()) == 2

    # Cancel tx2 -> frees slot; borrower can now borrow 1 copy of R3
    assert httpx.delete(f"{base}/api/v1/loans/{tx2}", headers=_auth(stack["admin_token"])).status_code == 200
    r4 = httpx.post(
        f"{base}/api/v1/loans",
        headers=_auth(stack["user_token"]),
        json={"borrower_id": "B-RULE", "resource_id": "4166-R3", "quantity": 1},
    )
    assert r4.status_code == 201
    assert tx1 != r4.json()["transaction_id"]


def test_grpc_insufficient_capacity_and_duplicate_release(stack):
    channel = grpc.insecure_channel(stack["grpc_target"])
    stub = availability_pb2_grpc.AvailabilityServiceStub(channel)

    # Insufficient capacity (requested 5000 > 4186)
    with pytest.raises(grpc.RpcError) as exc_info:
        stub.ReserveCopies(
            availability_pb2.ReservationChangeRequest(
                transaction_id="G-OVER", resource_id="4166-R1", quantity=5000
            )
        )
    assert exc_info.value.code() == grpc.StatusCode.FAILED_PRECONDITION
    assert stub.GetAvailability(availability_pb2.GetAvailabilityRequest(resource_id="4166-R1")).remaining_capacity == 4186

    # Invalid quantity <= 0
    with pytest.raises(grpc.RpcError) as exc_qty:
        stub.ReserveCopies(
            availability_pb2.ReservationChangeRequest(
                transaction_id="G-ZERO", resource_id="4166-R1", quantity=0
            )
        )
    assert exc_qty.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    # Reserve -> duplicate reserve rejected -> release -> duplicate release rejected
    r_ok = stub.ReserveCopies(
        availability_pb2.ReservationChangeRequest(
            transaction_id="G-TX1", resource_id="4166-R2", quantity=2
        )
    )
    assert r_ok.remaining_capacity == 4189

    with pytest.raises(grpc.RpcError) as exc_dup:
        stub.ReserveCopies(
            availability_pb2.ReservationChangeRequest(
                transaction_id="G-TX1", resource_id="4166-R2", quantity=1
            )
        )
    assert exc_dup.value.code() == grpc.StatusCode.ALREADY_EXISTS

    r_rel = stub.ReleaseCopies(availability_pb2.ReleaseCopiesRequest(transaction_id="G-TX1"))
    assert r_rel.remaining_capacity == 4191

    with pytest.raises(grpc.RpcError) as exc_rel2:
        stub.ReleaseCopies(availability_pb2.ReleaseCopiesRequest(transaction_id="G-TX1"))
    assert exc_rel2.value.code() == grpc.StatusCode.FAILED_PRECONDITION
    assert stub.GetAvailability(availability_pb2.GetAvailabilityRequest(resource_id="4166-R2")).remaining_capacity == 4191
    channel.close()


def test_grpc_failure_returns_503_and_leaves_state_unchanged(stack):
    # Create an isolated Service A pointed at an unreachable gRPC port
    dead_grpc_port = _free_port()
    dead_cfg = AppConfig(
        **{**stack["cfg"].__dict__, "grpc_target": f"127.0.0.1:{dead_grpc_port}"}
    )
    os.environ["DISABLE_SOAP_SERVER"] = "1"
    dead_app = create_app(dead_cfg)

    from fastapi.testclient import TestClient

    with TestClient(dead_app) as client:
        r = client.post(
            "/api/v1/loans",
            headers=_auth(stack["admin_token"]),
            json={"borrower_id": "B-FAIL", "resource_id": "4166-R1", "quantity": 1},
        )
        assert r.status_code == 503
        loans = client.get("/api/v1/loans", headers=_auth(stack["admin_token"])).json()
        assert loans == []


def test_soap_wsdl_valid_response_and_fault(stack):
    # WSDL served
    r_wsdl = httpx.get(f"{stack['soap_url']}?wsdl")
    assert r_wsdl.status_code == 200
    assert "GetCopyAvailability" in r_wsdl.text

    # Perform REST loan first
    r_loan = httpx.post(
        f"{stack['base_url']}/api/v1/loans",
        headers=_auth(stack["user_token"]),
        json={"borrower_id": "B-SOAP", "resource_id": "4166-R1", "quantity": 2},
    )
    assert r_loan.status_code == 201

    # Valid SOAP response reflects REST transaction (4186 - 2 = 4184)
    status_ok, xml_ok = _soap_call(stack["soap_url"], "4166-R1")
    assert status_ok == 200
    root_ok = ET.fromstring(xml_ok)
    text_values = {el.tag.split("}")[-1]: el.text for el in root_ok.iter()}
    assert text_values["resourceId"] == "4166-R1"
    assert text_values["reservedCapacity"] == "2"
    assert text_values["remainingCapacity"] == "4184"

    # Invalid resource ID returns SOAP Fault
    status_fault, xml_fault = _soap_call(stack["soap_url"], "9999-INVALID")
    assert status_fault == 500
    assert "Fault" in xml_fault
    assert "NOT_FOUND" in xml_fault


def test_jwt_validation_and_rbac_403(stack):
    base = stack["base_url"]
    # Missing token -> 401
    assert httpx.get(f"{base}/api/v1/resources").status_code == 401
    # Invalid signature -> 401
    bad_sig = _make_jwt(secret="completely-wrong-secret")
    assert httpx.get(f"{base}/api/v1/resources", headers=_auth(bad_sig)).status_code == 401
    # Expired -> 401
    expired = _make_jwt(minutes=-10)
    assert httpx.get(f"{base}/api/v1/resources", headers=_auth(expired)).status_code == 401
    # Wrong issuer -> 401
    bad_iss = _make_jwt(issuer="wrong-issuer")
    assert httpx.get(f"{base}/api/v1/resources", headers=_auth(bad_iss)).status_code == 401
    # Wrong audience -> 401
    bad_aud = _make_jwt(audience="wrong-audience")
    assert httpx.get(f"{base}/api/v1/resources", headers=_auth(bad_aud)).status_code == 401

    # Valid non-admin can POST & GET, but PUT/DELETE/reset return 403 and leave state unchanged
    r_post = httpx.post(
        f"{base}/api/v1/loans",
        headers=_auth(stack["user_token"]),
        json={"borrower_id": "B-RBAC", "resource_id": "4166-R3", "quantity": 1},
    )
    assert r_post.status_code == 201
    tx_id = r_post.json()["transaction_id"]

    assert httpx.put(
        f"{base}/api/v1/loans/{tx_id}",
        headers=_auth(stack["user_token"]),
        json={"quantity": 2},
    ).status_code == 403
    assert httpx.delete(f"{base}/api/v1/loans/{tx_id}", headers=_auth(stack["user_token"])).status_code == 403
    assert httpx.post(f"{base}/api/v1/admin/reset", headers=_auth(stack["user_token"])).status_code == 403

    # Verify loan unchanged
    loan = httpx.get(f"{base}/api/v1/loans/{tx_id}", headers=_auth(stack["user_token"])).json()
    assert loan["status"] == "ACTIVE"
    assert loan["quantity"] == 1


@pytest.mark.asyncio
async def test_websocket_auth_subscribe_validation_and_live_events(stack):
    ws_url = stack["ws_url"]
    base = stack["base_url"]

    # Missing token rejected on handshake
    with pytest.raises(Exception):
        async with websockets.connect(ws_url):
            pass

    # Invalid token rejected on handshake
    with pytest.raises(Exception):
        async with websockets.connect(f"{ws_url}?token={_make_jwt(secret='wrong')}"):
            pass

    async with websockets.connect(f"{ws_url}?token={stack['user_token']}") as ws:
        welcome = json.loads(await ws.recv())
        assert welcome["status"] == "connected"

        # Invalid resource -> validation error JSON
        await ws.send(json.dumps({"action": "subscribe", "resource_id": "INVALID-ID"}))
        err = json.loads(await ws.recv())
        assert err["status"] == "error"

        # Valid subscribe -> ack
        await ws.send(json.dumps({"action": "subscribe", "resource_id": "4166-R1"}))
        ack = json.loads(await ws.recv())
        assert ack["status"] == "subscribed"
        assert ack["resource_id"] == "4166-R1"

        async with httpx.AsyncClient() as client:
            # CREATE event on same open connection
            r1 = await client.post(
                f"{base}/api/v1/loans",
                headers=_auth(stack["user_token"]),
                json={"borrower_id": "B-WS", "resource_id": "4166-R1", "quantity": 1},
            )
            assert r1.status_code == 201
            tx_id = r1.json()["transaction_id"]
            ev1 = json.loads(await ws.recv())
            assert ev1["transaction_id"] == tx_id
            assert ev1["resource_id"] == "4166-R1"
            assert ev1["event_type"] == "CREATED"
            assert ev1["remaining_capacity"] == 4185

            # UPDATE event on same open connection
            r2 = await client.put(
                f"{base}/api/v1/loans/{tx_id}",
                headers=_auth(stack["admin_token"]),
                json={"quantity": 2},
            )
            assert r2.status_code == 200
            ev2 = json.loads(await ws.recv())
            assert ev2["transaction_id"] == tx_id
            assert ev2["event_type"] == "UPDATED"
            assert ev2["remaining_capacity"] == 4184

            # CANCEL event on same open connection
            r3 = await client.delete(
                f"{base}/api/v1/loans/{tx_id}",
                headers=_auth(stack["admin_token"]),
            )
            assert r3.status_code == 200
            ev3 = json.loads(await ws.recv())
            assert ev3["transaction_id"] == tx_id
            assert ev3["event_type"] == "CANCELLED"
            assert ev3["remaining_capacity"] == 4186
