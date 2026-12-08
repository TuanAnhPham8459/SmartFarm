"""Tests for prepare_data.py. Run: ml/.venv/Scripts/python -m unittest discover -s ml -p "test_*.py" -v"""
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prepare_data import CLASS_MAP, crop_box, prepare, remap_label_line  # noqa: E402

DATA_YAML = """train: ../train/images
val: ../valid/images
test: ../test/images

nc: 3
names: ['Half-ripe', 'Ripe', 'Unripe']
"""


def make_zip(path):
    """Tiny Pongleng-shaped zip: one image per split, plus an empty-label image in train."""
    tmp = tempfile.mkdtemp()
    try:
        img = np.full((416, 416, 3), 200, np.uint8)
        labels = {
            'train': ['2 0.5 0.5 0.2 0.3', '0 0.2 0.2 0.1 0.1'],   # unripe + half-ripe
            'valid': ['1 0.6 0.6 0.2 0.2'],                          # ripe
            'test': ['2 0.98 0.5 0.1 0.2'],                          # unripe touching right edge
        }
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('data.yaml', DATA_YAML)
            for split, lines in labels.items():
                name = 'img_%s.jpg' % split
                ok, buf = cv2.imencode('.jpg', img)
                z.writestr('%s/images/%s' % (split, name), buf.tobytes())
                z.writestr('%s/labels/img_%s.txt' % (split, split), '\n'.join(lines) + '\n')
            ok, buf = cv2.imencode('.jpg', img)
            z.writestr('train/images/empty.jpg', buf.tobytes())
            z.writestr('train/labels/empty.txt', '')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class PrepareTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.zip = os.path.join(self.dir, 'pongleng.zip')
        make_zip(self.zip)
        self.out = os.path.join(self.dir, 'out')

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_class_map(self):
        self.assertEqual(CLASS_MAP, {0: 'half_ripe', 1: 'ripe', 2: 'unripe'})

    def test_remap_label_line(self):
        self.assertEqual(remap_label_line('2 0.5 0.5 0.2 0.3'), '0 0.5 0.5 0.2 0.3')

    def test_crop_box_size_and_clamp(self):
        img = np.zeros((416, 416, 3), np.uint8)
        crop = crop_box(img, 0.99, 0.5, 0.1, 0.2)
        self.assertEqual(crop.shape, (128, 128, 3))

    def test_prepare_writes_detector_and_classifier(self):
        prepare(self.zip, self.out)
        det = os.path.join(self.out, 'detector')
        with open(os.path.join(det, 'data.yaml')) as f:
            yaml_text = f.read()
        self.assertIn('nc: 1', yaml_text)
        self.assertIn("'chili'", yaml_text)
        for split in ('train', 'valid', 'test'):
            for name in os.listdir(os.path.join(det, split, 'labels')):
                with open(os.path.join(det, split, 'labels', name)) as f:
                    for line in f.read().split('\n'):
                        if line.strip():
                            self.assertTrue(line.startswith('0 '), line)
        cls = os.path.join(self.out, 'classifier')
        self.assertEqual(len(os.listdir(os.path.join(cls, 'val', 'ripe'))), 1)
        self.assertEqual(len(os.listdir(os.path.join(cls, 'train', 'unripe'))), 1)
        self.assertEqual(len(os.listdir(os.path.join(cls, 'train', 'half_ripe'))), 1)
        self.assertEqual(len(os.listdir(os.path.join(cls, 'test', 'unripe'))), 1)

    def test_empty_label_file_kept_for_detector_no_crops(self):
        counts = prepare(self.zip, self.out)
        det_train = os.path.join(self.out, 'detector', 'train', 'images')
        self.assertIn('empty.jpg', os.listdir(det_train))
        self.assertEqual(counts['classifier']['train'], {'unripe': 1, 'half_ripe': 1, 'ripe': 0})


if __name__ == '__main__':
    unittest.main()
