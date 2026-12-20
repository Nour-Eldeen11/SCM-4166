"""gRPC server for Service B (Copy Availability Service - SCM-4166)."""

from __future__ import annotations

import logging
import os
import signal
import sys
from concurrent import futures

import grpc

# Ensure local generated protobuf modules can be imported both directly and as a package.
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

import availability_pb2  # noqa: E402
import availability_pb2_grpc  # noqa: E402
from store import AvailabilityStore, ResourceState, StoreError  # noqa: E402

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [Service-B] %(levelname)s %(message)s",
)
logger = logging.getLogger("service_b")

STATUS_MAP = {
    "INVALID_ARGUMENT": grpc.StatusCode.INVALID_ARGUMENT,
    "NOT_FOUND": grpc.StatusCode.NOT_FOUND,
    "ALREADY_EXISTS": grpc.StatusCode.ALREADY_EXISTS,
    "FAILED_PRECONDITION": grpc.StatusCode.FAILED_PRECONDITION,
}


def _to_proto(
    state: ResourceState, transaction_id: str = "", status: str = "OK"
) -> availability_pb2.AvailabilityResponse:
    return availability_pb2.AvailabilityResponse(
        resource_id=state.resource_id,
        title=state.title,
        initial_capacity=state.initial_capacity,
        reserved_capacity=state.reserved_capacity,
        remaining_capacity=state.remaining_capacity,
        transaction_id=transaction_id,
        status=status,
    )


class AvailabilityServicer(availability_pb2_grpc.AvailabilityServiceServicer):
    def __init__(self, store: AvailabilityStore) -> None:
        self._store = store

    def _abort_store_error(self, context: grpc.ServicerContext, err: StoreError) -> None:
        grpc_code = STATUS_MAP.get(err.code_name, grpc.StatusCode.INTERNAL)
        logger.warning("Rejected gRPC request [%s]: %s", err.code_name, err.message)
        context.abort(grpc_code, err.message)

    def GetAvailability(self, request, context):
        try:
            state = self._store.get_availability(request.resource_id)
            logger.info(
                "GetAvailability resource=%s remaining=%d",
                state.resource_id,
                state.remaining_capacity,
            )
            return _to_proto(state, status="AVAILABLE")
        except StoreError as err:
            self._abort_store_error(context, err)

    def ListAvailability(self, request, context):
        states = self._store.list_availability()
        return availability_pb2.AvailabilityListResponse(
            resources=[_to_proto(s, status="AVAILABLE") for s in states]
        )

    def ReserveCopies(self, request, context):
        try:
            state = self._store.reserve(
                transaction_id=request.transaction_id,
                resource_id=request.resource_id,
                quantity=request.quantity,
            )
            logger.info(
                "ReserveCopies tx=%s resource=%s qty=%d remaining=%d",
                request.transaction_id,
                state.resource_id,
                request.quantity,
                state.remaining_capacity,
            )
            return _to_proto(
                state, transaction_id=request.transaction_id, status="RESERVED"
            )
        except StoreError as err:
            self._abort_store_error(context, err)

    def AdjustCopies(self, request, context):
        try:
            new_state, old_state = self._store.adjust(
                transaction_id=request.transaction_id,
                new_resource_id=request.new_resource_id,
                new_quantity=request.new_quantity,
            )
            logger.info(
                "AdjustCopies tx=%s new_resource=%s new_qty=%d remaining=%d moved_from=%s",
                request.transaction_id,
                new_state.resource_id,
                request.new_quantity,
                new_state.remaining_capacity,
                old_state.resource_id if old_state else "-",
            )
            return _to_proto(
                new_state, transaction_id=request.transaction_id, status="ADJUSTED"
            )
        except StoreError as err:
            self._abort_store_error(context, err)

    def ReleaseCopies(self, request, context):
        try:
            state = self._store.release(transaction_id=request.transaction_id)
            logger.info(
                "ReleaseCopies tx=%s resource=%s remaining=%d",
                request.transaction_id,
                state.resource_id,
                state.remaining_capacity,
            )
            return _to_proto(
                state, transaction_id=request.transaction_id, status="RELEASED"
            )
        except StoreError as err:
            self._abort_store_error(context, err)

    def ResetState(self, request, context):
        states = self._store.reset()
        logger.info("ResetState restored %d resources to initial capacity", len(states))
        return availability_pb2.AvailabilityListResponse(
            resources=[_to_proto(s, status="RESET") for s in states]
        )


def serve() -> None:
    port = int(os.getenv("GRPC_PORT", "50051"))
    bind_host = os.getenv("GRPC_BIND_HOST", "0.0.0.0")
    config_path = os.getenv("ASSIGNMENT_CONFIG_PATH")

    store = AvailabilityStore(config_path=config_path)
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    availability_pb2_grpc.add_AvailabilityServiceServicer_to_server(
        AvailabilityServicer(store), server
    )
    listen_addr = f"{bind_host}:{port}"
    server.add_insecure_port(listen_addr)
    server.start()
    logger.info("Service B (Availability gRPC) listening on %s", listen_addr)

    stop_event = signal.Signals

    def _handle_stop(signum, frame):
        logger.info("Received signal %s; shutting down gRPC server...", signum)
        server.stop(grace=2)

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)
    server.wait_for_termination()


if __name__ == "__main__":
    serve()
