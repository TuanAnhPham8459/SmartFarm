# Camera ripeness detection — design

Date: 2026-12-01
Size: project (model training + Pi service + Firestore + app UI)
Branch: `feature/ripeness-camera` (from `feature/auto-watering`)

## Intent

The webcam becomes the **main** way to judge ripeness. The OPT4048 color sensor
only works pressed close to one fruit; the camera sees the whole plant. A trained
model finds each fruit in the picture, judges its ripeness by how it looks, and
everything is sent to the app. The user wants more crops later (tomato next);
the first crop is **chili**, because the user has a chili plant now and no tomato.
The user's chili is **Thai chili: green when unripe, red when ripe** — the same
kind of small chili and colour change as the Pongleng dataset.
Later, ripeness history feeds a "next harvest" prediction (separate project).

## Goals

- On the Pi, every 10 minutes while there is enough light: take a camera
  snapshot, find every chili, give each one a ripeness stage and confidence.
- Send the results to the app: per fruit (crop, stage, confidence, box), counts
  per stage, and the photo with boxes drawn on it.
- A "Ripeness" card on the app's Home screen; an alert when a chili first
  becomes Ripe.
- Built so adding a crop later = one more detector class + one more ripeness
  classifier, without redesign.
- Keep a small ripeness history (no images) for the future harvest prediction.

## Non-goals

- Tomato or any crop other than chili (comes later; the design must allow it).
- Harvest-date prediction (separate project).
- Analysing the live video continuously; a Coral/TPU accelerator (the user
  doesn't have one).
- Training on the user's own photos now (later improvement; the user asked to
  start with the public dataset).
- Removing the color-sensor ripeness code (it stays as a backup).

## Anti-goals

- A "Ripe" alert storm: the same fruit flipping Half-ripe ↔ Ripe between checks
  must not produce repeated alerts.
- Silently stale results: the app must make clear how old the last check is,
  and when checks are paused (dark, camera down, Pi off).
- Slowing down or crashing the sensor program: a model or camera failure must
  never stop `hardware_program.py` (it stops everything if a worker exits).
- Committing the dataset or credentials to git.

## Constraints (found in the project)

- **Pi:** Raspberry Pi 4 Model B (4 cores, 4 GB RAM, 20 GB free), Raspberry Pi OS 11,
  Python 3.9.2, project in `~/project` with `venv`. Installed in the venv:
  `tflite_runtime` **2.5.0.post1** (old), numpy 1.26.4, OpenCV 4.11, Pillow,
  requests, firebase_admin 7.7. No TPU attached. SSH alias `smartfarm-pi`.
- **Camera:** Logitech C922 served by uStreamer on port 8080 (started by hand);
  `http://127.0.0.1:8080/snapshot` returns a 1280×720 JPEG.
  A test snapshot (2026-12-01, indoor ceiling lights, taken with the user's
  permission and deleted afterwards) showed chilis held close to the camera at
  roughly 100×330 px each; the plant's final position isn't set yet, so 640 px
  input is kept for fruits further away. Frames can contain people and a room in
  the background: the annotated photo sent to the app is the full frame, so the
  camera should point at the plant.
- **PC (training):** Windows 11, AMD Radeon 740M integrated GPU (no CUDA), 30 GB RAM.
  Local Python is MSYS 3.14 without numpy; training needs its own environment.
- **Dataset:** Pongleng v8 (Roboflow Universe, "Maturity level of Chili"),
  **CC BY 4.0** (attribution required), YOLOv8 export, downloaded by the user to
  `~/Downloads/Pongleng.v8-900-.yolov8.zip` (14 MB). 908 images resized to
  416×416 (stretched); splits train 632 / valid 179 / test 97; 1,197 boxes:
  Unripe 813, Half-ripe 252, **Ripe 133** (imbalanced). Class ids in the export:
  0 = Half-ripe, 1 = Ripe, 2 = Unripe. Photos: small upright chilis on potted
  plants plus picked chilis on a white table. Two label files are empty.
- **Firestore rules:** catch-all `allow read, write: if request.auth != null` covers
  any new collection; the Pi uses the Admin SDK (bypasses rules).
- **App:** Java, minSdk 31, Material 3, English + French, portrait + landscape
  Home layouts (`layout/home.xml`, `layout-land/home.xml`). Existing color-sensor
  ripeness: `FruitStatus` (Unripe/Ripening/Ripe/Overripe) and
  `Home.handleFruitAlert` (alert after 3 stable readings, de-duplicated per
  device via SharedPreferences, saved through `AlertManager`).
- **Pi program:** `hardware_program.py` runs one thread per job; shared
  `get_firestore_client()`; `state.lux` from the VEML7700.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| A | One detector trained on crop×stage classes (`chili_unripe`, …) | One model, simplest runtime; every new crop retrains everything and classes multiply |
| **B (chosen)** | Two steps: a **crop detector** (what/where is each fruit) + a **per-crop ripeness classifier** on each fruit's cut-out | New crop = one detector class + one small classifier with its own stages; two kinds of model to manage |
| C | Color thresholds only (OpenCV) | No training, but green fruit can't be told apart from leaves; rejected |

