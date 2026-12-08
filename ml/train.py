#!/usr/bin/env python3
"""Train, evaluate and export the chili detector and ripeness classifier.

    ml\\.venv\\Scripts\\python ml\\train.py --data ml\\data --out ml\\models

Writes to --out:
    chili_detector.onnx          input 1x3x640x640, output 1x5xN (cx, cy, w, h, score)
    chili_ripeness.onnx          input 1x3x128x128, output 1x3 probabilities
    chili_ripeness_labels.json   class names in output order
    metrics.json                 test-split results + whether the quality bar passed
"""
import argparse
import json
import os
import shutil
import time

# Quality bar from the design (Pongleng test split)
MIN_DET_MAP50 = 0.80
MIN_CLS_ACCURACY = 0.80
MIN_RIPE_RECALL = 0.75

STAGES = ('unripe', 'half_ripe', 'ripe')
RIPE_OVERSAMPLE = 4


def balanced_classifier_dir(src, dst):
    """Copy the classifier set; in train/, repeat each ripe crop RIPE_OVERSAMPLE times."""
    if os.path.exists(dst):
        shutil.rmtree(dst)
    for split in ('train', 'val', 'test'):
        for stage in STAGES:
            s = os.path.join(src, split, stage)
            d = os.path.join(dst, split, stage)
            os.makedirs(d)
            for name in os.listdir(s):
                copies = RIPE_OVERSAMPLE if (split == 'train' and stage == 'ripe') else 1
                stem, ext = os.path.splitext(name)
                for k in range(copies):
                    shutil.copy(os.path.join(s, name), os.path.join(d, '%s_r%d%s' % (stem, k, ext)))
    return dst


def train_detector(data_dir, runs, epochs):
    from ultralytics import YOLO
    model = YOLO('yolov8n.pt')
    model.train(data=os.path.join(data_dir, 'detector', 'data.yaml'), imgsz=640, epochs=epochs,
                patience=15, batch=16, device='cpu', workers=0, project=runs, name='detector',
                exist_ok=True, plots=False, verbose=False)
    best = YOLO(os.path.join(runs, 'detector', 'weights', 'best.pt'))
    res = best.val(data=os.path.join(data_dir, 'detector', 'data.yaml'), split='test', imgsz=640,
                   device='cpu', workers=0, plots=False, verbose=False)
    return best, float(res.box.map50)


def train_classifier(data_dir, runs, epochs):
    from ultralytics import YOLO
    cls_dir = balanced_classifier_dir(os.path.join(data_dir, 'classifier'),
                                      os.path.join(data_dir, 'classifier_balanced'))
    model = YOLO('yolov8n-cls.pt')
    model.train(data=cls_dir, imgsz=128, epochs=epochs, patience=10, batch=64, device='cpu',
                workers=0, project=runs, name='classifier', exist_ok=True, plots=False, verbose=False)
    best = YOLO(os.path.join(runs, 'classifier', 'weights', 'best.pt'))

    # Per-class recall on the untouched test split
    names = best.names                     # {index: name}
    correct = {s: 0 for s in STAGES}
    total = {s: 0 for s in STAGES}
    test_dir = os.path.join(data_dir, 'classifier', 'test')
    for stage in STAGES:
        files = [os.path.join(test_dir, stage, f) for f in os.listdir(os.path.join(test_dir, stage))]
        for i in range(0, len(files), 32):
            for r in best.predict(files[i:i + 32], imgsz=128, device='cpu', verbose=False):
                total[stage] += 1
                if names[int(r.probs.top1)] == stage:
                    correct[stage] += 1
    recall = {s: (correct[s] / total[s] if total[s] else 0.0) for s in STAGES}
    accuracy = sum(correct.values()) / max(1, sum(total.values()))
    return best, accuracy, recall


def export(model, imgsz, dst):
    path = model.export(format='onnx', imgsz=imgsz, opset=12, simplify=True, dynamic=False)
    shutil.copy(path, dst)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='ml/data')
    ap.add_argument('--out', default='ml/models')
    ap.add_argument('--runs', default='ml/runs')
    ap.add_argument('--det-epochs', type=int, default=60)
    ap.add_argument('--cls-epochs', type=int, default=40)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    runs = os.path.abspath(args.runs)
    t0 = time.time()

    det, map50 = train_detector(args.data, runs, args.det_epochs)
    print('Detector test mAP50: %.3f (%.0f min)' % (map50, (time.time() - t0) / 60))
    export(det, 640, os.path.join(args.out, 'chili_detector.onnx'))

    cls, acc, recall = train_classifier(args.data, runs, args.cls_epochs)
    print('Classifier test accuracy: %.3f, recall %s' % (acc, recall))
    export(cls, 128, os.path.join(args.out, 'chili_ripeness.onnx'))
    with open(os.path.join(args.out, 'chili_ripeness_labels.json'), 'w') as f:
        json.dump([cls.names[i] for i in range(len(cls.names))], f)

    passed = map50 >= MIN_DET_MAP50 and acc >= MIN_CLS_ACCURACY and recall['ripe'] >= MIN_RIPE_RECALL
    metrics = {
        'detector': {'map50': round(map50, 4)},
        'classifier': {'accuracy': round(acc, 4), 'recall': {k: round(v, 4) for k, v in recall.items()}},
        'quality_bar': {'detector_map50': MIN_DET_MAP50, 'classifier_accuracy': MIN_CLS_ACCURACY,
                        'ripe_recall': MIN_RIPE_RECALL},
        'passed': passed,
        'minutes': round((time.time() - t0) / 60, 1),
    }
    with open(os.path.join(args.out, 'metrics.json'), 'w') as f:
        json.dump(metrics, f, indent=2)
    print(json.dumps(metrics, indent=2))


if __name__ == '__main__':
    main()
