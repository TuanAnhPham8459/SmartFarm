#!/usr/bin/env python3
"""Camera ripeness thread: snapshot -> chili detector -> ripeness classifier -> Firestore.

Started from hardware_program.main() as the 'Ripeness' task. Models are ONNX files
in models/ next to this script, run with OpenCV's DNN module (nothing to install
on the Pi). Never returns before stop_event is set; every error is logged and the
loop carries on (hardware_program stops everything if a worker exits).
"""
import json
import os
import time

import cv2
import numpy as np
import requests

from ripeness import (CHECK_S, DET_SIZE, CROP_SIZE, MIN_LUX, STATUS_CAMERA, STATUS_MODEL, STATUS_OK,
                      STATUS_TOO_DARK, FruitTracker, annotate_and_encode, build_payload, crop_fruit,
                      decode_detections, history_doc, letterbox, probs_to_stage)

SNAPSHOT_URL = 'http://127.0.0.1:8080/snapshot'
MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models')
DNN_THREADS = 2


class Models:
    """The two ONNX models, run with OpenCV DNN."""

    def __init__(self, model_dir=MODEL_DIR):
        cv2.setNumThreads(DNN_THREADS)
        self.detector = cv2.dnn.readNetFromONNX(os.path.join(model_dir, 'chili_detector.onnx'))
        self.classifier = cv2.dnn.readNetFromONNX(os.path.join(model_dir, 'chili_ripeness.onnx'))
        with open(os.path.join(model_dir, 'chili_ripeness_labels.json')) as f:
            self.labels = json.load(f)

    def detect(self, img_bgr):
        """-> [((x1, y1, x2, y2) in pixels, score)]"""
        boxed, scale, pad = letterbox(img_bgr, DET_SIZE)
        blob = cv2.dnn.blobFromImage(boxed, 1 / 255.0, (DET_SIZE, DET_SIZE), swapRB=True)
        self.detector.setInput(blob)
        out = self.detector.forward()
        h, w = img_bgr.shape[:2]
        return decode_detections(out, scale, pad, (w, h))

    def classify(self, crop_bgr):
        """-> (stage, probability)"""
        blob = cv2.dnn.blobFromImage(crop_bgr, 1 / 255.0, (CROP_SIZE, CROP_SIZE), swapRB=True)
        self.classifier.setInput(blob)
        return probs_to_stage(self.classifier.forward(), self.labels)


def fetch_snapshot(url=SNAPSHOT_URL, timeout=5.0):
    """One JPEG from uStreamer as a BGR image, or None (unreachable, error page, bad bytes)."""
    try:
        resp = requests.get(url, timeout=timeout)
        if resp.status_code != 200:
            return None
        img = cv2.imdecode(np.frombuffer(resp.content, np.uint8), cv2.IMREAD_COLOR)
        return img if img is not None and img.size > 0 else None
    except Exception as exc:
        print('Ripeness: snapshot failed:', exc)
        return None


def run_check(now_ms, lux, fetch, models, tracker):
    """One check. Returns (latest-result payload, history doc or None). Never raises."""
    events = tracker.ripe_events
    if lux is None or lux < MIN_LUX:
        return build_payload(now_ms, STATUS_TOO_DARK, [], events, None), None
    if models is None:
        return build_payload(now_ms, STATUS_MODEL, [], events, None), None
    img = None
    try:
        img = fetch()
    except Exception as exc:
        print('Ripeness: snapshot error:', exc)
    if img is None:
        return build_payload(now_ms, STATUS_CAMERA, [], events, None), None
    try:
        h, w = img.shape[:2]
        detections = []
        for (x1, y1, x2, y2), _score in models.detect(img):
            stage, prob = models.classify(crop_fruit(img, (x1, y1, x2, y2)))
            detections.append(((x1 / w, y1 / h, x2 / w, y2 / h), stage, prob))
    except Exception as exc:
        print('Ripeness: model error:', exc)
        return build_payload(now_ms, STATUS_MODEL, [], events, None), None
    fruits = tracker.update(detections)
    payload = build_payload(now_ms, STATUS_OK, fruits, tracker.ripe_events,
                            annotate_and_encode(img, fruits))
    return payload, history_doc(payload)


def ripeness_worker(stop_event, get_lux, write_latest, write_history, read_latest_ripe_events,
                    store, load_models=Models, fetch=fetch_snapshot, interval_s=CHECK_S):
    """Thread body: a check right away, then every interval_s until stop_event is set."""
    try:
        tracker = FruitTracker(store.load())
    except Exception as exc:
        print('Ripeness: saved tracker state unusable, starting fresh:', exc)
        tracker = FruitTracker(None)
    # Until Firestore's ripeEvents has been read, nothing is written: a fresh counter
    # would otherwise overwrite a higher one and make it go backwards.
    remote_known = False
    models = None
    print('Ripeness thread started')
    while not stop_event.is_set():
        try:
            if not remote_known:
                try:
                    tracker.raise_ripe_events(read_latest_ripe_events())
                    remote_known = True
                except Exception as exc:
                    print('Ripeness: could not read previous ripeEvents (will retry):', exc)
                    stop_event.wait(interval_s)
                    continue
            if models is None:
                try:
                    models = load_models()
                    if models is not None:
                        print('Ripeness: models loaded')
                except Exception as exc:
                    print('Ripeness: models not loaded (will retry):', exc)
                    models = None
            lux = None
            try:
                lux = get_lux()
            except Exception as exc:
                print('Ripeness: light level unavailable:', exc)
            payload, hist = run_check(int(time.time() * 1000), lux, fetch, models, tracker)
            if payload['status'] == STATUS_OK:
                try:
                    store.save(tracker.to_state())
                except Exception as exc:
                    print('Ripeness: could not save tracker state:', exc)
            try:
                write_latest(payload)
            except Exception as exc:
                print('Ripeness: result not sent:', exc)
            if hist is not None:
                try:
                    write_history(hist)
                except Exception as exc:
                    print('Ripeness: history not sent:', exc)
            if payload['status'] == STATUS_OK:
                print('Ripeness: %s' % payload['counts'])
        except Exception as exc:
            print('Ripeness loop error:', exc)
        stop_event.wait(interval_s)
    print('Ripeness thread stopped')
