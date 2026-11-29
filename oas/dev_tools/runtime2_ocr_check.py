"""Compare local and pooled real OCR on annotated offline fixtures; no device I/O."""
from pathlib import Path
import gc
import json
import os
import sys
import tempfile
import time
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
import cv2
import numpy as np
import psutil
from module.ocr.ppocr import LocalTextSystem
from module.vision.inference_pool import SharedInferencePool


def normalize(text):
    return unicodedata.normalize('NFKC', text).replace(' ', '')


def main():
    output = ROOT.parent / 'r2-real-ocr.json'
    if psutil.virtual_memory().available < 1500 * 1024 ** 2:
        raise RuntimeError('Not enough memory headroom for an isolated OCR comparison')
    fixture = ROOT / 'dev_tools/fixtures/ocr_20261117'
    cases = json.loads((fixture / 'manifest.json').read_text(encoding='utf-8'))['cases']
    images = [cv2.cvtColor(cv2.imdecode(np.fromfile(str(fixture / case['file']), np.uint8), 1),
                          cv2.COLOR_BGR2RGB) for case in cases]
    model = LocalTextSystem()
    engine = model.recognition_engine
    model.ocr_lines(images[:1])
    start = time.perf_counter()
    expected = [(str(text), float(score)) for text, score in model.ocr_lines(images)]
    local_seconds = time.perf_counter() - start
    del model
    gc.collect()
    with tempfile.TemporaryDirectory() as folder:
        pool = SharedInferencePool(Path(folder, 'pool.json'))
        try:
            proxy = pool.start(timeout=60)
            proxy.ocr_lines(images[:1])
            start = time.perf_counter()
            actual = proxy.ocr_lines(images)
            pooled_seconds = time.perf_counter() - start
            report = {'engine': engine, 'pooled_engine': proxy.recognition_engine,
                      'cases': len(cases), 'equal_text': sum(a[0] == b[0] for a, b in zip(expected, actual)),
                      'local_correct': sum(normalize(value[0]) == normalize(case['expected']) for value, case in zip(expected, cases)),
                      'pooled_correct': sum(normalize(value[0]) == normalize(case['expected']) for value, case in zip(actual, cases)),
                      'max_score_delta': max(abs(a[1] - b[1]) for a, b in zip(expected, actual)),
                      'local_batch_seconds': local_seconds, 'pooled_batch_seconds': pooled_seconds,
                      'pool_rss_mb': psutil.Process(pool.process.pid).memory_info().rss / 1024 ** 2}
            report['passed'] = report['equal_text'] == len(cases) and report['max_score_delta'] < 1e-5
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(report, ensure_ascii=False))
            return 0 if report['passed'] else 1
        finally:
            pool.stop()


if __name__ == '__main__':
    sys.exit(main())
