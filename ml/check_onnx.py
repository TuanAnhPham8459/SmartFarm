#!/usr/bin/env python3
"""Check the exported ONNX models give the same answers through OpenCV DNN as Ultralytics.

    ml\\.venv\\Scripts\\python ml\\check_onnx.py ml\\models ml\\data

Uses the Pi's own code path (hardware/firmware/ripeness_worker.Models). Exits 1 on mismatch.
"""
import os
import sys

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'hardware', 'firmware'))
from ripeness import crop_fruit  # noqa: E402
from ripeness_worker import Models  # noqa: E402


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def main(model_dir, data_dir, runs_dir='ml/runs', n=5):
    from ultralytics import YOLO
    ours = Models(model_dir)
    det = YOLO(os.path.join(runs_dir, 'detector', 'weights', 'best.pt'))
    cls = YOLO(os.path.join(runs_dir, 'classifier', 'weights', 'best.pt'))
    img_dir = os.path.join(data_dir, 'detector', 'test', 'images')
    names = sorted(os.listdir(img_dir))
    picked, failures = 0, 0
    for name in names:
        img = cv2.imread(os.path.join(img_dir, name))
        ref = det.predict(img, imgsz=640, conf=0.35, device='cpu', verbose=False)[0]
        if len(ref.boxes) == 0:
            continue
        ref_box = ref.boxes.xyxy[0].tolist()
        got = ours.detect(img)
        if not got:
            print('%s: OpenCV found nothing, Ultralytics found %d' % (name, len(ref.boxes)))
            failures += 1
        else:
            best = max(iou(ref_box, g[0]) for g in got)
            crop = crop_fruit(img, got[0][0])
            ref_stage = cls.names[int(cls.predict(crop, imgsz=128, device='cpu', verbose=False)[0].probs.top1)]
            stage, prob = ours.classify(crop)
            ok = best >= 0.9 and stage == ref_stage
            failures += 0 if ok else 1
            print('%s: box IoU %.3f, stage %s/%s (%.2f) %s' % (name, best, stage, ref_stage, prob,
                                                              'OK' if ok else 'MISMATCH'))
        picked += 1
        if picked >= n:
            break
    print('%d checked, %d mismatches' % (picked, failures))
    return 1 if failures or picked == 0 else 0


if __name__ == '__main__':
    args = sys.argv[1:]
    sys.exit(main(args[0] if args else 'ml/models', args[1] if len(args) > 1 else 'ml/data'))
