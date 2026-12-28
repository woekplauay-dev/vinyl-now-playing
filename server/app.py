"""Links a phone (the microphone) to a TV (the screen).

The TV opens a socket and gets a QR code holding a one-time link. The phone that
opens the link is paired with that TV and sends short recordings when asked, which
are used to name the song and then dropped. Nothing is saved to disk: restarting the
server just means scanning a new code.
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import time
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

import segno
from aiohttp import WSCloseCode, WSMsgType, web

from listener import Listener
from music import RATE, Music, album_side, clean, find_side, neighbour, sides_of, simple

log = logging.getLogger("relay")
WEB = Path(__file__).resolve().parent.parent / "web"

GRACE = 6              # seconds a record stays up if the phone drops out
PHONE_SILENT = 12      # seconds without a message before a phone counts as gone
TV_GONE = 600          # seconds a session waits for its TV to come back
MAX_SESSIONS = 200
CLIP_WAIT = 20         # seconds a phone has to send a recording
REPLACED = 4000        # close code: the same phone or TV connected again elsewhere

SESSIONS = web.AppKey("sessions", dict)
MUSIC = web.AppKey("music", Music)
PICTURES = web.AppKey("pictures", dict)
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
        self.phone_left = float("-inf")
        self.busy = False      # naming a song right now
        self.tv_left = None
        self.listener = Listener()
        self.clip = None       # (seconds, when) of the recording asked for
        self.tasks = set()
        self.looking = None    # the search for the album's sides
        self.searching = None  # the person's search
        self.pictures = {}
        self.shown = None      # last state sent, to skip repeats
        self.show_code = False # the TV remote asked for the code
        self.mic = False       # the phone has been listening, not only a remote
        self.paused = False    # a phone was paired but has dropped out
        self.new_code()

    def new_code(self):
        self.code = secrets.token_urlsafe(16)

    def tv_state(self):
        now = time.monotonic()
        away = not self.phone and now - self.phone_left >= GRACE
        # Without the phone, a known side can still be followed to its end.
        kept = self.listener.kept(now) and not self.show_code
        if not away or kept:
            return {**self.music_state(now), "away": away and self.mic}
        # The code follows a #, which browsers never send, so it stays out of logs.
        link = f"{self.base_url}/listen#{self.code}"
        rows = segno.make(link, error="m", micro=False).matrix
        return {
            "type": "scan",
            "paused": self.paused,
            "qr": ["".join("1" if cell else "0" for cell in row) for row in rows],
        }

    def music_state(self, now):
        ear = self.listener
        if not ear.kept(now):
            if not ear.hearing(now):
                return {"type": "waiting"}
            if not ear.match:
                return {"type": "listening", "trying": ear.misses > 1}
        match, side = ear.match, ear.side
        sides = sides_of(side.release) if side.release else {}
        before = 0  # songs on earlier sides
        for letter, tracks in sides.items():
            if letter == side.letter:
                break
            before += len(tracks)
        return {
            "type": "song",
            "seconds": round(ear.position(now), 2),
            "record": {
                "artist": match.artist, "album": match.album, "year": match.year,
                "genre": match.genre, "label": side.label or match.label,
                "side": side.letter, "guessed": side.guessed,
                "before": before, "songs": sum(map(len, sides.values())),
                "last": not sides or side.letter == list(sides)[-1],
                "artistPhoto": self.pictures.get(match.photo, ""),
                "cover": self.pictures.get(match.cover, ""),
                "tracks": [{"title": clean(t), "seconds": s} for t, s in side.tracks],
            },
            "album": {k: [clean(t) for t, _ in v] for k, v in sides.items()},
        }

    async def update_tv(self, resync=False):
        """Tell the TV and phone what's happening, if it has changed."""
        state = self.tv_state()
        same = {k: v for k, v in state.items() if k != "seconds"}
        if same == self.shown and not resync:
            return
        self.shown = same
        await send(self.phone, state)
        state.pop("album", None)  # only the phone lists the whole album
        await send(self.tv, state)

    def run(self, job):
        task = asyncio.create_task(job)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task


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


async def identify(app, session, pcm, recorded_from):
    """Name the song in a recording and show it, then look for its track list."""
    try:
        side = await name_song(app, session, pcm, recorded_from)
    finally:
        session.clip, session.busy = None, False
    if side:
        look_for_sides(app, session)


