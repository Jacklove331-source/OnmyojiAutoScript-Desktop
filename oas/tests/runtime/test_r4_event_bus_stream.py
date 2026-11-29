"""R4 backend tests: multiplexed EventBus v2 (epoch/seq/overflow), OnDemand Stream & API v2.

Uses real loopback uvicorn + urllib + websockets (zero httpx dependency).
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from fastapi import FastAPI
import uvicorn
import websockets

from module.config.migrations.v2 import ConfigV2Store
from module.server.event_bus import ServerEventBus
from module.server.runtime_v2_router import runtime_v2_app, stream_subscriber_count


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def _http_json(method: str, url: str, body: dict | None = None, headers: dict | None = None):
    data = json.dumps(body).encode('utf-8') if body is not None else None
    hdrs = {'Content-Type': 'application/json', **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode('utf-8', errors='replace')


class EventBusUnitTests(unittest.TestCase):
    def test_atomic_replay_epoch_mismatch_and_slow_consumer_overflow(self):
        async def _run():
            bus = ServerEventBus(history_size=10, subscriber_queue_size=8)
            bus.publish('oas1', 'state.changed', {'state': 1})
            bus.publish('oas1', 'log.line', {'message': 'hello'})

            sub1, q1, hs1 = bus.subscribe(
                last_epoch=bus.epoch,
                last_seq=1,
                snapshot_builder=lambda: {'instances': {'oas1': {'state': 1}}},
            )
            self.assertEqual(hs1['type'], 'replay')
            self.assertEqual(hs1['seq'], 2)
            self.assertEqual(len(hs1['events']), 1)
            self.assertEqual(hs1['events'][0]['topic'], 'log.line')

            sub2, q2, hs2 = bus.subscribe(
                last_epoch='old-epoch',
                last_seq=1,
                snapshot_builder=lambda: {'instances': {'oas1': {'state': 1}}},
            )
            self.assertEqual(hs2['type'], 'snapshot')
            self.assertEqual(hs2['epoch'], bus.epoch)
            self.assertEqual(hs2['seq'], 2)
            self.assertEqual(hs2['data']['instances']['oas1']['state'], 1)

            for i in range(20):
                bus.publish('oas1', 'log.line', {'message': f'm{i}'})
            await asyncio.sleep(0.05)
            items = []
            while not q1.empty():
                items.append(q1.get_nowait())
            self.assertLessEqual(len(items), 8)
            self.assertTrue(any(isinstance(x, dict) and x.get('type') == 'resync_required' for x in items))

            bus.unsubscribe(sub1)
            bus.unsubscribe(sub2)
            self.assertEqual(bus.subscriber_count, 0)

        asyncio.run(_run())


class RuntimeV2ApiAndStreamTests(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(runtime_v2_app)
        self.port = _free_port()
        self.config = uvicorn.Config(self.app, host='127.0.0.1', port=self.port, log_level='error')
        self.server = uvicorn.Server(self.config)
        self.server.install_signal_handlers = lambda: None
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 5.0
        while not self.server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(self.server.started, 'Ephemeral uvicorn failed to start')
        self.base = f'http://127.0.0.1:{self.port}'
        self.ws_base = f'ws://127.0.0.1:{self.port}'

    def tearDown(self):
        self.server.should_exit = True
        self.thread.join(timeout=5.0)

    def test_config_v2_rest_lifecycle_and_remote_input_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = Path.cwd()
            os.chdir(tmp)
            try:
                cfg = Path(tmp) / 'config' / 'oas_demo.json'
                ConfigV2Store(cfg).replace({
                    'config_name': 'oas_demo',
                    'running_task': 'Orochi',
                    'script': {'device': {'serial': '127.0.0.1:16384'}},
                    'orochi': {'scheduler': {'enable': True, 'next_run': '2026-11-29 01:00:00'}},
                })
                code, body = _http_json('GET', f'{self.base}/api/v2/config/oas_demo/status')
                self.assertEqual(code, 200)
                self.assertEqual(body['schema_version'], 1)

                code, body = _http_json('POST', f'{self.base}/api/v2/config/oas_demo/migrate')
                self.assertEqual(code, 200)
                self.assertTrue(body['migrated'])
                self.assertEqual(body['status']['schema_version'], 2)

                code, body = _http_json('GET', f'{self.base}/api/v2/config/oas_demo/export')
                self.assertEqual(code, 200)
                self.assertNotIn('_runtime_state_id', body['data'])

                code, body = _http_json('POST', f'{self.base}/api/v2/config/oas_demo/downgrade')
                self.assertEqual(code, 200)
                self.assertEqual(body['status']['schema_version'], 1)

                # Remote input disabled by default -> 403
                code, _ = _http_json('POST', f'{self.base}/api/v2/stream/oas_demo/input',
                                     {'action': 'tap', 'x': 100, 'y': 100})
                self.assertEqual(code, 403)

                with patch.dict(os.environ, {'OAS_RUNTIME_REMOTE_INPUT': '1', 'OAS_HOST_TOKEN': 'tok-123'}):
                    code, _ = _http_json('POST', f'{self.base}/api/v2/stream/oas_demo/input',
                                         {'action': 'tap', 'x': 100, 'y': 100},
                                         headers={'X-OAS-Host-Token': 'wrong'})
                    self.assertEqual(code, 403)
                    code, body = _http_json('POST', f'{self.base}/api/v2/stream/oas_demo/input',
                                            {'action': 'tap', 'x': 100, 'y': 100},
                                            headers={'X-OAS-Host-Token': 'tok-123'})
                    self.assertEqual(code, 200)
                    self.assertTrue(body['accepted'])
                    code, _ = _http_json('POST', f'{self.base}/api/v2/stream/oas_demo/input',
                                         {'action': 'tap', 'x': 100, 'y': 100},
                                         headers={'X-OAS-Host-Token': 'tok-123'})
                    self.assertEqual(code, 429)
            finally:
                os.chdir(old_cwd)

    def test_ws_v2_events_and_ondemand_binary_stream(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                old_cwd = Path.cwd()
                os.chdir(tmp)
                try:
                    live_dir = Path(tmp) / 'log' / 'live'
                    live_dir.mkdir(parents=True, exist_ok=True)
                    frame_bytes = b'\xff\xd8\xff\xe0FAKEJPEG1234'
                    (live_dir / 'oas_demo.jpg').write_bytes(frame_bytes)

                    with patch('module.server.runtime_v2_router._build_runtime_snapshot',
                               return_value={'instances': {'oas_demo': {'state': 1}}}):
                        async with websockets.connect(f'{self.ws_base}/ws/v2/events') as ws:
                            hs = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
                            self.assertEqual(hs['type'], 'snapshot')
                            self.assertEqual(hs['data']['instances']['oas_demo']['state'], 1)
                            await ws.send(json.dumps({'type': 'ping'}))
                            pong = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
                            self.assertEqual(pong['type'], 'pong')

                    async with websockets.connect(f'{self.ws_base}/ws/v2/stream/oas_demo?fps=10&quality=75') as ws:
                        ready = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
                        self.assertEqual(ready['type'], 'stream_ready')
                        self.assertEqual(stream_subscriber_count('oas_demo'), 1)
                        binary = await asyncio.wait_for(ws.recv(), timeout=3)
                        self.assertEqual(binary, frame_bytes)
                        hb = json.loads(await asyncio.wait_for(ws.recv(), timeout=3))
                        self.assertEqual(hb['type'], 'heartbeat')
                        self.assertTrue(hb['unchanged'])
                        await ws.send('close')

                    await asyncio.sleep(0.1)
                    self.assertEqual(stream_subscriber_count('oas_demo'), 0)
                finally:
                    os.chdir(old_cwd)

        asyncio.run(_run())


if __name__ == '__main__':
    unittest.main()
