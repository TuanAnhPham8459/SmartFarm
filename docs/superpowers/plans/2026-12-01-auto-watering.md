# Automatic Watering Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Pi waters the plant automatically when soil moisture stays below a threshold, with the safety limits from the spec, and the app's Control Panel shows and controls it.

**Architecture:** Pure-Python decision logic (`WateringRules`) and a controller (`WateringController`) in `hardware/firmware/watering.py`, unit-tested on the PC. A watering thread in `hardware_program.py` feeds them settings from a Firestore listener on `device_controls/{id}` and moisture from the in-process `SoilMonitor`. The pump is only ever switched by a separate short-lived process, `pump_pulse.py`. The app gets new `DeviceControlModel` fields and an "Auto watering" card in Control Panel.

**Tech Stack:** Python 3.9 (Pi) with Blinka `digitalio`/`board` and `firebase_admin` 7.7; `unittest` for Pi tests (run on the PC with any Python ≥ 3.9). Android Java, Material 3 (`MaterialSwitch`, `Slider`), JUnit 4 + Robolectric.

**Spec:** `docs/superpowers/specs/2026-12-01-auto-watering-design.md`

## Global Constraints

- Pi code must run on **Python 3.9.2**: no `match`, no `X | None` annotations, no 3.10+ stdlib APIs. Use `typing.Optional/List/Dict`.
- `watering.py` must import on the PC without Blinka or Firebase: no top-level `board`, `digitalio`, `firebase_admin` or `google.cloud` imports.
- Pump: GPIO 23 = `board.D23`, active-high. Only `pump_pulse.py` touches it. Never call `RPi.GPIO` / `GPIO.cleanup()`.
- Values: threshold default **30**, app range **10–60** step 1; dry hold **60 s**; pump **3 s** max; soak **600 s**; daily cap **12** per rolling **86 400 s**; soil reading fresh if updated within **30 s**; water-now request max age **120 s**; pulse wait timeout **10 s**.
- Firestore doc: `device_controls/{FIRESTORE_DEVICE_ID}`. App fields: `autoWatering` (bool, default true), `moistureThreshold` (int, default 30), `waterNowRequestedAt` (ms). Pi fields: `pumpRunning`, `lastWateredAt` (ms), `lastWaterSeconds`, `lastWaterReason` (`auto`/`manual`), `waterNowHandledAt` (ms), `wateringStatus`.
- Status codes (exact): `ready`, `soaking`, `waiting_dry`, `daily_limit`, `sensor_unavailable`, `disabled`, `watering`.
- Pi writes use `set(fields, merge=True)` with only Pi fields.
- History file: `watering_state.json` next to `hardware_program.py`. Missing/unreadable → history = `[now]`.
- Never open, print, copy or commit the service-account JSON in `~/project`.
- App strings in English **and** French (`values-fr`). Control Panel changes go in both `layout/` and `layout-land/`.
- **Do not run the pump on the Pi without asking the user first** (no plant/water yet; a pump can be damaged running dry).

## Review Focus

1. Soil sensor fails or reading goes stale **during** the 60 s dry hold → the hold must reset, no watering when it recovers. → Task 1 `test_invalid_reading_resets_dry_hold`.
2. The same "Water now" request delivered twice (Firestore resends the snapshot, or a second snapshot arrives while the pump runs) → exactly one watering. → Task 2 `test_same_request_twice_waters_once`.
3. Phone clock ahead of the Pi (request dated in the future) → ignored and marked handled, never waters later. → Task 1 `test_future_request_ignored_and_handled`.
4. Firestore unreachable (write raises) → watering keeps following the rules and the controller never raises; unsent fields go out on a later tick. → Task 2 `test_write_failure_does_not_stop_watering`.
5. `watering_state.json` corrupt (half-written at power loss) → treated as missing: full soak before first watering, no crash. → Task 1 `test_corrupt_history_file_means_just_watered`.

---

### Task 1: Watering rules and history file (pure Python)

**Files:**
- Create: `hardware/firmware/watering.py`
- Test: `hardware/firmware/test_watering.py`

