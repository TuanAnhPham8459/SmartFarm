#!/usr/bin/env python3
"""Chili ripeness from the camera: pure logic (numpy + OpenCV only).

- letterbox / decode_detections: YOLOv8 detector input and output
- crop_fruit / probs_to_stage: per-fruit cut-out and ripeness classifier output
- FruitTracker: follows fruits between checks (sticky Ripe, ripe events)
- build_payload / history_doc / annotate_and_encode: what goes to Firestore
- TrackerStore: tracker state on disk, so restarts don't re-alert

Python 3.9 compatible (runs on the Pi). Tests: test_ripeness.py.
"""
import base64
import json
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

# ---------------- Settings agreed in the design ----------------
DET_SIZE = 640           # detector input (square)
DET_CONF = 0.35          # minimum detector score
NMS_IOU = 0.5
MAX_FRUITS = 30
CROP_PAD = 0.10          # cut-out = box enlarged by 10 % on each side, squared
CROP_SIZE = 128          # classifier input
CHECK_S = 600            # one check every 10 minutes
MIN_LUX = 20             # skip checks when darker than this
MATCH_IOU = 0.3          # same fruit between checks if boxes overlap this much
RIPE_CONFIRM = 2         # Ripe only after this many Ripe checks in a row
MISS_LIMIT = 3           # remember a fruit for this many missed checks
IMG_MAX_W = 640          # annotated photo width for the app
JPEG_QUALITY = 70
MAX_IMAGE_B64 = 200000   # base64 characters (Firestore doc limit is 1 MiB)
STAGES = ('unripe', 'half_ripe', 'ripe')    # in ripening order
CROP_NAME = 'chili'
MODEL_VERSION = 'chili-v1'

STATUS_OK = 'ok'
STATUS_TOO_DARK = 'too_dark'
STATUS_CAMERA = 'camera_unavailable'
STATUS_MODEL = 'model_unavailable'

Box = Tuple[float, float, float, float]

# BGR colours for the annotated photo
_COLOURS = {'unripe': (60, 170, 60), 'half_ripe': (0, 150, 255), 'ripe': (40, 40, 220)}
_LABELS = {'unripe': 'Unripe', 'half_ripe': 'Half-ripe', 'ripe': 'Ripe'}


# ---------------- Detector ----------------
def letterbox(img, size=DET_SIZE):
    """Resize keeping aspect ratio and pad to size x size (BGR uint8, pad 114).

    Returns (image, scale, (pad_x, pad_y)); original = (input - pad) / scale.
    """
    h, w = img.shape[:2]
    scale = min(size / float(w), size / float(h))
    nw, nh = int(round(w * scale)), int(round(h * scale))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    pad_x, pad_y = (size - nw) // 2, (size - nh) // 2
    out = np.full((size, size, 3), 114, np.uint8)
    out[pad_y:pad_y + nh, pad_x:pad_x + nw] = resized
    return out, scale, (pad_x, pad_y)


def decode_detections(output, scale, pad, orig_wh, conf=DET_CONF, iou=NMS_IOU):
    """YOLOv8 one-class output (1,5,N) or (1,N,5) -> [((x1,y1,x2,y2), score)] in original pixels."""
    out = np.asarray(output, dtype=np.float32)
    out = out.reshape(out.shape[-2], out.shape[-1])
    if out.shape[0] != 5 and out.shape[1] == 5:
        out = out.T
    cx, cy, bw, bh, scores = out[0], out[1], out[2], out[3], out[4]
    keep = scores >= conf
    if not np.any(keep):
        return []
    cx, cy, bw, bh, scores = cx[keep], cy[keep], bw[keep], bh[keep], scores[keep]
    w0, h0 = orig_wh
    x1 = np.clip((cx - bw / 2 - pad[0]) / scale, 0, w0)
    y1 = np.clip((cy - bh / 2 - pad[1]) / scale, 0, h0)
    x2 = np.clip((cx + bw / 2 - pad[0]) / scale, 0, w0)
    y2 = np.clip((cy + bh / 2 - pad[1]) / scale, 0, h0)
    rects = [[float(a), float(b), float(c - a), float(d - b)] for a, b, c, d in zip(x1, y1, x2, y2)]
    idx = cv2.dnn.NMSBoxes(rects, [float(s) for s in scores], conf, iou)
    idx = sorted(np.array(idx).reshape(-1).tolist(), key=lambda i: -float(scores[i]))
    return [((float(x1[i]), float(y1[i]), float(x2[i]), float(y2[i])), float(scores[i]))
            for i in idx[:MAX_FRUITS]]


