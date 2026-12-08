#!/usr/bin/env python3
"""Turn the Pongleng YOLOv8 export into the two training sets we need.

    python ml/prepare_data.py PATH/TO/Pongleng.v8-900-.yolov8.zip ml/data

Creates
    ml/data/detector/{train,valid,test}/{images,labels} + data.yaml
        one class, 'chili' (every Pongleng box, whatever its ripeness)
    ml/data/classifier/{train,val,test}/{unripe,half_ripe,ripe}/*.jpg
        one 128x128 cut-out per box, sorted by ripeness

The zip is downloaded data: it is only unpacked and read (images + label
text), nothing in it is executed.
"""
import os
import shutil
import sys
import tempfile
import zipfile

import cv2
import numpy as np

# Pongleng export class ids -> our stage names
CLASS_MAP = {0: 'half_ripe', 1: 'ripe', 2: 'unripe'}
STAGES = ('unripe', 'half_ripe', 'ripe')
SPLITS = {'train': 'train', 'valid': 'val', 'test': 'test'}   # detector name -> classifier name
CROP_PAD = 0.10
CROP_SIZE = 128


def remap_label_line(line):
    """'2 cx cy w h' -> '0 cx cy w h' (every box becomes class 0 = chili)."""
    parts = line.split()
    return ' '.join(['0'] + parts[1:])


def crop_box(img, cx, cy, w, h, pad=CROP_PAD, size=CROP_SIZE):
    """YOLO-normalised box -> padded square cut-out, clamped to the image, resized."""
    ih, iw = img.shape[:2]
    side = max(w * iw, h * ih) * (1 + 2 * pad)
    side = max(side, 2.0)
    x1 = int(round(cx * iw - side / 2))
    y1 = int(round(cy * ih - side / 2))
    x2 = int(round(cx * iw + side / 2))
    y2 = int(round(cy * ih + side / 2))
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(iw, max(x1 + 2, x2)), min(ih, max(y1 + 2, y2))
    x1, y1 = min(x1, iw - 2), min(y1, ih - 2)
    return cv2.resize(img[y1:y2, x1:x2], (size, size), interpolation=cv2.INTER_AREA)


def _read_labels(path):
    rows = []
    with open(path) as f:
        for line in f:
            parts = line.split()
            if len(parts) == 5:
                rows.append((int(float(parts[0])), *map(float, parts[1:])))
    return rows


def prepare(zip_path, out_dir):
    """Build both datasets; returns counts {'detector': {split: n}, 'classifier': {split: {stage: n}}}."""
    if os.path.exists(out_dir):
        shutil.rmtree(out_dir)
    det_dir = os.path.join(out_dir, 'detector')
    cls_dir = os.path.join(out_dir, 'classifier')
    counts = {'detector': {}, 'classifier': {}}

    src = tempfile.mkdtemp(prefix='pongleng_')
    try:
        with zipfile.ZipFile(zip_path) as z:
            for member in z.namelist():
                low = member.lower()
                if low.endswith(('.jpg', '.jpeg', '.png', '.txt')) and '..' not in member:
                    z.extract(member, src)

        for split, cls_split in SPLITS.items():
            img_src = os.path.join(src, split, 'images')
            lbl_src = os.path.join(src, split, 'labels')
            img_dst = os.path.join(det_dir, split, 'images')
            lbl_dst = os.path.join(det_dir, split, 'labels')
            os.makedirs(img_dst)
            os.makedirs(lbl_dst)
            for stage in STAGES:
                os.makedirs(os.path.join(cls_dir, cls_split, stage))
            counts['classifier'][cls_split] = {s: 0 for s in STAGES}
            n_images = 0
            if not os.path.isdir(img_src):
                counts['detector'][split] = 0
                continue
            for name in sorted(os.listdir(img_src)):
                stem, _ = os.path.splitext(name)
                img_path = os.path.join(img_src, name)
                img = cv2.imread(img_path)
                if img is None:
                    continue
                shutil.copy(img_path, os.path.join(img_dst, name))
                n_images += 1
                lbl_path = os.path.join(lbl_src, stem + '.txt')
                rows = _read_labels(lbl_path) if os.path.isfile(lbl_path) else []
                with open(os.path.join(lbl_dst, stem + '.txt'), 'w') as f:
                    for cid, cx, cy, w, h in rows:
                        f.write('0 %.6f %.6f %.6f %.6f\n' % (cx, cy, w, h))
                for i, (cid, cx, cy, w, h) in enumerate(rows):
                    stage = CLASS_MAP.get(cid)
                    if stage is None:
                        continue
                    crop = crop_box(img, cx, cy, w, h)
                    cv2.imwrite(os.path.join(cls_dir, cls_split, stage, '%s_%d.jpg' % (stem, i)), crop)
                    counts['classifier'][cls_split][stage] += 1
            counts['detector'][split] = n_images
    finally:
        shutil.rmtree(src, ignore_errors=True)

    with open(os.path.join(det_dir, 'data.yaml'), 'w') as f:
        root = os.path.abspath(det_dir).replace('\\', '/')
        f.write("path: %s\ntrain: train/images\nval: valid/images\ntest: test/images\n\n"
                "nc: 1\nnames: ['chili']\n" % root)
    return counts


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    counts = prepare(argv[1], argv[2])
    print('Detector images:', counts['detector'])
    for split, c in counts['classifier'].items():
        print('Classifier %-5s' % split, c)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
