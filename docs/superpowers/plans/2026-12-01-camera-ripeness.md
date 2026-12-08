# Camera Ripeness Detection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every 10 minutes the Pi photographs the chili plant, finds each chili, judges its ripeness, and the app's Home screen shows the annotated photo, counts per stage, and alerts once per newly ripe chili.

**Architecture:** Two YOLOv8-nano models trained on this PC from the Pongleng dataset (a one-class chili detector and a 3-class ripeness classifier) are exported to ONNX and run on the Pi with OpenCV DNN. Pure logic (`ripeness.py`: decoding, cut-outs, tracking, payload) is unit-tested; a worker thread in `hardware_program.py` writes `ripeness/{id}` (+ history) to Firestore. The app reads that document into a Home card.

**Tech Stack:** Python 3.11/3.12 + `ultralytics` (CPU) in `ml/.venv` for training; Pi: Python 3.9, numpy 1.26, OpenCV 4.11 `cv2.dnn`; Android Java, Material 3, JUnit 4 + Robolectric.

**Spec:** `docs/superpowers/specs/2026-12-01-camera-ripeness-design.md`

## Global Constraints

- Pi code runs on **Python 3.9.2** with only what's installed (numpy 1.26.4, OpenCV 4.11, requests, firebase_admin 7.7). **No installs or upgrades on the Pi without asking the user.** `ripeness.py` must not import `firebase_admin`/`google.cloud` at module level.
- Dataset: `~/Downloads/Pongleng.v8-900-.yolov8.zip`, CC BY 4.0. Export class ids: **0 = Half-ripe, 1 = Ripe, 2 = Unripe**. Never commit images; credit in `ml/README.md` and the app Help screen: "Chili ripeness model trained on the Pongleng dataset by 'Maturity level of Chili' (Roboflow Universe), CC BY 4.0."
- Stages (exact strings): `unripe`, `half_ripe`, `ripe` (order of ripeness: unripe < half_ripe < ripe). Crop: `chili`. `modelVersion`: `chili-v1`.
- Values: detector input **640**, conf **0.35**, NMS IoU **0.5**, max **30** fruits; cut-out padding **10 %**, squared, **128×128**; check every **600 s**, only at lux **≥ 20**; snapshot `http://127.0.0.1:8080/snapshot`, timeout **5 s**; match IoU **≥ 0.3**; Ripe after **2** consecutive Ripe; forget after **3** missed checks; annotated photo max **640 px** wide, JPEG quality **70**, base64 ≤ **200 000** chars; stale after **30 min**; OpenCV DNN threads: **2**.
- Status codes (exact): `ok`, `too_dark`, `camera_unavailable`, `model_unavailable`.
- Firestore: latest `ripeness/{FIRESTORE_DEVICE_ID}` (fields `checkedAt`, `status`, `crop`, `fruits[{stage, confidence, box}]`, `counts{unripe, half_ripe, ripe}`, `imageJpeg`, `modelVersion`, `ripeEvents`), written with `merge=True`; history `ripeness/{id}/history/{checkedAt}` (no image) for `ok` checks only.
- Models committed to `ml/models/`: `chili_detector.onnx`, `chili_ripeness.onnx`, `chili_ripeness_labels.json`, `metrics.json`. On the Pi: `~/project/models/`.
- Quality bar (Pongleng test split): detector mAP50 ≥ 0.80; classifier accuracy ≥ 0.80 and Ripe recall ≥ 0.75. If missed: stop and report numbers to the user before deploying.
- Ultralytics is AGPL-3.0 — note in `ml/README.md`.
- App strings in English and French; Home changes in both `layout/home.xml` and `layout-land/home.xml`.
- **Ask the user before the first end-to-end run on the Pi that uploads a photo to Firestore** (camera frames can show people/room).

## Review Focus