async def name_song(app, session, pcm, recorded_from):
    music, ear = app[MUSIC], session.listener
    before = ear.started
    try:
        match = await music.recognise(pcm)
    except Exception as e:  # offline, rate limited, or Shazam has changed
        log.warning("Recognition failed: %s: %s", type(e).__name__, e)
        ear.failed(time.monotonic())
        return
    now = time.monotonic()
    if ear.sound_start is not None and ear.sound_start > recorded_from + 5:
        return  # a new song began meanwhile: this answer is about the old one
    if match is None:
        ear.missed(now)
        await session.update_tv()
        return

    old, side = ear.match, None
    if old and ear.side.release:
        side = find_side(ear.side.release, match.title)
        if side:  # a song on the record we have: keep the record's details
            match = replace(match, album=old.album, year=old.year, cover=old.cover,
                            artist=old.artist, photo=match.photo or old.photo)
    elif old and simple(old.title) == simple(match.title) and old.artist == match.artist:
        match, side = replace(old, offset=match.offset), ear.side
    if side is None and not ear.fits(match, recorded_from):
        log.info("Not from this record: %s", match.title)
        ear.ignore(now)
        return
    if side is None:
        side, _, _ = await asyncio.gather(
            music.album_order(match),
            keep_picture(app, session, match.cover), keep_picture(app, session, match.photo))
    else:
        await keep_picture(app, session, match.photo)
    if ear.started != before:
        return  # the person chose a song meanwhile, and they know best
    ear.heard(match, side, recorded_from, time.monotonic())
    log.info("Playing: %s - %s", match.artist, match.title)
    await session.update_tv(resync=True)
    return side


async def add_track_list(app, session):
    """Look for the real vinyl sides of the album on screen."""
    music, ear = app[MUSIC], session.listener
    match = ear.match
    for wait in (0, 20, 60):
        await asyncio.sleep(wait)
        if ear.match is None or ear.match.album != match.album or not needs_sides(ear):
            return
        songs = sides_of(ear.side.release) if ear.side.release else {}
        title = ear.side.tracks[ear.side.at(ear.position(time.monotonic()))[0]][0]
        try:
            release = await music.vinyl_release(match, title, sum(map(len, songs.values())))
            if release is None and not songs:
                release = await music.any_release(match, title)
        except Exception as e:
            log.warning("No track list: %s: %s", type(e).__name__, e)
            continue
        # Things may have moved on while we looked.
        if release is None or ear.match is None or ear.match.album != match.album:
            return
        now = time.monotonic()
        index, elapsed = ear.side.at(ear.position(now))
        if side := find_side(release, ear.side.tracks[index][0]):
            ear.side, ear.started = side, now - elapsed
            ear.plan(now)
            await session.update_tv(resync=True)
        return


def needs_sides(ear):
    return ear.side is not None and (ear.side.guessed or not ear.side.letter)


def look_for_sides(app, session):
    if needs_sides(session.listener) and (session.looking is None or session.looking.done()):
        session.looking = session.run(add_track_list(app, session))


async def choose(app, session, album_id, reply_to):
    """Put an album on by hand, from its first song."""
    try:
        match, release = await app[MUSIC].album(album_id) or (None, None)
    except ConnectionError:
        match = None
    if match is None:
        await send(reply_to, {"type": "problem"})
        return
    await keep_picture(app, session, match.cover)
    session.show_code = False
    session.listener.play(match, album_side(release), 0, time.monotonic())
    if session.looking:
        session.looking.cancel()
        session.looking = None
    await session.update_tv(resync=True)
    look_for_sides(app, session)
    photo = await app[MUSIC].artist_photo(match)
    await keep_picture(app, session, photo)
    ear = session.listener
    if photo and ear.match and ear.match.album == match.album and not ear.match.photo:
        ear.match = replace(ear.match, photo=photo)
        await session.update_tv(resync=True)


async def search(app, session, text, reply_to):
    try:
        albums = await app[MUSIC].search(text)
    except ConnectionError:
        await send(reply_to, {"type": "problem"})
        return
    await send(reply_to, {"type": "results", "albums": albums})


async def move(session, letter, track):
    """Put the needle at the start of a song on this record."""
    ear = session.listener
    side = album_side(ear.side.release, letter, track) if ear.side and ear.side.release else None
    if side:
        ear.play(ear.match, side, 0, time.monotonic())
        await session.update_tv(resync=True)


async def skip(session, by):
    ear = session.listener
    if by in (1, -1) and ear.side and ear.side.release:
        await move(session, *neighbour(ear.side, by, ear.position(time.monotonic())))


async def control(app, session, message, ws):
    """Something a person did on their phone or TV remote. True if this was such a message."""
    kind = message.get("type")
    if kind == "search" and isinstance(message.get("text"), str) and message["text"].strip():
        if session.searching:
            session.searching.cancel()  # only the latest matters
        session.searching = session.run(search(app, session, message["text"].strip()[:100], ws))
    elif kind == "choose" and re.fullmatch(r"\d{1,15}", str(message.get("id"))):
        session.run(choose(app, session, str(message["id"]), ws))
    elif kind == "play" and type(message.get("track")) is int and isinstance(message.get("side"), str):
        await move(session, message.get("side"), message["track"])
    elif kind == "skip":
        await skip(session, message.get("by"))
    else:
        return kind in ("search", "choose", "play")
    return True


async def keep_picture(app, session, url):
    """Copy a picture here, so the TV can read its colours."""
    if not url or url in session.pictures:
        return
    # Apple makes any size on request.
    if found := await app[MUSIC].picture(re.sub(r"/\d+x\d+(\w*)\.(\w+)$", r"/800x800\1.\2", url)):
        name = hashlib.sha256(url.encode()).hexdigest()[:32]
        store = app[PICTURES]
        store[name] = found
        while len(store) > 60:
            del store[next(iter(store))]
        session.pictures[url] = f"/picture/{name}"


