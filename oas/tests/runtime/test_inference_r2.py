from concurrent.futures import ThreadPoolExecutor
import json
from multiprocessing import shared_memory
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from module.vision.inference_pool import SharedInferencePool, SharedModelProxy, InferenceError


class FakeModel:
    def __init__(self):
        self.text_recognizer = lambda crops: [f'{crop.shape[0]}x{crop.shape[1]}' for crop in crops]

    def ocr_single_line(self, image):
        if int(image.flat[0]) == 254:
            raise RuntimeError('injected model failure')
        return f'{image.shape[0]}x{image.shape[1]}:{int(image.flat[0])}', 0.99

    def ocr_lines(self, images):
        return [self.ocr_single_line(image) for image in images]

    def detect_and_ocr(self, image, **kwargs):
        time.sleep(0.01)
        text = self.text_recognizer([image])[0]
        return [SimpleNamespace(box=np.array([[0, 0], [2, 0], [2, 2], [0, 2]]), ocr_text=text, score=0.9)]


def fake_model_factory():
    return FakeModel()


class SharedPoolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.registry = Path(cls.folder.name, 'pool.json')
        cls.pool = SharedInferencePool(cls.registry, model_factory=fake_model_factory)
        cls.proxy = cls.pool.start()

    @classmethod
    def tearDownClass(cls):
        cls.pool.stop()
        cls.folder.cleanup()

    def test_single_and_batch_preserve_pixel_values(self):
        image = np.full((7, 9, 3), 42, dtype=np.uint8)
        self.assertEqual(self.proxy.ocr_single_line(image), ('7x9:42', 0.99))
        self.assertEqual(self.proxy.ocr_lines([image, image[:3, :4]]), [('7x9:42', 0.99), ('3x4:42', 0.99)])
        self.assertTrue(np.all(image == 42))

    def test_default_textsystem_constructor_uses_the_shared_facade(self):
        from module.ocr.ppocr import TextSystem
        with patch.dict(os.environ, {'OAS_RUNTIME_SHARED_OCR': '1'}):
            model = TextSystem()
            self.assertTrue(model.is_proxy)
            self.assertEqual(model.ocr_single_line(np.zeros((2, 3, 3), dtype=np.uint8))[0], '2x3:0')

    def test_existing_six_realms_vertical_facade_uses_the_safe_proxy_protocol(self):
        from tasks.SixRealms.oas_ocr import VerticalText
        rule = VerticalText('vertical', 'Full', 'Default', (0, 0, 3, 9), (0, 0, 3, 9), '')
        rule.__dict__['model'] = self.proxy
        result = rule.detect_and_ocr(np.zeros((9, 3, 3), dtype=np.uint8))
        self.assertEqual(result[0].ocr_text, '3x9')

    def test_another_pool_cannot_take_over_a_live_registry_or_clear_its_environment(self):
        other = SharedInferencePool(self.registry, fake_model_factory)
        with self.assertRaises(InferenceError):
            other.start()
        other.stop()
        self.assertEqual(os.environ.get('OAS_OCR_POOL_REGISTRY'), str(self.registry.resolve()))
        self.assertEqual(self.proxy.health()['service'], 'OAS.Inference')

    def test_concurrent_vertical_requests_cannot_change_other_clients_recognizer(self):
        image = np.zeros((9, 3, 3), dtype=np.uint8)
        jobs = [bool(i % 2) for i in range(12)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(lambda vertical: self.proxy.detect_and_ocr(image, vertical=vertical)[0].ocr_text,
                                        jobs))
        self.assertEqual(results, ['3x9' if vertical else '9x3' for vertical in jobs])

    def test_loopback_auth_never_uses_environment_http_proxy(self):
        with patch.dict(os.environ, {'http_proxy': 'http://127.0.0.1:1', 'HTTP_PROXY': 'http://127.0.0.1:1',
                                     'no_proxy': '', 'NO_PROXY': ''}):
            self.assertEqual(self.proxy.health()['service'], 'OAS.Inference')

    def test_wrong_owner_token_and_wrong_epoch_are_rejected(self):
        descriptor = json.loads(self.registry.read_text())
        fake_registry = Path(self.folder.name, 'wrong.json')
        fake_registry.write_text(json.dumps({**descriptor, 'token': 'not-the-owner'}))
        with self.assertRaises(InferenceError):
            SharedModelProxy(fake_registry).health()
        fake_registry.write_text(json.dumps({**descriptor, 'epoch': 'stale-epoch'}))
        with self.assertRaises(InferenceError):
            SharedModelProxy(fake_registry).health()

    def test_invalid_control_messages_and_unsafe_types_are_rejected(self):
        with self.assertRaises(InferenceError):
            self.proxy._request('/infer', {'operation': 'ocr_single_line', 'images': [{'dtype': 'object'}]})
        with self.assertRaises(ValueError):
            self.proxy.ocr_single_line(np.zeros((2, 2), dtype=np.float32))

    def test_failed_inference_unlinks_only_the_requests_owned_buffers(self):
        real = shared_memory.SharedMemory
        names = []
        def track(*args, **kwargs):
            result = real(*args, **kwargs)
            if kwargs.get('create'):
                names.append(result.name)
            return result
        with patch('module.vision.inference_pool.shared_memory.SharedMemory', side_effect=track):
            with self.assertRaises(InferenceError):
                self.proxy.ocr_single_line(np.full((5, 5, 3), 254, dtype=np.uint8))
        self.assertEqual(len(names), 1)
        for name in names:
            with self.assertRaises(FileNotFoundError):
                real(name=name)


class PoolRestartTests(unittest.TestCase):
    def test_existing_proxy_follows_a_fresh_descriptor_after_owned_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            pool = SharedInferencePool(Path(folder, 'pool.json'), fake_model_factory)
            try:
                proxy = pool.start()
                first = proxy.health()
                pool.stop()
                pool.start()
                second = proxy.health()
                self.assertNotEqual(first['epoch'], second['epoch'])
                self.assertEqual(proxy.ocr_single_line(np.zeros((2, 3), dtype=np.uint8))[0], '2x3:0')
            finally:
                pool.stop()

    def test_primary_script_import_works_when_legacy_rpc_packages_are_unavailable(self):
        code = '''import sys, importlib.abc
class NoLegacy(importlib.abc.MetaPathFinder):
 def find_spec(self, fullname, path=None, target=None):
  if fullname.split('.')[0] in {'zerorpc','zmq','msgpack'}: raise ImportError('legacy blocked')
sys.meta_path.insert(0, NoLegacy())
import script
import module.ocr.rpc
assert not any(name in sys.modules for name in ('zerorpc','zmq','msgpack'))
print('primary imports without legacy RPC passed')
'''
        result = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True,
                                text=True, encoding='utf-8', errors='replace', timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('primary imports without legacy RPC passed', result.stdout)


if __name__ == '__main__':
    unittest.main()