1. A chili at the very edge of the photo (box touching or crossing the border) → cut-out is clamped, no crash, no empty crop. → Task 3 `test_crop_at_image_edge`.
2. A ripe chili hidden by a leaf for 1–3 checks then visible again → same fruit, still Ripe, **no second alert**; after 4 missed checks it's forgotten. → Task 3 `test_missed_checks_keep_fruit_then_forget`.
3. Snapshot endpoint returns an error page or garbage bytes → status `camera_unavailable`, previous photo kept, no exception. → Task 4 `test_bad_snapshot_bytes_is_camera_unavailable`.
4. `ripeness_state.json` corrupt or missing after a restart → fresh tracker, but `ripeEvents` continues from the Firestore value so the app doesn't re-alert or go backwards. → Task 4 `test_ripe_events_seeded_from_firestore_when_state_missing`.
5. A busy photo makes the annotated JPEG too large → re-encoded smaller until within 200 000 base64 chars. → Task 3 `test_annotated_image_stays_under_limit`.

---

### Task 1: Training environment and data preparation

**Files:**
- Create: `ml/README.md`, `ml/.gitignore` (`data/`, `runs/`, `.venv/`, `*.pt` except none needed), `ml/requirements.txt` (`ultralytics`, `onnx`, `opencv-python`), `ml/prepare_data.py`
- Test: `ml/test_prepare_data.py`

**Interfaces:**
- Produces:
  - `prepare_data.py` CLI: `python ml/prepare_data.py ZIP_PATH OUT_DIR` → creates `OUT_DIR/detector/{train,valid,test}/{images,labels}` + `OUT_DIR/detector/data.yaml` (`nc: 1`, `names: ['chili']`, absolute paths) and `OUT_DIR/classifier/{train,val,test}/{unripe,half_ripe,ripe}/*.jpg` (Ultralytics classify layout; note `valid` → `val`).
  - Functions: `CLASS_MAP = {0: 'half_ripe', 1: 'ripe', 2: 'unripe'}`; `remap_label_line(line: str) -> str` (class id → `0`, coordinates unchanged); `crop_box(img, cx, cy, w, h, pad=0.10, size=128) -> np.ndarray` (YOLO-normalised box → padded square crop, clamped to image, resized); returns counts per split/class (`dict`) and prints them.
  - Empty label files: image kept for the detector (background), no crops.
- Environment: `ml/.venv` created with Python 3.12 (or 3.11) — e.g. `py -3.12 -m venv ml/.venv` or `uv venv --python 3.12 ml/.venv`; install `ml/requirements.txt`. If no 3.11/3.12 interpreter exists, ask the user before installing one.

- [ ] **Step 1: Create the venv and install requirements**; record versions in `ml/README.md`.

Run: `ml/.venv/Scripts/python -c "import ultralytics, cv2, numpy; print(ultralytics.__version__)"`
Expected: a version string, no error.

- [ ] **Step 2: Write the failing tests** (`unittest`; build a tiny synthetic zip in a temp dir: `data.yaml` with 3 names, one 416×416 image per split, labels with one box of each class id and one empty label file):

```python
def test_remap_label_line(self): assert remap_label_line('2 0.5 0.5 0.2 0.3') == '0 0.5 0.5 0.2 0.3'
def test_crop_box_size_and_clamp(self): # box touching the right edge → crop shape (128,128,3)
def test_prepare_writes_detector_and_classifier(self):
    # detector/data.yaml has nc 1 and names ['chili']; all label lines start with '0 '
    # classifier/val/ripe has 1 crop from the valid split's class-1 box; train/unripe has the class-2 crop
def test_empty_label_file_kept_for_detector_no_crops(self):
```

- [ ] **Step 3: Run to verify they fail**

Run: `ml/.venv/Scripts/python -m unittest discover -s ml -p "test_*.py" -v`
Expected: `ModuleNotFoundError: No module named 'prepare_data'`

- [ ] **Step 4: Implement `prepare_data.py`.** Extract the zip into a fresh temp dir (untrusted data: never execute anything from it), read only `*.jpg`/`*.txt`.

- [ ] **Step 5: Run tests (PASS), then prepare the real data**

