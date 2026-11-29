"""Bounded precompiled template pyramid; RGB semantics remain unchanged."""
from collections import OrderedDict
import threading

import cv2


class TemplateCache:
    def __init__(self, max_bytes=32 * 1024 * 1024, max_entries=128):
        self.max_bytes = max_bytes
        self.max_entries = max_entries
        self.entries = OrderedDict()
        self.bytes = 0
        self.lock = threading.RLock()

    def get(self, image, scale=1.0, gray=False):
        key = (id(image), image.shape, float(scale), bool(gray))
        with self.lock:
            if key in self.entries:
                self.entries.move_to_end(key)
                return self.entries[key][1]
            result = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY) if gray else image
            if scale != 1.0:
                result = cv2.resize(result, (int(image.shape[1] * scale), int(image.shape[0] * scale)))
            if result is not image:
                result.setflags(write=False)
            # Keep the source alive so an object id cannot be reused underneath a cached template.
            size = image.nbytes + (result.nbytes if result is not image else 0)
            if size > self.max_bytes:
                return result
            self.entries[key] = (image, result, size)
            self.bytes += size
            while self.bytes > self.max_bytes or len(self.entries) > self.max_entries:
                _, item = self.entries.popitem(last=False)
                self.bytes -= item[2]
            return result

    def clear(self):
        with self.lock:
            self.entries.clear()
            self.bytes = 0


TEMPLATES = TemplateCache()
