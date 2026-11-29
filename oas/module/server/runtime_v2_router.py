"""Runtime 2.0 REST + WebSocket v2 routers (R3 Telemetry/Diagnostics/ConfigV2 + R4 EventBus/Stream)."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel

from module.config.migrations.v2 import ConfigStateError, ConfigV2Store
from module.logger import logger
from module.runtime import features
from module.runtime.diagnostics import DiagnosticStore
from module.runtime.telemetry import TelemetryStore
from module.server.event_bus import EventEnvelope, server_event_bus

runtime_v2_app = APIRouter(tags=['runtime_v2'])

_SAFE_CONFIG_NAME = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_stream_subscribers: dict[str, int] = {}
_remote_input_last_ts: dict[str, float] = {}


def _telemetry_store() -> TelemetryStore:
    db_path = Path.cwd() / 'log' / 'runtime_telemetry.sqlite3'
    return TelemetryStore(db_path)


def _diagnostic_store() -> DiagnosticStore:
    return DiagnosticStore(Path.cwd() / 'log' / 'diagnostics')


def _validate_config_name(name: str) -> Path:
    if not _SAFE_CONFIG_NAME.fullmatch(name or '') or name == 'template':
        raise HTTPException(status_code=400, detail='Invalid configuration name')
    return Path.cwd() / 'config' / f'{name}.json'


def _build_runtime_snapshot() -> dict[str, Any]:
    from module.server.main_manager import mm
    instances: dict[str, Any] = {}
    for name, proc in list(mm.script_process.items()):
        instances[name] = {
            'state': int(proc.state),
            'heartbeat': getattr(proc, 'last_heartbeat', None),
        }
    return {'instances': instances}


# ------------------------------ R3: Telemetry ------------------------------

@runtime_v2_app.get('/api/v2/telemetry/recent')
async def telemetry_recent(instance: str | None = None, limit: int = Query(default=50, ge=1, le=200)):
    store = _telemetry_store()
    return {'items': store.recent(instance=instance, limit=limit)}


@runtime_v2_app.get('/api/v2/telemetry/summary')
async def telemetry_summary(instance: str | None = None, since: float = Query(default=0.0, ge=0.0)):
    store = _telemetry_store()
    return {'items': store.summary(since=since, instance=instance)}


# ----------------------------- R3: Diagnostics -----------------------------

@runtime_v2_app.get('/api/v2/diagnostics/recent')
async def diagnostics_recent(instance: str | None = None, limit: int = Query(default=30, ge=1, le=100)):
    store = _diagnostic_store()
    return {'items': store.list_bundles(instance=instance, limit=limit)}


@runtime_v2_app.get('/api/v2/diagnostics/{bundle_id}')
async def diagnostics_detail(bundle_id: str):
    data = _diagnostic_store().get_bundle(bundle_id)
    if data is None:
        raise HTTPException(status_code=404, detail='Diagnostic bundle not found')
    return data


@runtime_v2_app.get('/api/v2/diagnostics/{bundle_id}/frames/{filename}')
async def diagnostics_frame(bundle_id: str, filename: str):
    raw = _diagnostic_store().get_frame_bytes(bundle_id, filename)
    if raw is None:
        raise HTTPException(status_code=404, detail='Frame not found')
    media = 'image/png' if filename.endswith('.png') else 'image/jpeg'
    return Response(content=raw, media_type=media)


# ------------------------------ R3: Config v2 ------------------------------

@runtime_v2_app.get('/api/v2/config/{name}/status')
async def config_v2_status(name: str):
    path = _validate_config_name(name)
    return ConfigV2Store(path).status()


@runtime_v2_app.post('/api/v2/config/{name}/migrate')
async def config_v2_migrate(name: str):
    if not features.enabled('CONFIG_V2_API', default=True):
        raise HTTPException(status_code=403, detail='Config v2 migration API disabled')
    path = _validate_config_name(name)
    try:
        backup = ConfigV2Store(path).migrate()
    except ConfigStateError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        'migrated': backup is not None,
        'backup': str(backup) if backup is not None else None,
        'status': ConfigV2Store(path).status(),
    }


@runtime_v2_app.post('/api/v2/config/{name}/downgrade')
async def config_v2_downgrade(name: str):
    path = _validate_config_name(name)
    try:
        ConfigV2Store(path).downgrade()
    except ConfigStateError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {'downgraded': True, 'status': ConfigV2Store(path).status()}


@runtime_v2_app.get('/api/v2/config/{name}/export')
async def config_v2_export(name: str, include_runtime: bool = False):
    path = _validate_config_name(name)
    if not path.exists():
        raise HTTPException(status_code=404, detail='Configuration not found')
    try:
        data = ConfigV2Store(path).export_portable(include_runtime=include_runtime)
    except ConfigStateError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {'name': name, 'include_runtime': include_runtime, 'data': data}


# --------------------------- R4: Event Bus & Snapshot ---------------------------

@runtime_v2_app.get('/api/v2/runtime/snapshot')
async def runtime_snapshot():
    return {
        'epoch': server_event_bus.epoch,
        'seq': server_event_bus.current_seq,
        **_build_runtime_snapshot(),
    }


@runtime_v2_app.websocket('/ws/v2/events')
async def ws_v2_events(
    websocket: WebSocket,
    last_epoch: str | None = Query(default=None),
    last_seq: int | None = Query(default=None),
):
    await websocket.accept()
    sub_id, queue, handshake = server_event_bus.subscribe(
        last_epoch=last_epoch,
        last_seq=last_seq,
        snapshot_builder=_build_runtime_snapshot,
    )

    async def sender():
        try:
            await websocket.send_text(json.dumps(handshake, ensure_ascii=False))
            while True:
                item = await queue.get()
                if isinstance(item, EventEnvelope):
                    payload = {'type': 'event', **item.to_dict()}
                else:
                    payload = item
                await websocket.send_text(json.dumps(payload, ensure_ascii=False))
        except (WebSocketDisconnect, RuntimeError, Exception):
            return

    async def receiver():
        from module.server.main_manager import mm
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                msg_type = msg.get('type')
                if msg_type == 'ping':
                    await websocket.send_text(json.dumps({
                        'type': 'pong',
                        'ts': time.time(),
                        'epoch': server_event_bus.epoch,
                        'seq': server_event_bus.current_seq,
                    }))
                elif msg_type == 'command':
                    instance = str(msg.get('instance') or '')
                    action = str(msg.get('action') or '')
                    proc = mm.script_process.get(instance)
                    if proc is None:
                        continue
                    if action == 'start':
                        await proc.start()
                    elif action == 'stop':
                        await proc.stop()
                    elif action == 'get_state':
                        server_event_bus.publish(instance, 'state.changed', {'state': int(proc.state)})
        except WebSocketDisconnect:
            return

    send_task = asyncio.create_task(sender())
    recv_task = asyncio.create_task(receiver())
    try:
        done, pending = await asyncio.wait(
            {send_task, recv_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*done, *pending, return_exceptions=True)
    except WebSocketDisconnect:
        pass
    finally:
        server_event_bus.unsubscribe(sub_id)


# --------------------- R4: On-Demand Binary Live Stream ---------------------

def stream_subscriber_count(instance: str) -> int:
    return _stream_subscribers.get(instance, 0)


def _read_latest_frame_bytes(instance: str) -> bytes | None:
    """Read latest live monitor image without forcing background encoding when idle."""
    candidates = (
        Path.cwd() / 'log' / 'live' / f'{instance}.jpg',
        Path.cwd() / 'log' / 'live' / f'{instance}.png',
    )
    for path in candidates:
        if path.exists():
            try:
                return path.read_bytes()
            except OSError:
                return None
    return None


@runtime_v2_app.websocket('/ws/v2/stream/{instance}')
async def ws_v2_stream(
    websocket: WebSocket,
    instance: str,
    fps: int = Query(default=5, ge=1, le=10),
    quality: int = Query(default=75, ge=30, le=95),
):
    if not _SAFE_CONFIG_NAME.fullmatch(instance or ''):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    _stream_subscribers[instance] = _stream_subscribers.get(instance, 0) + 1
    interval = 1.0 / max(1, min(10, int(fps)))
    last_digest: bytes | None = None
    try:
        await websocket.send_text(json.dumps({
            'type': 'stream_ready',
            'instance': instance,
            'fps': fps,
            'quality': quality,
        }))
        while True:
            frame = _read_latest_frame_bytes(instance)
            if frame:
                digest = hashlib.blake2b(frame, digest_size=16).digest()
                if digest != last_digest:
                    last_digest = digest
                    await websocket.send_bytes(frame)
                else:
                    await websocket.send_text(json.dumps({
                        'type': 'heartbeat',
                        'unchanged': True,
                        'ts': time.time(),
                    }))
            else:
                await websocket.send_text(json.dumps({
                    'type': 'heartbeat',
                    'missing': True,
                    'ts': time.time(),
                }))
            try:
                # Allow client ping/control frames while pacing to target FPS.
                ctrl = await asyncio.wait_for(websocket.receive_text(), timeout=interval)
                if ctrl == 'close':
                    break
            except asyncio.TimeoutError:
                pass
    except WebSocketDisconnect:
        pass
    finally:
        remaining = _stream_subscribers.get(instance, 1) - 1
        if remaining <= 0:
            _stream_subscribers.pop(instance, None)
        else:
            _stream_subscribers[instance] = remaining


class RemoteInputRequest(BaseModel):
    action: str  # 'tap' | 'swipe'
    x: int
    y: int
    x2: int | None = None
    y2: int | None = None
    duration_ms: int = 200


@runtime_v2_app.post('/api/v2/stream/{instance}/input')
async def stream_remote_input(
    instance: str,
    body: RemoteInputRequest,
    request: Request,
    x_oas_host_token: str | None = Header(default=None),
):
    """Explicit opt-in, loopback + owner-token authenticated, rate-limited remote input."""
    if not features.enabled('REMOTE_INPUT', default=False):
        raise HTTPException(status_code=403, detail='Remote input is disabled (set OAS_RUNTIME_REMOTE_INPUT=1)')
    expected = os.environ.get('OAS_HOST_TOKEN', '')
    if (request.client is None or request.client.host not in {'127.0.0.1', '::1', 'testclient'}
            or not expected or not hmac.compare_digest(expected, x_oas_host_token or '')):
        raise HTTPException(status_code=403, detail='Remote input requires local host owner token')
    _validate_config_name(instance)
    if body.action not in {'tap', 'swipe'}:
        raise HTTPException(status_code=400, detail='Unsupported input action')
    if not (0 <= body.x <= 4096 and 0 <= body.y <= 4096):
        raise HTTPException(status_code=400, detail='Coordinates out of bounds')
    now = time.monotonic()
    last = _remote_input_last_ts.get(instance, 0.0)
    if (now - last) < 0.15:
        raise HTTPException(status_code=429, detail='Remote input rate limit exceeded')
    _remote_input_last_ts[instance] = now
    server_event_bus.publish(instance, 'input.remote', body.model_dump())
    return {'accepted': True, 'instance': instance, 'action': body.action}