Run: `ml/.venv/Scripts/python ml/prepare_data.py "$USERPROFILE/Downloads/Pongleng.v8-900-.yolov8.zip" ml/data`
Expected: detector images 632/179/97; classifier crop totals per class ≈ unripe 813, half_ripe 252, ripe 133 (minus boxes in empty/odd files).

- [ ] **Step 6: Commit** (no data)

```bash
git add ml/README.md ml/.gitignore ml/requirements.txt ml/prepare_data.py ml/test_prepare_data.py
git commit -m "feat(ml): Pongleng data preparation for chili detector and ripeness classifier"
```

---

### Task 2: Train, evaluate and export the two models

**Files:**
- Create: `ml/train.py`, `ml/check_onnx.py`
- Create (outputs, committed): `ml/models/chili_detector.onnx`, `ml/models/chili_ripeness.onnx`, `ml/models/chili_ripeness_labels.json`, `ml/models/metrics.json`
- Modify: `ml/README.md` (results table, how to retrain)

**Interfaces:**
- Consumes: Task 1 `ml/data/detector/data.yaml`, `ml/data/classifier/`.
- Produces:
  - `chili_detector.onnx`: input `1×3×640×640` float32 RGB 0–1; output `1×5×N` (cx, cy, w, h in input pixels, score).
  - `chili_ripeness.onnx`: input `1×3×128×128` float32 RGB 0–1; output `1×3` probabilities in the order of `chili_ripeness_labels.json` (a JSON list, e.g. `["half_ripe", "ripe", "unripe"]`).
  - `metrics.json`: `{"detector": {"map50": float}, "classifier": {"accuracy": float, "recall": {"unripe": float, "half_ripe": float, "ripe": float}}, "passed": bool}`.
- `train.py`: detector `yolov8n.pt`, `imgsz=640`, `device='cpu'`, epochs ~60 with early stopping; classifier `yolov8n-cls.pt`, `imgsz=128`, balance Ripe by **oversampling ripe crops ×4 in a train copy** (Ultralytics classify has no class weights); evaluate both on the **test** split; export `format='onnx', opset=12, simplify=True, dynamic=False`; write `metrics.json` with `passed` = quality bar.
- `check_onnx.py`: loads both ONNX files with `cv2.dnn.readNetFromONNX`, runs 5 test images, prints boxes/classes next to Ultralytics' own predictions; exits non-zero if any image's top detection differs by IoU < 0.9 or the class differs.

- [ ] **Step 1: Implement `train.py` and run it in the background** (long: 1–2 h)

Run: `ml/.venv/Scripts/python ml/train.py --data ml/data --out ml/models` (run in background, log to `ml/runs/train.log`)
Expected: `ml/models/metrics.json` written.

- [ ] **Step 2: Read `metrics.json` against the quality bar.** If `passed` is false: stop, report the numbers to the user, ask how to proceed (more epochs, different balance, or accept).

- [ ] **Step 3: Implement and run `check_onnx.py`**

Run: `ml/.venv/Scripts/python ml/check_onnx.py ml/models ml/data`
Expected: exit 0, five matching lines.

- [ ] **Step 4: Commit models and results** (model files are a few MB each)

```bash
git add ml/train.py ml/check_onnx.py ml/models ml/README.md
git commit -m "feat(ml): train and export chili detector and ripeness classifier (ONNX)"
```

---

### Task 3: Ripeness logic on the Pi (pure, tested)

**Files:**
- Create: `hardware/firmware/ripeness.py`
- Test: `hardware/firmware/test_ripeness.py` (needs numpy + OpenCV: run with `ml/.venv` Python on the PC and with the Pi venv)

