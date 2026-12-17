"""Leads, campaigns, a campaign's leads and the WhatsApp log a page at a time, and the live notices
those pages listen to (app.api.paging, app.core.events)."""

import asyncio
import unittest
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.api import campaigns as campaigns_api
from app.api import leads as leads_api
from app.api import whatsapp as whatsapp_api
from app.core import events
from app.core.db import Agent, CallbackRequest, CallSession, Campaign, CampaignEntry, Client, Lead, PhoneLine, WhatsAppMessage, get_session
from app.core.security import Principal, client_may, principal

ADMIN = Principal(role="admin", email="admin@example.com")
ZEN = Principal(role="client", email="ops@zen.example", client_id="zen", client_name="Zen Clinics")
T0 = datetime(2026, 12, 1, 9, 0, 0, tzinfo=UTC)


def make_engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    return engine


def seed(db: Session) -> None:
    db.add(Client(id="acme", name="Acme Realty"))
    db.add(Client(id="zen", name="Zen Clinics"))
    db.add(Agent(id="a1", client_id="acme", name="Priya Sales", config={}))
    db.add(PhoneLine(id="l1", client_id="acme", provider="exotel", number="+918000000001"))
    db.add(Agent(id="a2", client_id="zen", name="Front Desk", config={}))
    db.commit()


