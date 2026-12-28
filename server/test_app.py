import time
import unittest
from unittest import mock

from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

import app as relay


class RelayTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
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
        self.assertEqual(await tv.receive_json(timeout=3), {"type": "phone", "hearing": False})
        return tv, phone, session, reply["key"]

    async def test_tv_gets_a_code(self):
        _, _, state = await self.tv()
        self.assertEqual((state["type"], state["paused"]), ("scan", False))
        self.assertTrue(all(len(row) == len(state["qr"]) for row in state["qr"]))

    async def test_sound_reaches_the_tv(self):
        tv, phone, _, _ = await self.paired()
        await phone.send_json({"level": -20})
        self.assertTrue((await tv.receive_json(timeout=3))["hearing"])
        with mock.patch.object(relay, "QUIET_FOR", 0):
            await phone.send_json({"level": -80})
            self.assertFalse((await tv.receive_json(timeout=3))["hearing"])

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
        await phone.close()
        state = await tv.receive_json(timeout=3)
        self.assertEqual((state["type"], state["paused"]), ("scan", True))
        again = await self.socket("phone", {"key": key})
        self.assertEqual((await again.receive_json(timeout=3))["type"], "paired")
        self.assertEqual((await tv.receive_json(timeout=3))["type"], "phone")

    async def test_same_phone_in_a_second_tab_takes_over(self):
        _, phone, session, key = await self.paired()
        second = await self.socket("phone", {"key": key})
        await second.receive_json(timeout=3)
        await phone.receive(timeout=3)
        self.assertEqual(phone.close_code, relay.REPLACED)
        self.assertFalse(session.paused)

    async def test_new_phone_replaces_the_old_ones_key(self):
        tv, phone, session, key = await self.paired()
        await phone.close()
        await tv.receive_json(timeout=3)
        await (await self.socket("phone", {"code": session.code})).receive_json(timeout=3)
        old = await self.socket("phone", {"key": key})
        self.assertEqual((await old.receive_json(timeout=3))["type"], "expired")

    async def test_tv_reconnects_to_its_phone(self):
        tv, _, session, _ = await self.paired()
        await tv.close()
        _, again, state = await self.tv(session.key)
        self.assertIs(again, session)
        self.assertEqual(state["type"], "phone")

    async def test_silent_phone_and_absent_tv_are_tidied(self):
        tv, phone, session, _ = await self.paired()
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
