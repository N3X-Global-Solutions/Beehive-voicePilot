"""Live updates for open pages: small notices such as "call X changed", pushed over Server-Sent Events
(app.api.events). A notice says what changed, not the data: the page fetches the rows through the
normal endpoints, so the usual access rules and payloads apply.

Notices are published after the database commit (the session events at the bottom), so a page that
fetches on a notice always sees the change, and a rolled-back change publishes nothing. Commits run
on the event loop (calls, runners) and in FastAPI's thread pool (sync endpoints); publish() hands
notices over to the loop either way.

One process only: the bus lives in memory, which fits the single uvicorn worker this app runs. With
more workers, publish through Redis or Postgres LISTEN/NOTIFY instead.
"""

import asyncio
import signal
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.core.db import CallSession

# Notices a stream may fall behind by before it is told to fetch everything again instead.
QUEUE_SIZE = 200
RESYNC = {"kind": "resync"}  # "fetch everything again": sent to a stream that fell behind
BYE = {"kind": "bye"}  # the server is stopping: the stream ends

_loop: asyncio.AbstractEventLoop | None = None
_subscribers: set["Subscriber"] = set()


@dataclass(eq=False)
class Subscriber:
    """One open stream. client_id: a client login sees only its own client's notices; "" = everything."""

    client_id: str = ""
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(QUEUE_SIZE))
    behind: bool = False  # it fell behind and was told to resync: later notices are moot until it does

    def offer(self, notice: dict) -> None:
        if self.behind or (self.client_id and notice.get("client_id") != self.client_id):
            return
        try:
            self.queue.put_nowait(notice)
        except asyncio.QueueFull:  # a stalled page: drop what it missed, it fetches afresh
            self._replace_queue(RESYNC)
            self.behind = True

    def end(self) -> None:
        self._replace_queue(BYE)

    def _replace_queue(self, notice: dict) -> None:
        while not self.queue.empty():
            self.queue.get_nowait()
        self.queue.put_nowait(notice)

    async def next(self, timeout: float) -> dict:
        """The next notice; raises TimeoutError if none comes within timeout seconds."""
        notice = await asyncio.wait_for(self.queue.get(), timeout=timeout)
        if notice is RESYNC:
            self.behind = False
        return notice


def bind(loop: asyncio.AbstractEventLoop) -> None:
    """Called once at startup with the server's event loop: notices are delivered on it."""
    global _loop
    _loop = loop


def subscribe(client_id: str = "") -> Subscriber:
    """A new stream's queue. Call on the event loop, and unsubscribe() when the stream ends."""
    sub = Subscriber(client_id=client_id)
    _subscribers.add(sub)
    return sub


def unsubscribe(sub: Subscriber) -> None:
    _subscribers.discard(sub)


def subscriber_count() -> int:
    return len(_subscribers)


def publish(notices: list[dict]) -> None:
    """Deliver notices to every open stream. Safe from any thread; a no-op before bind()."""
    loop = _loop
    if not notices or loop is None or loop.is_closed():
        return
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is loop:
        _deliver(notices)
    else:
        loop.call_soon_threadsafe(_deliver, notices)


def _deliver(notices: list[dict]) -> None:
    for sub in list(_subscribers):
        for notice in notices:
            sub.offer(notice)


def close_all() -> None:
    """End every open stream (server shutdown). Their pages reconnect to the next server."""
    def end() -> None:
        for sub in list(_subscribers):
            sub.end()

    loop = _loop
    if loop is not None and not loop.is_closed():
        loop.call_soon_threadsafe(end)


def end_streams_on_exit() -> None:
    """uvicorn waits for open responses before it shuts down, and a stream never ends by itself, so a
    deploy would hang until Docker kills the process. Wrap uvicorn's signal handlers (installed before
    the app starts) so a stop signal first ends the streams. Main thread only, as signals need."""
    if threading.current_thread() is not threading.main_thread():
        return
    for sig in (signal.SIGINT, signal.SIGTERM):
        previous = signal.getsignal(sig)
        if not callable(previous) or getattr(previous, "_ends_streams", False):
            continue  # not under uvicorn (tests, scripts), or already wrapped

        def handler(signum, frame, previous=previous):
            close_all()
            previous(signum, frame)

        handler._ends_streams = True  # type: ignore[attr-defined]
        signal.signal(sig, handler)


# ---------------------------------------------------------------- what changed, from the ORM

# Agent id -> client id. Agents never move between clients, so this only ever grows.
_client_of_agent: dict[str, str] = {}


def _client_of(session: Session, agent_id: str) -> str:
    if agent_id not in _client_of_agent:
        row = session.connection().execute(text("SELECT client_id FROM agent WHERE id = :id"), {"id": agent_id}).first()
        if row is None:
            return ""
        _client_of_agent[agent_id] = row[0]
    return _client_of_agent[agent_id]


def _call_notice(session: Session, call: CallSession) -> dict:
    return {"kind": "call", "id": call.id, "agent_id": call.agent_id, "status": call.status, "client_id": _client_of(session, call.agent_id)}


# Watched tables: model -> what its notice says. More pages add theirs here.
WATCHED: dict[type, Callable[[Session, object], dict]] = {CallSession: _call_notice}


@event.listens_for(Session, "after_flush")
def _collect(session: Session, _flush_context) -> None:
    pending: dict = session.info.setdefault("live_notices", {})
    changed = [*session.new, *(obj for obj in session.dirty if session.is_modified(obj, include_collections=False))]
    for obj in changed:
        notice_of = WATCHED.get(type(obj))
        if notice_of is None:
            continue
        try:
            notice = notice_of(session, obj)
        except Exception as exc:  # a notice must never break the write it describes
            logger.warning(f"Live update for {type(obj).__name__} skipped: {exc}")
            continue
        pending[(notice["kind"], notice["id"])] = notice


@event.listens_for(Session, "after_commit")
def _publish(session: Session) -> None:
    pending = session.info.pop("live_notices", None)
    if pending:
        publish(list(pending.values()))


@event.listens_for(Session, "after_rollback")
def _discard(session: Session) -> None:
    session.info.pop("live_notices", None)
