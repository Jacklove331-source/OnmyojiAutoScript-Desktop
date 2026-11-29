"""Host-owned lifecycle API; an occupied port never implies process ownership."""
import hmac
import os
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request

system_app = APIRouter(prefix='/api/v2/system', tags=['runtime'])


@system_app.get('/health')
async def health():
    from module.server.event_bus import server_event_bus
    return {
        'service': 'OAS',
        'runtime_version': 2,
        'server_id': os.environ.get('OAS_HOST_ID', ''),
        'epoch': server_event_bus.epoch,
        'root': str(Path.cwd().resolve()),
        'capabilities': [
            'graceful_shutdown',
            'config_v2',
            'telemetry',
            'diagnostics',
            'ws_v2_events',
            'ws_v2_stream',
        ],
    }


@system_app.post('/shutdown')
async def shutdown(request: Request, background_tasks: BackgroundTasks,
                   x_oas_host_token: str | None = Header(default=None)):
    expected = os.environ.get('OAS_HOST_TOKEN', '')
    if (request.client is None or request.client.host not in {'127.0.0.1', '::1', 'testclient'}
            or not expected or not hmac.compare_digest(expected, x_oas_host_token or '')):
        raise HTTPException(status_code=403, detail='Only the owning local host can stop this server')

    async def stop_owned_server():
        from module.server.main_manager import mm
        from module.server.setting import State
        await mm.shutdown()
        server = getattr(State, 'uvicorn_server', None)
        if server is not None:
            server.should_exit = True

    background_tasks.add_task(stop_owned_server)
    return {'accepted': True}
