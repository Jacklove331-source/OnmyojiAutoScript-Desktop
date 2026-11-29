"""Local authenticated JSON control plus explicitly owned shared image buffers.

Only the image's creator unlinks a buffer. The inference process closes its
mapping and never deserializes Python objects received over the network.
"""
from contextlib import ExitStack, contextmanager
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import multiprocessing as mp
from multiprocessing import shared_memory
import os
from pathlib import Path
import re
import secrets
import threading
import urllib.error
import urllib.request
import uuid

import numpy as np

from module.config.store import JsonConfigStore
from module.runtime.cancel_token import checkpoint

MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_REQUEST_BYTES = 32 * 1024 * 1024
MAX_CONTROL_BYTES = 16384


class InferenceError(RuntimeError):
    pass


def create_ocr_model():
    from module.ocr.ppocr import LocalTextSystem
    return LocalTextSystem()


def _monitor_parent():
    parent = mp.parent_process()
    if parent is None:
        return
    def watch():
        while parent.is_alive():
            threading.Event().wait(0.5)
        # This process owns only inference resources, never an emulator or game.
        os._exit(1)
    threading.Thread(target=watch, daemon=True, name='inference-parent-watch').start()


def _dimensions(metadata):
    if not isinstance(metadata, dict):
        raise ValueError('Invalid image descriptor')
    shape = metadata.get('shape')
    if (metadata.get('dtype') != 'uint8' or not isinstance(shape, list)
            or len(shape) not in (2, 3) or any(type(v) is not int or v < 1 for v in shape)
            or (len(shape) == 3 and shape[2] not in (1, 3, 4))):
        raise ValueError('Invalid image shape or dtype')
    count = math.prod(shape)
    if count > MAX_IMAGE_BYTES or metadata.get('nbytes') != count:
        raise ValueError('Image exceeds the bounded buffer size')
    if not re.fullmatch(r'oas2_[0-9a-f]{32}', str(metadata.get('name', ''))):
        raise ValueError('Invalid owned buffer name')
    return tuple(shape), count


@contextmanager
def _mapped_image(metadata):
    shape, count = _dimensions(metadata)
    segment = shared_memory.SharedMemory(name=metadata['name'], create=False)
    image = None
    try:
        if segment.size < count or segment.size > MAX_IMAGE_BYTES:
            raise ValueError('Shared buffer size does not match the descriptor')
        image = np.ndarray(shape, dtype=np.uint8, buffer=segment.buf)
        image.setflags(write=False)
        yield image
    finally:
        del image
        segment.close()  # The client remains the sole unlink owner.


def _score(value):
    value = float(value)
    return value if math.isfinite(value) else 0.0


class InferenceService:
    def __init__(self, model):
        self.model = model
        self.lock = threading.RLock()
        self.calls = 0

    def infer(self, operation, images, options):
        # Existing vertical OCR temporarily replaces a recognizer. Protect the
        # whole inference, including restore; ORT still parallelizes operators.
        with self.lock:
            self.calls += 1
            if not isinstance(options, dict) or ('vertical' in options and type(options['vertical']) is not bool):
                raise ValueError('Invalid inference options')
            if operation == 'ocr_lines':
                return [[str(text), _score(score)] for text, score in self.model.ocr_lines(images)]
            if len(images) != 1:
                raise ValueError('This operation requires one image')
            image = images[0]
            if operation == 'ocr_single_line':
                text, score = self.model.ocr_single_line(image)
                return [str(text), _score(score)]
            if operation != 'detect_and_ocr':
                raise ValueError('Unknown inference operation')
            allowed = {name: options[name] for name in ('drop_score', 'unclip_ratio', 'box_thresh')
                       if name in options and options[name] is not None}
            for value in allowed.values():
                if type(value) not in (int, float) or not math.isfinite(value):
                    raise ValueError('Invalid OCR threshold')
            original = None
            if options.get('vertical', False):
                original = self.model.text_recognizer
                def vertical(crops):
                    return original([np.rot90(crop) if crop.shape[0] / crop.shape[1] >= 1.5 else crop
                                     for crop in crops])
                self.model.text_recognizer = vertical
            try:
                results = self.model.detect_and_ocr(image, **allowed)
            finally:
                if original is not None:
                    self.model.text_recognizer = original
            return [{'box': np.asarray(item.box).tolist(), 'ocr_text': str(item.ocr_text), 'score': _score(item.score)}
                    for item in results]


