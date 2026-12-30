"""Integration tests for Pigeon Agents room creation, multiplayer sync, and capacity."""
import asyncio
import json
import sys
import unittest
from pathlib import Path

from aiohttp import WSMsgType, web
from aiohttp.test_utils import AioHTTPTestCase

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


class RoomTests(AioHTTPTestCase):
    async def get_application(self):
        app = web.Application()
        app.add_routes([
            web.get('/', server.index),
            web.get('/ws', server.socket),
            web.get('/three.min.js', server.three),
        ])
        return app

    async def setUpAsync(self):
        await super().setUpAsync()
        server.ROOMS.clear()

    async def _recv_json(self, ws, timeout=1.0):
        while True:
            msg = await ws.receive(timeout=timeout)
            if msg.type == WSMsgType.TEXT:
                return json.loads(msg.data)

    async def _drain_until_phase(self, ws):
        while True:
            data = await self._recv_json(ws)
            if data.get('t') == 'phase':
                return data

    async def test_blank_room_joins_public_park_room(self):
        async with self.client.ws_connect('/ws?room=&name=Alice') as ws1:
            p1 = await self._drain_until_phase(ws1)
            self.assertEqual(p1['host'], 'Alice')
            self.assertTrue(p1['youHost'])

            async with self.client.ws_connect('/ws?room=park&name=Bob') as ws2:
                p2 = await self._drain_until_phase(ws2)
                self.assertEqual(p2['host'], 'Alice')
                self.assertFalse(p2['youHost'])
                self.assertEqual(sorted(name for name, _ in p2['players']), ['Alice', 'Bob'])

    async def test_multiplayer_ready_starts_live_round(self):
        async with self.client.ws_connect('/ws?room=mtest&name=Alice') as ws1, \
                   self.client.ws_connect('/ws?room=mtest&name=Bob') as ws2:
            await self._drain_until_phase(ws1)
            await self._drain_until_phase(ws2)

            await ws1.send_str(json.dumps({'t': 'ready'}))
            await ws2.send_str(json.dumps({'t': 'ready'}))

            states = {1: {'phase': None, 'you': None, 'bin': False},
                      2: {'phase': None, 'you': None, 'bin': False}}
            for _ in range(200):
                for ws, idx in ((ws1, 1), (ws2, 2)):
                    try:
                        msg = await ws.receive(timeout=0.05)
                    except asyncio.TimeoutError:
                        continue
                    if msg.type == WSMsgType.TEXT:
                        d = json.loads(msg.data)
                        if d.get('t') == 'phase':
                            states[idx]['phase'] = d.get('phase')
                        elif d.get('t') == 'you':
                            states[idx]['you'] = d.get('i')
                    elif msg.type == WSMsgType.BINARY:
                        states[idx]['bin'] = True
                if all(s['phase'] == 'live' and s['you'] is not None and s['bin'] for s in states.values()):
                    break

            for idx in (1, 2):
                self.assertEqual(states[idx]['phase'], 'live')
                self.assertIsNotNone(states[idx]['you'])
                self.assertTrue(states[idx]['bin'])
            self.assertNotEqual(states[1]['you'], states[2]['you'])

    async def test_room_capacity_limit_eight_players(self):
        sockets = []
        try:
            for i in range(8):
                ws = await self.client.ws_connect(f'/ws?room=cap8&name=P{i}')
                sockets.append(ws)
                await self._drain_until_phase(ws)

            async with self.client.ws_connect('/ws?room=cap8&name=P9') as extra:
                msg = await self._recv_json(extra)
                self.assertEqual(msg, {'t': 'full'})
        finally:
            for ws in sockets:
                await ws.close()


if __name__ == '__main__':
    unittest.main()