**Interfaces:**
- Produces (in `ripeness.py`; constants from Global Constraints with names `DET_SIZE, DET_CONF, NMS_IOU, MAX_FRUITS, CROP_PAD, CROP_SIZE, CHECK_S, MIN_LUX, MATCH_IOU, RIPE_CONFIRM, MISS_LIMIT, IMG_MAX_W, JPEG_QUALITY, MAX_IMAGE_B64, STAGES, MODEL_VERSION`):
  - `letterbox(img: np.ndarray, size: int = DET_SIZE) -> Tuple[np.ndarray, float, Tuple[int, int]]` — returns RGB float32 blob-ready image `size×size`, scale, (pad_x, pad_y); pad value 114.
  - `decode_detections(output: np.ndarray, scale: float, pad: Tuple[int, int], orig_wh: Tuple[int, int], conf: float = DET_CONF, iou: float = NMS_IOU) -> List[Tuple[Tuple[float, float, float, float], float]]` — `output` shape `(1, 5, N)` or `(1, N, 5)`; boxes in original pixels `(x1, y1, x2, y2)` clamped to the image; NMS via `cv2.dnn.NMSBoxes`; at most `MAX_FRUITS`, highest score first.
  - `crop_fruit(img: np.ndarray, box: Tuple[float, float, float, float]) -> np.ndarray` — padded square cut-out, clamped, `CROP_SIZE×CROP_SIZE×3`; never empty (min 2 px source).
  - `probs_to_stage(probs: np.ndarray, labels: List[str]) -> Tuple[str, float]` — softmax if values don't already sum to ~1; returns best label and its probability.
  - `@dataclass Fruit: stage: str; confidence: float; box: Tuple[float, float, float, float]` (box as 0–1 fractions).
  - `class FruitTracker`: `__init__(self, state: Optional[dict] = None, ripe_events: int = 0)`; `update(self, detections: List[Tuple[Tuple[float,float,float,float], str, float]]) -> List[Fruit]` (input boxes 0–1; returns smoothed fruits seen in this check); property `ripe_events -> int`; `to_state(self) -> dict` (JSON-safe).
  - `build_payload(now_ms: int, status: str, fruits: List[Fruit], ripe_events: int, image_b64: Optional[str]) -> dict` — always `checkedAt`, `status`, `crop`, `modelVersion`, `ripeEvents`; for `ok` also `fruits` (`confidence` rounded 2, `box` rounded 3), `counts` (all three keys); `imageJpeg` only when given.
  - `history_doc(payload: dict) -> dict` — `checkedAt`, `counts`, `fruits` with only `stage` + `confidence`.
  - `annotate_and_encode(img: np.ndarray, fruits: List[Fruit]) -> str` — draw boxes + labels (colour per stage), resize to ≤ `IMG_MAX_W` wide, JPEG 70; if base64 > `MAX_IMAGE_B64`, retry at quality 50, 35, then halve the size; returns base64 str.
  - `class TrackerStore`: `__init__(self, path: str)`; `load(self) -> Optional[dict]` (None if missing/corrupt); `save(self, state: dict) -> None` (tmp + `os.replace`).

Tracker rules (the algorithm the tests pin):
```
match: greedy by IoU (highest first) between existing tracks and detections, only pairs with IoU >= MATCH_IOU
matched track:  raw == 'ripe' → streak += 1 else streak = 0
                candidate = raw if raw != 'ripe' else ('ripe' if streak >= RIPE_CONFIRM else track.stage)
                stage = max(stage, candidate) by STAGES order  (never goes back)
                box = detection box; missed = 0
new detection:  streak = 1 if raw == 'ripe' else 0; stage = raw if raw != 'ripe' else 'half_ripe'
unmatched track: missed += 1; dropped when missed > MISS_LIMIT
ripe_events += 1 whenever a track's stage changes to 'ripe'
returned fruits = tracks matched or created in this update (confidence = that check's classifier probability)
```

- [ ] **Step 1: Write the failing tests:**