**Interfaces:**
- Produces (all in `watering.py`):
  - Constants: `DRY_HOLD_S = 60`, `PUMP_S = 3.0`, `SOAK_S = 600`, `DAILY_CAP = 12`, `WINDOW_S = 86400`, `FRESH_S = 30`, `REQUEST_MAX_AGE_S = 120`, `MIN_THRESHOLD = 10`, `MAX_THRESHOLD = 60`, `DEFAULT_THRESHOLD = 30`.
  - `@dataclass(frozen=True) class Settings: auto: bool = True; threshold: int = 30; water_now_requested_at_ms: Optional[int] = None; water_now_handled_at_ms: Optional[int] = None` with `@staticmethod from_doc(data: Optional[dict]) -> Settings` (reads `autoWatering`, `moistureThreshold`, `waterNowRequestedAt`, `waterNowHandledAt`; missing/wrong type → default; threshold rounded and clamped to 10–60).
  - `@dataclass(frozen=True) class SoilReading: percent: Optional[float]; error: str; updated_at: Optional[float]` (epoch seconds).
  - `@dataclass(frozen=True) class Decision: action: str; status: str; handled_request_ms: Optional[int] = None` — `action` ∈ `'none' | 'auto' | 'manual'`.
  - `class WateringRules`: `__init__(self, history: List[float])`; property `history -> List[float]` (epoch s, pruned to the last 24 h); `prime(self, settings: Settings) -> None`; `decide(self, now: float, settings: Settings, soil: SoilReading) -> Decision`; `record_watering(self, at: float) -> None` (appends, prunes, clears the dry hold).
  - `class HistoryStore`: `__init__(self, path: str)`; `load(self, now: float) -> List[float]` (returns `[now]` if missing/unreadable/not a list of numbers); `save(self, history: List[float]) -> None` (write to `path + '.tmp'` then `os.replace`).

`decide` rules (the algorithm the tests pin; precedence matters):

```
valid  = soil.error == '' and soil.percent is not None and soil.updated_at is not None
         and now - soil.updated_at <= FRESH_S
soaking = history and now - history[-1] < SOAK_S
capped  = len(history in last WINDOW_S) >= DAILY_CAP

# dry hold bookkeeping (self._dry_since)
if valid and soil.percent < settings.threshold: start hold if not started
else: clear hold

# water-now request
req = settings.water_now_requested_at_ms
if req is not None and req > (self._handled_ms or 0) and req > (settings.water_now_handled_at_ms or 0):
    self._handled_ms = req
    fresh = 0 <= now*1000 - req <= REQUEST_MAX_AGE_S*1000
    if fresh and valid and not soaking and not capped:
        return Decision('manual', 'watering', req)
    handled = req          # refused, but still acknowledged
else: handled = None

status = first of: 'sensor_unavailable' (not valid), 'disabled' (not auto),
         'daily_limit' (capped), 'soaking', 'waiting_dry' (hold started), 'ready'
action = 'auto' if status == 'waiting_dry' and now - dry_since >= DRY_HOLD_S else 'none'
(if action == 'auto': status = 'watering')
return Decision(action, status, handled)
```

`prime(settings)` sets `self._handled_ms = max(requested, handled, current)` so a request that existed before start-up is never acted on.

- [ ] **Step 1: Write the failing tests** in `test_watering.py` (`unittest`; helper `soil(pct, now, error='')` returns `SoilReading(pct, error, now)`; `T = 1_000_000.0` as a base time; rules built with `WateringRules([])` unless stated):

