"""Versioned static/runtime storage with a recoverable two-file commit.

This is an explicit migration API, not yet wired into the legacy ConfigModel.
All operations use the same per-config lock as JsonConfigStore. A journal is
needed only when both static and runtime documents change; dynamic-only updates
do not rewrite the large static configuration.
"""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from module.config.store import JsonConfigStore


class ConfigStateError(ValueError):
    pass


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def _split(logical):
    static = deepcopy(logical)
    fields = {}
    if 'running_task' in static:
        fields['running_task'] = static.pop('running_task')
    for task, data in static.items():
        if not isinstance(data, dict) or not isinstance(data.get('scheduler'), dict):
            continue
        if '.' in task:
            raise ConfigStateError('Task names containing a dot cannot be migrated')
        for name in ('next_run', 'failure_count', 'last_duration'):
            if name in data['scheduler']:
                fields[f'{task}.scheduler.{name}'] = data['scheduler'].pop(name)
    return static, fields


def _join(static, state):
    if (state.get('schema_version') != 1 or
            state.get('state_id') != static.get('_runtime_state_id') or
            not isinstance(state.get('fields'), dict)):
        raise ConfigStateError('Runtime state does not match this configuration')
    logical = deepcopy(static)
    for key, value in state['fields'].items():
        path = key.split('.')
        if path == ['running_task']:
            logical['running_task'] = value
        elif (len(path) == 3 and path[1] == 'scheduler' and
              path[2] in {'next_run', 'failure_count', 'last_duration'}):
            task = logical.get(path[0])
            if not isinstance(task, dict) or not isinstance(task.get('scheduler'), dict):
                raise ConfigStateError('Runtime state refers to a missing task')
            task['scheduler'][path[2]] = value
        else:
            raise ConfigStateError('Unexpected runtime state field')
    return logical


