# Chili ripeness models

Two small models for the SmartFarm camera (see
`docs/superpowers/specs/2026-12-01-camera-ripeness-design.md`):

1. **Detector** — finds every chili in a photo (one class, `chili`).
2. **Ripeness classifier** — looks at one chili's cut-out: `unripe`, `half_ripe`, `ripe`.

Both are YOLOv8 nano, trained on this PC's CPU, exported to ONNX and run on the
Raspberry Pi with OpenCV's DNN module (`ml/models/` → `~/project/models/` on the Pi).

## Dataset credit

Chili ripeness model trained on the **Pongleng** dataset by "Maturity level of Chili"
(Roboflow Universe, https://universe.roboflow.com/maturity-level-of-chili/pongleng),
licensed **CC BY 4.0**. The images are not stored in this repository.

Export used: `Pongleng.v8-900-.yolov8.zip` (Roboflow v8, 908 images, 416×416).
Class ids in that export: 0 = Half-ripe, 1 = Ripe, 2 = Unripe.

After `prepare_data.py`:

| Split | Detector images | Unripe | Half-ripe | Ripe |
|---|---|---|---|---|
| train | 632 | 831 | 437 | 218 |
| val   | 179 | 224 | 114 | 82 |
| test  | 97  | 110 | 50  | 37 |

## Licences

Training uses **Ultralytics** (AGPL-3.0). Fine for this school project; check the
licence before any commercial use.

## Setup (Windows, Python 3.11)

```powershell
C:\Users\<you>\AppData\Local\Programs\Python\Python311\python.exe -m venv ml\.venv
ml\.venv\Scripts\python -m pip install -r ml\requirements.txt
```

Versions used: ultralytics 8.4.225, torch 2.15.0+cpu, opencv-python 5.1, numpy 2.4.6, onnx 1.23.2.

## Steps

```powershell
ml\.venv\Scripts\python ml\prepare_data.py "$env:USERPROFILE\Downloads\Pongleng.v8-900-.yolov8.zip" ml\data
ml\.venv\Scripts\python -m unittest discover -s ml -p "test_*.py" -v
```

## Train and check

```powershell
ml\.venv\Scripts\python ml\train.py --data ml\data --out ml\models
ml\.venv\Scripts\python ml\check_onnx.py ml\models ml\data
```

`train.py` takes about 4 hours on this PC's CPU and writes the ONNX models plus
`ml/models/metrics.json`. `check_onnx.py` confirms OpenCV DNN (the Pi's code path)
gives the same boxes and stages as Ultralytics.

## Results (`chili-v1`, test split)

| Model | Measure | Result | Bar |
|---|---|---|---|
| Detector | mAP50 | 0.850 | ≥ 0.80 |
| Classifier | accuracy | 0.965 | ≥ 0.80 |
| Classifier | recall, ripe | 1.00 | ≥ 0.75 |
| Classifier | recall, half-ripe | 0.86 | — |
| Classifier | recall, unripe | 1.00 | — |

ONNX check: 5 of 5 test images matched (box IoU 1.000, same stage).
