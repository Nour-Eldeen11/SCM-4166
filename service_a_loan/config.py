"""Runtime configuration loader for Service A (SCM-4166).

Reads personalised assignment metadata from assignment-config.json and reads
runtime secrets/addresses strictly from environment variables.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class ResourceMeta:
    resource_id: str
    title: str
    initial_capacity: int


@dataclass(frozen=True)
class AppConfig:
    student_id: str
    assignment_number: int
    project_name: str
    namespace: str
    max_active_copies_per_borrower: int
    resources: Dict[str, ResourceMeta]
    jwt_algorithm: str
    jwt_issuer: str
    jwt_audience: str
    jwt_secret: str
    grpc_target: str
    rest_port: int
    soap_port: int
    soap_bind_host: str
    config_path: str
    wsdl_path: str


def _default_config_path() -> str:
    env_path = os.getenv("ASSIGNMENT_CONFIG_PATH")
    if env_path:
        return env_path
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(os.path.join(here, "..", "assignment-config.json"))


def load_config() -> AppConfig:
    config_path = _default_config_path()
    with open(config_path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)

    jwt_secret = os.getenv("JWT_SECRET", "")
    if not jwt_secret:
        raise RuntimeError(
            "JWT_SECRET environment variable is required and must not be committed to Git."
        )

    resources: Dict[str, ResourceMeta] = {}
    for item in raw["initial_resources"]:
        meta = ResourceMeta(
            resource_id=item["resource_id"],
            title=item["title"],
            initial_capacity=int(item["initial_capacity"]),
        )
        resources[meta.resource_id] = meta

    here = os.path.dirname(os.path.abspath(__file__))
    wsdl_path = os.getenv(
        "WSDL_PATH", os.path.join(here, "soap", "availability.wsdl")
    )

    return AppConfig(
        student_id=str(raw["student_id"]),
        assignment_number=int(raw["assignment_number"]),
        project_name=str(raw["project_name"]),
        namespace=str(raw["namespace"]),
        max_active_copies_per_borrower=int(
            raw["business_rule"]["max_active_copies_per_borrower"]
        ),
        resources=resources,
        jwt_algorithm=os.getenv("JWT_ALGORITHM", raw["jwt"]["algorithm"]),
        jwt_issuer=os.getenv("JWT_ISSUER", raw["jwt"]["issuer"]),
        jwt_audience=os.getenv("JWT_AUDIENCE", raw["jwt"]["audience"]),
        jwt_secret=jwt_secret,
        grpc_target=os.getenv("GRPC_TARGET", "localhost:50051"),
        rest_port=int(os.getenv("REST_PORT", "8000")),
        soap_port=int(os.getenv("SOAP_PORT", "8001")),
        soap_bind_host=os.getenv("SOAP_BIND_HOST", "0.0.0.0"),
        config_path=config_path,
        wsdl_path=wsdl_path,
    )
