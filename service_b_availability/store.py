"""Thread-safe in-memory copy availability store for Service B (SCM-4166).

All mutating operations are atomic: if any validation or capacity check fails,
neither resource capacities nor reservation records are modified.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from typing import Dict, List, Tuple


class StoreError(Exception):
    """Base error mapped to a gRPC status code by the server."""

    def __init__(self, code_name: str, message: str) -> None:
        super().__init__(message)
        self.code_name = code_name
        self.message = message


@dataclass
class ResourceState:
    resource_id: str
    title: str
    initial_capacity: int
    reserved_capacity: int = 0

    @property
    def remaining_capacity(self) -> int:
        return self.initial_capacity - self.reserved_capacity


@dataclass
class ReservationRecord:
    transaction_id: str
    resource_id: str
    quantity: int
    released: bool = False


class AvailabilityStore:
    def __init__(self, config_path: str | None = None) -> None:
        self._lock = threading.RLock()
        self._config_path = config_path or self._default_config_path()
        self._initial_resources: List[dict] = self._load_config()
        self._resources: Dict[str, ResourceState] = {}
        self._reservations: Dict[str, ReservationRecord] = {}
        self.reset()

    @staticmethod
    def _default_config_path() -> str:
        env_path = os.getenv("ASSIGNMENT_CONFIG_PATH")
        if env_path:
            return env_path
        here = os.path.dirname(os.path.abspath(__file__))
        return os.path.abspath(os.path.join(here, "..", "assignment-config.json"))

    def _load_config(self) -> List[dict]:
        with open(self._config_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        resources = data.get("initial_resources", [])
        if not resources:
            raise RuntimeError(f"No initial_resources found in {self._config_path}")
        return resources

    def reset(self) -> List[ResourceState]:
        with self._lock:
            self._resources = {
                item["resource_id"]: ResourceState(
                    resource_id=item["resource_id"],
                    title=item["title"],
                    initial_capacity=int(item["initial_capacity"]),
                    reserved_capacity=0,
                )
                for item in self._initial_resources
            }
            self._reservations = {}
            return [self._clone(r) for r in self._resources.values()]

    @staticmethod
    def _clone(state: ResourceState) -> ResourceState:
        return ResourceState(
            resource_id=state.resource_id,
            title=state.title,
            initial_capacity=state.initial_capacity,
            reserved_capacity=state.reserved_capacity,
        )

    def _require_resource(self, resource_id: str) -> ResourceState:
        rid = (resource_id or "").strip()
        if not rid:
            raise StoreError("INVALID_ARGUMENT", "resource_id is required.")
        res = self._resources.get(rid)
        if res is None:
            raise StoreError("NOT_FOUND", f"Unknown resource_id '{rid}'.")
        return res

    @staticmethod
    def _require_tx_id(transaction_id: str) -> str:
        tx = (transaction_id or "").strip()
        if not tx:
            raise StoreError("INVALID_ARGUMENT", "transaction_id is required.")
        return tx

    @staticmethod
    def _require_positive_qty(quantity: int) -> int:
        if quantity <= 0:
            raise StoreError("INVALID_ARGUMENT", f"quantity must be > 0, got {quantity}.")
        return quantity

    def get_availability(self, resource_id: str) -> ResourceState:
        with self._lock:
            return self._clone(self._require_resource(resource_id))

    def list_availability(self) -> List[ResourceState]:
        with self._lock:
            return [self._clone(r) for r in self._resources.values()]

    def reserve(self, transaction_id: str, resource_id: str, quantity: int) -> ResourceState:
        with self._lock:
            tx = self._require_tx_id(transaction_id)
            qty = self._require_positive_qty(quantity)
            res = self._require_resource(resource_id)

            if tx in self._reservations:
                raise StoreError(
                    "ALREADY_EXISTS",
                    f"Reservation for transaction_id '{tx}' already exists.",
                )
            if res.remaining_capacity < qty:
                raise StoreError(
                    "FAILED_PRECONDITION",
                    f"Insufficient capacity for '{res.resource_id}': requested {qty}, available {res.remaining_capacity}.",
                )

            res.reserved_capacity += qty
            self._reservations[tx] = ReservationRecord(
                transaction_id=tx,
                resource_id=res.resource_id,
                quantity=qty,
                released=False,
            )
            return self._clone(res)

    def adjust(
        self, transaction_id: str, new_resource_id: str, new_quantity: int
    ) -> Tuple[ResourceState, ResourceState | None]:
        """Atomically adjust an active reservation.

        Returns (updated_new_resource_state, old_resource_state_if_moved_else_None).
        """
        with self._lock:
            tx = self._require_tx_id(transaction_id)
            qty = self._require_positive_qty(new_quantity)
            target_res = self._require_resource(new_resource_id)

            rec = self._reservations.get(tx)
            if rec is None:
                raise StoreError(
                    "NOT_FOUND", f"No reservation found for transaction_id '{tx}'."
                )
            if rec.released:
                raise StoreError(
                    "FAILED_PRECONDITION",
                    f"Cannot adjust released transaction_id '{tx}'.",
                )

            if rec.resource_id == target_res.resource_id:
                delta = qty - rec.quantity
                if delta > 0 and target_res.remaining_capacity < delta:
                    raise StoreError(
                        "FAILED_PRECONDITION",
                        f"Insufficient capacity for '{target_res.resource_id}': need additional {delta}, available {target_res.remaining_capacity}.",
                    )
                target_res.reserved_capacity += delta
                rec.quantity = qty
                return self._clone(target_res), None

            # Moving reservation to a different resource: validate BEFORE mutating.
            old_res = self._resources[rec.resource_id]
            if target_res.remaining_capacity < qty:
                raise StoreError(
                    "FAILED_PRECONDITION",
                    f"Insufficient capacity for '{target_res.resource_id}': requested {qty}, available {target_res.remaining_capacity}.",
                )
            old_res.reserved_capacity -= rec.quantity
            target_res.reserved_capacity += qty
            rec.resource_id = target_res.resource_id
            rec.quantity = qty
            return self._clone(target_res), self._clone(old_res)

    def release(self, transaction_id: str) -> ResourceState:
        with self._lock:
            tx = self._require_tx_id(transaction_id)
            rec = self._reservations.get(tx)
            if rec is None:
                raise StoreError(
                    "NOT_FOUND", f"No reservation found for transaction_id '{tx}'."
                )
            if rec.released:
                raise StoreError(
                    "FAILED_PRECONDITION",
                    f"Duplicate release rejected: transaction_id '{tx}' was already released.",
                )

            res = self._resources[rec.resource_id]
            res.reserved_capacity -= rec.quantity
            rec.released = True
            return self._clone(res)