The user chose **B**, starting with chili.

## Design

### Models (trained on the PC, run on the Pi)

- **Detector:** YOLOv8 nano (`yolov8n`), **one class `chili`** (all Pongleng boxes
  merged). Trained and run at **640×640** input (not 416), so chilis that are small
  in a whole-plant 1280×720 frame keep enough pixels; about 2–4 s per check on the
  Pi CPU, fine every 10 minutes.
- **Chili ripeness classifier:** YOLOv8 nano classification (`yolov8n-cls`), 3 classes
  **`unripe`, `half_ripe`, `ripe`**, trained on box cut-outs from Pongleng
  (box enlarged by 10 %, squared, resized to 128×128). Ripe is under-represented:
  balance it in training (oversampling or class weights) and report per-class
  results.
- **Runtime format (my call, after the builder check):** export both models to
  **ONNX** and run them on the Pi with **OpenCV's DNN module** (`cv2.dnn`,
  OpenCV 4.11 already in the venv; Pi OS is 64-bit aarch64). Nothing has to be
  installed on the Pi. The Pi's `tflite_runtime 2.5` is too old for current
  Ultralytics TFLite exports, so TFLite is not used. Keep the model loading behind
  one small function so another backend could be swapped in later.
- **Training environment:** a separate Python 3.11/3.12 virtual environment in
  `ml/.venv` (git-ignored) with `ultralytics` (CPU PyTorch). Estimated 1–2 h for
  both models on this PC's CPU. Google Colab is the fallback if local training is
  too slow.