```python
def test_settings_defaults_and_clamp(self):
    self.assertEqual(Settings.from_doc(None), Settings(True, 30, None, None))
    self.assertEqual(Settings.from_doc({'moistureThreshold': 5}).threshold, 10)
    self.assertEqual(Settings.from_doc({'moistureThreshold': 99}).threshold, 60)
    self.assertEqual(Settings.from_doc({'moistureThreshold': 'x', 'autoWatering': 'yes'}), Settings())

def test_dry_less_than_60s_no_water(self):        # decide at T (pct 20) and T+59 → action 'none', status 'waiting_dry'
def test_dry_60s_waters_auto(self):                # T and T+60 → Decision('auto', 'watering', None)
def test_recovery_above_threshold_resets_hold(self):  # T dry, T+30 pct 35, T+40 dry, T+99 → 'none'; T+100 → 'auto'
def test_invalid_reading_resets_dry_hold(self):    # T dry, T+30 error 'bus', T+40 dry, T+99 → 'none'
def test_stale_reading_is_sensor_unavailable(self):  # soil updated_at = T-31 → status 'sensor_unavailable', action 'none'
def test_soak_blocks_for_600s(self):               # history [T]; soil dry at every decide from T+1; T+599 → 'none', status 'soaking'; T+600 → 'auto' (dry hold has run since T+1)
def test_daily_cap(self):                          # history = 12 times within last 24 h, last > 600 s ago → status 'daily_limit', 'none'; with 11 → can water
def test_auto_off_no_auto_but_manual_allowed(self):   # Settings(auto=False), dry 60 s → status 'disabled', 'none'; request at now → 'manual'
def test_manual_needs_valid_sensor(self):          # request fresh, soil error → action 'none', status 'sensor_unavailable', handled_request_ms == req
def test_manual_refused_while_soaking_but_handled(self):  # history [T], request at T+10 s → 'none', 'soaking', handled == req
def test_old_request_ignored_and_handled(self):    # req = (T-121)*1000 → 'none', handled == req; next decide with same req → handled None
def test_future_request_ignored_and_handled(self): # req = (T+60)*1000 at now T → 'none', handled == req; at T+60 same req → 'none', handled None
def test_prime_ignores_existing_request(self):     # prime(Settings(water_now_requested_at_ms=req)); decide same req → 'none', handled None
def test_record_watering_prunes_old(self):         # WateringRules([T-90000, T-10]).record_watering(T) → history == [T-10, T]
def test_history_store_roundtrip(self):            # tmp dir; save([1.0, 2.0]); load(5.0) == [1.0, 2.0]
def test_missing_history_file_means_just_watered(self):   # load(T) == [T]
def test_corrupt_history_file_means_just_watered(self):   # file contains '{"half'; load(T) == [T]
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd hardware/firmware && python -m unittest test_watering -v`
Expected: errors — `ModuleNotFoundError: No module named 'watering'`

- [ ] **Step 3: Implement `watering.py`** (Settings, SoilReading, Decision, WateringRules, HistoryStore) per the Interfaces and the `decide` rules above.

- [ ] **Step 4: Run to verify they pass**

Run: `cd hardware/firmware && python -m unittest test_watering -v`
Expected: all tests OK

- [ ] **Step 5: Commit**

```bash
git add hardware/firmware/watering.py hardware/firmware/test_watering.py
git commit -m "feat(watering): watering rules and history file"
```

---

### Task 2: Pump pulse process and watering controller

**Files:**
- Create: `hardware/firmware/pump_pulse.py`
- Modify: `hardware/firmware/watering.py` (add `Pump`, `WateringController`)
- Modify: `hardware/firmware/soil_sensor.py` (`updated_at` + `reading()`)
- Test: `hardware/firmware/test_watering.py` (add tests)

**Interfaces:**
- Consumes: Task 1 `Settings`, `SoilReading`, `Decision`, `WateringRules`, `HistoryStore`, `PUMP_S`.
- Produces:
  - `pump_pulse.py`: CLI `python3 pump_pulse.py SECONDS` → exit 0 on success, 2 on bad/missing argument. Clamps to `0 ≤ SECONDS ≤ 3`. Opens `digitalio.DigitalInOut(board.D23)` as output `False`, sets `True` for the clamped time (skip when 0), sets `False` in `finally`, then `switch_to_input(pull=digitalio.Pull.DOWN)`; installs SIGTERM/SIGINT handlers that raise `SystemExit` so `finally` always runs. No `deinit()`, no `GPIO.cleanup()`. Prints one line per run.
  - `watering.Pump`: `__init__(self, script: str = <dir of watering.py>/pump_pulse.py, python: str = sys.executable, timeout_s: float = 10.0)`; `run(self, seconds: float) -> bool` (subprocess, waits up to `timeout_s`, returns True only on exit code 0; logs and returns False on timeout/error, never raises); `force_off(self) -> bool` = `run(0)`.
  - `soil_sensor.SoilMonitor`: new attribute `updated_at: Optional[float]` (set to `time.time()` in `_update`, cleared with the other values after `SOIL_ERROR_READS` errors); new method `reading(self) -> Tuple[Optional[float], str, Optional[float]]` returning `(percent, error, updated_at)` under `self._lock`.
  - `watering.WateringController`: `__init__(self, rules: WateringRules, pump: Pump, store: HistoryStore, soil_reading: Callable[[], SoilReading], write: Callable[[dict], None], clock: Callable[[], float] = time.time)`; `start(self) -> None` (writes `{'pumpRunning': False}`); `on_settings(self, data: Optional[dict]) -> None` (thread-safe; on the **first** call also `rules.prime(...)`); `tick(self) -> None` (never raises).