```python
def test_letterbox_scale_and_pad(self):           # 1280x720 → scale 0.5, pad (0, 140), shape (640,640,3)
def test_decode_maps_back_to_original(self):      # synthetic (1,5,3) output: one box at input centre → original-pixel box at image centre ±1 px
def test_decode_filters_low_conf_and_nms(self):   # two overlapping boxes 0.9/0.8 + one 0.2 → 1 box kept
def test_decode_accepts_transposed_output(self):  # (1,N,5) gives same result
def test_decode_no_detections(self):              # all scores < conf → []
def test_crop_at_image_edge(self):                # box (1270,700,1290,730) on 1280x720 → shape (128,128,3), no exception
def test_probs_to_stage(self):                    # [0.1,0.7,0.2] with labels ['half_ripe','ripe','unripe'] → ('ripe', 0.7); logits [0,5,0] → 'ripe'
def test_ripe_needs_two_checks(self):             # same box ripe once → stage 'half_ripe', ripe_events 0; twice → 'ripe', ripe_events 1
def test_ripe_is_sticky(self):                    # after ripe, a 'half_ripe' raw → still 'ripe', ripe_events stays 1
def test_stage_never_goes_back(self):             # half_ripe then unripe raw → 'half_ripe'
def test_missed_checks_keep_fruit_then_forget(self):  # ripe fruit missing 3 checks then seen → still ripe, ripe_events 1; missing 4 checks then seen → new track (stage from raw), ripe_events unchanged until confirmed again
def test_two_fruits_matched_independently(self):  # two far-apart boxes keep their own stages
def test_state_roundtrip(self):                   # FruitTracker(state=t.to_state(), ripe_events=t.ripe_events) behaves the same next update
def test_tracker_store_corrupt_returns_none(self):
def test_build_payload_ok_and_counts(self):       # counts {'unripe':1,'half_ripe':0,'ripe':1}; confidence/box rounding; imageJpeg present
def test_build_payload_too_dark_has_no_image_or_fruits(self):
def test_history_doc_has_no_image(self):
def test_annotated_image_stays_under_limit(self): # random-noise 1280x720 image + 30 fruits → len(b64) <= 200000, decodes to width <= 640
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd hardware/firmware && ../../ml/.venv/Scripts/python -m unittest test_ripeness -v`
Expected: `ModuleNotFoundError: No module named 'ripeness'`

- [ ] **Step 3: Implement `ripeness.py`** (Python 3.9 syntax; numpy + cv2 only).

- [ ] **Step 4: Run to verify they pass** (same command) → all OK. Also run `test_watering` with the same Python to keep it green.

- [ ] **Step 5: Commit**

```bash
git add hardware/firmware/ripeness.py hardware/firmware/test_ripeness.py
git commit -m "feat(ripeness): detection decoding, cut-outs, fruit tracking and payloads"
```

---

### Task 4: Ripeness worker on the Pi, deploy, on-device check

**Files:**
- Create: `hardware/firmware/ripeness_worker.py`
- Modify: `hardware/firmware/hardware_program.py` (task + Firestore refs)
- Test: `hardware/firmware/test_ripeness.py` (worker tests with fakes)

**Interfaces:**
- Consumes: Task 3 API; Task 2 model files and labels JSON; `hardware_program.get_firestore_client()`, `state.lux`, `stop_event`, `FIRESTORE_DEVICE_ID`.
- Produces (in `ripeness_worker.py`):
  - `class Models`: `__init__(self, model_dir: str)` loads `chili_detector.onnx`, `chili_ripeness.onnx`, labels JSON via `cv2.dnn.readNetFromONNX`, `cv2.setNumThreads(2)`; `detect(self, img_bgr) -> List[(box_px, score)]` (uses `letterbox`/`decode_detections`); `classify(self, crop_bgr) -> (stage, prob)`.
  - `fetch_snapshot(url: str = 'http://127.0.0.1:8080/snapshot', timeout: float = 5.0) -> Optional[np.ndarray]` — `requests.get`, `cv2.imdecode`; None on any error or undecodable bytes.
  - `run_check(now_ms: int, lux: Optional[float], fetch, models, tracker: FruitTracker) -> Tuple[dict, Optional[dict]]` — returns (latest payload, history doc or None). `lux is None or < MIN_LUX` → `too_dark`; `fetch()` None → `camera_unavailable`; `models` None → `model_unavailable`; else `ok` with fruits and image. Never raises (any exception → logs, returns `camera_unavailable`/`model_unavailable` payload as appropriate).
  - `ripeness_worker(stop_event, get_lux, write_latest, write_history, read_latest_ripe_events, store: TrackerStore, load_models, fetch, interval_s: float = CHECK_S) -> None` — on start: `tracker = FruitTracker(store.load(), ripe_events=max(saved, read_latest_ripe_events() or 0))`; models loaded lazily, retried each cycle while None; after every `ok` check `store.save(tracker.to_state() + ripe_events)`; first check runs immediately; never returns before `stop_event`; any write error logged and ignored.