async def picture(request):
    found = request.app[PICTURES].get(request.match_info["name"])
    if found is None:
        raise web.HTTPNotFound()
    return web.Response(
        body=found[1], content_type=found[0], headers={"Cache-Control": "max-age=86400"})


async def open_socket(request, limit=4096):
    # Other websites must not be able to connect through a visitor's browser.
    origin = urlsplit(request.headers.get("Origin", "")).netloc
    if origin != request.host:
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=limit)
    await ws.prepare(request)
    return ws


async def receive(ws):
    """Yield each JSON object or recording, ignoring anything else."""
    async for raw in ws:
        if raw.type is WSMsgType.BINARY:
            yield raw.data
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
            if not isinstance(message, dict):
                continue
            if session:  # the remote control; "awake" only keeps the server up
                if message.get("type") == "code":
                    session.show_code = not session.show_code and session.phone is None
                    await session.update_tv()
                else:
                    await control(request.app, session, message, ws)
                continue
            if message.get("type") != "hello":
                continue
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
                await old.close(code=REPLACED)
            await send(ws, {"type": "welcome", "key": session.key})
            session.shown = None
            await session.update_tv()
    finally:
        if session and session.tv is ws:
            session.tv, session.tv_left = None, time.monotonic()
    return ws


async def phone_socket(request):
    sessions = request.app[SESSIONS]
    ws = await open_socket(request, limit=RATE * 2 * 13)
    session = None
    try:
        async for message in receive(ws):
            if session is None:
                session = pair(sessions, message) if isinstance(message, dict) else None
                if session is None:
                    await send(ws, {"type": "expired"})
                    break
                old, session.phone = session.phone, ws
                session.phone_seen = time.monotonic()
                session.paused, session.clip, session.shown = False, None, None
                session.show_code = session.mic = False
                await send(ws, {"type": "paired", "key": session.phone_key})
                await session.update_tv()
                if old is not None:
                    await old.close(code=REPLACED)
            elif session.phone is ws:
                session.phone_seen = time.monotonic()
                if isinstance(message, bytes):
                    take_clip(request.app, session, message)
                else:
                    if message.get("type") in ("hold", "remote"):
                        session.listener.hold(time.monotonic())
                        if message["type"] == "remote":  # off on purpose
                            session.listener.held = session.mic = False
                        session.clip = None
                        await session.update_tv()
                    elif not await control(request.app, session, message, ws):
                        await take_level(session, message.get("level"))
    finally:
        if session and session.phone is ws:
            await drop_phone(session)
    return ws


async def take_level(session, level):
    if not isinstance(level, (int, float)):
        return
    now = time.monotonic()
    session.mic = True
    session.listener.release(now)
    session.listener.hear(level, now)
    if session.clip and now - session.clip[1] > CLIP_WAIT and not session.busy:
        session.clip = None  # the recording never came
    if session.clip is None and (seconds := session.listener.clip_seconds(now)):
        session.clip = (seconds, now)
        await send(session.phone, {"type": "record", "seconds": seconds})
    await session.update_tv()


def take_clip(app, session, pcm):
    """A recording arrived. Only accept one we asked for."""
    if session.clip is None or session.busy or len(pcm) % 2:
        return
    seconds = len(pcm) / 2 / RATE
    if 3 <= seconds <= 12:
        session.busy = True
        session.run(identify(app, session, pcm, session.clip[1] - seconds))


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
    session.phone, session.paused = None, True
    session.phone_left = time.monotonic()
    session.listener.hold(time.monotonic())
    await session.update_tv()


async def tidy(sessions, now):
    for session in list(sessions.values()):
        phone = session.phone
        if phone and now - session.phone_seen > PHONE_SILENT:
            await drop_phone(session)
            await phone.close()
        elif not phone:
            await session.update_tv()  # the grace period may have ended
        if session.tv_left is not None and now - session.tv_left > TV_GONE:
            del sessions[session.key]
            for task in session.tasks:
                task.cancel()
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


async def music_service(app):
    app[MUSIC] = Music()
    yield
    await app[MUSIC].close()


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
    app[PICTURES] = {}
    app.add_routes([
        web.get("/", page("phone/index.html")),
        web.get("/listen", page("phone/index.html")),
        web.get("/tv", page("tv/index.html")),
        web.get("/health", health),
        web.get("/socket/tv", tv_socket),
        web.get("/socket/phone", phone_socket),
        web.get("/picture/{name}", picture),
        web.static("/web", WEB),
    ])
    app.on_response_prepare.append(add_headers)
    app.cleanup_ctx.append(music_service)
    app.cleanup_ctx.append(tidy_often)
    app.on_shutdown.append(close_sockets)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    web.run_app(make_app(), port=int(os.environ.get("PORT", 8080)), access_log=None)
