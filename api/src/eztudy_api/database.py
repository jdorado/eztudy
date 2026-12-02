"""Canonical MongoDB account/tenant mapping, atomic on verified Privy subject."""
import hashlib
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException
from pymongo import MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError

MONGO_URL = os.environ.get("MONGO_URL", "").strip()
MONGO_DATABASE = os.environ.get("MONGO_DATABASE", "").strip()
if not MONGO_URL or not MONGO_DATABASE:
    raise RuntimeError("Configure MONGO_URL and MONGO_DATABASE before starting the API.")

client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=8000)
database = client[MONGO_DATABASE]
accounts = database.accounts
# A device's own sign-in: only the SHA-256 of its random token is kept, 90 days from last use.
device_sessions = database.device_sessions
DEVICE_LIFETIME = timedelta(days=90)


def initialize() -> None:
    database.command("ping")
    allowed = allowed_subjects()
    for account in accounts.find({}, {"_id": True}):
        if account["_id"] not in allowed:
            raise RuntimeError("An existing account is absent from EZTUDY_ALLOWED_SUBJECTS.")
    # The old one-owner index must be removed before a second approved subject
    # signs in. Existing records retain their legacy singleton field harmlessly.
    if "singleton_1" in accounts.index_information():
        accounts.drop_index("singleton_1")
    accounts.create_index("tenant_id", unique=True)
    device_sessions.create_index("expires_at", expireAfterSeconds=0)


def allowed_subjects() -> set[str]:
    raw = os.environ.get("EZTUDY_ALLOWED_SUBJECTS")
    if raw is None:
        raw = os.environ.get("EZTUDY_ALLOWED_SUBJECT", "")
    subjects = [part.strip() for part in raw.split(",") if part.strip()]
    if len(subjects) != len(set(subjects)) or any(
        not re.fullmatch(r"did:privy:[A-Za-z0-9_-]+", subject) for subject in subjects
    ):
        raise RuntimeError("Configure unique Privy subjects in EZTUDY_ALLOWED_SUBJECTS.")
    return set(subjects)


def account_for(subject: str) -> dict:
    if subject not in allowed_subjects():
        raise HTTPException(403, "This Eztudy installation is invite-only.")
    existing = accounts.find_one({"_id": subject}, {"_id": False})
    if existing:
        return existing
    # _id is the unique Privy subject: concurrent first-sign-in retries reuse one mapping.
    try:
        return accounts.find_one_and_update(
            {"_id": subject},
            {"$setOnInsert": {
                "id": str(uuid4()),
                "tenant_id": str(uuid4()),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }},
            upsert=True,
            return_document=ReturnDocument.AFTER,
            projection={"_id": False},
        )
    except DuplicateKeyError as error:
        raise HTTPException(409, "Account creation conflicted; retry sign-in.") from error


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def mint_device_session(subject: str) -> str:
    """A new device session for an already verified subject; returns the one-time token."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    device_sessions.insert_one({
        "_id": _digest(token), "subject": subject, "created_at": now,
        "last_used_at": now, "expires_at": now + DEVICE_LIFETIME,
    })
    return token


def device_subject(token: str | None, renew: bool = False) -> str | None:
    """The subject of a live (unexpired, unrevoked) device session, else None."""
    if not token:
        return None
    now = datetime.now(timezone.utc)
    update = {"$set": {"last_used_at": now, "expires_at": now + DEVICE_LIFETIME}} if renew else None
    query = {"_id": _digest(token), "revoked_at": None, "expires_at": {"$gt": now}}
    found = device_sessions.find_one_and_update(query, update, projection={"subject": True}) \
        if update else device_sessions.find_one(query, {"subject": True})
    return found["subject"] if found else None


def revoke_device_session(token: str | None) -> None:
    if token:
        device_sessions.update_one({"_id": _digest(token)}, {"$set": {"revoked_at": datetime.now(timezone.utc)}})