- `hardware_program.py`: add `(ripeness_worker, (...), 'Ripeness')` to `tasks`; `write_latest(p)` = `client.collection('ripeness').document(FIRESTORE_DEVICE_ID).set(p, merge=True, timeout=8)`; `write_history(h)` = `.collection('history').document(str(h['checkedAt'])).set(h, timeout=8)`; `read_latest_ripe_events()` reads that doc's `ripeEvents` (None on error); model dir `Path(__file__).parent / 'models'`; state file `ripeness_state.json`; `get_lux` reads `state.lux` under `state.lock`.

- [ ] **Step 1: Write the failing tests** (append to `test_ripeness.py`; `FakeModels.detect/classify` return scripted values; `fetch` returns a 1280×720 numpy image or None):

```python
def test_run_check_ok(self):                          # payload status 'ok', counts match, imageJpeg present; history doc returned
def test_run_check_too_dark(self):                    # lux 5 → 'too_dark', history None, fetch not called
def test_run_check_lux_unknown_is_too_dark(self):     # lux None → 'too_dark'
def test_bad_snapshot_bytes_is_camera_unavailable(self):  # fetch_snapshot with a fake requests response of b'<html>' → None; run_check → 'camera_unavailable', no imageJpeg
def test_models_missing_is_model_unavailable(self):  # models None → 'model_unavailable'
def test_classifier_exception_does_not_raise(self):   # FakeModels.classify raises → payload returned, no exception
def test_worker_runs_check_now_and_stops(self):       # interval 0.05; stop after 0.2 s → write_latest called ≥ 2, thread ends
def test_ripe_events_seeded_from_firestore_when_state_missing(self):  # store.load() None, read_latest_ripe_events() → 7; first ripe confirmation writes ripeEvents 8
def test_worker_survives_write_errors(self):          # write_latest raises → keeps looping
```

- [ ] **Step 2: Run to verify they fail** → `ModuleNotFoundError: No module named 'ripeness_worker'`.

- [ ] **Step 3: Implement `ripeness_worker.py` and the `hardware_program.py` wiring.**

- [ ] **Step 4: Run tests (PASS), plus `py_compile` of all firmware files.**

Run: `cd hardware/firmware && ../../ml/.venv/Scripts/python -m unittest test_ripeness test_watering && python -m py_compile hardware_program.py ripeness.py ripeness_worker.py`
Expected: OK; no output from `py_compile`.

- [ ] **Step 5: Deploy and test on the Pi (no Firestore writes yet)**

```bash
ssh smartfarm-pi 'cd ~/project && cp -n hardware_program.py backup/hardware_program.before_ripeness.py; mkdir -p models'
scp hardware/firmware/{hardware_program.py,ripeness.py,ripeness_worker.py,test_ripeness.py} smartfarm-pi:project/
scp ml/models/{chili_detector.onnx,chili_ripeness.onnx,chili_ripeness_labels.json} smartfarm-pi:project/models/
ssh smartfarm-pi 'cd ~/project && ./venv/bin/python -W ignore -m unittest test_ripeness test_watering 2>&1 | tail -3'
ssh smartfarm-pi 'cd ~/project && ./venv/bin/python -W ignore -c "from ripeness_worker import Models, fetch_snapshot; import time; m=Models(\"models\"); img=fetch_snapshot(); t=time.time(); d=m.detect(img); print(len(d), \"chilis\", round(time.time()-t,2), \"s\")"'
```
Expected: tests OK on Python 3.9.2; models load in `cv2.dnn`; detection prints a count and takes ≤ ~5 s.

- [ ] **Step 6: Commit**

