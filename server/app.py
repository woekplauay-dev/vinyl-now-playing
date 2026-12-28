"""Links a phone (the microphone) to a TV (the screen).

The TV opens a socket and gets a QR code holding a one-time link. The phone that
opens the link is paired with that TV. Nothing is saved to disk: restarting the
server just means scanning a new code.
"""

import asyncio
import json
import logging
import os
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

import segno
from aiohttp import WSCloseCode, WSMsgType, web

log = logging.getLogger("relay")
WEB = Path(__file__).resolve().parent.parent / "web"

PHONE_SILENT = 12      # seconds without a message before a phone counts as gone
TV_GONE = 120          # seconds a session waits for its TV to come back
MAX_SESSIONS = 200
SOUND = -50            # dB level that counts as music playing
QUIET_FOR = 6          # seconds of quiet before the music counts as stopped
REPLACED = 4000        # close code: the same phone connected again elsewhere

SESSIONS = web.AppKey("sessions", dict)
HEADERS = {
    "Cache-Control": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' https: data:; "
        "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
    ),
}


class Session:
    def __init__(self, base_url):
        self.key = secrets.token_urlsafe(24)  # lets the TV reconnect
        self.base_url = base_url
        self.tv = None
        self.phone = None
        self.phone_key = None  # lets the paired phone reconnect
        self.phone_seen = 0.0
        self.tv_left = None
        self.hearing = False
        self.last_sound = 0.0
        self.paused = False    # a phone was paired but has dropped out
        self.new_code()

    def new_code(self):
        self.code = secrets.token_urlsafe(16)

    def tv_state(self):
        if self.phone:
            return {"type": "phone", "hearing": self.hearing}
        # The code follows a #, which browsers never send, so it stays out of logs.
        link = f"{self.base_url}/listen#{self.code}"
        rows = segno.make(link, error="m", micro=False).matrix
        return {
            "type": "scan",
            "paused": self.paused,
            "qr": ["".join("1" if cell else "0" for cell in row) for row in rows],
        }

    async def update_tv(self):
        await send(self.tv, self.tv_state())


async def send(ws, message):
    if ws is not None and not ws.closed:
        try:
            await ws.send_json(message)
        except ConnectionError:
            pass  # the socket's own loop will notice and clean up


def base_url(request):
    if url := os.environ.get("RENDER_EXTERNAL_URL"):
        return url.rstrip("/")
    return f"{request.scheme}://{request.host}"


async def open_socket(request):
    # Other websites must not be able to connect through a visitor's browser.
    origin = urlsplit(request.headers.get("Origin", "")).netloc
    if origin != request.host:
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=4096)
    await ws.prepare(request)
    return ws


async def receive(ws):
    """Yield each message that is a JSON object, ignoring anything else."""
    async for raw in ws:
        if raw.type is not WSMsgType.TEXT:
            continue
        try:
            message = json.loads(raw.data)
        except ValueError:
            continue
        if isinstance(message, dict):
            yield message


def same(a, b):
    return (
        isinstance(a, str) and isinstance(b, str)
        and secrets.compare_digest(a.encode(), b.encode())
    )


async def tv_socket(request):
    sessions = request.app[SESSIONS]
    ws = await open_socket(request)
    session = None
    try:
        async for message in receive(ws):
            if session or message.get("type") != "hello":
                continue  # later messages only keep the server awake
            key = message.get("key")
            session = sessions.get(key) if isinstance(key, str) else None
            if session is None:
                if len(sessions) >= MAX_SESSIONS:
                    await ws.close(code=WSCloseCode.TRY_AGAIN_LATER)
                    break
                session = Session(base_url(request))
                sessions[session.key] = session
            old, session.tv, session.tv_left = session.tv, ws, None
            if old is not None:
                await old.close()
            await send(ws, {"type": "welcome", "key": session.key})
            await session.update_tv()
    finally:
        if session and session.tv is ws:
            session.tv, session.tv_left = None, time.monotonic()
    return ws


async def phone_socket(request):
    sessions = request.app[SESSIONS]
    ws = await open_socket(request)
    session = None
    try:
        async for message in receive(ws):
            if session is None:
                session = pair(sessions, message)
                if session is None:
                    await send(ws, {"type": "expired"})
                    break
                old, session.phone = session.phone, ws
                session.phone_seen = time.monotonic()
                session.hearing = session.paused = False
                session.last_sound = float("-inf")
                await send(ws, {"type": "paired", "key": session.phone_key})
                await session.update_tv()
                if old is not None:
                    await old.close(code=REPLACED)
            elif session.phone is ws:
                session.phone_seen = time.monotonic()
                level = message.get("level")
                if isinstance(level, (int, float)):
                    if level > SOUND:
                        session.last_sound = session.phone_seen
                    hearing = session.phone_seen - session.last_sound < QUIET_FOR
                    if hearing != session.hearing:
                        session.hearing = hearing
                        await session.update_tv()
    finally:
        if session and session.phone is ws:
            await drop_phone(session)
    return ws


def pair(sessions, message):
    """Find the session for a scanned code, or for a phone that is returning."""
    code, key = message.get("code"), message.get("key")
    for session in sessions.values():
        if same(key, session.phone_key):
            return session
    for session in sessions.values():
        if session.phone is None and same(code, session.code):
            session.phone_key = secrets.token_urlsafe(24)
            session.new_code()  # each code works once
            return session
    return None


async def drop_phone(session):
    session.phone, session.hearing, session.paused = None, False, True
    await session.update_tv()


async def tidy(sessions, now):
    for session in list(sessions.values()):
        phone = session.phone
        if phone and now - session.phone_seen > PHONE_SILENT:
            await drop_phone(session)
            await phone.close()
        if session.tv_left is not None and now - session.tv_left > TV_GONE:
            del sessions[session.key]
            if session.phone:
                await send(session.phone, {"type": "expired"})
                await session.phone.close()


async def tidy_often(app):
    async def loop():
        while True:
            await asyncio.sleep(3)
            try:
                await tidy(app[SESSIONS], time.monotonic())
            except Exception:
                log.exception("Tidying failed")

    task = asyncio.create_task(loop())
    yield
    task.cancel()


async def close_sockets(app):
    for session in app[SESSIONS].values():
        for ws in (session.tv, session.phone):
            if ws is not None:
                await ws.close(code=WSCloseCode.GOING_AWAY)


async def health(request):
    # The TV app's loading page is on another address, so it needs permission.
    return web.Response(text="ok", headers={"Access-Control-Allow-Origin": "*"})


def page(name):
    async def handler(request):
        return web.FileResponse(WEB / name)
    return handler


async def add_headers(request, response):
    for name, value in HEADERS.items():
        response.headers.setdefault(name, value)


def make_app():
    app = web.Application()
    app[SESSIONS] = {}
    app.add_routes([
        web.get("/", page("phone/index.html")),
        web.get("/listen", page("phone/index.html")),
        web.get("/tv", page("tv/index.html")),
        web.get("/health", health),
        web.get("/socket/tv", tv_socket),
        web.get("/socket/phone", phone_socket),
        web.static("/web", WEB),
    ])
    app.on_response_prepare.append(add_headers)
    app.cleanup_ctx.append(tidy_often)
    app.on_shutdown.append(close_sockets)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    web.run_app(make_app(), port=int(os.environ.get("PORT", 8080)), access_log=None)
