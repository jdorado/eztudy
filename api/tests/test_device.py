"""Device session: one verified subject either way, hash-only storage, expiry and revocation refused."""
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import HTTPException, Response

from eztudy_api import auth, database, device


class FakeSessions:
    def __init__(self):
        self.docs = {}

    def insert_one(self, doc):
        self.docs[doc["_id"]] = dict(doc)

    def _match(self, query):
        doc = self.docs.get(query["_id"])
        live = doc and not doc.get("revoked_at") and doc["expires_at"] > query["expires_at"]["$gt"]
        return doc if live else None

    def find_one(self, query, projection=None):
        return self._match(query)

    def find_one_and_update(self, query, update, projection=None):
        doc = self._match(query)
        if doc:
            doc.update(update["$set"])
        return doc

    def update_one(self, query, update):
        if query["_id"] in self.docs:
            self.docs[query["_id"]].update(update["$set"])


class DeviceSessionTests(unittest.TestCase):
    def setUp(self):
        self.sessions = FakeSessions()
        for started in (patch.dict(os.environ, {"EZTUDY_ALLOWED_SUBJECTS": "did:privy:owner"}),
                        patch.object(database, "device_sessions", self.sessions),
                        patch.object(database, "accounts")):
            started.start()
            self.addCleanup(started.stop)
        database.accounts.find_one.return_value = {"id": "a", "tenant_id": "t", "created_at": "now"}

    def mint(self):
        response = Response()
        device.mint(response, "did:privy:owner", None)
        cookie = response.headers["set-cookie"]
        return cookie.split(";")[0].split("=", 1)[1], cookie.lower()

    def stored(self):
        return next(iter(self.sessions.docs.values()))

    def test_mint_sets_secure_cookie_and_stores_only_a_hash(self):
        token, cookie = self.mint()
        for part in ("httponly", "secure", "samesite=lax", "max-age=7776000", "path=/"):
            self.assertIn(part, cookie)
        self.assertNotIn(token, self.sessions.docs)
        self.assertEqual(self.stored()["subject"], "did:privy:owner")
        self.assertNotIn("domain", cookie)

    def test_cookie_domain_follows_the_configured_site(self):
        with patch.dict(os.environ, {"EZTUDY_COOKIE_DOMAIN": "eztudy.space"}):
            self.assertIn("domain=eztudy.space", self.mint()[1])

    def test_cookie_resolves_to_the_same_subject_and_is_renewed(self):
        token, _ = self.mint()
        self.stored()["expires_at"] = datetime.now(timezone.utc) + timedelta(days=1)
        self.assertEqual(device.me(Response(), token)["tenant_id"], "t")
        self.assertGreater(self.stored()["expires_at"], datetime.now(timezone.utc) + timedelta(days=80))
        self.assertEqual(auth.authenticated_user(None, token), "did:privy:owner")

    def test_absent_expired_revoked_and_unlisted_are_refused(self):
        self.assertIsNone(database.device_subject(None))
        token, _ = self.mint()
        self.stored()["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
        response = Response()
        device.me(response, token)
        self.assertEqual(response.status_code, 401)
        self.stored()["expires_at"] = datetime.now(timezone.utc) + timedelta(days=1)
        with patch.dict(os.environ, {"EZTUDY_ALLOWED_SUBJECTS": "did:privy:someone-else"}), \
             self.assertRaises(HTTPException) as unlisted:
            device.me(Response(), token)
        self.assertEqual(unlisted.exception.status_code, 403)
        device.end(Response(), token)
        with self.assertRaises(HTTPException) as revoked:
            auth.authenticated_user(None, token)
        self.assertEqual(revoked.exception.status_code, 401)


if __name__ == "__main__":
    unittest.main()