`tick` behaviour:
- Ask `rules.decide(now, settings, soil_reading())`.
- If `handled_request_ms` is set → queue `waterNowHandledAt`.
- If action is `auto`/`manual`: write `{'pumpRunning': True, 'wateringStatus': 'watering'}`, `pump.run(PUMP_S)`, then — **whether or not the pulse succeeded** — `rules.record_watering(clock())`, `store.save(rules.history)`, and queue `{'pumpRunning': False, 'lastWateredAt': ms, 'lastWaterSeconds': PUMP_S (0.0 if the pulse failed), 'lastWaterReason': action}`.
- Queue `wateringStatus` only when it changed since the last successful write.
- Writes: merge all queued fields into one dict and call `write(fields)`; on exception log and keep them queued for the next tick.
- Until `on_settings` has been called once, use `Settings()` defaults (auto on, 30 %).

- [ ] **Step 1: Write the failing tests** (append to `test_watering.py`; fakes: `FakePump` records calls and returns True, `FakeStore` records saves, `writes` list, `clock` returns a mutable `now[0]`; stub pulse script written to a temp dir that appends its argv to a file):

```python
def test_pump_run_passes_seconds_and_returns_true(self):   # Pump(script=stub).run(3) → True; stub log == ['3']
def test_pump_nonzero_exit_returns_false(self):            # stub exits 1 → run(3) is False, no exception
def test_pump_timeout_returns_false(self):                 # stub sleeps 5, Pump(timeout_s=0.5).run(3) → False
def test_force_off_runs_zero(self):                        # stub log == ['0']
def test_start_writes_pump_not_running(self):              # writes[0] == {'pumpRunning': False}
def test_auto_watering_writes_and_saves(self):             # dry 60 s → pump.calls == [3.0]; store.saved[-1] == rules.history;
                                                           # writes contain pumpRunning True then {'pumpRunning': False, 'lastWateredAt': ms, 'lastWaterSeconds': 3.0, 'lastWaterReason': 'auto', ...}
def test_failed_pulse_still_counts_as_watering(self):      # FakePump returns False → history grows, lastWaterSeconds == 0.0
def test_manual_request_waters_and_acknowledges(self):     # on_settings({'waterNowRequestedAt': ms}) after first on_settings → one pump call, a write has waterNowHandledAt == ms, lastWaterReason 'manual'
def test_same_request_twice_waters_once(self):             # same doc passed to on_settings twice, tick twice → pump.calls == [3.0]
def test_request_present_at_first_snapshot_is_ignored(self):  # first on_settings already carries a fresh request → no pump call
def test_status_written_only_on_change(self):              # three ticks with moist soil → exactly one write with wateringStatus 'ready'
def test_write_failure_does_not_stop_watering(self):       # write raises on first 2 calls → tick doesn't raise, pump still runs per rules, later successful write contains the queued fields
def test_soil_monitor_reading(self):                       # SoilMonitor via object.__new__ with _lock/_history set; _update(700, 21.0) → reading() == (pct, '', updated_at≈time.time())
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd hardware/firmware && python -m unittest test_watering -v`
Expected: new tests error (`AttributeError`/`ImportError` for `Pump`, `WateringController`, `reading`); Task 1 tests still pass.

- [ ] **Step 3: Implement** `pump_pulse.py`, `Pump`, `WateringController`, and the `SoilMonitor` additions per the Interfaces.

- [ ] **Step 4: Run to verify they pass**

Run: `cd hardware/firmware && python -m unittest test_watering -v`
Expected: all OK

- [ ] **Step 5: Commit**