class Api(unittest.TestCase):
    """The four paged lists, against one in-memory database."""

    def setUp(self):
        self.engine = make_engine()
        with Session(self.engine) as db:
            seed(db)
            # 9 Acme leads a minute apart (statuses cycle), 2 that share a time, and one Zen lead.
            statuses = ["new", "answered", "no_answer"]
            for i in range(9):
                db.add(Lead(id=f"l{i}", client_id="acme", phone=f"+9198765430{i:02d}", first_name=f"Lead{i}", status=statuses[i % 3],
                            source="csv" if i < 6 else "manual", do_not_call=i == 4, created_at=T0 + timedelta(minutes=i)))  # fmt: skip
            for i in range(2):
                db.add(Lead(id=f"t{i}", client_id="acme", phone=f"+9190000000{i:02d}", first_name="Tie", created_at=T0 + timedelta(hours=1)))
            db.add(Lead(id="z0", client_id="zen", phone="+919111111111", first_name="Zed", created_at=T0))
            # 5 Acme campaigns a day apart; the newest has 7 entries and some WhatsApp and call-me-back activity.
            for i in range(5):
                db.add(Campaign(id=f"cp{i}", client_id="acme", name=f"Drive {i}", agent_id="a1", line_id="l1", created_at=T0 + timedelta(days=i)))
            db.add(Campaign(id="zc", client_id="zen", name="Zen drive", agent_id="a2", line_id="gone", created_at=T0))
            for i in range(7):
                db.add(CampaignEntry(id=f"e{i}", campaign_id="cp4", lead_id=f"l{i}", status="done" if i < 3 else "queued",
                                     outcome="interested" if i == 0 else "", last_call_id="call0" if i == 0 else ""))  # fmt: skip
            db.add(CampaignEntry(id="e9", campaign_id="cp3", lead_id="l0", status="done"))
            db.add(CallSession(id="call0", agent_id="a1", agent_version=1, channel="exotel", status="completed", lead_id="l0", campaign_id="cp4"))
            # l1: two templates (the later one counts) and a button tap; l2: a text reply only (ignored).
            db.add(WhatsAppMessage(id="w1", client_id="acme", campaign_id="cp4", lead_id="l1", template="old", status="failed", created_at=T0))
            db.add(WhatsAppMessage(id="w2", client_id="acme", campaign_id="cp4", lead_id="l1", template="promo", status="sent", delivered_at=T0,
                                   reply="Interested", replied_at=T0 + timedelta(minutes=5), created_at=T0 + timedelta(minutes=1)))  # fmt: skip
            db.add(WhatsAppMessage(id="w3", client_id="acme", campaign_id="cp4", lead_id="l2", kind="text", status="sent", created_at=T0 + timedelta(minutes=2)))
            for i in range(4):
                db.add(WhatsAppMessage(id=f"m{i}", client_id="acme", lead_id="l3", template="hello", status="pending", created_at=T0 + timedelta(hours=1)))
            db.add(WhatsAppMessage(id="zm", client_id="zen", status="sent", created_at=T0))
            db.add(CallbackRequest(id="cb1", client_id="acme", campaign_id="cp4", lead_id="l1", status="done", outcome="interested"))
            db.add(CallbackRequest(id="cb2", client_id="acme", campaign_id="cp4", lead_id="l5", status="queued"))
            db.commit()
        self.who = ADMIN

        def session():
            with Session(self.engine) as db:
                yield db

        app = FastAPI()
        for module in (leads_api, campaigns_api, whatsapp_api):
            app.include_router(module.router)
        app.dependency_overrides[get_session] = session
        app.dependency_overrides[principal] = lambda: self.who
        self.http = TestClient(app)

    def get(self, path: str, expect: int = 200, **params):
        r = self.http.get(path, params=params)
        self.assertEqual(r.status_code, expect, r.text)
        return r.json()

    def walk(self, path: str, **params) -> list[str]:
        page, seen = self.get(path, **params), []
        while True:
            seen += [x["id"] for x in page["items"]]
            if not page["next_cursor"]:
                return seen
            page = self.get(path, **params, cursor=page["next_cursor"])
            self.assertNotIn("total", page, "total is on the first page only")

    # ------------------------------------------------------------ leads

    def test_leads_page_newest_first(self):
        first = self.get("/api/leads", client_id="acme", limit=3)
        self.assertEqual(first["total"], 11)
        self.assertEqual([x["id"] for x in first["items"]], ["t1", "t0", "l8"])  # same time: id breaks the tie
        everything = self.walk("/api/leads", client_id="acme", limit=3)
        self.assertEqual(everything, ["t1", "t0"] + [f"l{i}" for i in range(8, -1, -1)])
        self.assertEqual(self.walk("/api/leads", client_id="acme", limit=1), everything)

    def test_lead_filters_and_counts(self):
        self.assertEqual(self.walk("/api/leads", client_id="acme", status="answered"), ["l7", "l4", "l1"])
        self.assertEqual(self.walk("/api/leads", client_id="acme", status="do_not_call"), ["l4"])
        self.assertEqual(self.get("/api/leads", client_id="acme", source="manual")["total"], 5)  # l6-l8 and the two ties
        self.assertEqual([x["id"] for x in self.get("/api/leads", client_id="acme", q="lead3")["items"]], ["l3"])
        counts = self.get("/api/leads/counts", client_id="acme")
        self.assertEqual((counts["new"], counts["answered"], counts["no_answer"], counts["do_not_call"]), (5, 3, 3, 1))
        self.assertEqual(self.get("/api/leads/counts", client_id="acme", source="csv")["new"], 2)

    def test_lead_ids_refresh_only_rows_that_still_match(self):
        self.assertEqual([x["id"] for x in self.get("/api/leads", client_id="acme", ids="l1,l2,z0,gone")["items"]], ["l2", "l1"])
        self.assertEqual([x["id"] for x in self.get("/api/leads", client_id="acme", ids="l1,l2", status="answered")["items"]], ["l1"])

    def test_a_client_login_sees_only_its_own_leads(self):
        self.who = ZEN
        self.assertEqual(self.get("/api/leads", client_id="zen")["total"], 1)
        self.get("/api/leads", expect=404, client_id="acme")
        self.get("/api/leads/counts", expect=404, client_id="acme")
        self.assertTrue(client_may("GET", "/api/leads/counts"))

    def test_a_bad_cursor_is_refused(self):
        self.get("/api/leads", expect=400, client_id="acme", cursor="nonsense")
        self.get("/api/campaigns/cp4/entries", expect=400, cursor="!!")

    # ------------------------------------------------------------ campaigns

    def test_campaigns_page_newest_first_with_figures(self):
        first = self.get("/api/campaigns", client_id="acme", limit=2)
        self.assertEqual([c["id"] for c in first["items"]], ["cp4", "cp3"])
        self.assertEqual(self.walk("/api/campaigns", client_id="acme", limit=2), [f"cp{i}" for i in range(4, -1, -1)])
        cp4 = first["items"][0]
        self.assertEqual(cp4["agent_name"], "Priya Sales")
        self.assertEqual(cp4["line_number"], "+918000000001")
        self.assertEqual(cp4["stats"], {"by_status": {"done": 3, "queued": 4}, "outcomes": {"interested": 1}})
        self.assertEqual(cp4["whatsapp_stats"], {"pending": 0, "sent": 2, "failed": 1, "delivered": 1, "read": 0})
        self.assertEqual(cp4["callback_stats"], {"by_status": {"done": 1, "queued": 1}, "interested": 1})
        self.assertEqual(first["items"][1]["stats"]["by_status"], {"done": 1})
        empty = self.get("/api/campaigns", client_id="acme", ids="cp0")["items"][0]
        self.assertEqual(empty["whatsapp_stats"], {"pending": 0, "sent": 0, "failed": 0, "delivered": 0, "read": 0})
        self.assertEqual(empty["callback_stats"], {"by_status": {}, "interested": 0})

    def test_the_figures_cost_the_same_few_queries_for_any_number_of_campaigns(self):
        def queries(**params) -> int:
            seen = []
            listener = lambda *a, **k: seen.append(1)  # noqa: E731
            event.listen(self.engine, "before_cursor_execute", listener)
            try:
                self.get("/api/campaigns", client_id="acme", **params)
            finally:
                event.remove(self.engine, "before_cursor_execute", listener)
            return len(seen)

        self.assertEqual(queries(limit=1), queries(limit=5))

    def test_campaign_detail_and_its_entries(self):
        detail = self.get("/api/campaigns/cp4")
        self.assertNotIn("entries", detail)
        self.assertEqual({c["id"] for c in detail["callbacks"]}, {"cb1", "cb2"})
        first = self.get("/api/campaigns/cp4/entries", limit=3)
        self.assertEqual(first["total"], 7)
        self.assertEqual(self.walk("/api/campaigns/cp4/entries", limit=3), [f"e{i}" for i in range(7)])
        e0, e1, e2 = first["items"]
        self.assertEqual((e0["last_call_status"], e0["lead"]["name"]), ("completed", "Lead0"))
        self.assertEqual(e1["whatsapp"]["template"], "promo")  # the latest template, not the text reply
        self.assertEqual(e1["tapped"], "Interested")
        self.assertIsNone(e2["whatsapp"])  # l2 only had a text reply
        self.assertEqual(self.walk("/api/campaigns/cp4/entries", status="queued", limit=2), ["e3", "e4", "e5", "e6"])
        self.assertEqual([e["id"] for e in self.get("/api/campaigns/cp4/entries", ids="e1,e5,e9", status="queued")["items"]], ["e5"])

    def test_a_client_login_sees_only_its_own_campaigns(self):
        self.who = ZEN
        self.assertEqual([c["id"] for c in self.get("/api/campaigns", client_id="zen")["items"]], ["zc"])
        self.assertEqual(self.get("/api/campaigns", client_id="zen")["items"][0]["line_number"], "Deleted number")
        self.get("/api/campaigns", expect=404, client_id="acme")
        self.get("/api/campaigns/cp4/entries", expect=404)
        self.assertTrue(client_may("GET", "/api/campaigns/cp4/entries"))
        self.assertTrue(client_may("POST", "/api/callbacks/cb2/cancel"))

    # ------------------------------------------------------------ WhatsApp log

    def test_whatsapp_log_pages_with_counts_on_the_first_page(self):
        path = "/api/clients/acme/whatsapp/messages"
        first = self.get(path, limit=3)
        self.assertEqual(first["total"], 7)
        self.assertEqual(first["counts"], {"pending": 4, "sent": 2, "failed": 1, "delivered": 1, "read": 0})
        self.assertEqual([m["id"] for m in first["items"]], ["m3", "m2", "m1"])
        self.assertEqual(self.walk(path, limit=3), ["m3", "m2", "m1", "m0", "w3", "w2", "w1"])
        second = self.get(path, limit=3, cursor=first["next_cursor"])
        self.assertNotIn("counts", second)
        self.assertEqual(second["items"][0]["lead_name"], "Lead3")
        self.assertEqual(self.walk(path, status="failed"), ["w1"])
        self.assertEqual([m["id"] for m in self.get(path, ids="w1,w2,zm", status="sent")["items"]], ["w2"])
        self.assertEqual(self.get("/api/clients/acme/whatsapp/counts"), first["counts"])
        self.assertEqual(self.get(path, ids="w2")["items"][0]["campaign_name"], "Drive 4")

    def test_a_client_login_sees_only_its_own_messages(self):
        self.who = ZEN
        self.assertEqual(self.get("/api/clients/zen/whatsapp/messages")["total"], 1)
        self.get("/api/clients/acme/whatsapp/messages", expect=404)
        self.get("/api/clients/acme/whatsapp/counts", expect=404)
        self.assertTrue(client_may("GET", "/api/clients/zen/whatsapp/counts"))


