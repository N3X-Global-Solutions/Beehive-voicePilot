"""WhatsApp call-me-back taps (app.outreach.callbacks): a lead taps "Interested" on a campaign's
WhatsApp message, gets a reply and is called back, even after the campaign has ended; "Stop" and
"Not interested"; late taps, do-not-call leads, double taps; the runner's limits; what the agent is
told on the call. No network: dialling is stubbed.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import hashlib
import hmac
import json
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.agents.models import AgentConfig
from app.api import whatsapp as whatsapp_api
from app.core import config, crypto
from app.core.db import (
    Agent,
    CallbackRequest,
    CallSession,
    Campaign,
    CampaignEntry,
    Client,
    Lead,
    PhoneLine,
    WhatsAppAccount,
    WhatsAppMessage,
    get_session,
)
from app.core.security import AuthMiddleware
from app.integrations import whatsapp
from app.outreach import callbacks, campaigns
from app.outreach.leads import now, on_call_ended
from app.outreach.runtime import prepare_call

SECRET = "0123456789abcdef0123456789abcdef"
WABA = "102290129340398"
PHONE_ID = "106540352242922"
TEMPLATE = {
    "name": "missed_call",
    "language": "en",
    "status": "APPROVED",
    "category": "UTILITY",
    "components": [
        {"type": "BODY", "text": "Hi {{1}}, we tried calling you about your enquiry. Would you like a call back?"},
        {"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": "Interested"}, {"type": "QUICK_REPLY", "text": "Not interested"}, {"type": "QUICK_REPLY", "text": "Stop"}]},
    ],
}
CHOICES = {"not_answered": {"name": "missed_call", "language": "en", "when": "final"}}
SETTINGS = {
    "enabled": True,
    "buttons": {"Interested": "call", "Not interested": "not_interested", "Stop": "stop"},
    "after_hours": "wait",
    "valid_days": 7,
    "max_attempts": 2,
    "retry_gap_minutes": 15,
    "greeting": "Hi {{first_name|there}}, this is Asha from Acme Homes. You asked us to call you back on WhatsApp.",
    "reply_now": "Thanks {{first_name|there}}! Our team will call you shortly.",
    "reply_later": "Thanks! Our team will call you {{call_time}}.",
    "reply_late": "",
}
IST_11AM = datetime(2026, 12, 16, 5, 30, tzinfo=UTC)  # Wednesday 11:00 AM in India
IST_11PM = datetime(2026, 12, 16, 17, 30, tzinfo=UTC)  # Wednesday 11:00 PM in India


def tap_event(context: str, text: str = "Interested", tap_id: str = "wamid.TAP1", at: datetime | None = None, waba: str = WABA) -> dict:
    message = {
        "from": "919876543210",
        "id": tap_id,
        "timestamp": str(int((at or now()).timestamp())),
        "type": "button",
        "context": {"from": "15550001111", "id": context},
        "button": {"text": text, "payload": text},
    }
    value = {"messaging_product": "whatsapp", "metadata": {"phone_number_id": PHONE_ID}, "contacts": [{"wa_id": "919876543210"}], "messages": [message]}
    return {"object": "whatsapp_business_account", "entry": [{"id": waba, "changes": [{"field": "messages", "value": value}]}]}


def signed(payload: dict) -> tuple[bytes, str]:
    body = json.dumps(payload).encode()
    return body, "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(config, "CREDENTIALS_KEY", Fernet.generate_key().decode())
        patcher.start()
        self.addCleanup(patcher.stop)
        slack = mock.patch("app.integrations.slack.notify_callback")
        self.slack = slack.start()
        self.addCleanup(slack.stop)
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        SQLModel.metadata.create_all(self.engine)
        with Session(self.engine) as db:
            db.add(Client(id="c1", name="Acme Homes"))
            db.add(Agent(id="a1", client_id="c1", name="Asha", config=AgentConfig().model_dump()))
            db.add(PhoneLine(id="l1", client_id="c1", provider="exotel", number="+918000000000"))
            db.add(Campaign(id="k1", client_id="c1", name="December leads", agent_id="a1", line_id="l1", status="completed", whatsapp=CHOICES, callback=SETTINGS))
            db.add(Lead(id="p1", client_id="c1", phone="+919876543210", first_name="Ravi", status="unreachable", attempts=3))
            secrets = crypto.encrypt({"access_token": "t" * 30, "app_secret": SECRET})
            db.add(WhatsAppAccount(client_id="c1", business_account_id=WABA, phone_number_id=PHONE_ID, secrets=secrets, templates=[TEMPLATE]))
            db.add(
                WhatsAppMessage(
                    id="m1",
                    client_id="c1",
                    campaign_id="k1",
                    lead_id="p1",
                    trigger="not_answered",
                    to_phone="+919876543210",
                    template="missed_call",
                    language="en",
                    preview="Hi Ravi, we tried calling you about your enquiry. Would you like a call back?",
                    status="sent",
                    wa_message_id="wamid.SENT",
                    sent_at=now() - timedelta(hours=1),
                )
            )
            db.commit()

    def tap(self, event: dict) -> bool:
        body, signature = signed(event)
        with Session(self.engine) as db:
            ok = whatsapp.handle_webhook(db, body, signature)
            db.commit()
        return ok

    def requests(self) -> list[CallbackRequest]:
        with Session(self.engine) as db:
            return list(db.exec(select(CallbackRequest).order_by(CallbackRequest.created_at)).all())

    def replies(self) -> list[WhatsAppMessage]:
        with Session(self.engine) as db:
            return list(db.exec(select(WhatsAppMessage).where(WhatsAppMessage.kind == "text")).all())

    def get(self, model, key):
        with Session(self.engine) as db:
            return db.get(model, key)

    def update(self, model, key, **values):
        with Session(self.engine) as db:
            row = db.get(model, key)
            for k, v in values.items():
                setattr(row, k, v)
            db.add(row)
            db.commit()


class Taps(Base):
    def test_interested_inside_hours_queues_a_call_and_replies(self):
        with mock.patch.object(callbacks, "now", return_value=IST_11AM), mock.patch.object(whatsapp, "_wake_soon"):
            self.assertTrue(self.tap(tap_event("wamid.SENT", at=IST_11AM)))
        [request] = self.requests()
        self.assertEqual((request.status, request.campaign_id, request.lead_id, request.button), ("queued", "k1", "p1", "Interested"))
        self.assertEqual(request.next_attempt_at.replace(tzinfo=UTC), IST_11AM)
        self.assertEqual((request.max_attempts, request.retry_gap_minutes, request.any_time), (2, 15, False))
        [reply] = self.replies()
        self.assertEqual((reply.preview, reply.trigger, reply.to_phone, reply.status), ("Thanks Ravi! Our team will call you shortly.", "reply", "+919876543210", "pending"))
        self.assertEqual(request.reply_message_id, reply.id)
        self.assertEqual(whatsapp.payload_of(reply)["text"]["body"], reply.preview)
        self.assertEqual(self.get(WhatsAppMessage, "m1").reply, "Interested")

    def test_same_tap_twice_or_tapping_again_calls_once(self):
        self.tap(tap_event("wamid.SENT"))
        self.tap(tap_event("wamid.SENT"))  # Meta sends the same webhook again
        self.tap(tap_event("wamid.SENT", tap_id="wamid.TAP2"))  # they tap again
        self.assertEqual(len(self.requests()), 1)
        self.assertEqual(len(self.replies()), 1)

    def test_outside_hours_waits_for_the_calling_hours_and_says_when(self):
        with mock.patch.object(callbacks, "now", return_value=IST_11PM):
            self.tap(tap_event("wamid.SENT", at=IST_11PM))
        [request] = self.requests()
        self.assertEqual(request.next_attempt_at.replace(tzinfo=UTC), datetime(2026, 12, 17, 3, 30, tzinfo=UTC))  # 9:00 AM IST
        self.assertEqual(self.replies()[0].preview, "Thanks! Our team will call you tomorrow at 9:00 AM.")

    def test_outside_hours_calls_right_away_when_the_campaign_says_so(self):
        self.update(Campaign, "k1", callback={**SETTINGS, "after_hours": "now"})
        with mock.patch.object(callbacks, "now", return_value=IST_11PM):
            self.tap(tap_event("wamid.SENT", at=IST_11PM))
        [request] = self.requests()
        self.assertTrue(request.any_time)
        self.assertEqual(request.next_attempt_at.replace(tzinfo=UTC), IST_11PM)
        self.assertIn("shortly", self.replies()[0].preview)

    def test_late_tap_is_not_called_back_and_slack_is_told(self):
        self.update(WhatsAppMessage, "m1", sent_at=now() - timedelta(days=10))
        self.update(Campaign, "k1", callback={**SETTINGS, "reply_late": "Thanks for your reply! This offer has ended."})
        self.tap(tap_event("wamid.SENT"))
        [request] = self.requests()
        self.assertEqual(request.status, "skipped")
        self.assertIn("10 days after the message", request.detail)
        self.slack.assert_called_once()
        self.assertEqual(self.replies()[0].preview, "Thanks for your reply! This offer has ended.")

    def test_tapping_late_again_and_again_tells_slack_once(self):
        self.update(WhatsAppMessage, "m1", sent_at=now() - timedelta(days=10))
        self.tap(tap_event("wamid.SENT"))
        self.tap(tap_event("wamid.SENT", tap_id="wamid.TAP2", at=now() + timedelta(seconds=5)))
        self.assertEqual(len(self.requests()), 1)
        self.slack.assert_called_once()

    def test_not_interested_also_ends_the_campaigns_own_retries(self):
        with Session(self.engine) as db:
            db.add(CampaignEntry(id="e1", campaign_id="k1", lead_id="p1", status="retry", attempts=1))
            db.commit()
        self.tap(tap_event("wamid.SENT", text="Not interested"))
        entry = self.get(CampaignEntry, "e1")
        self.assertEqual((entry.status, entry.outcome), ("skipped", "not_interested"))
        self.assertFalse(self.get(Lead, "p1").do_not_call)

    def test_do_not_call_lead_is_not_called_back(self):
        self.update(Lead, "p1", do_not_call=True)
        self.tap(tap_event("wamid.SENT"))
        [request] = self.requests()
        self.assertEqual(request.status, "skipped")
        self.assertIn("do not call", request.detail)
        self.slack.assert_called_once()
        self.assertEqual(self.replies(), [])

    def test_stop_marks_do_not_call_and_cancels_the_waiting_callback(self):
        self.tap(tap_event("wamid.SENT"))
        self.tap(tap_event("wamid.SENT", text="Stop", tap_id="wamid.TAP2", at=now() + timedelta(seconds=5)))
        lead = self.get(Lead, "p1")
        self.assertTrue(lead.do_not_call)
        self.assertEqual(lead.outcome, "do_not_call")
        self.assertEqual(self.requests()[0].status, "cancelled")

    def test_an_older_tap_arriving_late_does_not_undo_a_newer_one(self):
        self.tap(tap_event("wamid.SENT", text="Not interested", tap_id="wamid.NEW", at=now()))
        self.tap(tap_event("wamid.SENT", text="Interested", tap_id="wamid.OLD", at=now() - timedelta(minutes=2)))
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.get(Lead, "p1").outcome, "not_interested")

    def test_taps_are_only_logged_when_the_campaign_doesnt_act_on_them(self):
        self.update(Campaign, "k1", callback={})
        self.tap(tap_event("wamid.SENT"))
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.get(WhatsAppMessage, "m1").reply, "Interested")

    def test_a_tap_on_a_message_we_didnt_send_is_ignored(self):
        self.tap(tap_event("wamid.SOMEONE_ELSES"))
        self.assertEqual(self.requests(), [])

    def test_the_webhook_route_takes_a_signed_tap(self):
        app = FastAPI()
        app.include_router(whatsapp_api.router)
        app.add_middleware(AuthMiddleware)

        def session():
            with Session(self.engine) as db:
                yield db

        app.dependency_overrides[get_session] = session
        body, signature = signed(tap_event("wamid.SENT"))
        r = TestClient(app).post(whatsapp.WEBHOOK_PATH, content=body, headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self.requests()), 1)


class Settings(Base):
    def test_a_campaign_needs_a_template_with_quick_reply_buttons(self):
        with Session(self.engine) as db:
            with self.assertRaisesRegex(ValueError, "quick-reply"):
                callbacks.clean_settings(db, "c1", {}, SETTINGS)
            with self.assertRaisesRegex(ValueError, "at least one button"):
                callbacks.clean_settings(db, "c1", CHOICES, {**SETTINGS, "buttons": {"Interested": "none"}})
            self.assertEqual(callbacks.clean_settings(db, "c1", CHOICES, {**SETTINGS, "enabled": False}), {})
            cleaned = callbacks.clean_settings(db, "c1", CHOICES, {**SETTINGS, "buttons": {"Interested": "call", "Stop": "none"}})
        self.assertEqual(cleaned["buttons"], {"Interested": "call", "Stop": "none"})
        self.assertEqual(callbacks.quick_replies(self.get(WhatsAppAccount, self.account_id()), CHOICES), ["Interested", "Not interested", "Stop"])

    def test_creating_and_editing_a_campaign_saves_its_button_settings(self):
        from app.api import campaigns as campaigns_api
        from app.core.security import Principal, principal

        app = FastAPI()
        app.include_router(campaigns_api.router)

        def session():
            with Session(self.engine) as db:
                yield db

        app.dependency_overrides[get_session] = session
        app.dependency_overrides[principal] = lambda: Principal(role="admin", email="admin@example.com")
        http = TestClient(app)
        body = {"name": "Callbacks", "agent_id": "a1", "line_id": "l1", "always_on": True, "whatsapp": CHOICES, "callback": {**SETTINGS, "after_hours": "now", "valid_days": 3}}
        r = http.post("/api/clients/c1/campaigns", json=body)
        self.assertEqual(r.status_code, 201, r.text)
        saved = r.json()["callback"]
        self.assertEqual((saved["enabled"], saved["after_hours"], saved["valid_days"], saved["buttons"]["Interested"]), (True, "now", 3, "call"))
        self.assertEqual(r.json()["callback_stats"], {"by_status": {}, "interested": 0})

        r = http.post("/api/clients/c1/campaigns", json={**body, "callback": {**SETTINGS, "valid_days": 90}})
        self.assertEqual(r.status_code, 422)
        r = http.put("/api/campaigns/k1/whatsapp", json={"whatsapp": {}, "callback": None})
        self.assertEqual(r.status_code, 422)  # still acting on taps, but no template with buttons left
        self.assertIn("quick-reply", r.text)
        r = http.put("/api/campaigns/k1/whatsapp", json={"whatsapp": CHOICES, "callback": {"enabled": False}})
        self.assertEqual((r.status_code, r.json()["callback"]["enabled"]), (200, False))

    def account_id(self) -> str:
        with Session(self.engine) as db:
            return db.exec(select(WhatsAppAccount.id)).one()

    def test_buttons_match_without_regard_to_case(self):
        self.assertEqual(callbacks.action_for(SETTINGS, {"text": "INTERESTED ", "payload": ""}), "call")
        self.assertEqual(callbacks.action_for(SETTINGS, {"text": "", "payload": "stop"}), "stop")
        self.assertEqual(callbacks.action_for(SETTINGS, {"text": "Maybe", "payload": "Maybe"}), "none")

    def test_when_in_words(self):
        self.assertEqual(callbacks.when_words(datetime(2026, 12, 16, 3, 30, tzinfo=UTC), IST_11AM), "today at 9:00 AM")
        self.assertEqual(callbacks.when_words(datetime(2026, 12, 17, 3, 30, tzinfo=UTC), IST_11PM), "tomorrow at 9:00 AM")
        self.assertEqual(callbacks.when_words(datetime(2026, 12, 19, 12, 30, tzinfo=UTC), IST_11AM), "on Saturday at 6:00 PM")


async def fake_place_call(db, agent, to, *, line=None, lead_id="", campaign_id="", provider=None):
    call = CallSession(agent_id=agent.id, agent_version=agent.version, channel=line.provider, direction="outbound", phone_number=to, line_id=line.id, lead_id=lead_id, campaign_id=campaign_id, status="dialing", provider_call_id="sid")
    db.add(call)
    db.commit()
    db.refresh(call)
    return call


class Runner(Base, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        for target, value in (("engine", self.engine), ("place_call", fake_place_call), ("missing_keys_message", lambda cfg: "")):
            patcher = mock.patch.object(campaigns, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.update(Campaign, "k1", window_start=0, window_end=24 * 60)  # always inside calling hours
        with Session(self.engine) as db:
            db.add(CallbackRequest(id="r1", client_id="c1", campaign_id="k1", lead_id="p1", message_id="m1", reply_id="wamid.TAP1", button="Interested", max_attempts=2, retry_gap_minutes=15, next_attempt_at=now()))
            db.commit()

    def end_call(self, status: str):
        with Session(self.engine) as db:
            call = db.get(CallSession, db.get(CallbackRequest, "r1").last_call_id)
            call.status, call.ended_at = status, now()
            db.add(call)
            on_call_ended(db, call)
            db.commit()

    async def test_a_completed_campaign_still_calls_back_then_retries_then_gives_up(self):
        await campaigns.tick()
        request = self.get(CallbackRequest, "r1")
        self.assertEqual((request.status, request.attempts), ("calling", 1))
        self.assertEqual(self.get(Lead, "p1").status, "calling")
        self.end_call("no_answer")
        request = self.get(CallbackRequest, "r1")
        self.assertEqual(request.status, "retry")
        self.assertGreater(request.next_attempt_at.replace(tzinfo=UTC), now() + timedelta(minutes=14))

        self.update(CallbackRequest, "r1", next_attempt_at=now())
        await campaigns.tick()
        self.end_call("busy")
        self.assertEqual(self.get(CallbackRequest, "r1").status, "unreachable")
        self.assertEqual(self.get(Lead, "p1").status, "unreachable")

    async def test_an_answered_callback_is_done(self):
        await campaigns.tick()
        self.end_call("completed")
        self.assertEqual(self.get(CallbackRequest, "r1").status, "done")
        self.assertEqual(self.get(Lead, "p1").status, "answered")

    async def test_a_paused_campaign_holds_its_callbacks(self):
        self.update(Campaign, "k1", status="paused")
        await campaigns.tick()
        self.assertEqual(self.get(CallbackRequest, "r1").status, "queued")

    async def test_outside_calling_hours_it_waits_unless_told_to_call_any_time(self):
        self.update(Campaign, "k1", days=[])  # never inside calling hours
        await campaigns.tick()
        self.assertEqual(self.get(CallbackRequest, "r1").status, "queued")
        self.update(CallbackRequest, "r1", any_time=True)
        await campaigns.tick()
        self.assertEqual(self.get(CallbackRequest, "r1").status, "calling")

    async def test_the_lead_turning_do_not_call_meanwhile_stops_the_callback(self):
        self.update(Lead, "p1", do_not_call=True)
        await campaigns.tick()
        self.assertEqual(self.get(CallbackRequest, "r1").status, "skipped")

    async def test_the_campaign_doesnt_ring_a_lead_whose_callback_is_open(self):
        self.update(Campaign, "k1", status="running", always_on=True)
        self.update(CallbackRequest, "r1", next_attempt_at=now() + timedelta(hours=3))  # waiting for later
        with Session(self.engine) as db:
            db.add(CampaignEntry(id="e1", campaign_id="k1", lead_id="p1", status="retry", attempts=1, next_attempt_at=now() - timedelta(minutes=1)))
            db.commit()
        await campaigns.tick()
        self.assertEqual(self.get(CampaignEntry, "e1").status, "retry")

    async def test_after_the_conversation_the_campaign_stops_trying_and_the_outcome_is_kept(self):
        with Session(self.engine) as db:
            db.add(CampaignEntry(id="e1", campaign_id="k1", lead_id="p1", status="retry", attempts=1))
            db.commit()
        await campaigns.tick()
        self.end_call("completed")
        with Session(self.engine) as db:
            call = db.get(CallSession, db.get(CallbackRequest, "r1").last_call_id)
            callbacks.after_conversation(db, call, "interested")
            db.commit()
        self.assertEqual(self.get(CallbackRequest, "r1").outcome, "interested")
        entry = self.get(CampaignEntry, "e1")
        self.assertEqual((entry.status, entry.outcome), ("done", "interested"))

    async def test_speaking_on_another_call_first_cancels_the_waiting_callback(self):
        with Session(self.engine) as db:
            call = CallSession(agent_id="a1", agent_version=1, channel="exotel", direction="inbound", lead_id="p1", status="completed")
            db.add(call)
            db.commit()
            callbacks.after_conversation(db, call, "callback")
            db.commit()
        request = self.get(CallbackRequest, "r1")
        self.assertEqual(request.status, "cancelled")
        self.assertIn("another call", request.detail)


class AgentContext(Base):
    def test_the_agent_knows_why_it_is_calling_and_opens_with_the_callback_greeting(self):
        with Session(self.engine) as db:
            call = CallSession(id="call1", agent_id="a1", agent_version=1, channel="exotel", direction="outbound", lead_id="p1", campaign_id="k1", status="active")
            db.add(call)
            db.add(CallbackRequest(client_id="c1", campaign_id="k1", lead_id="p1", message_id="m1", button="Interested", tapped_at=now(), last_call_id="call1", status="calling"))
            db.commit()
            agent, lead = db.get(Agent, "a1"), db.get(Lead, "p1")
            setup = prepare_call(db, agent, AgentConfig.model_validate(agent.config), lead, "outbound", "call1")
            plain = prepare_call(db, agent, AgentConfig.model_validate(agent.config), lead, "outbound", "another-call")
        self.assertEqual(setup.cfg.greeting, "Hi Ravi, this is Asha from Acme Homes. You asked us to call you back on WhatsApp.")
        self.assertIn("tapped “Interested” on a WhatsApp message from Acme Homes after our earlier call didn't reach them", setup.system_prompt)
        self.assertIn("Would you like a call back?", setup.system_prompt)
        self.assertIn("Don't open as if this were a cold call", setup.system_prompt)
        self.assertNotIn("WhatsApp", plain.system_prompt)
        self.assertEqual(plain.cfg.greeting, AgentConfig().greeting)


if __name__ == "__main__":
    unittest.main()