- **Quality bar** (on Pongleng's test split): detector mAP50 ≥ 0.80; classifier
  overall accuracy ≥ 0.80 and **Ripe recall ≥ 0.75**. If not met, report the
  numbers to the user before deploying.
- **Compatibility:** the exported `.onnx` files must load with `cv2.dnn.readNetFromONNX`
  on the Pi (export with an opset OpenCV 4.11 supports, e.g. 12) and give the same
  boxes/classes as Ultralytics on a few test images. **Ask the user before
  installing or upgrading anything on the Pi.**
- **License notes:** Pongleng is CC BY 4.0 → credit in `ml/README.md` and the
  app's Help/About text. Ultralytics is AGPL-3.0; fine for this school project,
  noted in `ml/README.md`.

### Repo layout

```
ml/
  README.md              how to train, dataset credit, results table
  prepare_data.py        unzip Pongleng → detector set (1 class) + classifier crops
  train.py               train both models, evaluate, export TFLite, write metrics.json
  .gitignore             data/, runs/, .venv/
  models/                exported chili_detector.onnx, chili_ripeness.onnx,
                         labels + metrics.json   (committed; small)
hardware/firmware/
  ripeness.py            pure logic: YOLO output decoding, NMS, crops, smoothing,
                         Firestore payload (numpy + OpenCV; no TFLite import at top)
  ripeness_worker.py     thread: snapshot → models (cv2.dnn) → Firestore
  test_ripeness.py       unit tests (numpy/OpenCV only; run on PC and Pi)
```

The Pi gets `ml/models/*` copied to `~/project/models/`.

### Pi service (thread inside `hardware_program.py`)

- New `('Ripeness', ripeness_worker, …)` task. Never exits before `stop_event`;
  logs and continues on any error.
- Every **600 s**: if `state.lux` is known and **≥ 20 lux**, fetch the snapshot
  (timeout 5 s); otherwise record status `too_dark`. If the camera can't be
  reached: status `camera_unavailable`. If models fail to load: status
  `model_unavailable` (and keep retrying every cycle).
- Run the detector (letterbox to 640, confidence ≥ 0.35, NMS IoU 0.5), then for
  each box (max 30) the ripeness classifier on its cut-out.
- **Fruit tracking and smoothing (anti alert-storm; my call after the builder check):**
  - Fruits are matched between checks by box overlap (IoU ≥ 0.3) and get a
    stable id. A fruit not seen is **remembered for 3 missed checks** (30 min)
    before it is dropped, so a leaf or a lighting change doesn't make it "new".
  - A fruit becomes **Ripe** only after **2 consecutive** Ripe classifications, and
    then **stays Ripe** (stages only move forward: unripe → half_ripe → ripe).
  - Each time a tracked fruit becomes Ripe, a persistent counter `ripeEvents`
    increases by 1. A newly appearing fruit after harvest is a new fruit, so a
    re-ripening plant alerts again.
  - Tracking state and `ripeEvents` are saved to `ripeness_state.json` next to the
    script (like `watering_state.json`), so a restart doesn't re-alert; a
    missing/corrupt file starts fresh with `ripeEvents` kept at its Firestore value
    if available, else 0.
  - The counts use the smoothed stages of fruits seen in this check.
- Draw boxes and labels on the snapshot (color per stage), downscale to max
  640 px wide, JPEG quality 70.
- CPU use: run inference at most once per cycle; set the TFLite interpreter to
  2 threads so the sensor threads keep running.

### Firestore

`ripeness/{FIRESTORE_DEVICE_ID}` — latest result (overwritten each cycle):

| Field | Type | Meaning |
|---|---|---|
| `checkedAt` | number (Unix ms) | when this check ran |
| `status` | string | `ok`, `too_dark`, `camera_unavailable`, `model_unavailable` |
| `crop` | string | `chili` |
| `fruits` | array of maps | each: `stage` (`unripe`/`half_ripe`/`ripe`), `confidence` (0–1), `box` [x1,y1,x2,y2] as 0–1 fractions of the image |
| `counts` | map | `{unripe: n, half_ripe: n, ripe: n}` |
| `imageJpeg` | string | base64 JPEG of the annotated photo (≤ ~150 KB); omitted when status ≠ `ok` (previous image is then kept: write with merge) |
| `modelVersion` | string | e.g. `chili-v1` |
| `ripeEvents` | number | grows by 1 each time a tracked fruit becomes Ripe (never decreases) |

The annotated photo is stored **in the Firestore document** (base64), not in
Firebase Storage: no Storage rules or extra SDK setup needed, and the image is
small. Must stay well under Firestore's 1 MiB document limit.

`ripeness/{id}/history/{checkedAt}` — one small document per `ok` check, without
the image: `checkedAt`, `counts`, `fruits` (stage + confidence only). For the
future harvest prediction. (~144 documents/day.)

### App

- **Model:** `RipenessModel` (Firestore bean) for the latest document;
  `RipenessManager.listen(deviceId, callback)` like the other managers.
- **Home "Ripeness" card**, between the sensor grid and "Recent alerts", in both
  portrait and landscape layouts:
  - Header "Ripeness" + "Updated 12 min ago".
  - The annotated photo (16:9 area, decoded from `imageJpeg`); tap → full-screen
    image dialog.
  - One line of counts: "1 Ripe · 1 Half-ripe · 1 Unripe" (only non-zero stages).
  - States: no document → "Waiting for the first check"; `ok` with 0 fruits →
    "No chilis in view"; `too_dark` → "Paused – too dark for the camera";
    `camera_unavailable` → "Camera not reachable"; `model_unavailable` →
    "Ripeness model not loaded"; `checkedAt` older than 30 min → the time line
    is shown in the warning color.
- **Alert:** when `ripeEvents` is greater than the last value the app saw (stored
  per device in SharedPreferences, like `PREF_LAST_FRUIT_STATUS`), save one alert
  "Chili ready to harvest" through the existing `AlertManager` (severity `Warning`)
  and store the new value. The first time the app sees a device it only stores the
  value (no alert for old events).
- **Color-sensor alerts:** while a camera result newer than 30 minutes exists, the
  existing color-sensor `handleFruitAlert` does not raise alerts (camera is the
  main source; avoids two alerts for one event).
- Strings in English and French; dataset credit added to the Help screen.

## Testing

- **ml/**: `train.py` writes `metrics.json`; the quality bar above is checked
  and reported.
- **Pi logic (`test_ripeness.py`, PC + Pi):** YOLO output decoding on a synthetic
  tensor; NMS; letterbox → original-coordinate mapping; cut-out clamping at
  image edges; smoothing (Ripe only after 2 checks, IoU matching, new fruit,
  fruit disappears); payload builder (counts, rounding, image size limit); dark /
  camera-down / model-down status payloads; worker never raises.
- **Pi on device:** load both `.onnx` files with `cv2.dnn` and run one real snapshot
  end to end (no pump involved — safe to run).
- **Real-plant check (informational, not blocking):** run the models on a few real
  snapshots of the user's plant and show the user the annotated photos and what was
  found. Public-data results may not match the user's chili variety; training on the
  user's own photos is the planned improvement.
- **App:** unit tests for the card text (counts line, "updated" text, state
  strings) and the Ripe-transition alert rule; full suite green.

## Left to the builder

- Exact training hyper-parameters (epochs, augmentation) as long as the quality
  bar and the Ripe balancing are met.
- Box colors and label style on the photo; full-screen image dialog details.
- Exact Java class names beyond those above.

## Calls made (not decided by the user)

- Detector + classifier = YOLOv8 nano (Ultralytics, AGPL-3.0), trained on this PC's CPU.
- Run as ONNX with OpenCV DNN on the Pi (no installs); 640 px detector input.
- Fruit tracking: sticky Ripe, 3-check memory, `ripeEvents` counter persisted on the Pi;
  app alerts on `ripeEvents` growth.
- Every 10 min, only at ≥ 20 lux; Ripe needs 2 consecutive checks.
- Photo stored as base64 in Firestore instead of Firebase Storage.
- History without images in `ripeness/{id}/history`.
- Home card placement, states, and the "Chili ready to harvest" alert; color-sensor
  alerts muted while camera results are fresh.
- Stages Unripe / Half-ripe / Ripe come from the dataset (the user didn't pick
  stages).
- Branch from `feature/auto-watering`.
