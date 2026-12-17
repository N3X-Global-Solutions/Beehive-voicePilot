"""Call logs a page at a time (GET /api/calls with a cursor) and live updates (app.core.events,
GET /api/events): slim rows, paging without repeats or gaps, server-side search and filters, what a
client login may see, notices published only after a commit, and the stream itself.

Run from backend/:  .venv/bin/python -m unittest discover -s tests -t .
"""

import asyncio
import threading
import unittest
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.api import calls as calls_api
from app.api.events import notice_stream
from app.core import events
from app.core.db import Agent, CallSession, Client, get_session
from app.core.security import Principal, principal

ADMIN = Principal(role="admin", email="admin@example.com")
T0 = datetime(2026, 12, 1, 9, 0, 0, tzinfo=UTC)


def make_engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    return engine


def seed(db: Session) -> None:
    db.add(Client(id="acme", name="Acme Realty"))
    db.add(Client(id="zen", name="Zen Clinics"))
    db.add(Agent(id="a1", client_id="acme", name="Priya Sales", config={}))
    db.add(Agent(id="a2", client_id="zen", name="Front Desk", config={}))
    db.commit()


class CallPages(unittest.TestCase):
    def setUp(self):
        self.engine = make_engine()
        with Session(self.engine) as db:
            seed(db)
            # 12 Acme calls a minute apart, then 3 Zen calls that share one start time (ties on time).
            for i in range(12):
                db.add(
                    CallSession(
                        id=f"c{i:02d}", agent_id="a1", agent_version=1, channel="exotel" if i % 2 else "browser",
                        status="completed" if i % 3 else "no_answer", phone_number=f"+9198765430{i:02d}",
                        started_at=T0 + timedelta(minutes=i), cost_inr=1.5, transcript=[{"role": "user", "text": "hi"}],
                        analysis={"outcome": "interested", "summary": "Wants a visit", "fields": {"budget": "1cr"}} if i == 11 else {},
                    )
                )  # fmt: skip
            for i in range(3):
                db.add(CallSession(id=f"z{i}", agent_id="a2", agent_version=1, channel="plivo", status="completed", started_at=T0 + timedelta(hours=1)))
            db.commit()
        self.who = ADMIN

        def session():
            with Session(self.engine) as db:
                yield db

        app = FastAPI()
        app.include_router(calls_api.router)
        app.dependency_overrides[get_session] = session
        app.dependency_overrides[principal] = lambda: self.who
        self.http = TestClient(app)

    def get(self, **params):
        r = self.http.get("/api/calls", params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def walk(self, **params) -> list[str]:
        """Every page in turn; returns the ids in order."""
        page, seen = self.get(**params), []
        while True:
            seen += [c["id"] for c in page["items"]]
            if not page["next_cursor"]:
                return seen
            self.assertNotIn("total", self.get(**params, cursor=page["next_cursor"]), "total is on the first page only")
            page = self.get(**params, cursor=page["next_cursor"])

    def test_pages_walk_newest_first_without_repeats_or_gaps(self):
        first = self.get(limit=4)
        self.assertEqual(first["total"], 15)
        self.assertEqual([c["id"] for c in first["items"]], ["z2", "z1", "z0", "c11"])  # same start time: id breaks the tie
        everything = self.walk(limit=4)
        self.assertEqual(everything, ["z2", "z1", "z0"] + [f"c{i:02d}" for i in range(11, -1, -1)])
        self.assertEqual(self.walk(limit=2), everything)  # a cursor that lands between tied rows

    def test_rows_are_slim(self):
        row = self.get(agent_id="a1", limit=1)["items"][0]
        self.assertEqual(row["id"], "c11")
        self.assertNotIn("transcript", row)
        self.assertNotIn("latency_turns", row)
        self.assertEqual(row["analysis"], {"outcome": "interested"})  # not the summary or fields
        self.assertEqual(row["cost_inr"], 1.5)
        full = self.http.get("/api/calls/c11").json()  # the details dialog still gets everything
        self.assertEqual(full["transcript"], [{"role": "user", "text": "hi"}])

    def test_new_calls_at_the_top_do_not_shift_the_next_page(self):
        first = self.get(agent_id="a1", limit=5)
        with Session(self.engine) as db:
            db.add(CallSession(id="new", agent_id="a1", agent_version=1, channel="browser", started_at=T0 + timedelta(days=1)))
            db.commit()
        second = self.get(agent_id="a1", limit=5, cursor=first["next_cursor"])
        self.assertEqual([c["id"] for c in second["items"]], ["c06", "c05", "c04", "c03", "c02"])

    def test_search_and_filters_run_on_the_server(self):
        self.assertEqual(self.get(q="zen clin")["total"], 3)  # client name
        self.assertEqual(self.get(q="PRIYA")["total"], 12)  # agent name, any case
        self.assertEqual([c["id"] for c in self.get(q="98765-43007")["items"]], ["c07"])  # number, punctuation ignored
        self.assertEqual([c["id"] for c in self.get(q="c05")["items"]], ["c05"])  # call id
        self.assertEqual(self.get(channel="exotel")["total"], 6)
        self.assertEqual(self.get(status="no_answer")["total"], 4)
        self.assertEqual(self.get(channel="exotel", status="no_answer", agent_id="a1")["total"], 2)  # c03, c09
        self.assertEqual(self.walk(channel="exotel", limit=4), ["c11", "c09", "c07", "c05", "c03", "c01"])
        self.assertEqual(self.get(q="nobody")["items"], [])

    def test_ids_fetches_just_those_rows_if_they_still_match(self):
        page = self.get(ids="c01,c02,z0,missing")
        self.assertEqual([c["id"] for c in page["items"]], ["z0", "c02", "c01"])
        self.assertIsNone(page["next_cursor"])
        self.assertEqual([c["id"] for c in self.get(ids="c01,c02", channel="exotel")["items"]], ["c01"])

    def test_a_client_login_sees_only_its_own_calls_without_cost(self):
        self.who = Principal(role="client", email="ops@zen.example", client_id="zen", client_name="Zen Clinics")
        page = self.get()
        self.assertEqual(page["total"], 3)
        self.assertTrue(all(c["cost_inr"] is None for c in page["items"]))
        self.assertEqual(self.get(ids="c01,z1")["items"][0]["id"], "z1")
        self.assertEqual(len(self.get(ids="c01,z1")["items"]), 1)
        self.assertEqual(self.get(q="acme")["items"], [])
        self.assertEqual(self.http.get("/api/calls/c01").status_code, 404)

    def test_a_bad_cursor_is_refused(self):
        self.assertEqual(self.http.get("/api/calls", params={"cursor": "not-a-cursor"}).status_code, 400)
        self.assertEqual(self.http.get("/api/calls", params={"cursor": "!!"}).status_code, 400)

    def test_page_size_is_bounded(self):
        self.assertEqual(len(self.get(limit=0)["items"]), 1)
        self.assertEqual(len(self.get(limit=10_000)["items"]), 15)


class LiveNotices(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = make_engine()
        with Session(self.engine) as db:
            seed(db)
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

    async def test_a_commit_publishes_one_notice_per_changed_call(self):
        with Session(self.engine) as db:
            call = CallSession(id="n1", agent_id="a1", agent_version=1, channel="exotel", status="dialing")
            db.add(call)
            db.flush()
            call.status = "active"  # two flushes, one notice: the latest state
            db.commit()
        self.assertEqual(self.drain(self.admin), [{"kind": "call", "id": "n1", "agent_id": "a1", "status": "active", "lead_id": "", "campaign_id": "", "client_id": "acme"}])
        self.assertEqual(self.drain(self.zen), [], "a client login hears only about its own calls")

        with Session(self.engine) as db:
            call = db.get(CallSession, "n1")
            call.status = "completed"
            db.add(CallSession(id="n2", agent_id="a2", agent_version=1, channel="plivo"))
            db.commit()
        self.assertEqual(sorted(n["id"] for n in self.drain(self.admin)), ["n1", "n2"])
        self.assertEqual([n["id"] for n in self.drain(self.zen)], ["n2"])

    async def test_nothing_is_published_before_the_commit_or_after_a_rollback(self):
        with Session(self.engine) as db:
            db.add(CallSession(id="r1", agent_id="a1", agent_version=1, channel="browser"))
            db.flush()
            self.assertEqual(self.drain(self.admin), [])
            db.rollback()
        self.assertEqual(self.drain(self.admin), [])
        with Session(self.engine) as db:  # untouched rows publish nothing
            db.add(Agent(id="a3", client_id="acme", name="Other", config={}))
            db.commit()
        self.assertEqual(self.drain(self.admin), [])

    async def test_a_commit_in_a_worker_thread_reaches_the_loop(self):
        def write():  # as a sync FastAPI endpoint does, in the thread pool
            with Session(self.engine) as db:
                db.add(CallSession(id="t1", agent_id="a2", agent_version=1, channel="plivo"))
                db.commit()

        thread = threading.Thread(target=write)
        thread.start()
        await asyncio.to_thread(thread.join)
        notice = await asyncio.wait_for(self.zen.queue.get(), timeout=2)
        self.assertEqual(notice["id"], "t1")

    async def test_a_stalled_stream_is_told_to_resync(self):
        events.publish([{"kind": "call", "id": f"x{i}", "client_id": "acme"} for i in range(events.QUEUE_SIZE + 5)])
        self.assertTrue(self.admin.behind)
        events.publish([{"kind": "call", "id": "late", "client_id": "acme"}])  # moot: it fetches everything anyway
        self.assertEqual(self.admin.queue.qsize(), 1, "what it missed is dropped, for a single resync")
        self.assertEqual(await self.admin.next(1), events.RESYNC)
        self.assertFalse(self.admin.behind)
        events.publish([{"kind": "call", "id": "after", "client_id": "acme"}])
        self.assertEqual((await self.admin.next(1))["id"], "after")


class Stream(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        events.bind(asyncio.get_running_loop())

    async def asyncTearDown(self):
        events.bind(None)  # type: ignore[arg-type]

    async def test_stream_sends_notices_then_ends_on_shutdown(self):
        async def signed_in():
            return True

        stream = notice_stream("zen", signed_in, heartbeat=5)
        self.assertTrue((await anext(stream)).startswith("retry: "))
        self.assertEqual(events.subscriber_count(), 1)
        events.publish([{"kind": "call", "id": "c1", "status": "active", "client_id": "acme"}, {"kind": "call", "id": "c2", "status": "active", "client_id": "zen"}])
        self.assertEqual(await anext(stream), 'event: call\ndata: {"kind": "call", "id": "c2", "status": "active", "client_id": "zen"}\n\n')  # only its own
        events.close_all()
        with self.assertRaises(StopAsyncIteration):
            await anext(stream)
        self.assertEqual(events.subscriber_count(), 0)

    async def test_heartbeat_checks_the_session(self):
        answers = [True, False]

        async def signed_in():
            return answers.pop(0)

        stream = notice_stream("", signed_in, heartbeat=0.01)
        await anext(stream)
        self.assertEqual(await anext(stream), ": ping\n\n")
        with self.assertRaises(StopAsyncIteration):  # signed out (disabled login, expired cookie)
            await anext(stream)
        self.assertEqual(events.subscriber_count(), 0)

    async def test_closing_the_page_unsubscribes(self):
        async def signed_in():
            return True

        stream = notice_stream("", signed_in)
        await anext(stream)
        await stream.aclose()
        self.assertEqual(events.subscriber_count(), 0)


if __name__ == "__main__":
    unittest.main()
