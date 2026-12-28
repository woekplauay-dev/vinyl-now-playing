import asyncio
import time
import unittest
from unittest import mock

from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

import app as relay
from listener import Match, Side

SONG = Match("Dreams", "Fleetwood Mac", 60.0, album="Rumours", cover="https://x/c.jpg")
VINYL = {"media": [{"format": "Vinyl", "tracks": [
    {"number": n, "title": t, "length": s * 1000}
    for n, t, s in (("A1", "Second Hand News", 173), ("A2", "Dreams", 257), ("B1", "The Chain", 271))]}]}


class FakeMusic:
    """Stands in for Shazam, MusicBrainz and Apple."""
    answer = SONG

    async def recognise(self, pcm):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    async def album_order(self, match):
        return Side([(match.title, None)])

    async def vinyl_release(self, match, title, count):
        return VINYL

    async def album(self, album_id):
        return SONG, VINYL

    async def search(self, text):
        return [{"id": "7", "title": text}]

    async def artist_photo(self, match):
        return ""

    async def picture(self, url):
        return "image/jpeg", b"picture"

    async def close(self):
        pass


class RelayTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.music = FakeMusic()
        patch = mock.patch.object(relay, "Music", lambda: self.music)
        patch.start()
        self.addCleanup(patch.stop)
        self.app = relay.make_app()
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()
        self.origin = str(self.client.make_url("")).rstrip("/")

    async def asyncTearDown(self):
        await self.client.close()

    async def socket(self, who, first, origin=None):
        ws = await self.client.ws_connect(
            f"/socket/{who}", headers={"Origin": origin or self.origin})
        await ws.send_json(first)
        return ws

    async def tv(self, key=None):
        ws = await self.socket("tv", {"type": "hello", "key": key})
        welcome = await ws.receive_json(timeout=3)
        return ws, self.app[relay.SESSIONS][welcome["key"]], await ws.receive_json(timeout=3)

    async def paired(self):
        tv, session, _ = await self.tv()
        phone = await self.socket("phone", {"code": session.code})
        reply = await phone.receive_json(timeout=3)
        self.assertEqual(reply["type"], "paired")
        self.assertEqual(await tv.receive_json(timeout=3), {"type": "waiting", "away": False})
        return tv, phone, session, reply["key"]

    async def test_tv_gets_a_code(self):
        _, _, state = await self.tv()
        self.assertEqual((state["type"], state["paused"]), ("scan", False))
        self.assertTrue(all(len(row) == len(state["qr"]) for row in state["qr"]))

    async def until(self, ws, kind):
        while True:
            message = await ws.receive_json(timeout=3)
            if message["type"] == kind:
                return message

    async def send_clip(self, phone, session):
        """Play music for long enough that the relay asks for a recording."""
        await phone.send_json({"level": -30})
        await self.until(phone, "listening")
        session.listener.sound_start -= 30
        session.listener.next_check = 0.0
        await phone.send_json({"level": -30})
        ask = await self.until(phone, "record")
        await phone.send_bytes(bytes(2 * relay.RATE * ask["seconds"]))

    async def test_names_the_song_and_places_the_needle(self):
        tv, phone, session, _ = await self.paired()
        await self.send_clip(phone, session)
        await self.until(tv, "listening")
        first = await self.until(tv, "song")
        self.assertEqual(first["record"]["tracks"], [{"title": "Dreams", "seconds": None}])
        full = await self.until(tv, "song")
        self.assertEqual((full["record"]["side"], len(full["record"]["tracks"])), ("A", 2))
        # 173 s of the first song, 60 s into this one, plus the 10 s recording.
        self.assertAlmostEqual(full["seconds"], 173 + 60 + 10, delta=1)
        self.assertEqual((await self.until(phone, "song"))["record"]["tracks"][-1]["title"], "Dreams")
        image = await self.client.get(full["record"]["cover"])
        self.assertEqual(await image.read(), b"picture")

    async def test_unknown_songs_and_failures(self):
        tv, phone, session, _ = await self.paired()
        self.music.answer = None
        await self.send_clip(phone, session)
        for _ in range(100):
            if not session.busy and session.listener.misses:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(session.listener.misses, 1)
        self.music.answer = ConnectionError("offline")
        session.listener.next_check = 0.0
        await phone.send_json({"level": -30})
        await self.until(phone, "record")
        await phone.send_bytes(bytes(2 * relay.RATE * 8))
        for _ in range(100):
            if session.clip is None:
                break
            await asyncio.sleep(0.01)
        self.assertEqual((session.listener.misses, session.clip), (1, None))

    async def test_recordings_nobody_asked_for_are_ignored(self):
        _, phone, session, _ = await self.paired()
        await phone.send_bytes(bytes(2 * relay.RATE * 8))
        await phone.send_json({"level": -30})
        await self.until(phone, "listening")
        self.assertFalse(session.busy or session.tasks)

    async def test_other_sound_and_absence_keep_the_record(self):
        tv, phone, session, _ = await self.paired()
        await self.send_clip(phone, session)
        await self.until(tv, "song")
        await self.until(tv, "song")
        self.music.answer = Match("Other", "Someone", 5.0)
        self.assertIsNone(await relay.name_song(self.app, session, b"", time.monotonic()))
        self.assertEqual(session.listener.match.title, "Dreams")
        await phone.send_json({"type": "hold"})
        await phone.close()
        while session.phone:
            await asyncio.sleep(0.01)
        with mock.patch.object(relay, "GRACE", 0):
            await session.update_tv()
            self.assertTrue((await self.until(tv, "song"))["away"])
            session.listener.started -= 5000  # long after the end of the side
            await session.update_tv()
            self.assertEqual((await self.until(tv, "scan"))["paused"], True)

    async def test_choosing_an_album_without_the_microphone(self):
        tv, phone, session, _ = await self.paired()
        await phone.send_json({"type": "remote"})
        await phone.send_json({"type": "search", "text": " Rumours "})
        found = await self.until(phone, "results")
        await phone.send_json({"type": "choose", "id": found["albums"][0]["id"]})
        state = await self.until(phone, "song")
        self.assertEqual(state["album"], {"A": ["Second Hand News", "Dreams"], "B": ["The Chain"]})
        self.assertAlmostEqual(state["seconds"], 0, delta=1)
        for by, side, seconds in ((1, "A", 173), (1, "B", 0), (1, "B", 0), (-1, "A", 173)):
            await phone.send_json({"type": "skip", "by": by})
            state = await self.until(phone, "song")
            self.assertEqual(state["record"]["side"], side)
            self.assertAlmostEqual(state["seconds"], seconds, delta=1)
        await phone.send_json({"type": "play", "side": "B", "track": 0})
        self.assertEqual((await self.until(phone, "song"))["record"]["side"], "B")
        # The record stays without the phone, and the TV remote still works.
        await phone.close()
        while session.phone:
            await asyncio.sleep(0.01)
        session.phone_left = 0.0
        await tv.send_json({"type": "skip", "by": -1})
        for _ in range(8):
            state = await self.until(tv, "song")
            if state["record"]["side"] == "A":
                break
        self.assertFalse(state["away"])
        await tv.send_json({"type": "code"})
        await self.until(tv, "scan")
        await tv.send_json({"type": "code"})
        await self.until(tv, "song")

    async def test_the_tv_needs_no_phone(self):
        tv, session, _ = await self.tv()
        await tv.send_json({"type": "code"})
        await tv.send_json({"type": "search", "text": "Rumours"})
        found = await self.until(tv, "results")
        await tv.send_json({"type": "choose", "id": found["albums"][0]["id"]})
        state = await self.until(tv, "song")
        self.assertEqual((state["record"]["side"], state["away"]), ("A", False))
        await tv.send_json({"type": "skip", "by": 1})
        while state["seconds"] < 170:
            state = await self.until(tv, "song")
        await tv.close()  # the app was closed and opened again
        _, again, state = await self.tv(session.key)
        self.assertIs(again, session)
        self.assertEqual(state["type"], "song")

    async def test_bad_controls_are_ignored(self):
        _, phone, session, _ = await self.paired()
        session.listener.play(SONG, relay.album_side(VINYL), 0, time.monotonic())
        for bad in ({"type": "play", "side": [1], "track": 0}, {"type": "play", "side": "A", "track": 99},
                    {"type": "play", "side": "A", "track": True}, {"type": "skip", "by": 5},
                    {"type": "choose", "id": "../x"}, {"type": "search", "text": 3}, {"type": "search"}):
            await phone.send_json(bad)
        await phone.send_json({"type": "skip", "by": 1})
        state = await self.until(phone, "song")
        while state["seconds"] < 170:
            state = await self.until(phone, "song")
        self.assertFalse(phone.closed)

    async def test_code_works_once(self):
        tv, session, _ = await self.tv()
        code = session.code
        await (await self.socket("phone", {"code": code})).receive_json(timeout=3)
        second = await self.socket("phone", {"code": code})
        self.assertEqual((await second.receive_json(timeout=3))["type"], "expired")

    async def test_wrong_codes_are_refused(self):
        await self.tv()
        for bad in ({"code": "nope"}, {"code": None}, {"key": None}, {}):
            ws = await self.socket("phone", bad)
            self.assertEqual((await ws.receive_json(timeout=3))["type"], "expired")

    async def test_phone_drops_out_and_returns(self):
        tv, phone, _, key = await self.paired()
        with mock.patch.object(relay, "GRACE", 0):
            await phone.close()
            state = await tv.receive_json(timeout=3)
        self.assertEqual((state["type"], state["paused"]), ("scan", True))
        again = await self.socket("phone", {"key": key})
        self.assertEqual((await again.receive_json(timeout=3))["type"], "paired")
        self.assertEqual((await tv.receive_json(timeout=3))["type"], "waiting")

    async def test_same_phone_in_a_second_tab_takes_over(self):
        _, phone, session, key = await self.paired()
        second = await self.socket("phone", {"key": key})
        await second.receive_json(timeout=3)
        while not phone.closed:
            await phone.receive(timeout=3)
        self.assertEqual(phone.close_code, relay.REPLACED)
        self.assertFalse(session.paused)

    async def test_new_phone_replaces_the_old_ones_key(self):
        tv, phone, session, key = await self.paired()
        await phone.close()
        while session.phone:
            await asyncio.sleep(0.01)
        await (await self.socket("phone", {"code": session.code})).receive_json(timeout=3)
        old = await self.socket("phone", {"key": key})
        self.assertEqual((await old.receive_json(timeout=3))["type"], "expired")

    async def test_tv_reconnects_to_its_phone(self):
        tv, _, session, _ = await self.paired()
        await tv.close()
        _, again, state = await self.tv(session.key)
        self.assertIs(again, session)
        self.assertEqual(state["type"], "waiting")

    async def test_silent_phone_and_absent_tv_are_tidied(self):
        tv, phone, session, _ = await self.paired()
        with mock.patch.object(relay, "GRACE", 0):
            await relay.tidy(self.app[relay.SESSIONS], time.monotonic() + relay.PHONE_SILENT + 1)
        self.assertEqual((await tv.receive_json(timeout=3))["type"], "scan")
        session.tv_left = 0.0
        await relay.tidy(self.app[relay.SESSIONS], relay.TV_GONE + 1)
        self.assertEqual(self.app[relay.SESSIONS], {})

    async def test_other_websites_are_refused(self):
        with self.assertRaises(WSServerHandshakeError):
            await self.socket("tv", {}, origin="https://elsewhere.example")

    async def test_junk_is_ignored(self):
        ws = await self.client.ws_connect("/socket/tv", headers={"Origin": self.origin})
        for junk in ("not json", "[]", "3"):
            await ws.send_str(junk)
        await ws.send_json({"type": "hello", "key": 7})
        self.assertEqual((await ws.receive_json(timeout=3))["type"], "welcome")

    async def test_pages(self):
        for path in ("/", "/listen", "/tv", "/health", "/web/tv/screen.js"):
            r = await self.client.get(path)
            self.assertEqual(r.status, 200, path)
            self.assertIn("frame-ancestors", r.headers["Content-Security-Policy"])


if __name__ == "__main__":
    unittest.main()
