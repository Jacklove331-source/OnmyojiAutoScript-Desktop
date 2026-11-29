"""Bounded on-disk diagnostic bundle writer/reader for L3 recovery & UI inspection."""
from __future__ import annotations

from collections import deque
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import threading
import time
import uuid
from typing import Any

import cv2
import numpy as np

from module.logger import logger

_SAFE_ID = re.compile(r'^[A-Za-z0-9_.-]{1,128}$')


class FrameRingBuffer:
    """In-memory bounded ring buffer of the latest N frames (zero disk I/O until dump)."""

    def __init__(self, maxlen: int = 3):
        self._buf: deque[tuple[float, np.ndarray]] = deque(maxlen=max(1, int(maxlen)))
        self._lock = threading.Lock()

    def push(self, frame: np.ndarray | None) -> None:
        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            return
        with self._lock:
            self._buf.append((time.time(), frame.copy()))

    def snapshot(self) -> list[tuple[float, np.ndarray]]:
        with self._lock:
            return [(ts, arr.copy()) for ts, arr in self._buf]

    def clear(self) -> None:
        with self._lock:
            self._buf.clear()


class DiagnosticStore:
    """Manages bounded diagnostic bundles under `<root>/log/diagnostics`."""

    def __init__(self, root: str | Path = 'log/diagnostics', max_bundles: int = 50):
        self.root = Path(root)
        self.max_bundles = max(5, int(max_bundles))
        self._lock = threading.Lock()

    def save_bundle(
        self,
        *,
        instance: str,
        task: str,
        level: str,
        reason: str,
        frames: list[tuple[float, np.ndarray]] | None = None,
        actions: list[str] | None = None,
        device_state: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        safe_inst = re.sub(r'[^A-Za-z0-9_-]+', '_', str(instance or 'unknown'))[:40]
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        bundle_id = f'{safe_inst}_{stamp}_{uuid.uuid4().hex[:6]}'
        bundle_dir = self.root / bundle_id

        with self._lock:
            bundle_dir.mkdir(parents=True, exist_ok=True)
            saved_frames: list[dict[str, Any]] = []
            for idx, item in enumerate((frames or [])[-3:]):
                ts, arr = item
                fname = f'frame_{idx}.jpg'
                fpath = bundle_dir / fname
                try:
                    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR) if arr.ndim == 3 and arr.shape[2] == 3 else arr
                    ok, encoded = cv2.imencode('.jpg', bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                    if ok:
                        fpath.write_bytes(encoded.tobytes())
                        saved_frames.append({
                            'file': fname,
                            'ts': float(ts),
                            'shape': list(arr.shape),
                            'bytes': len(encoded),
                        })
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f'[Diagnostics] failed to encode frame {idx}: {exc}')

            manifest = {
                'bundle_id': bundle_id,
                'created_at': time.time(),
                'created_iso': datetime.now().isoformat(timespec='seconds'),
                'instance': str(instance),
                'task': str(task),
                'level': str(level),
                'reason': str(reason)[:512],
                'frames': saved_frames,
                'actions': [str(a)[:200] for a in (actions or [])[-20:]],
                'device_state': dict(device_state or {}),
                'extra': dict(extra or {}),
            }
            (bundle_dir / 'manifest.json').write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2, default=str),
                encoding='utf-8',
            )
            self._prune_locked()
            return manifest

    def _prune_locked(self) -> None:
        if not self.root.exists():
            return
        dirs = [p for p in self.root.iterdir() if p.is_dir()]
        if len(dirs) <= self.max_bundles:
            return
        dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in dirs[self.max_bundles:]:
            shutil.rmtree(stale, ignore_errors=True)

    def list_bundles(self, instance: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        limit = max(1, min(100, int(limit)))
        if not self.root.exists():
            return []
        items: list[dict[str, Any]] = []
        dirs = sorted(
            (p for p in self.root.iterdir() if p.is_dir()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for d in dirs:
            manifest_path = d / 'manifest.json'
            if not manifest_path.exists():
                continue
            try:
                data = json.loads(manifest_path.read_text(encoding='utf-8'))
            except Exception:  # noqa: BLE001
                continue
            if instance and data.get('instance') != instance:
                continue
            items.append(data)
            if len(items) >= limit:
                break
        return items

    def get_bundle(self, bundle_id: str) -> dict[str, Any] | None:
        if not _SAFE_ID.fullmatch(bundle_id or ''):
            return None
        manifest_path = (self.root / bundle_id / 'manifest.json').resolve()
        if not str(manifest_path).startswith(str(self.root.resolve())) or not manifest_path.exists():
            return None
        try:
            return json.loads(manifest_path.read_text(encoding='utf-8'))
        except Exception:  # noqa: BLE001
            return None

    def get_frame_bytes(self, bundle_id: str, filename: str) -> bytes | None:
        if not _SAFE_ID.fullmatch(bundle_id or '') or not _SAFE_ID.fullmatch(filename or ''):
            return None
        if not filename.endswith(('.jpg', '.jpeg', '.png')):
            return None
        fpath = (self.root / bundle_id / filename).resolve()
        if not str(fpath).startswith(str(self.root.resolve())) or not fpath.exists():
            return None
        return fpath.read_bytes()