# ---------------- Classifier ----------------
def crop_fruit(img, box):
    """Padded square cut-out around a pixel box, clamped to the image, CROP_SIZE x CROP_SIZE."""
    h, w = img.shape[:2]
    x1, y1, x2, y2 = box
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    side = max(x2 - x1, y2 - y1) * (1 + 2 * CROP_PAD)
    side = max(side, 2.0)
    a, b = int(round(cx - side / 2)), int(round(cy - side / 2))
    c, d = int(round(cx + side / 2)), int(round(cy + side / 2))
    a, b = max(0, min(a, w - 2)), max(0, min(b, h - 2))
    c, d = min(w, max(a + 2, c)), min(h, max(b + 2, d))
    return cv2.resize(img[b:d, a:c], (CROP_SIZE, CROP_SIZE), interpolation=cv2.INTER_AREA)


def probs_to_stage(probs, labels):
    """Classifier output -> (best label, its probability). Applies softmax to raw logits."""
    p = np.asarray(probs, dtype=np.float64).reshape(-1)
    if not (np.all(p >= 0) and abs(float(p.sum()) - 1.0) < 1e-3):
        e = np.exp(p - p.max())
        p = e / e.sum()
    i = int(np.argmax(p))
    return labels[i], float(p[i])


# ---------------- Tracking ----------------
@dataclass
class Fruit:
    stage: str
    confidence: float
    box: Box          # 0-1 fractions of the image: x1, y1, x2, y2


def _iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _later(a, b):
    return a if STAGES.index(a) >= STAGES.index(b) else b


class FruitTracker:
    """Follows fruits between checks. Ripe needs RIPE_CONFIRM checks in a row, then stays Ripe."""

    def __init__(self, state=None, ripe_events=0):
        state = state or {}
        self._tracks = [dict(t) for t in state.get('tracks', []) if isinstance(t, dict)]
        for t in self._tracks:
            t['box'] = tuple(t['box'])
        self._next_id = int(state.get('next_id', len(self._tracks)))
        self._ripe_events = max(int(state.get('ripe_events', 0) or 0), int(ripe_events or 0))

    @property
    def ripe_events(self):
        return self._ripe_events

    def raise_ripe_events(self, n):
        """Carry on from a higher count seen elsewhere (Firestore); never goes down."""
        self._ripe_events = max(self._ripe_events, int(n or 0))

    def to_state(self):
        return {'tracks': [dict(t, box=list(t['box'])) for t in self._tracks],
                'next_id': self._next_id, 'ripe_events': self._ripe_events}

    def update(self, detections):
        """detections: [(box 0-1, raw stage, confidence)] -> smoothed Fruits seen in this check."""
        pairs = []
        for ti, t in enumerate(self._tracks):
            for di, d in enumerate(detections):
                v = _iou(t['box'], d[0])
                if v >= MATCH_IOU:
                    pairs.append((v, ti, di))
        pairs.sort(reverse=True)
        used_t, used_d, matched = set(), set(), {}
        for v, ti, di in pairs:
            if ti not in used_t and di not in used_d:
                used_t.add(ti)
                used_d.add(di)
                matched[di] = ti

        seen = []
        for di, (box, raw, conf) in enumerate(detections):
            if di in matched:
                t = self._tracks[matched[di]]
                t['streak'] = t['streak'] + 1 if raw == 'ripe' else 0
                if raw == 'ripe':
                    candidate = 'ripe' if t['streak'] >= RIPE_CONFIRM else t['stage']
                else:
                    candidate = raw
                new_stage = _later(t['stage'], candidate)
                if new_stage == 'ripe' and t['stage'] != 'ripe':
                    self._ripe_events += 1
                t['stage'], t['box'], t['missed'] = new_stage, tuple(box), 0
            else:
                t = {'id': self._next_id, 'box': tuple(box), 'missed': 0,
                     'streak': 1 if raw == 'ripe' else 0,
                     'stage': raw if raw != 'ripe' else 'half_ripe'}
                self._next_id += 1
                self._tracks.append(t)
                used_t.add(len(self._tracks) - 1)
            seen.append(Fruit(t['stage'], float(conf), tuple(box)))

        kept = []
        for ti, t in enumerate(self._tracks):
            if ti not in used_t:
                t['missed'] += 1
            if t['missed'] <= MISS_LIMIT:
                kept.append(t)
        self._tracks = kept
        return seen