```bash
git add hardware/firmware/ripeness_worker.py hardware/firmware/hardware_program.py hardware/firmware/test_ripeness.py
git commit -m "feat(ripeness): worker thread with OpenCV DNN models and Firestore output"
```

- [ ] **Step 7: Ask the user before the first end-to-end run that uploads a photo** (start `hardware_program.py` over SSH for one check). With their OK: check `ripeness/AA:BB:CC:DD:EE:FF` in Firestore has `status: ok` and an image; show the user the annotated photo. Otherwise leave it to the user.

---

### Task 5: App data model, manager and card text

**Files:**
- Create: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/firestore/RipenessModel.java`, `.../firestore/RipenessManager.java`, `.../ripeness/RipenessText.java`
- Modify: `.../firestore/FireStoreService.java` (expose `getRipenessManager()` like the other managers), `res/values/strings.xml`, `res/values-fr/strings.xml`
- Test: `SmartFarmModule/src/test/java/ca/iot/innovators/smart/farm/ripeness/RipenessTextTest.java`

**Interfaces:**
- Produces:
  - `RipenessModel` (Firestore bean): `Long checkedAt`, `String status`, `String crop`, `List<Map<String, Object>> fruits`, `Map<String, Long> counts`, `String imageJpeg`, `String modelVersion`, `Long ripeEvents` with getters/setters.
  - `RipenessManager extends BaseFireStoreManager` (collection `ripeness`): `ListenerRegistration listen(String deviceId, FireStoreCallbackWthData<RipenessModel> callback)` — `onSuccess(null)` when the document doesn't exist.
  - `RipenessText` (static): `String countsLine(Context, @Nullable Map<String, Long>)` → e.g. "1 Ripe · 1 Half-ripe · 1 Unripe" (order ripe, half_ripe, unripe; zero stages skipped; "" if none); `String updatedText(Context, @Nullable Long checkedAt, long nowMs)` → "Updated just now" / "Updated 12 min ago" / "Updated 2 h ago" / "Updated 3 d ago"; `boolean isStale(@Nullable Long checkedAt, long nowMs)` (> 30 min or null); `@StringRes int stateText(@Nullable RipenessModel)` → `ripeness_waiting` (null), `ripeness_no_chilis` (ok, no fruits), `ripeness_too_dark`, `ripeness_camera_unavailable`, `ripeness_model_unavailable`, `0` when ok with fruits; `boolean shouldAlert(@Nullable Long lastSeen, @Nullable Long current)` → false if either null, true if current > lastSeen.
  - Strings (English; French in `values-fr`, escape apostrophes as `\'`): `ripeness_title` "Ripeness", `ripeness_updated` "Updated %1$s", `ripeness_just_now` "just now", `ripeness_min_ago` "%1$d min ago", `ripeness_h_ago` "%1$d h ago", `ripeness_d_ago` "%1$d d ago", `ripeness_count_ripe` "%1$d Ripe", `ripeness_count_half_ripe` "%1$d Half-ripe", `ripeness_count_unripe` "%1$d Unripe", `ripeness_waiting` "Waiting for the first check", `ripeness_no_chilis` "No chilis in view", `ripeness_too_dark` "Paused – too dark for the camera", `ripeness_camera_unavailable` "Camera not reachable", `ripeness_model_unavailable` "Ripeness model not loaded", `ripeness_photo_desc` "Latest plant photo with detected chilis", `ripeness_alert_title` "Chili ready to harvest", `ripeness_alert_msg` "A chili on your plant has turned ripe.", `ripeness_credit` "Chili ripeness model trained on the Pongleng dataset by \"Maturity level of Chili\" (Roboflow Universe), CC BY 4.0."

- [ ] **Step 1: Write the failing tests** (Robolectric `@Config(sdk = 31)`, `now = 1_700_000_000_000L`):

