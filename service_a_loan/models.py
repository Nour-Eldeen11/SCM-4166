"""Pydantic request/response schemas with OpenAPI examples for Service A."""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class LoanCreateRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "borrower_id": "BRW-201",
                    "resource_id": "4166-R1",
                    "quantity": 2,
                    "notes": "Two copies for SCM study group",
                }
            ]
        }
    )

    borrower_id: str = Field(..., min_length=1, max_length=64, description="Unique borrower identifier")
    resource_id: str = Field(..., min_length=1, max_length=32, description="Library title ID (4166-R1, 4166-R2, 4166-R3)")
    quantity: int = Field(..., ge=1, description="Number of copies to borrow (borrower max is 3 active copies total)")
    notes: Optional[str] = Field(default="", max_length=256)


class LoanUpdateRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "resource_id": "4166-R1",
                    "quantity": 3,
                    "notes": "Adjusted loan quantity to maximum allowed",
                }
            ]
        }
    )

    resource_id: Optional[str] = Field(default=None, min_length=1, max_length=32)
    quantity: int = Field(..., ge=1, description="Updated number of copies for this loan")
    notes: Optional[str] = Field(default=None, max_length=256)


class LoanResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "transaction_id": "LN-8F3A12BC",
                    "borrower_id": "BRW-201",
                    "resource_id": "4166-R1",
                    "title": "Clean Architecture",
                    "quantity": 2,
                    "status": "ACTIVE",
                    "remaining_capacity": 4184,
                    "notes": "Two copies for SCM study group",
                    "created_by": "member1",
                    "created_at": "2026-12-20T20:15:00Z",
                    "updated_at": "2026-12-20T20:15:00Z",
                }
            ]
        }
    )

    transaction_id: str
    borrower_id: str
    resource_id: str
    title: str
    quantity: int
    status: Literal["ACTIVE", "CANCELLED"]
    remaining_capacity: int
    notes: str
    created_by: str
    created_at: datetime
    updated_at: datetime


class ResourceAvailabilityResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "resource_id": "4166-R1",
                    "title": "Clean Architecture",
                    "initial_capacity": 4186,
                    "reserved_capacity": 2,
                    "remaining_capacity": 4184,
                }
            ]
        }
    )

    resource_id: str
    title: str
    initial_capacity: int
    reserved_capacity: int
    remaining_capacity: int


class ResetResponse(BaseModel):
    status: str
    cleared_loans: int
    resources: List[ResourceAvailabilityResponse]


class ErrorResponse(BaseModel):
    detail: str