def _serve_pool(token, epoch, stop_event, ready, model_factory):
    _monitor_parent()
    server = None
    try:
        service = InferenceService(model_factory())
        slots = threading.BoundedSemaphore(8)

        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(2)

            def log_message(self, *args):
                pass

            def reply(self, status, payload):
                body = json.dumps(payload, allow_nan=False, ensure_ascii=False).encode('utf-8')
                try:
                    self.send_response(status)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.send_header('Cache-Control', 'no-store')
                    self.end_headers()
                    self.wfile.write(body)
                except (OSError, BrokenPipeError):
                    pass

            def authenticate(self):
                if not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + token):
                    self.reply(403, {'error': 'OWNER_TOKEN_REQUIRED'})
                    return False
                return True

            def do_GET(self):
                if not self.authenticate():
                    return
                if self.path != '/health':
                    self.reply(404, {'error': 'NOT_FOUND'})
                    return
                self.reply(200, {'service': 'OAS.Inference', 'epoch': epoch, 'pid': os.getpid(), 'calls': service.calls})

            def do_POST(self):
                if not self.authenticate():
                    return
                if self.path != '/infer':
                    self.reply(404, {'error': 'NOT_FOUND'})
                    return
                if not slots.acquire(blocking=False):
                    self.reply(429, {'error': 'INFERENCE_BUSY'})
                    return
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                    if length < 1 or length > MAX_CONTROL_BYTES:
                        raise ValueError('Invalid control message size')
                    payload = json.loads(self.rfile.read(length))
                    if not isinstance(payload, dict):
                        raise ValueError('Invalid control message')
                    descriptors = payload.get('images')
                    if not isinstance(descriptors, list) or not 1 <= len(descriptors) <= 32:
                        raise ValueError('Invalid image list')
                    if sum(_dimensions(item)[1] for item in descriptors) > MAX_REQUEST_BYTES:
                        raise ValueError('Request exceeds the memory budget')
                    with ExitStack() as stack:
                        images = [stack.enter_context(_mapped_image(item)) for item in descriptors]
                        try:
                            result = service.infer(payload.get('operation'), images, payload.get('options') or {})
                        finally:
                            images.clear()
                    self.reply(200, {'epoch': epoch, 'result': result})
                except (ValueError, KeyError, TypeError, FileNotFoundError) as error:
                    self.reply(400, {'error': 'INVALID_REQUEST', 'reason': str(error)})
                except Exception as error:
                    self.reply(500, {'error': 'INFERENCE_FAILED', 'reason': type(error).__name__})
                finally:
                    slots.release()

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.daemon_threads = True
        ready.send_bytes(json.dumps({'port': server.server_port, 'epoch': epoch,
                                    'engine': str(getattr(service.model, 'recognition_engine', type(service.model).__name__))}).encode())
        ready.close()

        def stop():
            stop_event.wait()
            server.shutdown()
        threading.Thread(target=stop, daemon=True, name='inference-stop').start()
        server.serve_forever(poll_interval=0.1)
    except BaseException as error:
        try:
            ready.send_bytes(json.dumps({'error': type(error).__name__}).encode())
        except (OSError, ValueError):
            pass
        raise
    finally:
        if server is not None:
            server.server_close()
        ready.close()


class SharedInferencePool:
    def __init__(self, registry, model_factory=create_ocr_model):
        self.registry = Path(registry).resolve()
        self.model_factory = model_factory
        self.process = None
        self.stop_event = None
        self.epoch = None
        self.lifecycle = threading.RLock()

    def start(self, timeout=40):
        with self.lifecycle:
            return self._start(timeout)

    def _start(self, timeout):
        if self.process is not None and self.process.is_alive():
            return SharedModelProxy(self.registry)
        if self.process is not None:
            self.stop(timeout=0)
        if self.registry.exists():
            try:
                SharedModelProxy(self.registry, timeout=0.5).health()
            except InferenceError:
                pass
            else:
                raise InferenceError('The inference registry belongs to another live owner')
        if mp.current_process().daemon:
            raise InferenceError('A daemon worker cannot own an inference pool; start the backend first')
        token, epoch = secrets.token_urlsafe(32), uuid.uuid4().hex
        receiver, sender = mp.Pipe(duplex=False)
        self.stop_event = mp.Event()
        process = mp.Process(target=_serve_pool, args=(token, epoch, self.stop_event, sender, self.model_factory),
                             name='oas_inference_pool', daemon=True)
        try:
            process.start()
        except BaseException:
            receiver.close()
            sender.close()
            process.close()
            raise
        self.process, self.epoch = process, epoch
        sender.close()
        try:
            if not receiver.poll(timeout):
                raise InferenceError('Shared inference startup timed out')
            address = json.loads(receiver.recv_bytes(MAX_CONTROL_BYTES))
            if 'error' in address:
                raise InferenceError('Shared inference initialization failed: ' + address['error'])
            JsonConfigStore(self.registry).replace({'port': address['port'], 'epoch': epoch, 'token': token,
                                                     'engine': address.get('engine', 'Shared OCR'),
                                                     'owner_pid': os.getpid(), 'pid': process.pid})
            os.environ['OAS_OCR_POOL_REGISTRY'] = str(self.registry)
            return SharedModelProxy(self.registry)
        except BaseException:
            self.stop()
            raise
        finally:
            receiver.close()

    def stop(self, timeout=5):
        with self.lifecycle:
            return self._stop(timeout)

    def _stop(self, timeout):
        process = self.process
        owned_process = process is not None
        removed_owned_descriptor = False
        if process is not None:
            self.stop_event.set()
            process.join(timeout)
            if process.is_alive():
                process.terminate()
                process.join(1)
            if process.is_alive():
                process.kill()
                process.join(1)
            if process.is_alive():
                raise InferenceError('Owned inference process did not exit')
            process.close()
            self.process = None
        if self.registry.exists():
            store = JsonConfigStore(self.registry)
            with store.lock:
                try:
                    value = store._read()
                    if self.epoch is not None and value.get('epoch') == self.epoch:
                        self.registry.unlink(missing_ok=True)
                        removed_owned_descriptor = True
                except (OSError, ValueError):
                    pass
        if ((removed_owned_descriptor or (owned_process and not self.registry.exists()))
                and os.environ.get('OAS_OCR_POOL_REGISTRY') == str(self.registry)):
            os.environ.pop('OAS_OCR_POOL_REGISTRY', None)