class Notices(unittest.IsolatedAsyncioTestCase):
    """What each list hears about, and who hears it."""

    async def asyncSetUp(self):
        self.engine = make_engine()
        with Session(self.engine) as db:
            seed(db)
            db.add(Campaign(id="cp", client_id="acme", name="Drive", agent_id="a1", line_id="l1"))
            db.add(Lead(id="l1", client_id="acme", phone="+919800000001"))
            db.commit()
        events.bind(asyncio.get_running_loop())
        self.admin = events.subscribe("")
        self.zen = events.subscribe("zen")
        self.addCleanup(events.unsubscribe, self.admin)
        self.addCleanup(events.unsubscribe, self.zen)

    async def asyncTearDown(self):
        events.bind(None)  # type: ignore[arg-type]

    def drain(self, sub: events.Subscriber) -> list[dict]:
        out = []
        while not sub.queue.empty():
            out.append(sub.queue.get_nowait())
        return out

    async def test_each_list_hears_about_its_rows(self):
        with Session(self.engine) as db:
            db.add(CampaignEntry(id="e1", campaign_id="cp", lead_id="l1"))
            db.add(CallbackRequest(id="cb", client_id="acme", campaign_id="cp", lead_id="l1"))
            db.add(WhatsAppMessage(id="w", client_id="acme", campaign_id="cp", lead_id="l1"))
            db.get(Lead, "l1").status = "queued"
            db.get(Campaign, "cp").status = "paused"
            db.commit()
        got = {n["kind"]: n for n in self.drain(self.admin)}
        self.assertEqual(got["entry"], {"kind": "entry", "id": "e1", "status": "queued", "campaign_id": "cp", "lead_id": "l1", "client_id": "acme"})
        self.assertEqual(got["callback"], {"kind": "callback", "id": "cb", "status": "queued", "campaign_id": "cp", "lead_id": "l1", "client_id": "acme"})
        self.assertEqual(got["whatsapp"], {"kind": "whatsapp", "id": "w", "status": "pending", "campaign_id": "cp", "lead_id": "l1", "client_id": "acme"})
        self.assertEqual(got["lead"], {"kind": "lead", "id": "l1", "status": "queued", "client_id": "acme"})
        self.assertEqual(got["campaign"], {"kind": "campaign", "id": "cp", "status": "paused", "client_id": "acme"})
        self.assertEqual(self.drain(self.zen), [], "another client hears nothing")

    async def test_a_deleted_lead_is_announced(self):
        with Session(self.engine) as db:
            db.delete(db.get(Lead, "l1"))
            db.commit()
        self.assertEqual([(n["kind"], n["id"]) for n in self.drain(self.admin)], [("lead", "l1")])

    async def test_a_big_commit_becomes_one_resync_per_client(self):
        with Session(self.engine) as db:
            for i in range(events.BULK + 1):
                db.add(Lead(client_id="acme", phone=f"+91990000{i:04d}"))
            db.add(Lead(client_id="zen", phone="+919911111111"))
            db.commit()
        admin = self.drain(self.admin)
        self.assertEqual(sorted(n["client_id"] for n in admin), ["acme", "zen"])
        self.assertTrue(all(n["kind"] == "resync" for n in admin))
        self.assertEqual(self.drain(self.zen), [{"kind": "resync", "client_id": "zen"}])


if __name__ == "__main__":
    unittest.main()
