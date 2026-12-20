"""JWT authentication and role-based authorization helpers for Service A."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, WebSocket, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from config import AppConfig

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    subject: str
    role: str
    issuer: str
    audience: str


def validate_jwt_token(token: str, cfg: AppConfig) -> AuthenticatedUser:
    """Validate signature, expiry, issuer, and audience on a signed JWT."""
    if not token or not token.strip():
        raise ValueError("Missing JWT access token.")

    try:
        payload = jwt.decode(
            token.strip(),
            cfg.jwt_secret,
            algorithms=[cfg.jwt_algorithm],
            issuer=cfg.jwt_issuer,
            audience=cfg.jwt_audience,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise ValueError("JWT access token has expired.") from exc
    except jwt.InvalidIssuerError as exc:
        raise ValueError("Invalid JWT issuer.") from exc
    except jwt.InvalidAudienceError as exc:
        raise ValueError("Invalid JWT audience.") from exc
    except jwt.InvalidSignatureError as exc:
        raise ValueError("Invalid JWT signature.") from exc
    except jwt.PyJWTError as exc:
        raise ValueError(f"Invalid JWT access token: {exc}") from exc

    role = str(payload.get("role", "user")).lower()
    if role not in ("user", "admin"):
        raise ValueError(f"Unsupported role claim '{role}'.")

    return AuthenticatedUser(
        subject=str(payload["sub"]),
        role=role,
        issuer=str(payload["iss"]),
        audience=str(payload["aud"]),
    )


def make_auth_dependencies(cfg: AppConfig):
    def get_current_user(
        credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    ) -> AuthenticatedUser:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing or malformed Authorization Bearer token.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            return validate_jwt_token(credentials.credentials, cfg)
        except ValueError as err:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(err),
                headers={"WWW-Authenticate": "Bearer"},
            ) from err

    def require_admin(
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if user.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrator role is required for this operation.",
            )
        return user

    return get_current_user, require_admin


def extract_ws_token(websocket: WebSocket) -> Optional[str]:
    """Read JWT from Authorization header or ?token= query parameter."""
    auth_header = websocket.headers.get("authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    query_token = websocket.query_params.get("token")
    if query_token:
        return query_token.strip()
    return None
