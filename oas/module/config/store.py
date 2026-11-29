"""Locked read/modify/write transactions, preserving unrelated concurrent edits."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile

from filelock import FileLock

_MISSING = object()


def changed_leaves(before, after, path=()):
    if isinstance(before, dict) and isinstance(after, dict):
        for key in before.keys() | after.keys():
            if key not in after:
                yield path + (key,), _MISSING
            elif key not in before:
                yield path + (key,), deepcopy(after[key])
            else:
                yield from changed_leaves(before[key], after[key], path + (key,))
    elif before != after:
        yield path, deepcopy(after)


def apply_changes(target, changes):
    for path, value in changes:
        if not path:
            target = deepcopy(value)
            continue
        node = target
        for key in path[:-1]:
            if not isinstance(node.get(key), dict):
                node[key] = {}
            node = node[key]
        if value is _MISSING:
            node.pop(path[-1], None)
        else:
            node[path[-1]] = deepcopy(value)
    return target


class JsonConfigStore:
    def __init__(self, path, timeout=15):
        self.path = Path(path)
        # Same lock name as legacy read_file/write_file, across all processes.
        self.lock = FileLock(str(self.path) + '.lock', timeout=timeout)

    def _read(self):
        if not self.path.exists():
            return {}
        with self.path.open(encoding='utf-8') as stream:
            result = json.load(stream)
        if not isinstance(result, dict):
            raise ValueError('Configuration root must be a JSON object')
        return result

    def read(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            return self._read()

    def _write(self, value):
        # Serialize before creating a temp file, and leave the last good JSON intact on failure.
        payload = json.dumps(value, ensure_ascii=False, indent=2, default=str)
        fd, temporary = tempfile.mkstemp(prefix=self.path.name + '.', suffix='.tmp', dir=self.path.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def transaction(self, update):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            current = self._read()
            result = update(deepcopy(current))
            if not isinstance(result, dict):
                raise ValueError('Configuration transaction must return an object')
            self._write(result)
            return deepcopy(result)

    def replace(self, data):
        return self.transaction(lambda _: data)

    def merge_changes(self, baseline, current):
        changes = list(changed_leaves(baseline, current))
        if not changes and self.path.exists():
            return self.read()
        return self.transaction(lambda disk: apply_changes(disk, changes) if self.path.exists() else current)
