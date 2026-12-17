"""GET /api/events: one Server-Sent Events stream per open tab, carrying live notices
(app.core.events) such as "call X changed". The page fetches what it shows through the normal
endpoints. A client login hears only about its own client's records.

Every HEARTBEAT seconds the stream sends a comment, so proxies keep it open and a closed tab is
noticed; it also re-checks the session then, so a disabled login or an expired cookie ends it.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.core import events
from app.core.security import COOKIE_NAME, Principal, principal, principal_from_token

router = APIRouter(tags=["events"])

HEARTBEAT = 20  # seconds
RECONNECT_MS = 3000  # how soon a dropped page reconnects


async def notice_stream(client_id: str, still_signed_in: Callable[[], Awaitable[bool]], heartbeat: float = HEARTBEAT) -> AsyncIterator[str]:
    """client_id: "" for the administrator (every notice), else the client login's client."""
    sub = events.subscribe(client_id)  # here, not in the route: the finally below always runs
    try:
        yield f"retry: {RECONNECT_MS}\n: connected\n\n"
        while True:
            try:
                notice = await sub.next(heartbeat)
            except TimeoutError:
                if not await still_signed_in():
                    return
                yield ": ping\n\n"
                continue
            if notice is events.BYE:  # the server is stopping; the page reconnects to the next one
                return
            data = {k: v for k, v in notice.items() if k != "client_id"}
            yield f"event: {notice['kind']}\ndata: {json.dumps(data)}\n\n"
    finally:
        events.unsubscribe(sub)


@router.get("/api/events")
async def stream(request: Request, who: Principal = Depends(principal)):
    token = request.cookies.get(COOKIE_NAME)

    async def still_signed_in() -> bool:
        return await asyncio.to_thread(principal_from_token, token) is not None

    return StreamingResponse(
        notice_stream("" if who.is_admin else who.client_id, still_signed_in),
        media_type="text/event-stream",
        # no-transform/X-Accel-Buffering: proxies (Nginx) must pass each notice through, not buffer it.
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