```bash
git add hardware/firmware/pump_pulse.py hardware/firmware/watering.py hardware/firmware/soil_sensor.py hardware/firmware/test_watering.py
git commit -m "feat(watering): pump pulse process and watering controller"
```

---

### Task 3: Watering thread in `hardware_program.py`, deploy to the Pi

**Files:**
- Modify: `hardware/firmware/hardware_program.py` (shared Firestore client, `watering_worker`, `main()` wiring, shutdown)
- Modify: `hardware/firmware/watering.py` (add `watering_worker`)
- Test: `hardware/firmware/test_watering.py` (worker test with fakes)

**Interfaces:**
- Consumes: Task 2 `Pump`, `WateringController`, `SoilMonitor.reading()`; Task 1 `WateringRules`, `HistoryStore`, `SoilReading`.
- Produces:
  - `hardware_program.get_firestore_client()` → the one `firestore.client()` (initialises `firebase_admin` once, thread-safe with a lock); returns `None` if the service-account file is missing. `firestore_worker` uses it instead of initialising itself.
  - `watering.watering_worker(controller: WateringController, controls_ref, stop_event: threading.Event, tick_s: float = 1.0) -> None`: calls `controller.start()`; subscribes `controls_ref.on_snapshot(cb)` where `cb(docs, changes, read_time)` passes `docs[0].to_dict()` if `docs and docs[0].exists` else `None` to `controller.on_settings`; loops `controller.tick()` every `tick_s` until `stop_event` is set; on any exception logs and continues; if subscribing fails, retries every 30 s while still ticking with the last settings; unsubscribes on exit. `controls_ref` may be `None` (no Firestore): then only ticks with defaults. Never returns before `stop_event` is set.
  - In `main()`: `pump = Pump()`, `pump.force_off()` before threads start; build `HistoryStore(<script dir>/watering_state.json)`, `WateringRules(store.load(time.time()))`, `WateringController(..., soil_reading=<lambda building SoilReading from soil.reading(), or SoilReading(None, SOIL_DISABLED_REASON, None) if soil is None>, write=<controls_ref.set(fields, merge=True) or no-op if no client>)`; append `(watering_worker, (controller, controls_ref, stop_event), 'Watering')` to `tasks`. `controls_ref = client.collection('device_controls').document(FIRESTORE_DEVICE_ID)`.
  - In the shutdown `finally`: `pump.force_off()` first (before joining threads), wrapped in `try/except`.
  - Start-up print line mentions `Watering`.

- [ ] **Step 1: Write the failing test** (append):

```python
def test_worker_ticks_and_stops(self):
    # FakeRef.on_snapshot(cb) stores cb, returns obj with unsubscribe(); worker in a thread with tick_s=0.01;
    # call cb([FakeDoc({'autoWatering': False})], [], None); wait 0.1 s; stop_event.set(); join(1)
    # assert thread finished, controller.ticks > 3, controller.settings_seen[-1]['autoWatering'] is False, ref.unsubscribed
def test_worker_survives_tick_exception(self):  # controller.tick raises once → worker keeps running until stop_event
def test_worker_without_firestore(self):       # controls_ref=None → still ticks, no exception
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd hardware/firmware && python -m unittest test_watering -v`
Expected: `AttributeError: module 'watering' has no attribute 'watering_worker'`

- [ ] **Step 3: Implement `watering_worker` and the `hardware_program.py` changes** per the Interfaces.

- [ ] **Step 4: Run tests and a syntax check against Python 3.9 rules**

Run: `cd hardware/firmware && python -m unittest test_watering -v && python -m py_compile hardware_program.py watering.py pump_pulse.py soil_sensor.py`
Expected: all OK, no output from `py_compile`

- [ ] **Step 5: Deploy to the Pi and run the tests there (no pump run)**

```bash
ssh smartfarm-pi 'cd ~/project && mkdir -p backup && cp hardware_program.py soil_sensor.py backup/'
scp hardware/firmware/{hardware_program.py,soil_sensor.py,watering.py,pump_pulse.py,test_watering.py} smartfarm-pi:project/
ssh smartfarm-pi 'cd ~/project && ./venv/bin/python -m unittest test_watering -v 2>&1 | tail -5'
```
Expected: `OK` on the Pi's Python 3.9 (proves 3.9 compatibility). Do **not** start `hardware_program.py` or `pump_pulse.py` with seconds > 0 here.