class TrackerStore:
    """Tracker state in a small JSON file next to the script."""

    def __init__(self, path):
        self.path = path

    def load(self):
        try:
            with open(self.path) as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def save(self, state):
        tmp = self.path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(state, f)
        os.replace(tmp, self.path)


# ---------------- Output ----------------
def build_payload(now_ms, status, fruits, ripe_events, image_b64):
    """Latest-result document for ripeness/{device}."""
    p = {'checkedAt': int(now_ms), 'status': status, 'crop': CROP_NAME,
         'modelVersion': MODEL_VERSION, 'ripeEvents': int(ripe_events)}
    if status == STATUS_OK:
        counts = {s: 0 for s in STAGES}
        for f in fruits:
            counts[f.stage] = counts.get(f.stage, 0) + 1
        p['counts'] = counts
        p['fruits'] = [{'stage': f.stage, 'confidence': round(float(f.confidence), 2),
                        'box': [round(float(v), 3) for v in f.box]} for f in fruits]
    if image_b64 is not None:
        p['imageJpeg'] = image_b64
    return p


def history_doc(payload):
    """Small history entry (no image) for the harvest prediction later."""
    return {'checkedAt': payload['checkedAt'], 'counts': payload.get('counts', {}),
            'fruits': [{'stage': f['stage'], 'confidence': f['confidence']}
                       for f in payload.get('fruits', [])]}


def annotate_and_encode(img, fruits):
    """Draw boxes + labels, shrink to IMG_MAX_W wide, JPEG -> base64 under MAX_IMAGE_B64."""
    out = img.copy()
    h, w = out.shape[:2]
    thick = max(2, w // 400)
    for f in fruits:
        x1, y1, x2, y2 = [int(round(v * s)) for v, s in zip(f.box, (w, h, w, h))]
        colour = _COLOURS.get(f.stage, (255, 255, 255))
        cv2.rectangle(out, (x1, y1), (x2, y2), colour, thick)
        label = '%s %d%%' % (_LABELS.get(f.stage, f.stage), int(round(f.confidence * 100)))
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5 * thick, thick)
        ty = max(th + 4, y1)
        cv2.rectangle(out, (x1, ty - th - 4), (x1 + tw + 4, ty), colour, -1)
        cv2.putText(out, label, (x1 + 2, ty - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.5 * thick,
                    (255, 255, 255), thick, cv2.LINE_AA)
    if w > IMG_MAX_W:
        out = cv2.resize(out, (IMG_MAX_W, int(round(h * IMG_MAX_W / float(w)))),
                         interpolation=cv2.INTER_AREA)
    while True:
        for quality in (JPEG_QUALITY, 50, 35):
            ok, buf = cv2.imencode('.jpg', out, [cv2.IMWRITE_JPEG_QUALITY, quality])
            b64 = base64.b64encode(buf.tobytes()).decode('ascii')
            if len(b64) <= MAX_IMAGE_B64:
                return b64
        out = cv2.resize(out, (max(1, out.shape[1] // 2), max(1, out.shape[0] // 2)),
                         interpolation=cv2.INTER_AREA)
