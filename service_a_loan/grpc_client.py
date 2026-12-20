"""Typed gRPC client wrapper used by Service A to call Service B."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import List

import grpc

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

import availability_pb2  # noqa: E402
import availability_pb2_grpc  # noqa: E402


class GrpcClientError(Exception):
    """Structured error raised when Service B rejects or fails a call."""

    def __init__(self, code: grpc.StatusCode, details: str) -> None:
        super().__init__(details)
        self.code = code
        self.details = details


@dataclass(frozen=True)
class AvailabilitySnapshot:
    resource_id: str
    title: str
    initial_capacity: int
    reserved_capacity: int
    remaining_capacity: int
    transaction_id: str
    status: str


class AvailabilityGrpcClient:
    def __init__(self, target: str, timeout_seconds: float = 3.0) -> None:
        self._target = target
        self._timeout = timeout_seconds
        self._channel = grpc.insecure_channel(target)
        self._stub = availability_pb2_grpc.AvailabilityServiceStub(self._channel)

    @property
    def target(self) -> str:
        return self._target

    @staticmethod
    def _from_proto(resp) -> AvailabilitySnapshot:
        return AvailabilitySnapshot(
            resource_id=resp.resource_id,
            title=resp.title,
            initial_capacity=resp.initial_capacity,
            reserved_capacity=resp.reserved_capacity,
            remaining_capacity=resp.remaining_capacity,
            transaction_id=resp.transaction_id,
            status=resp.status,
        )

    def _call(self, fn, request):
        try:
            return fn(request, timeout=self._timeout)
        except grpc.RpcError as exc:
            raise GrpcClientError(exc.code(), exc.details() or str(exc)) from exc

    def get_availability(self, resource_id: str) -> AvailabilitySnapshot:
        resp = self._call(
            self._stub.GetAvailability,
            availability_pb2.GetAvailabilityRequest(resource_id=resource_id),
        )
        return self._from_proto(resp)

    def list_availability(self) -> List[AvailabilitySnapshot]:
        resp = self._call(self._stub.ListAvailability, availability_pb2.Empty())
        return [self._from_proto(r) for r in resp.resources]

    def reserve_copies(
        self, transaction_id: str, resource_id: str, quantity: int
    ) -> AvailabilitySnapshot:
        resp = self._call(
            self._stub.ReserveCopies,
            availability_pb2.ReservationChangeRequest(
                transaction_id=transaction_id,
                resource_id=resource_id,
                quantity=quantity,
            ),
        )
        return self._from_proto(resp)

    def adjust_copies(
        self, transaction_id: str, new_resource_id: str, new_quantity: int
    ) -> AvailabilitySnapshot:
        resp = self._call(
            self._stub.AdjustCopies,
            availability_pb2.AdjustCopiesRequest(
                transaction_id=transaction_id,
                new_resource_id=new_resource_id,
                new_quantity=new_quantity,
            ),
        )
        return self._from_proto(resp)

    def release_copies(self, transaction_id: str) -> AvailabilitySnapshot:
        resp = self._call(
            self._stub.ReleaseCopies,
            availability_pb2.ReleaseCopiesRequest(transaction_id=transaction_id),
        )
        return self._from_proto(resp)

    def reset_state(self) -> List[AvailabilitySnapshot]:
        resp = self._call(self._stub.ResetState, availability_pb2.Empty())
        return [self._from_proto(r) for r in resp.resources]

    def close(self) -> None:
        self._channel.close()
