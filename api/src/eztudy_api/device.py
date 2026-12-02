"""A device's own sign-in: one Privy sign-in mints a 90-day rolling cookie so a known device opens without the SDK.
The web app reaches these three routes through its own origin (a rewrite), so the cookie is first-party.

The cookie token is random and only its SHA-256 is stored; it resolves to the same verified subject the Privy
token did (auth.authenticated_user), and the subject must still be on the allowlist. Expired or revoked sessions
are refused. Cookie-authenticated writes must come from the app's own origin."""
import os
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Cookie, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse

from .auth import COOKIE, privy_user
from .database import DEVICE_LIFETIME, account_for, device_subject, mint_device_session, revoke_device_session

router = APIRouter(prefix="/api/device")
Device = Annotated[str | None, Cookie(alias=COOKIE)]


def _domain() -> str | None:
    """The site's registrable domain when the cookie is issued through the app origin (a rewrite to this API),
    so the cookie is first-party there (Safari caps cookies set by a host on another IP at 7 days) yet still
    reaches this API host on credentialed fetches. Unset: host-only."""
    return os.environ.get("EZTUDY_COOKIE_DOMAIN", "").strip() or None


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=int(DEVICE_LIFETIME.total_seconds()), path="/",
                        secure=True, httponly=True, samesite="lax", domain=_domain())


@router.get("/me")
def me(response: Response, device: Device = None):
    """The account of this device's live session (renewed by every open), else 401 without touching Privy."""
    response.headers["Cache-Control"] = "no-store"
    subject = device_subject(device, renew=True)
    if not subject:
        response.status_code = 401
        return {"detail": "Sign in to continue."}
    account = account_for(subject)
    _set_cookie(response, device)
    return account


@router.post("/session")
def mint(response: Response, subject: str = Depends(privy_user), device: Device = None):
    """Mint this device's session from a verified Privy token; only the token proves the subject."""
    response.headers["Cache-Control"] = "no-store"
    account = account_for(subject)
    revoke_device_session(device)
    _set_cookie(response, mint_device_session(subject))
    return account


@router.delete("/session")
def end(response: Response, device: Device = None):
    response.headers["Cache-Control"] = "no-store"
    revoke_device_session(device)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax", domain=_domain())
    return {"ok": True}


def refuse_cross_site_cookie_writes(app: FastAPI, origins: list[str]) -> None:
    """A cookie-only write (no Authorization header) must name the app's own origin, or the API's own host."""
    @app.middleware("http")
    async def check(request: Request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"} and COOKIE in request.cookies \
                and "authorization" not in request.headers:
            origin = (request.headers.get("origin") or "").rstrip("/")
            if origin not in origins and urlparse(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Cross-site request refused."}, status_code=403)
        return await call_next(request)
