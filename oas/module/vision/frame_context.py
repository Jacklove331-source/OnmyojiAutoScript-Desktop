"""Immutable snapshots and bounded caches, independent of mutable legacy images."""
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
import threading
import time
import uuid
import weakref

import cv2
import numpy as np

_padding = ContextVar('oas_roi_padding', default=0)
_images = {}
_image_lock = threading.RLock()


def set_default_padding(value):
    _padding.set(max(0, int(value)))


def current_padding():
    return _padding.get()


@contextmanager
def roi_padding(value):
    token = _padding.set(max(0, int(value)))
    try:
        yield
    finally:
        _padding.reset(token)


def register_image_padding(image, padding):
    """Metadata belongs to an image, not whichever device captured most recently."""
    key = id(image)
    def remove(reference):
        with _image_lock:
            item = _images.get(key)
            if item is not None and item[0] is reference:
                _images.pop(key, None)
    reference = weakref.ref(image, remove)
    with _image_lock:
        _images[key] = reference, max(0, int(padding))


def padding_for_image(image):
    visited = set()
    while isinstance(image, np.ndarray) and id(image) not in visited:
        visited.add(id(image))
        with _image_lock:
            item = _images.get(id(image))
            if item is not None and item[0]() is image:
                return item[1]
        image = image.base
    return current_padding()


def freeze(value):
    if isinstance(value, np.ndarray):
        return ('array', value.shape, str(value.dtype), freeze(value.tolist()))
    if isinstance(value, dict):
        return tuple(sorted((key, freeze(item)) for key, item in value.items()))
    if isinstance(value, (tuple, list)):
        return tuple(freeze(item) for item in value)
    return value


class FrameContext:
    def __init__(self, image, pad_px=0, cache_limit=256):
        if (not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 3
                or image.shape[2] != 3 or not image.shape[0] or not image.shape[1]):
            raise ValueError('FrameContext requires an RGB uint8 array')
        self.frame_id = uuid.uuid4().hex
        self.ts = time.time()
        self.pad_px = max(0, int(pad_px))
        self._source = weakref.ref(image)
        self.rgb = np.array(image, copy=True, order='C')
        self.rgb.setflags(write=False)
        register_image_padding(self.rgb, self.pad_px)
        self._gray = None
        self.cache_limit = max(1, int(cache_limit))
        self.template_cache = OrderedDict()
        self.ocr_cache = OrderedDict()
        self.template_hits = 0
        self.ocr_hits = 0

    def belongs_to(self, image):
        return self._source() is image

    @property
    def gray(self):
        if self._gray is None:
            self._gray = cv2.cvtColor(self.rgb, cv2.COLOR_RGB2GRAY)
            self._gray.setflags(write=False)
        return self._gray

    def _put(self, cache, key, value):
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > self.cache_limit:
            cache.popitem(last=False)

    def match_rule(self, rule, function, args, kwargs):
        template = rule.image  # Finish lazy size normalization before constructing the key.
        key = (id(rule), id(template), function.__name__, rule.method, rule.threshold,
               tuple(rule.roi_back), freeze(args), freeze(kwargs))
        if key in self.template_cache and not rule.debug_mode:
            self.template_hits += 1
            value, score, scale, front, _owner, _template = self.template_cache[key]
            self.template_cache.move_to_end(key)
            rule.last_score, rule.last_scale = score, scale
            if value:
                rule.roi_front[:] = front
            return value
        with roi_padding(self.pad_px):
            value = bool(function(rule, self.rgb, *args, **kwargs))
        self._put(self.template_cache, key, (value, rule.last_score, rule.last_scale, tuple(rule.roi_front), rule, template))
        return value

    def ocr_rule(self, rule, function, args, kwargs):
        key = (id(rule), tuple(rule.roi), str(rule.mode), str(rule.method), rule.keyword,
               rule.score, rule.min_score, freeze(args), freeze(kwargs))
        if key in self.ocr_cache:
            self.ocr_hits += 1
            result, state, _owner = self.ocr_cache[key]
            self.ocr_cache.move_to_end(key)
            for name, value in state.items():
                setattr(rule, name, deepcopy(value))
            return deepcopy(result)
        result = function(rule, self.rgb, *args, **kwargs)
        state = {name: deepcopy(rule.__dict__[name]) for name in ('area', 'ocr_result', 'ocr_results', 'last_score')
                 if name in rule.__dict__}
        if str(getattr(rule.mode, 'name', rule.mode)) == 'FULL' and result == (0, 0, 0, 0):
            state.pop('area', None)  # A miss must leave the caller's current click area unchanged.
        self._put(self.ocr_cache, key, (deepcopy(result), state, rule))
        return result


def frame_match(function):
    @wraps(function)
    def wrapped(rule, image, *args, **kwargs):
        if isinstance(image, FrameContext):
            return image.match_rule(rule, function, args, kwargs)
        with roi_padding(padding_for_image(image)):
            return function(rule, image, *args, **kwargs)
    wrapped.supports_frame_context = True
    return wrapped


def frame_ocr(function):
    @wraps(function)
    def wrapped(rule, image, *args, **kwargs):
        if isinstance(image, FrameContext):
            return image.ocr_rule(rule, function, args, kwargs)
        return function(rule, image, *args, **kwargs)
    wrapped.supports_frame_context = True
    return wrapped
