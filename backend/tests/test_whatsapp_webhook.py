"""WhatsApp delivery reports: Meta's webhook check (through the sign-in guard), signed status events
(delivered, read, failed with 131049) and the 24-hour wait before resending a held-back message.
No network.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import hashlib
import hmac
import json
import unittest
from datetime import timedelta
from unittest import mock

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.api import whatsapp as whatsapp_api
from app.core import config, crypto
from app.core.db import WhatsAppAccount, WhatsAppMessage, get_session
from app.core.security import AuthMiddleware
from app.integrations import whatsapp
from app.outreach.leads import now

SECRET = "0123456789abcdef0123456789abcdef"
WABA = "102290129340398"


def signed(payload: dict, secret: str = SECRET) -> tuple[bytes, str]:
    body = json.dumps(payload).encode()
    return body, "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def status_event(wamid: str, status: str, *, waba: str = WABA, errors: list | None = None) -> dict:
    s = {"id": wamid, "status": status, "timestamp": "1765900000", "recipient_id": "919876543210"}
    if errors:
        s["errors"] = errors
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": waba, "changes": [{"field": "messages", "value": {"metadata": {"phone_number_id": "106540352242922"}, "statuses": [s]}}]}],
    }


class Webhook(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(config, "CREDENTIALS_KEY", Fernet.generate_key().decode())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        SQLModel.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            db.add(WhatsAppAccount(client_id="c1", business_account_id=WABA, phone_number_id="106540352242922", secrets=crypto.encrypt({"access_token": "t" * 30, "app_secret": SECRET})))
            db.add(WhatsAppMessage(id="m1", client_id="c1", to_phone="+919876543210", status="sent", wa_message_id="wamid.ONE"))
            db.add(WhatsAppMessage(id="m2", client_id="other", to_phone="+919876543210", status="sent", wa_message_id="wamid.OTHER"))
            db.commit()

        app = FastAPI()
        app.include_router(whatsapp_api.router)
        app.add_middleware(AuthMiddleware)

        def session():
            with Session(self.engine) as db:
                yield db

        app.dependency_overrides[get_session] = session
        self.http = TestClient(app)

    def message(self, message_id: str) -> WhatsAppMessage:
        with Session(self.engine) as db:
            return db.get(WhatsAppMessage, message_id)

    def post(self, payload: dict, secret: str = SECRET):
        body, signature = signed(payload, secret)
        return self.http.post(whatsapp.WEBHOOK_PATH, content=body, headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"})

    def test_meta_verification_is_public_and_echoes_the_challenge(self):
        r = self.http.get(whatsapp.WEBHOOK_PATH, params={"hub.mode": "subscribe", "hub.verify_token": whatsapp.verify_token(), "hub.challenge": "1158201444"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.text, "1158201444")

    def test_wrong_verify_token_is_refused(self):
        r = self.http.get(whatsapp.WEBHOOK_PATH, params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"})
        self.assertEqual(r.status_code, 403)

    def test_delivered_then_read(self):
        self.assertEqual(self.post(status_event("wamid.ONE", "delivered")).status_code, 200)
        self.assertIsNotNone(self.message("m1").delivered_at)
        self.post(status_event("wamid.ONE", "read"))
        m = self.message("m1")
        self.assertEqual(m.status, "sent")
        self.assertIsNotNone(m.read_at)
        with Session(self.engine) as db:
            counts = whatsapp.counts(db, client_id="c1")
        self.assertEqual((counts["sent"], counts["delivered"], counts["read"]), (1, 1, 1))

    def test_held_back_131049_fails_the_message_and_blocks_resend_for_24_hours(self):
        error = {"code": 131049, "title": "This message was not delivered to maintain healthy ecosystem engagement."}
        self.post(status_event("wamid.ONE", "failed", errors=[error]))
        m = self.message("m1")
        self.assertEqual((m.status, m.error_code), ("failed", 131049))
        self.assertIn("held this back", m.error)

        m.failed_at = now() - timedelta(hours=2)
        self.assertIn("24 hours", whatsapp.resend_blocked(m))
        m.failed_at = now() - timedelta(hours=25)
        self.assertEqual(whatsapp.resend_blocked(m), "")

    def test_unsigned_or_wrongly_signed_events_are_refused(self):
        r = self.post(status_event("wamid.ONE", "delivered"), secret="not-the-app-secret")
        self.assertEqual(r.status_code, 401)
        self.assertIsNone(self.message("m1").delivered_at)

    def test_another_clients_message_is_not_touched(self):
        self.post(status_event("wamid.OTHER", "delivered"))
        self.assertIsNone(self.message("m2").delivered_at)

    def test_events_for_an_account_not_connected_here_are_ignored(self):
        r = self.post(status_event("wamid.ONE", "delivered", waba="999"), secret="anything")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self.message("m1").delivered_at)


if __name__ == "__main__":
    unittest.main()