class ConfigV2Store(JsonConfigStore):
    def __init__(self, path, timeout=15):
        super().__init__(path, timeout)
        self.journal = JsonConfigStore(self.path.parent / 'runtime_state' / 'transactions' / f'{self.path.name}.json')

    def _state_store(self, static):
        identity = static.get('_runtime_state_id')
        if not isinstance(identity, str) or not re.fullmatch(r'[0-9a-f]{32}', identity):
            raise ConfigStateError('Invalid runtime state identity')
        return JsonConfigStore(self.path.parent / 'runtime_state' / f'{identity}.json')

    @staticmethod
    def _atomic_write(store, value):
        store.path.parent.mkdir(parents=True, exist_ok=True)
        store._write(value)

    def _recover(self):
        if not self.journal.path.exists():
            return
        intent = self.journal._read()
        static = super()._read()
        after = intent.get('static')
        state = intent.get('state')
        if not isinstance(after, dict) or not isinstance(state, dict):
            raise ConfigStateError('Invalid configuration transaction journal')
        if _digest(static) not in {intent.get('before_hash'), _digest(after)}:
            raise ConfigStateError('Config changed outside an unfinished transaction; restore or resolve explicitly')
        if after.get('schema_version') != 2:
            raise ConfigStateError('Invalid journal schema version')
        _join(after, state)  # Validate all fields before writing anything.
        self._atomic_write(self._state_store(after), state)
        if static != after:
            super()._write(after)
        self.journal.path.unlink()

    def _read(self):
        self._recover()
        static = super()._read()
        version = static.get('schema_version', 1)
        if type(version) is not int or version not in {1, 2}:
            raise ConfigStateError(f'Unsupported configuration schema: {version!r}')
        if version == 1:
            return static
        state_store = self._state_store(static)
        if not state_store.path.exists():
            raise ConfigStateError('Runtime state is missing; refusing to reset the schedule')
        return _join(static, state_store._read())

    def _write(self, logical):
        before = super()._read()
        if before.get('schema_version', 1) == 1:
            if logical.get('schema_version', 1) != 1:
                raise ConfigStateError('Use migrate() to upgrade a configuration')
            return super()._write(logical)
        if before.get('schema_version') != 2:
            raise ConfigStateError('Unsupported configuration schema')
        logical = deepcopy(logical)
        logical['schema_version'] = 2
        logical['_runtime_state_id'] = before['_runtime_state_id']
        self._commit(before, logical)

    def _commit(self, before, logical):
        static, fields = _split(logical)
        state = {'schema_version': 1, 'state_id': static['_runtime_state_id'], 'fields': fields}
        _join(static, state)
        state_store = self._state_store(static)
        old_state = state_store._read() if state_store.path.exists() else None
        static_changed = static != before
        state_changed = state != old_state
        if not static_changed and not state_changed:
            return
        if static_changed and state_changed:
            self._atomic_write(self.journal, {
                'before_hash': _digest(before), 'static': static, 'state': state})
        if state_changed:
            self._atomic_write(state_store, state)
        if static_changed:
            super()._write(static)
        if self.journal.path.exists():
            self.journal.path.unlink()

    def migrate(self, validator=None):
        """Back up exact original bytes, validate, then migrate; return backup path.

        Ordinary exceptions restore the original configuration before escaping.
        Process death leaves a durable intent that the next locked read finishes.
        A conflicting external edit is never silently overwritten by recovery.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            logical = self._read()
            if logical.get('schema_version', 1) == 2:
                return None
            if not self.path.exists():
                raise ConfigStateError('Cannot migrate a missing configuration')
            if validator is not None:
                validator(deepcopy(logical))
            original = self.path.read_bytes()
            backup = self.path.parent / 'backups' / (
                f'{self.path.stem}_{datetime.now():%Y%m%d_%H%M%S_%f}_{uuid.uuid4().hex[:8]}.json.bak')
            backup.parent.mkdir(parents=True, exist_ok=True)
            with backup.open('xb') as stream:
                stream.write(original)
                stream.flush()
                os.fsync(stream.fileno())
            upgraded = deepcopy(logical)
            upgraded['schema_version'] = 2
            upgraded['_runtime_state_id'] = uuid.uuid4().hex
            try:
                static, fields = _split(upgraded)
                if validator is not None:
                    validator(_join(static, {'schema_version': 1,
                        'state_id': static['_runtime_state_id'], 'fields': fields}))
                self._commit(logical, upgraded)
            except Exception:
                # The backup remains available even if restoring fails (disk/ACL failure).
                if super()._read() != logical:
                    super()._write(logical)
                self.journal.path.unlink(missing_ok=True)
                self._state_store(upgraded).path.unlink(missing_ok=True)
                raise
            return backup

    def downgrade(self):
        """Export current logical values back to the legacy single-file format."""
        with self.lock:
            logical = self._read()
            logical.pop('_runtime_state_id', None)
            logical.pop('schema_version', None)
            # Keep the detached state file for diagnostics; it is no longer authoritative.
            super()._write(logical)
            return deepcopy(logical)

    def status(self) -> dict:
        """Inspect current on-disk storage state without mutating anything."""
        with self.lock:
            if not self.path.exists():
                return {
                    'exists': False,
                    'schema_version': 0,
                    'has_runtime_state': False,
                    'pending_journal': self.journal.path.exists(),
                    'backup_count': 0,
                }
            static = super()._read()
            version = static.get('schema_version', 1)
            has_state = False
            if version == 2:
                try:
                    has_state = self._state_store(static).path.exists()
                except ConfigStateError:
                    has_state = False
            backups_dir = self.path.parent / 'backups'
            backup_count = len(list(backups_dir.glob(f'{self.path.stem}_*.json.bak'))) if backups_dir.exists() else 0
            return {
                'exists': True,
                'schema_version': version,
                'has_runtime_state': has_state,
                'pending_journal': self.journal.path.exists(),
                'backup_count': backup_count,
            }

    def export_portable(self, include_runtime: bool = False) -> dict:
        """Export a portable JSON dict stripped of internal v2 state pointers."""
        with self.lock:
            logical = self._read()
            logical.pop('_runtime_state_id', None)
            logical.pop('schema_version', None)
            if not include_runtime:
                logical, _ = _split(logical)
            return deepcopy(logical)


def copy_config(src_path, dst_path, *, keep_v2: bool = False) -> bool:
    """Copy a config logically; never duplicate a v2 `_runtime_state_id` pointer."""
    src_store = ConfigV2Store(src_path)
    dst_store = ConfigV2Store(dst_path)
    if src_store.path.resolve() == dst_store.path.resolve():
        raise ConfigStateError('Source and destination config paths are identical')
    first, second = sorted((src_store, dst_store), key=lambda s: str(s.path.resolve()))
    src_store.path.parent.mkdir(parents=True, exist_ok=True)
    dst_store.path.parent.mkdir(parents=True, exist_ok=True)
    with first.lock, second.lock:
        if not src_store.path.exists() or dst_store.path.exists():
            return False
        logical = src_store._read()
        was_v2 = logical.get('schema_version', 1) == 2
        logical.pop('_runtime_state_id', None)
        logical.pop('schema_version', None)
        if keep_v2 and was_v2:
            upgraded = deepcopy(logical)
            upgraded['schema_version'] = 2
            upgraded['_runtime_state_id'] = uuid.uuid4().hex
            dst_store._commit({}, upgraded)
        else:
            JsonConfigStore._write(dst_store, logical)
        return True


def rename_config(old_path, new_path) -> bool:
    """Rename a config under both locks after recovering any pending journal."""
    old_store = ConfigV2Store(old_path)
    new_store = ConfigV2Store(new_path)
    if old_store.path.resolve() == new_store.path.resolve():
        return False
    first, second = sorted((old_store, new_store), key=lambda s: str(s.path.resolve()))
    old_store.path.parent.mkdir(parents=True, exist_ok=True)
    new_store.path.parent.mkdir(parents=True, exist_ok=True)
    with first.lock, second.lock:
        if not old_store.path.exists() or new_store.path.exists():
            return False
        # Finish any interrupted two-file commit before renaming; UUID state file stays valid.
        old_store._recover()
        os.replace(old_store.path, new_store.path)
        old_store.journal.path.unlink(missing_ok=True)
        return True


def delete_config(path) -> bool:
    """Delete a config and its detached v2 runtime state & transaction journal."""
    store = ConfigV2Store(path)
    with store.lock:
        if not store.path.exists():
            return False
        state_path = None
        try:
            store._recover()
            static = JsonConfigStore._read(store)
            if static.get('schema_version') == 2:
                state_path = store._state_store(static).path
        except Exception:  # noqa: BLE001
            state_path = None
        store.path.unlink(missing_ok=True)
        store.journal.path.unlink(missing_ok=True)
        if state_path is not None:
            state_path.unlink(missing_ok=True)
        return True
