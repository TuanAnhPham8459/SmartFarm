#!/usr/bin/env python3
"""Tests for ripeness.py (and ripeness_worker.py). Needs numpy + OpenCV.

PC:  ml/.venv/Scripts/python -m unittest test_ripeness -v   (from hardware/firmware)
Pi:  ./venv/bin/python -m unittest test_ripeness -v
"""
import base64
import os
import shutil
import tempfile
import unittest

import cv2
import numpy as np

from ripeness import (MAX_IMAGE_B64, Fruit, FruitTracker, TrackerStore, annotate_and_encode,
                      build_payload, crop_fruit, decode_detections, history_doc, letterbox,
                      probs_to_stage)

LABELS = ['half_ripe', 'ripe', 'unripe']


def det_output(boxes):
    """boxes: list of (cx, cy, w, h, score) in 640-input pixels -> YOLOv8 output (1, 5, N)."""
    arr = np.zeros((1, 5, max(1, len(boxes))), np.float32)
    for i, b in enumerate(boxes):
        arr[0, :, i] = b
    return arr


class GeometryTest(unittest.TestCase):

    def test_letterbox_scale_and_pad(self):
        img = np.zeros((720, 1280, 3), np.uint8)
        out, scale, pad = letterbox(img, 640)
        self.assertEqual(out.shape, (640, 640, 3))
        self.assertAlmostEqual(scale, 0.5)
        self.assertEqual(pad, (0, 140))

    def test_decode_maps_back_to_original(self):
        # centre of the 640 input = centre of the 1280x720 image
        out = det_output([(320, 320, 40, 60, 0.9)])
        boxes = decode_detections(out, 0.5, (0, 140), (1280, 720))
        self.assertEqual(len(boxes), 1)
        (x1, y1, x2, y2), score = boxes[0]
        self.assertAlmostEqual((x1 + x2) / 2, 640, delta=1)
        self.assertAlmostEqual((y1 + y2) / 2, 360, delta=1)
        self.assertAlmostEqual(x2 - x1, 80, delta=1)
        self.assertAlmostEqual(score, 0.9, places=5)

    def test_decode_filters_low_conf_and_nms(self):
        out = det_output([(300, 300, 50, 50, 0.9), (302, 302, 50, 50, 0.8), (100, 100, 20, 20, 0.2)])
        boxes = decode_detections(out, 0.5, (0, 140), (1280, 720))
        self.assertEqual(len(boxes), 1)
        self.assertAlmostEqual(boxes[0][1], 0.9, places=5)

    def test_decode_accepts_transposed_output(self):
        out = det_output([(320, 320, 40, 60, 0.9)])
        a = decode_detections(out, 0.5, (0, 140), (1280, 720))
        b = decode_detections(np.transpose(out, (0, 2, 1)), 0.5, (0, 140), (1280, 720))
        self.assertEqual(a, b)

    def test_decode_no_detections(self):
        out = det_output([(320, 320, 40, 60, 0.1)])
        self.assertEqual(decode_detections(out, 0.5, (0, 140), (1280, 720)), [])

    def test_decode_clamps_to_image(self):
        out = det_output([(635, 320, 60, 60, 0.9)])   # spills over the right edge
        (x1, y1, x2, y2), _ = decode_detections(out, 0.5, (0, 140), (1280, 720))[0]
        self.assertLessEqual(x2, 1280)
        self.assertGreaterEqual(x1, 0)

    def test_crop_at_image_edge(self):
        img = np.zeros((720, 1280, 3), np.uint8)
        crop = crop_fruit(img, (1270, 700, 1290, 730))
        self.assertEqual(crop.shape, (128, 128, 3))
        crop = crop_fruit(img, (1279.5, 719.5, 1280, 720))   # almost zero-size at the corner
        self.assertEqual(crop.shape, (128, 128, 3))

    def test_probs_to_stage(self):
        self.assertEqual(probs_to_stage(np.array([[0.1, 0.7, 0.2]]), LABELS)[0], 'ripe')
        stage, p = probs_to_stage(np.array([0.1, 0.7, 0.2]), LABELS)
        self.assertAlmostEqual(p, 0.7, places=5)
        stage, p = probs_to_stage(np.array([0.0, 5.0, 0.0]), LABELS)   # logits
        self.assertEqual(stage, 'ripe')
        self.assertLess(p, 1.0)