```java
@Test public void countsLineOrderAndSkipsZero()   // {ripe:1, half_ripe:0, unripe:2} → "1 Ripe · 2 Unripe"
@Test public void countsLineEmpty()                // null or all zero → ""
@Test public void updatedText()                    // now-30s → "Updated just now"; now-12min → "Updated 12 min ago"; now-2h → "Updated 2 h ago"
@Test public void stale()                          // null → true; now-31min → true; now-29min → false
@Test public void stateTexts()                     // null → R.string.ripeness_waiting; ok+empty fruits → ripeness_no_chilis; "too_dark" → ripeness_too_dark; ok+1 fruit → 0
@Test public void alertRule()                      // (null,5) false; (5,5) false; (5,6) true; (5,null) false
```

- [ ] **Step 2: Run to verify they fail** — `./gradlew :SmartFarmModule:testDebugUnitTest --tests "*RipenessTextTest"` → compile errors.
- [ ] **Step 3: Implement** model, manager, `FireStoreService.getRipenessManager()`, `RipenessText`, strings.
- [ ] **Step 4: Run to verify they pass** → 6 tests PASS.
- [ ] **Step 5: Commit**

```bash
git add SmartFarmModule/src
git commit -m "feat(ripeness): app model, manager and card text"
```

---

### Task 6: Home "Ripeness" card, photo viewer, alert, credit

**Files:**
- Create: `res/layout/ripeness_card.xml`, `res/drawable/ic_chili.xml` (simple vector, Apache-2.0 Material "local_fire_department" or similar, tinted `?attr/colorPrimary`), `.../ripeness/RipenessImageDialog.java` (full-screen `DialogFragment` using `Theme.SmartFarm.FullscreenCamera`, shows a `Bitmap` passed via a static holder or re-decoded from the base64 string argument, close button `ic_close`)
- Modify: `res/layout/home.xml` and `res/layout-land/home.xml` (`<include layout="@layout/ripeness_card">` after the sensor `GridLayout`, before the "Recent alerts" header; margins like neighbouring cards), `.../ui/Home.java`, `res/layout/activity_help.xml` (credit line `ripeness_credit`)

**Interfaces:**
- Consumes: Task 5 `RipenessModel`, `RipenessManager.listen`, `RipenessText`, strings; existing `AlertManager.saveAlert`, `AlertModel`.
- Produces: view ids `ripenessCard`, `tvRipenessUpdated`, `ivRipenessPhoto` (16:9, `scaleType=centerCrop`, content description `ripeness_photo_desc`), `tvRipenessCounts`, `tvRipenessState`.

Behaviour in `Home`:
- Listen to `ripeness/{deviceId}` alongside the other listeners (start/stop in the same places, including `onHiddenChanged`, `refreshForNewDevice`, `onDestroyView`).
- On each result: updated text (warning colour when `isStale`); photo decoded with `Base64.decode` + `BitmapFactory.decodeByteArray` **off the main thread** (e.g. a single-thread executor), set on the main thread if the view still exists; photo hidden when there is no image; counts line hidden when empty; state line hidden when `stateText == 0`. Refresh the updated text every 60 s while visible.
- Tap photo → `RipenessImageDialog`.
- Alert: `RipenessText.shouldAlert(prefs lastSeen for "last_ripe_events_" + deviceId, model.getRipeEvents())` → save `AlertModel(ripeness_alert_title, ripeness_alert_msg, "Warning")`; always store the new value (first sight stores without alerting).
- Mute color-sensor alerts: at the top of `handleFruitAlert`, return early when the latest ripeness result is `ok` and not stale.

- [ ] **Step 1: Implement the card, dialog, Home wiring, Help credit.**
- [ ] **Step 2: Build and run the whole suite**

Run: `./gradlew :SmartFarmModule:assembleDebug :SmartFarmModule:testDebugUnitTest`
Expected: BUILD SUCCESSFUL, all tests pass.

- [ ] **Step 3: Commit**

```bash
git add SmartFarmModule/src
git commit -m "feat(ripeness): Home ripeness card with photo, counts, states and ripe alert"
```

- [ ] **Step 4: Device check (left to the user unless they ask):** card placement in portrait/landscape; photo opens full screen; states show correctly.
