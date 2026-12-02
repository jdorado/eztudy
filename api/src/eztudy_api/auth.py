"""Verify Privy access tokens or this API's own device session; browser identity claims never establish authority."""
import os
import re
from typing import Annotated

import jwt
from fastapi import Cookie, Header, HTTPException

from .database import device_subject

# Host-only (__Host-): set by this API alone, never by a sibling subdomain.
COOKIE = "__Host-eztudy_device"

APP_ID = os.environ.get("PRIVY_APP_ID", "").strip()
if not re.fullmatch(r"[a-zA-Z0-9_-]+", APP_ID):
    raise RuntimeError("Configure PRIVY_APP_ID before starting the API.")

# Public signing keys: this authentication slice needs no Privy app secret.
keys = jwt.PyJWKClient(
    f"https://auth.privy.io/api/v1/apps/{APP_ID}/jwks.json", timeout=8
)


def verify_token(token: str) -> str:
    payload = jwt.decode(
        token,
        keys.get_signing_key_from_jwt(token).key,
        algorithms=["ES256"],
        audience=APP_ID,
        issuer="privy.io",
        options={"require": ["exp", "iat", "sub", "aud", "iss"]},
    )
    subject = payload["sub"]
    if not isinstance(subject, str) or not subject.startswith("did:privy:"):
        raise jwt.InvalidTokenError("Invalid subject")
    return subject


def bearer_subject(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    try:
        return verify_token(token.strip())
    except jwt.PyJWKClientConnectionError as error:
        raise HTTPException(503, "Sign-in verification is temporarily unavailable.") from error
    except jwt.PyJWTError as error:
        raise HTTPException(401, "Your sign-in has expired or is invalid.", headers={"WWW-Authenticate": "Bearer"}) from error


def authenticated_user(
    authorization: Annotated[str | None, Header()] = None,
    device: Annotated[str | None, Cookie(alias=COOKIE)] = None,
) -> str:
    """The same verified subject from the Privy token, or, with no Authorization header, from the device cookie."""
    if authorization:
        return bearer_subject(authorization)
    subject = device_subject(device)
    if not subject:
        raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    return subject


def privy_user(authorization: Annotated[str | None, Header()] = None) -> str:
    """Privy token only: the one proof that may mint a device session."""
    return bearer_subject(authorization)