A = (0.10, 0.10, 0.20, 0.30)
B = (0.70, 0.60, 0.80, 0.80)


class TrackerTest(unittest.TestCase):

    def test_ripe_needs_two_checks(self):
        t = FruitTracker()
        f = t.update([(A, 'ripe', 0.9)])
        self.assertEqual(f[0].stage, 'half_ripe')
        self.assertEqual(t.ripe_events, 0)
        f = t.update([(A, 'ripe', 0.9)])
        self.assertEqual(f[0].stage, 'ripe')
        self.assertEqual(t.ripe_events, 1)

    def test_ripe_is_sticky(self):
        t = FruitTracker()
        t.update([(A, 'ripe', 0.9)])
        t.update([(A, 'ripe', 0.9)])
        f = t.update([(A, 'half_ripe', 0.6)])
        self.assertEqual(f[0].stage, 'ripe')
        self.assertEqual(t.ripe_events, 1)

    def test_stage_never_goes_back(self):
        t = FruitTracker()
        t.update([(A, 'half_ripe', 0.8)])
        self.assertEqual(t.update([(A, 'unripe', 0.8)])[0].stage, 'half_ripe')

    def test_ripe_streak_must_be_consecutive(self):
        t = FruitTracker()
        t.update([(A, 'ripe', 0.9)])
        t.update([(A, 'half_ripe', 0.9)])
        self.assertEqual(t.update([(A, 'ripe', 0.9)])[0].stage, 'half_ripe')
        self.assertEqual(t.ripe_events, 0)

    def test_missed_checks_keep_fruit_then_forget(self):
        t = FruitTracker()
        t.update([(A, 'ripe', 0.9)])
        t.update([(A, 'ripe', 0.9)])
        for _ in range(3):
            self.assertEqual(t.update([]), [])
        f = t.update([(A, 'unripe', 0.5)])          # same fruit back after 3 misses
        self.assertEqual(f[0].stage, 'ripe')
        self.assertEqual(t.ripe_events, 1)
        for _ in range(4):
            t.update([])
        f = t.update([(A, 'ripe', 0.9)])            # forgotten → new fruit
        self.assertEqual(f[0].stage, 'half_ripe')
        self.assertEqual(t.ripe_events, 1)
        t.update([(A, 'ripe', 0.9)])
        self.assertEqual(t.ripe_events, 2)

    def test_two_fruits_matched_independently(self):
        t = FruitTracker()
        t.update([(A, 'unripe', 0.9), (B, 'half_ripe', 0.9)])
        f = t.update([(B, 'half_ripe', 0.9), (A, 'unripe', 0.9)])
        stages = {fr.box: fr.stage for fr in f}
        self.assertEqual(stages[A], 'unripe')
        self.assertEqual(stages[B], 'half_ripe')

    def test_state_roundtrip(self):
        t = FruitTracker()
        t.update([(A, 'ripe', 0.9)])
        t2 = FruitTracker(state=t.to_state(), ripe_events=t.ripe_events)
        self.assertEqual(t2.update([(A, 'ripe', 0.9)])[0].stage, 'ripe')
        self.assertEqual(t2.ripe_events, 1)

    def test_state_ripe_events_never_decrease(self):
        t = FruitTracker()
        t.update([(A, 'ripe', 0.9)])
        t.update([(A, 'ripe', 0.9)])
        t2 = FruitTracker(state=t.to_state(), ripe_events=0)
        self.assertEqual(t2.ripe_events, 1)


class StoreAndPayloadTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_tracker_store_roundtrip_and_corrupt(self):
        path = os.path.join(self.dir, 'ripeness_state.json')
        store = TrackerStore(path)
        self.assertIsNone(store.load())
        store.save({'tracks': [], 'ripe_events': 3})
        self.assertEqual(store.load(), {'tracks': [], 'ripe_events': 3})
        with open(path, 'w') as f:
            f.write('{"half')
        self.assertIsNone(store.load())

    def test_build_payload_ok_and_counts(self):
        fruits = [Fruit('unripe', 0.876, (0.1, 0.1, 0.2, 0.3)), Fruit('ripe', 0.91234, (0.12345, 0.5, 0.6, 0.7))]
        p = build_payload(1700000000000, 'ok', fruits, 4, 'abc')
        self.assertEqual(p['checkedAt'], 1700000000000)
        self.assertEqual(p['status'], 'ok')
        self.assertEqual(p['crop'], 'chili')
        self.assertEqual(p['modelVersion'], 'chili-v1')
        self.assertEqual(p['ripeEvents'], 4)
        self.assertEqual(p['counts'], {'unripe': 1, 'half_ripe': 0, 'ripe': 1})
        self.assertEqual(p['fruits'][1], {'stage': 'ripe', 'confidence': 0.91, 'box': [0.123, 0.5, 0.6, 0.7]})
        self.assertEqual(p['imageJpeg'], 'abc')

    def test_build_payload_too_dark_has_no_image_or_fruits(self):
        p = build_payload(1, 'too_dark', [], 2, None)
        self.assertEqual(p['status'], 'too_dark')
        self.assertNotIn('imageJpeg', p)
        self.assertNotIn('fruits', p)
        self.assertNotIn('counts', p)
        self.assertEqual(p['ripeEvents'], 2)

    def test_history_doc_has_no_image(self):
        p = build_payload(5, 'ok', [Fruit('ripe', 0.9, (0, 0, 1, 1))], 1, 'abc')
        h = history_doc(p)
        self.assertEqual(set(h), {'checkedAt', 'counts', 'fruits'})
        self.assertEqual(h['fruits'], [{'stage': 'ripe', 'confidence': 0.9}])

    def test_annotated_image_stays_under_limit(self):
        rng = np.random.default_rng(0)
        img = rng.integers(0, 256, (720, 1280, 3), dtype=np.uint8)
        fruits = [Fruit('ripe', 0.9, (i / 40.0, 0.1, i / 40.0 + 0.02, 0.3)) for i in range(30)]
        b64 = annotate_and_encode(img, fruits)
        self.assertLessEqual(len(b64), MAX_IMAGE_B64)
        decoded = cv2.imdecode(np.frombuffer(base64.b64decode(b64), np.uint8), cv2.IMREAD_COLOR)
        self.assertIsNotNone(decoded)
        self.assertLessEqual(decoded.shape[1], 640)


class FakeModels:
    """detect() returns scripted pixel boxes; classify() returns scripted stages in order."""

    def __init__(self, boxes, stages, fail_classify=False):
        self.boxes = boxes
        self.stages = list(stages)
        self.fail_classify = fail_classify

    def detect(self, img):
        return list(self.boxes)

    def classify(self, crop):
        if self.fail_classify:
            raise RuntimeError('model blew up')
        return self.stages.pop(0) if self.stages else 'unripe', 0.8


def frame():
    return np.full((720, 1280, 3), 90, np.uint8)


class RunCheckTest(unittest.TestCase):

    def test_run_check_ok(self):
        t = FruitTracker()
        m = FakeModels([((100, 100, 200, 300), 0.9), ((600, 300, 700, 500), 0.8)], ['unripe', 'half_ripe'])
        p, h = run_check(1000, 200.0, frame, m, t)
        self.assertEqual(p['status'], 'ok')
        self.assertEqual(p['counts'], {'unripe': 1, 'half_ripe': 1, 'ripe': 0})
        self.assertIn('imageJpeg', p)
        self.assertEqual(p['fruits'][0]['box'], [round(100 / 1280, 3), round(100 / 720, 3),
                                                 round(200 / 1280, 3), round(300 / 720, 3)])
        self.assertEqual(h['counts'], p['counts'])

    def test_run_check_too_dark(self):
        called = []
        p, h = run_check(1000, 5.0, lambda: called.append(1), FakeModels([], []), FruitTracker())
        self.assertEqual(p['status'], 'too_dark')
        self.assertIsNone(h)
        self.assertEqual(called, [])

    def test_run_check_lux_unknown_is_too_dark(self):
        p, _ = run_check(1000, None, frame, FakeModels([], []), FruitTracker())
        self.assertEqual(p['status'], 'too_dark')

    def test_bad_snapshot_bytes_is_camera_unavailable(self):
        import ripeness_worker

        class Resp:
            status_code = 200
            content = b'<html>not a jpeg</html>'

        saved = ripeness_worker.requests.get
        ripeness_worker.requests.get = lambda *a, **k: Resp()
        try:
            self.assertIsNone(fetch_snapshot())
        finally:
            ripeness_worker.requests.get = saved
        p, h = run_check(1000, 200.0, lambda: None, FakeModels([], []), FruitTracker())
        self.assertEqual(p['status'], 'camera_unavailable')
        self.assertNotIn('imageJpeg', p)
        self.assertIsNone(h)

    def test_models_missing_is_model_unavailable(self):
        p, h = run_check(1000, 200.0, frame, None, FruitTracker())
        self.assertEqual(p['status'], 'model_unavailable')
        self.assertIsNone(h)

    def test_classifier_exception_does_not_raise(self):
        m = FakeModels([((100, 100, 200, 300), 0.9)], [], fail_classify=True)
        p, h = run_check(1000, 200.0, frame, m, FruitTracker())
        self.assertEqual(p['status'], 'model_unavailable')

    def test_ripe_events_carried_into_payload(self):
        t = FruitTracker()
        m = FakeModels([((100, 100, 200, 300), 0.9)], ['ripe', 'ripe'])
        run_check(1000, 200.0, frame, m, t)
        p, _ = run_check(2000, 200.0, frame, m, t)
        self.assertEqual(p['ripeEvents'], 1)
        self.assertEqual(p['counts']['ripe'], 1)


class WorkerTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = TrackerStore(os.path.join(self.dir, 'state.json'))
        self.latest = []
        self.history = []

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def start(self, models, read_events=lambda: None, write_latest=None, seconds=0.3):
        import threading
        import time as _time
        stop = threading.Event()
        t = threading.Thread(target=ripeness_worker, kwargs=dict(
            stop_event=stop, get_lux=lambda: 300.0,
            write_latest=write_latest or self.latest.append, write_history=self.history.append,
            read_latest_ripe_events=read_events, store=self.store,
            load_models=lambda: models, fetch=frame, interval_s=0.05))
        t.start()
        _time.sleep(seconds)
        stop.set()
        t.join(2)
        self.assertFalse(t.is_alive())

    def test_worker_runs_check_now_and_stops(self):
        self.start(FakeModels([((100, 100, 200, 300), 0.9)], ['unripe'] * 100))
        self.assertGreaterEqual(len(self.latest), 2)
        self.assertEqual(self.latest[0]['status'], 'ok')
        self.assertIsNotNone(self.store.load())

    def test_ripe_events_seeded_from_firestore_when_state_missing(self):
        self.start(FakeModels([((100, 100, 200, 300), 0.9)], ['ripe'] * 100), read_events=lambda: 7)
        self.assertEqual(self.latest[0]['ripeEvents'], 7)
        self.assertEqual(self.latest[-1]['ripeEvents'], 8)

    def test_wrong_shape_state_file_starts_fresh(self):
        with open(self.store.path, 'w') as f:
            f.write('{"tracks": [{}], "next_id": "x"}')
        self.start(FakeModels([((100, 100, 200, 300), 0.9)], ['unripe'] * 100), read_events=lambda: 3)
        self.assertGreaterEqual(len(self.latest), 1)
        self.assertEqual(self.latest[0]['status'], 'ok')
        self.assertEqual(self.latest[0]['ripeEvents'], 3)

    def test_ripe_events_never_written_lower_when_firestore_read_fails_at_start(self):
        tries = []

        def flaky():
            tries.append(1)
            if len(tries) < 3:
                raise IOError('network not up yet')
            return 5

        self.start(FakeModels([((100, 100, 200, 300), 0.9)], ['unripe'] * 100), read_events=flaky)
        self.assertGreaterEqual(len(tries), 3)
        self.assertGreaterEqual(len(self.latest), 1)
        self.assertTrue(all(p['ripeEvents'] >= 5 for p in self.latest), [p['ripeEvents'] for p in self.latest])

    def test_worker_survives_write_errors(self):
        calls = []

        def boom(p):
            calls.append(p)
            raise IOError('offline')

        self.start(FakeModels([], []), write_latest=boom)
        self.assertGreaterEqual(len(calls), 2)

    def test_models_loaded_lazily_and_retried(self):
        self.start(None)
        self.assertTrue(all(p['status'] == 'model_unavailable' for p in self.latest))


from ripeness_worker import fetch_snapshot, ripeness_worker, run_check  # noqa: E402

if __name__ == '__main__':
    unittest.main()