- [ ] **Step 6: Commit**

```bash
git add hardware/firmware/hardware_program.py hardware/firmware/watering.py hardware/firmware/test_watering.py
git commit -m "feat(watering): watering thread in hardware_program with shared Firestore client"
```

- [ ] **Step 7: Ask the user before any pump run on the device.** With their go-ahead (pump outlet in a cup, intake in water), run over SSH: `pump_pulse.py 0` (pump stays off), then `hardware_program.py`, press "Water now" in the app → ~3 s of pumping; second press within 10 min → refused (`soaking`); `kill -9` the main program during a pulse → pump stops within 3 s. Otherwise record this check as left to the user.

---

### Task 4: App data model and display text

**Files:**
- Modify: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/firestore/DeviceControlModel.java`
- Modify: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/firestore/DeviceControlManager.java`
- Create: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/watering/WateringText.java`
- Modify: `SmartFarmModule/src/main/res/values/strings.xml`, `values-fr/strings.xml`
- Test: `SmartFarmModule/src/test/java/ca/iot/innovators/smart/farm/watering/WateringTextTest.java`

**Interfaces:**
- Produces:
  - `DeviceControlModel` new fields with getters/setters (Firestore bean names = Firestore field names): `boolean autoWatering = true`, `int moistureThreshold = 30`, `Long waterNowRequestedAt`, `Boolean pumpRunning`, `Long lastWateredAt`, `Double lastWaterSeconds`, `String lastWaterReason`, `Long waterNowHandledAt`, `String wateringStatus`. Existing constructor and sensor fields unchanged.
  - `DeviceControlManager.updateControlValue(String macAddress, String field, Object value)` (same logging as `updateControlField`).
  - `WateringText` (final, static methods):
    - `static String lastWatered(Context ctx, @Nullable Long lastWateredAtMs, @Nullable Double seconds, long nowMs)` → `"Never"` | `"Just now (3 s)"` (< 60 s) | `"12 min ago (3 s)"` (< 60 min) | `"2 h ago (3 s)"` (< 24 h) | `"3 d ago (3 s)"`; the `(N s)` part is omitted when `seconds` is null or 0; seconds rounded to whole numbers.
    - `@StringRes static int statusText(@Nullable String code)` → one string per status code, plus a fallback for null/unknown.
  - Strings (English; French equivalents in `values-fr`): `watering_title` "Auto watering", `watering_threshold` "Water when moisture is below %1$d%%", `watering_last` "Last watered: %1$s", `watering_never` "Never", `watering_just_now` "Just now", `watering_min_ago` "%1$d min ago", `watering_h_ago` "%1$d h ago", `watering_d_ago` "%1$d d ago", `watering_seconds_suffix` "%1$s (%2$d s)", `watering_now` "Water now", `watering_sent` "Sent to the Pi…", status strings: `watering_status_ready` "Ready – soil is moist enough", `watering_status_waiting_dry` "Soil is dry – watering in under a minute", `watering_status_soaking` "Soaking – waiting 10 min between waterings", `watering_status_daily_limit` "Daily limit reached (12 waterings)", `watering_status_sensor_unavailable` "Soil sensor not working – watering paused", `watering_status_disabled` "Auto watering is off", `watering_status_watering` "Watering now…", `watering_status_unknown` "Waiting for the Pi…".

- [ ] **Step 1: Write the failing tests** (Robolectric, `@Config(sdk = 31)`, `now = 1_700_000_000_000L`):

```java
@Test public void never() { assertEquals("Never", WateringText.lastWatered(ctx, null, null, now)); }
@Test public void justNow() { assertEquals("Just now (3 s)", WateringText.lastWatered(ctx, now - 59_000, 3.0, now)); }
@Test public void minutes() { assertEquals("12 min ago (3 s)", WateringText.lastWatered(ctx, now - 12 * 60_000, 3.0, now)); }
@Test public void hours() { assertEquals("2 h ago", WateringText.lastWatered(ctx, now - 2 * 3_600_000, null, now)); }
@Test public void days() { assertEquals("3 d ago (3 s)", WateringText.lastWatered(ctx, now - 3 * 86_400_000L, 3.0, now)); }
@Test public void zeroSecondsOmitted() { assertEquals("12 min ago", WateringText.lastWatered(ctx, now - 12 * 60_000, 0.0, now)); }
@Test public void statusCodes() {
    assertEquals(R.string.watering_status_soaking, WateringText.statusText("soaking"));
    assertEquals(R.string.watering_status_unknown, WateringText.statusText(null));
    assertEquals(R.string.watering_status_unknown, WateringText.statusText("bogus"));
}
@Test public void modelDefaults() {
    DeviceControlModel m = new DeviceControlModel();
    assertTrue(m.isAutoWatering()); assertEquals(30, m.getMoistureThreshold()); assertNull(m.getLastWateredAt());
}
```

- [ ] **Step 2: Run to verify they fail**

Run: `./gradlew :SmartFarmModule:testDebugUnitTest --tests "*WateringTextTest"`
Expected: compile errors (`WateringText` / getters missing)

- [ ] **Step 3: Implement** the model fields, `updateControlValue`, `WateringText`, and the strings.

- [ ] **Step 4: Run to verify they pass**

Run: `./gradlew :SmartFarmModule:testDebugUnitTest --tests "*WateringTextTest"`
Expected: 8 tests PASS

- [ ] **Step 5: Commit**

```bash
git add SmartFarmModule/src
git commit -m "feat(watering): app model fields and display text"
```

---

### Task 5: Auto watering card in Control Panel

**Files:**
- Create: `SmartFarmModule/src/main/res/layout/watering_card.xml`, `SmartFarmModule/src/main/res/drawable/ic_water_drop.xml` (Material "water_drop" icon, Apache 2.0, tinted `?attr/colorPrimary`)
- Modify: `SmartFarmModule/src/main/res/layout/control_panel.xml`, `layout-land/control_panel.xml` (`<include layout="@layout/watering_card">` directly **above** the camera include, same margins as the camera include in each file)
- Modify: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/ui/ControlPanel.java`

