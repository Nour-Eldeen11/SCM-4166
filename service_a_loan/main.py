"""Service A: Library Loan Service (REST, OpenAPI, WebSocket, internal SOAP 1.1).

Assignment: SCM-4166 | Student ID: 2124165
Project: Library: Loan / Copy availability
Business rule: A borrower may hold no more than 3 active copies across all titles.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Dict, List

import grpc
import uvicorn
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import JSONResponse

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from auth import AuthenticatedUser, extract_ws_token, make_auth_dependencies, validate_jwt_token  # noqa: E402
from config import AppConfig, load_config  # noqa: E402
from grpc_client import AvailabilityGrpcClient, GrpcClientError  # noqa: E402
from models import (  # noqa: E402
    ErrorResponse,
    LoanCreateRequest,
    LoanResponse,
    LoanUpdateRequest,
    ResetResponse,
    ResourceAvailabilityResponse,
)
from soap_server import start_soap_server_background  # noqa: E402
from ws_manager import SubscriptionManager  # noqa: E402

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [Service-A] %(levelname)s %(message)s",
)
logger = logging.getLogger("service_a")


def _grpc_error_to_http(exc: GrpcClientError) -> HTTPException:
    if exc.code == grpc.StatusCode.NOT_FOUND:
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.details)
    if exc.code == grpc.StatusCode.INVALID_ARGUMENT:
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=exc.details
        )
    if exc.code in (
        grpc.StatusCode.FAILED_PRECONDITION,
        grpc.StatusCode.ALREADY_EXISTS,
    ):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.details)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"Availability service (gRPC) failure [{exc.code.name}]: {exc.details}",
    )


def create_app(cfg: AppConfig | None = None) -> FastAPI:
    config = cfg or load_config()
    get_current_user, require_admin = make_auth_dependencies(config)

    loans_lock = threading.RLock()
    loans_store: Dict[str, dict] = {}
    ws_manager = SubscriptionManager()
    grpc_client = AvailabilityGrpcClient(target=config.grpc_target)

    def _active_copies_for_borrower(
        borrower_id: str, exclude_tx_id: str | None = None
    ) -> int:
        with loans_lock:
            return sum(
                rec["quantity"]
                for tx_id, rec in loans_store.items()
                if tx_id != exclude_tx_id
                and rec["status"] == "ACTIVE"
                and rec["borrower_id"] == borrower_id
            )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        soap_server = None
        if os.getenv("DISABLE_SOAP_SERVER", "0") != "1":
            soap_server, _ = start_soap_server_background(config, grpc_client)
        app.state.soap_server = soap_server
        logger.info(
            "Service A ready (REST+WS port=%d, SOAP port=%d, gRPC target=%s, max_copies=%d)",
            config.rest_port,
            config.soap_port,
            config.grpc_target,
            config.max_active_copies_per_borrower,
        )
        try:
            yield
        finally:
            if soap_server is not None:
                soap_server.shutdown()
                soap_server.server_close()
            grpc_client.close()

    app = FastAPI(
        title="SCM-4166 Library Loan Service",
        version="1.0.0",
        description=(
            "Microservice A for **Software Configuration Management Practical Assignment (N=4166, Student ID 2124165)**.\n\n"
            "**Project:** Library: Loan / Copy availability\n\n"
            "**Business rule:** A borrower may hold no more than **3 active copies** across all titles.\n\n"
            "**Security:** All REST endpoints and the WebSocket handshake require a signed HS256 JWT "
            "(validating signature, `exp`, `iss`, and `aud`). `PUT` and `DELETE` require role `admin`.\n\n"
            "**Internal APIs:** SOAP 1.1 (port 8001, WSDL at `/soap?wsdl`) and Service B gRPC (port 50051) are internal."
        ),
        lifespan=lifespan,
    )

    # Expose internals on app.state for integration tests if needed.
    app.state.config = config
    app.state.grpc_client = grpc_client
    app.state.ws_manager = ws_manager

    @app.get("/health", tags=["System"], summary="Service health check")
    def health():
        return {
            "status": "ok",
            "service": "scm-4166-loan-service",
            "assignment_number": config.assignment_number,
            "namespace": config.namespace,
            "grpc_target": config.grpc_target,
        }

    @app.get(
        "/api/v1/resources",
        response_model=List[ResourceAvailabilityResponse],
        responses={401: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
        tags=["Resources"],
        summary="List copy availability from Service B (gRPC)",
    )
    def list_resources(user: AuthenticatedUser = Depends(get_current_user)):
        try:
            snapshots = grpc_client.list_availability()
        except GrpcClientError as exc:
            raise _grpc_error_to_http(exc) from exc
        return [
            ResourceAvailabilityResponse(
                resource_id=s.resource_id,
                title=s.title,
                initial_capacity=s.initial_capacity,
                reserved_capacity=s.reserved_capacity,
                remaining_capacity=s.remaining_capacity,
            )
            for s in snapshots
        ]

    @app.post(
        "/api/v1/loans",
        response_model=LoanResponse,
        status_code=status.HTTP_201_CREATED,
        responses={
            400: {"model": ErrorResponse},
            401: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
        tags=["Loans"],
        summary="Create a new library loan (reserves copies via gRPC)",
    )
    async def create_loan(
        payload: LoanCreateRequest,
        user: AuthenticatedUser = Depends(get_current_user),
    ):
        borrower_id = payload.borrower_id.strip()
        resource_id = payload.resource_id.strip()
        if not borrower_id:
            raise HTTPException(status_code=400, detail="borrower_id must not be blank.")
        if resource_id not in config.resources:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown resource_id '{resource_id}'. Valid IDs: {sorted(config.resources.keys())}",
            )

        with loans_lock:
            current_active = _active_copies_for_borrower(borrower_id)
            projected = current_active + payload.quantity
            if projected > config.max_active_copies_per_borrower:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Business rule violation: borrower '{borrower_id}' currently holds "
                        f"{current_active} active copy/copies; requesting {payload.quantity} "
                        f"would total {projected}, exceeding the limit of "
                        f"{config.max_active_copies_per_borrower}."
                    ),
                )

            tx_id = f"LN-{uuid.uuid4().hex[:8].upper()}"

            # Reserve capacity in Service B first; if gRPC fails, do not record the loan.
            try:
                snap = grpc_client.reserve_copies(
                    transaction_id=tx_id,
                    resource_id=resource_id,
                    quantity=payload.quantity,
                )
            except GrpcClientError as exc:
                raise _grpc_error_to_http(exc) from exc

            now = datetime.now(timezone.utc)
            record = {
                "transaction_id": tx_id,
                "borrower_id": borrower_id,
                "resource_id": snap.resource_id,
                "title": snap.title,
                "quantity": payload.quantity,
                "status": "ACTIVE",
                "remaining_capacity": snap.remaining_capacity,
                "notes": (payload.notes or "").strip(),
                "created_by": user.subject,
                "created_at": now,
                "updated_at": now,
            }
            loans_store[tx_id] = record

        await ws_manager.broadcast_event(
            transaction_id=tx_id,
            resource_id=snap.resource_id,
            event_type="CREATED",
            remaining_capacity=snap.remaining_capacity,
            borrower_id=borrower_id,
            quantity=payload.quantity,
        )
        return LoanResponse(**record)

    @app.get(
        "/api/v1/loans",
        response_model=List[LoanResponse],
        responses={401: {"model": ErrorResponse}},
        tags=["Loans"],
        summary="List all loan transactions",
    )
    def list_loans(user: AuthenticatedUser = Depends(get_current_user)):
        with loans_lock:
            return [LoanResponse(**r) for r in loans_store.values()]

    @app.get(
        "/api/v1/loans/{transaction_id}",
        response_model=LoanResponse,
        responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
        tags=["Loans"],
        summary="Get a loan transaction by ID",
    )
    def get_loan(
        transaction_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
    ):
        with loans_lock:
            record = loans_store.get(transaction_id)
            if record is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Loan '{transaction_id}' not found.",
                )
            return LoanResponse(**record)

    @app.put(
        "/api/v1/loans/{transaction_id}",
        response_model=LoanResponse,
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
        tags=["Loans"],
        summary="Update an active loan (admin only; adjusts copies via gRPC)",
    )
    async def update_loan(
        transaction_id: str,
        payload: LoanUpdateRequest,
        admin: AuthenticatedUser = Depends(require_admin),
    ):
        with loans_lock:
            record = loans_store.get(transaction_id)
            if record is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Loan '{transaction_id}' not found.",
                )
            if record["status"] != "ACTIVE":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cannot update loan '{transaction_id}' with status '{record['status']}'.",
                )

            old_resource_id = record["resource_id"]
            new_resource_id = (
                payload.resource_id.strip() if payload.resource_id else old_resource_id
            )
            if new_resource_id not in config.resources:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Unknown resource_id '{new_resource_id}'.",
                )

            other_active = _active_copies_for_borrower(
                record["borrower_id"], exclude_tx_id=transaction_id
            )
            projected = other_active + payload.quantity
            if projected > config.max_active_copies_per_borrower:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Business rule violation: borrower '{record['borrower_id']}' holds "
                        f"{other_active} other active copy/copies; updating this loan to "
                        f"{payload.quantity} would total {projected}, exceeding the limit of "
                        f"{config.max_active_copies_per_borrower}."
                    ),
                )

            # Call Service B first; leave local loan untouched on any gRPC failure.
            try:
                snap = grpc_client.adjust_copies(
                    transaction_id=transaction_id,
                    new_resource_id=new_resource_id,
                    new_quantity=payload.quantity,
                )
            except GrpcClientError as exc:
                raise _grpc_error_to_http(exc) from exc

            old_snap = None
            if new_resource_id != old_resource_id:
                try:
                    old_snap = grpc_client.get_availability(old_resource_id)
                except GrpcClientError:
                    old_snap = None

            record["resource_id"] = snap.resource_id
            record["title"] = snap.title
            record["quantity"] = payload.quantity
            record["remaining_capacity"] = snap.remaining_capacity
            if payload.notes is not None:
                record["notes"] = payload.notes.strip()
            record["updated_at"] = datetime.now(timezone.utc)
            updated_copy = dict(record)

        if old_snap is not None:
            await ws_manager.broadcast_event(
                transaction_id=transaction_id,
                resource_id=old_snap.resource_id,
                event_type="UPDATED",
                remaining_capacity=old_snap.remaining_capacity,
                borrower_id=updated_copy["borrower_id"],
                quantity=0,
            )

        await ws_manager.broadcast_event(
            transaction_id=transaction_id,
            resource_id=snap.resource_id,
            event_type="UPDATED",
            remaining_capacity=snap.remaining_capacity,
            borrower_id=updated_copy["borrower_id"],
            quantity=updated_copy["quantity"],
        )
        return LoanResponse(**updated_copy)

    @app.delete(
        "/api/v1/loans/{transaction_id}",
        response_model=LoanResponse,
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
        tags=["Loans"],
        summary="Cancel a loan (admin only; releases copies via gRPC)",
    )
    async def delete_loan(
        transaction_id: str,
        admin: AuthenticatedUser = Depends(require_admin),
    ):
        with loans_lock:
            record = loans_store.get(transaction_id)
            if record is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Loan '{transaction_id}' not found.",
                )
            if record["status"] == "CANCELLED":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Loan '{transaction_id}' is already cancelled (duplicate release prevented).",
                )

            try:
                snap = grpc_client.release_copies(transaction_id=transaction_id)
            except GrpcClientError as exc:
                raise _grpc_error_to_http(exc) from exc

            record["status"] = "CANCELLED"
            record["remaining_capacity"] = snap.remaining_capacity
            record["updated_at"] = datetime.now(timezone.utc)
            cancelled_copy = dict(record)

        await ws_manager.broadcast_event(
            transaction_id=transaction_id,
            resource_id=snap.resource_id,
            event_type="CANCELLED",
            remaining_capacity=snap.remaining_capacity,
            borrower_id=cancelled_copy["borrower_id"],
            quantity=cancelled_copy["quantity"],
        )
        return LoanResponse(**cancelled_copy)

    @app.post(
        "/api/v1/admin/reset",
        response_model=ResetResponse,
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
        tags=["Admin"],
        summary="Reset Service A and Service B back to personalised initial capacities (admin only)",
    )
    def reset_all(admin: AuthenticatedUser = Depends(require_admin)):
        try:
            snapshots = grpc_client.reset_state()
        except GrpcClientError as exc:
            raise _grpc_error_to_http(exc) from exc

        with loans_lock:
            cleared = len(loans_store)
            loans_store.clear()

        return ResetResponse(
            status="RESET",
            cleared_loans=cleared,
            resources=[
                ResourceAvailabilityResponse(
                    resource_id=s.resource_id,
                    title=s.title,
                    initial_capacity=s.initial_capacity,
                    reserved_capacity=s.reserved_capacity,
                    remaining_capacity=s.remaining_capacity,
                )
                for s in snapshots
            ],
        )

    @app.websocket("/ws/availability")
    async def ws_availability(websocket: WebSocket):
        token = extract_ws_token(websocket)
        try:
            user = validate_jwt_token(token or "", config)
        except ValueError as err:
            logger.warning("Rejected WebSocket handshake: %s", err)
            await websocket.close(code=1008, reason=str(err)[:120])
            return

        await websocket.accept()
        await websocket.send_json(
            {
                "status": "connected",
                "user": user.subject,
                "role": user.role,
                "valid_resources": sorted(config.resources.keys()),
                "message": "Send JSON {\"action\":\"subscribe\",\"resource_id\":\"4166-R1\"} to subscribe.",
            }
        )

        try:
            while True:
                try:
                    msg = await websocket.receive_json()
                except ValueError:
                    await websocket.send_json(
                        {
                            "status": "error",
                            "error": "Message must be valid JSON.",
                        }
                    )
                    continue

                if not isinstance(msg, dict):
                    await websocket.send_json(
                        {
                            "status": "error",
                            "error": "Message must be a JSON object.",
                        }
                    )
                    continue

                action = str(msg.get("action", "")).lower().strip()
                resource_id = str(msg.get("resource_id", "")).strip()

                if action not in ("subscribe", "unsubscribe"):
                    await websocket.send_json(
                        {
                            "status": "error",
                            "error": f"Invalid action '{action}'. Use 'subscribe' or 'unsubscribe'.",
                        }
                    )
                    continue

                if resource_id not in config.resources:
                    await websocket.send_json(
                        {
                            "status": "error",
                            "error": (
                                f"Invalid resource_id '{resource_id}'. "
                                f"Allowed values: {sorted(config.resources.keys())}"
                            ),
                        }
                    )
                    continue

                if action == "subscribe":
                    await ws_manager.subscribe(websocket, resource_id)
                    await websocket.send_json(
                        {
                            "status": "subscribed",
                            "resource_id": resource_id,
                            "message": f"Subscribed to availability updates for {resource_id}.",
                        }
                    )
                else:
                    await ws_manager.unsubscribe(websocket, resource_id)
                    await websocket.send_json(
                        {
                            "status": "unsubscribed",
                            "resource_id": resource_id,
                            "message": f"Unsubscribed from {resource_id}.",
                        }
                    )
        except WebSocketDisconnect:
            await ws_manager.disconnect(websocket)
        except Exception as exc:
            logger.warning("WebSocket error: %s", exc)
            await ws_manager.disconnect(websocket)

    @app.exception_handler(RuntimeError)
    async def runtime_error_handler(request, exc: RuntimeError):
        return JSONResponse(status_code=500, content={"detail": str(exc)})

    return app


def main() -> None:
    cfg = load_config()
    app = create_app(cfg)
    uvicorn.run(
        app,
        host=os.getenv("REST_BIND_HOST", "0.0.0.0"),
        port=cfg.rest_port,
        log_level=os.getenv("LOG_LEVEL", "info").lower(),
    )


if __name__ == "__main__":
    main()
