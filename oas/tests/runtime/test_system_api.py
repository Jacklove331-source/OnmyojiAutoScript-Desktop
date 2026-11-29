import os
import json
from pathlib import Path
from types import SimpleNamespace, ModuleType
import sys
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from module.server.system_router import system_app


class SystemApi(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(system_app)
        self.app = app

    async def request(self, method, path, headers=None):
        messages = []
        async def receive():
            return {'type': 'http.request', 'body': b'', 'more_body': False}
        async def send(message):
            messages.append(message)
        await self.app({'type': 'http', 'asgi': {'version': '3.0'},
                        'http_version': '1.1', 'scheme': 'http', 'method': method,
                        'root_path': '', 'path': path, 'raw_path': path.encode(),
                        'query_string': b'', 'client': ('127.0.0.1', 12345),
                        'server': ('127.0.0.1', 12346),
                        'headers': [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]},
                       receive, send)
        status = next(item['status'] for item in messages if item['type'] == 'http.response.start')
        body = b''.join(item.get('body', b'') for item in messages if item['type'] == 'http.response.body')
        return SimpleNamespace(status_code=status, data=json.loads(body))

    async def test_health_exposes_identity_without_secret(self):
        with patch.dict(os.environ, {'OAS_HOST_ID': 'test-id', 'OAS_HOST_TOKEN': 'secret'}):
            data = (await self.request('GET', '/api/v2/system/health')).data
        self.assertEqual(data['server_id'], 'test-id')
        self.assertEqual(data['root'], str(Path.cwd().resolve()))
        self.assertNotIn('secret', str(data))

    async def test_shutdown_requires_owner_token_even_from_loopback(self):
        with patch.dict(os.environ, {'OAS_HOST_TOKEN': 'secret'}):
            self.assertEqual((await self.request('POST', '/api/v2/system/shutdown')).status_code, 403)
            self.assertEqual((await self.request('POST', '/api/v2/system/shutdown',
                             headers={'X-OAS-Host-Token': 'wrong'})).status_code, 403)

    async def test_valid_shutdown_waits_for_workers_then_requests_server_exit(self):
        manager = ModuleType('module.server.main_manager')
        manager.mm = SimpleNamespace(shutdown=AsyncMock())
        settings = ModuleType('module.server.setting')
        server = SimpleNamespace(should_exit=False)
        settings.State = SimpleNamespace(uvicorn_server=server)
        with patch.dict(os.environ, {'OAS_HOST_TOKEN': 'secret'}), \
             patch.dict(sys.modules, {'module.server.main_manager': manager, 'module.server.setting': settings}):
            response = await self.request('POST', '/api/v2/system/shutdown', headers={'X-OAS-Host-Token': 'secret'})
        self.assertEqual(response.status_code, 200)
        manager.mm.shutdown.assert_awaited_once()
        self.assertTrue(server.should_exit)