**Interfaces:**
- Consumes: Task 4 model getters, `updateControlValue`, `updateControlField`, `WateringText`, strings.
- Produces: view ids `wateringCard`, `switchAutoWatering`, `tvWateringThreshold`, `sliderWateringThreshold` (Material `Slider`, `valueFrom=10`, `valueTo=60`, `stepSize=1`), `tvLastWatered`, `tvWateringStatus`, `btnWaterNow`.

Behaviour in `ControlPanel`:
- `updateUIFromModel` also fills the card: switch from `isAutoWatering()`; slider + label from `getMoistureThreshold()` (clamped 10–60), **skipped while the user is touching the slider**; last-watered and status via `WateringText`; `btnWaterNow` disabled while `Boolean.TRUE.equals(getPumpRunning())`.
- Switch click → `updateControlField(id, "autoWatering", checked)`. Slider → label updates live; `onStopTrackingTouch` → `updateControlValue(id, "moistureThreshold", (int) value)`. Water now → `updateControlValue(id, "waterNowRequestedAt", System.currentTimeMillis())` + Toast `watering_sent`. Same offline-queued toast as the sensor switches when there's no network.
- `setControlsEnabled` also enables/disables the switch, slider and button.
- While visible (resumed and not hidden), refresh the last-watered text every 60 s with the last model; stop the refresh in `onPause`, `onHiddenChanged(true)`, `onDestroyView`.

- [ ] **Step 1: Build and run the whole suite**

Run: `./gradlew :SmartFarmModule:assembleDebug :SmartFarmModule:testDebugUnitTest`
Expected: BUILD SUCCESSFUL, all tests pass (no new unit tests here: the card's logic lives in `WateringText`, tested in Task 4; ControlPanel needs Firebase and is checked on a device).

- [ ] **Step 2: Commit**

```bash
git add SmartFarmModule/src
git commit -m "feat(watering): auto watering card in Control Panel"
```

- [ ] **Step 3: Device check (left to the user unless they ask):** card shows above the camera in portrait and landscape; toggling the switch and moving the slider update `device_controls/AA:BB:CC:DD:EE:FF` in the Firebase console; "Water now" sets `waterNowRequestedAt`.
