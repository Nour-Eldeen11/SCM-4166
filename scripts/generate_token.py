"""Local JWT token generator for SCM-4166 (reads JWT_SECRET from env only)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import jwt


def load_jwt_defaults() -> dict:
    here = os.path.dirname(os.path.abspath(__file__))
    cfg_path = os.path.abspath(os.path.join(here, "..", "assignment-config.json"))
    with open(cfg_path, "r", encoding="utf-8") as fh:
        return json.load(fh)["jwt"]


def generate_token(
    *,
    subject: str,
    role: str,
    secret: str,
    issuer: str,
    audience: str,
    algorithm: str = "HS256",
    expires_minutes: int = 60,
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "role": role,
        "iss": issuer,
        "aud": audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=algorithm)


def main() -> None:
    defaults = load_jwt_defaults()
    parser = argparse.ArgumentParser(description="Generate signed JWT tokens for SCM-4166 testing.")
    parser.add_argument("--sub", default="librarian-admin", help="Token subject (user ID)")
    parser.add_argument("--role", choices=["user", "admin"], default="admin", help="Role claim")
    parser.add_argument("--minutes", type=int, default=60, help="Expiry in minutes (use negative for expired)")
    parser.add_argument("--issuer", default=defaults["issuer"], help="JWT issuer claim")
    parser.add_argument("--audience", default=defaults["audience"], help="JWT audience claim")
    parser.add_argument("--bad-signature", action="store_true", help="Sign with an invalid secret for testing")
    args = parser.parse_args()

    secret = os.getenv("JWT_SECRET", "")
    if not secret and not args.bad_signature:
        print("ERROR: Set JWT_SECRET environment variable before running this script.", file=sys.stderr)
        sys.exit(1)

    signing_key = "wrong-secret-for-negative-test" if args.bad_signature else secret
    token = generate_token(
        subject=args.sub,
        role=args.role,
        secret=signing_key,
        issuer=args.issuer,
        audience=args.audience,
        algorithm=defaults["algorithm"],
        expires_minutes=args.minutes,
    )
    print(token)


if __name__ == "__main__":
    main()