class SharedModelProxy:
    is_proxy = True

    def __init__(self, registry, timeout=8):
        self.registry = Path(registry)
        self.timeout = timeout

    @property
    def recognition_engine(self):
        return JsonConfigStore(self.registry).read().get('engine', 'Shared OCR')

    def _request(self, path, payload=None):
        descriptor = JsonConfigStore(self.registry).read()
        port, token, epoch = descriptor.get('port'), descriptor.get('token'), descriptor.get('epoch')
        if type(port) is not int or not 1 <= port <= 65535 or not isinstance(token, str) or not token:
            raise InferenceError('Shared inference descriptor is missing or invalid')
        request = urllib.request.Request('http://127.0.0.1:' + str(port) + path,
                                         data=None if payload is None else json.dumps(payload).encode(),
                                         headers={'Authorization': 'Bearer ' + token,
                                                  'Content-Type': 'application/json'})
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        # Loopback credentials and buffer names must never go to HTTP_PROXY or a redirect target.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        try:
            with opener.open(request, timeout=self.timeout) as response:
                data = response.read(16 * 1024 * 1024 + 1)
                if len(data) > 16 * 1024 * 1024:
                    raise InferenceError('Inference response is too large')
                value = json.loads(data)
        except urllib.error.HTTPError as error:
            code = error.code
            error.close()
            raise InferenceError('Shared inference rejected the request: HTTP ' + str(code)) from error
        except (OSError, ValueError) as error:
            raise InferenceError('Shared inference request failed: ' + type(error).__name__) from error
        if value.get('epoch') != epoch:
            raise InferenceError('Inference process identity changed')
        return value

    def health(self):
        return self._request('/health')

    def _infer(self, operation, images, options=None):
        checkpoint()
        owned = []
        descriptors = []
        try:
            total = 0
            for image in images:
                if len(descriptors) >= 32:
                    raise ValueError('OCR batch has too many images')
                if not isinstance(image, np.ndarray) or image.dtype != np.uint8:
                    raise ValueError('OCR image must be a uint8 ndarray')
                metadata = {'name': 'oas2_' + uuid.uuid4().hex, 'shape': list(image.shape),
                            'dtype': 'uint8', 'nbytes': image.nbytes}
                _dimensions(metadata)
                total += image.nbytes
                if total > MAX_REQUEST_BYTES:
                    raise ValueError('OCR batch exceeds the memory budget')
                segment = shared_memory.SharedMemory(name=metadata['name'], create=True, size=image.nbytes)
                owned.append(segment)
                view = np.ndarray(image.shape, dtype=np.uint8, buffer=segment.buf)
                view[:] = image
                del view
                descriptors.append(metadata)
            result = self._request('/infer', {'operation': operation, 'images': descriptors, 'options': options or {}})['result']
            checkpoint()
            return result
        finally:
            for segment in owned:
                segment.close()
                try:
                    segment.unlink()
                except FileNotFoundError:
                    pass

    def ocr_single_line(self, image):
        text, score = self._infer('ocr_single_line', [image])
        return text, float(score)

    def ocr_lines(self, images):
        return [tuple(item) for item in self._infer('ocr_lines', images)]

    def detect_and_ocr(self, image, drop_score=0.5, unclip_ratio=None, box_thresh=None, vertical=False):
        results = self._infer('detect_and_ocr', [image], {'drop_score': drop_score, 'unclip_ratio': unclip_ratio,
                                                        'box_thresh': box_thresh, 'vertical': vertical})
        from ppocronnx.predict_system import BoxedResult
        return [BoxedResult(np.asarray(item['box']), None, item['ocr_text'], item['score']) for item in results]
