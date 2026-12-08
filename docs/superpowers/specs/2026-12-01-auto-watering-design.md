# Automatic watering — design

Date: 2026-12-01
Size: project (Pi firmware + Firestore fields + app UI)
Branch: `feature/auto-watering` (from `feature/live-camera-feed`, because both edit Control Panel)

## Intent

The plant (one tomato plant) should get water by itself when the soil gets dry,
without anyone watching. The user also wants to see and control it from the
SmartFarm app: turn auto watering on/off, set the dryness threshold, see when it
last watered, and water on demand (handy for the school Expo demo).

## Goals

- The Pi waters automatically when soil moisture stays below a threshold.
- It keeps working when the phone is off or the app is closed.
- From the app's **Control Panel**: an "Auto watering" on/off switch, a threshold
  slider, "Last watered …", and a "Water now" button.
- Settings changed in the app reach the Pi within a few seconds.

## Non-goals

- Ripeness detection (separate project, comes after this one).
- Watering schedules (time of day), multiple pumps/zones, tank-level sensing.
- Fixing the existing sensor on/off switches: the Pi ignores them today and
  still will (out of scope; noted for later).
- Push notifications about watering.

## Anti-goals (failure even if it "works")

- Flooding the pot: the pump runs too long, too often, or keeps running after
  the program stops or crashes.
- Watering on bad data: a broken, missing or unplugged soil sensor must never
  cause watering.
- Watering at start-up because of an old "Water now" press.
- The watering code taking down the rest of the Pi program (the main loop stops
  everything if any worker thread exits).

## Constraints (from the existing project)

- Pi: Raspberry Pi 4, Raspberry Pi OS 11 (bullseye), Python 3.9.2, project in
  `~/project` with a `venv` (`firebase_admin` 7.7.0, `google-cloud-firestore`
  2.27.0). Repo copy: `hardware/firmware/`. The Pi's `hardware_program.py` and
  `soil_sensor.py` match this repo's `master` version (checked 2026-12-01, apart
  from line endings). The teammate branch `origin/firmware/sensor-failsafe`
  (adds `camera.py`, rewrites failure handling) is **not** on the Pi and is not
  merged; build on the current version. The camera on the Pi is uStreamer
  (port 8080), started by hand, not `camera.py`.
- Nothing starts `hardware_program.py` (or uStreamer) at boot; it is run by
  hand. **User decision: keep starting it manually** (no startup service).
- **Soil calibration:** `SOIL_DRY_RAW = 350` / `SOIL_WET_RAW = 1000` are still the
  example values. **User decision: keep them for now**; the plant and pot come
  later, and calibration happens then (`python3 soil_sensor.py` on the Pi).
  Until then the 30 % threshold is only approximate.
- Firestore today: `device_controls` has several test documents; one
  (`11:22:33:44:55:66`) has old fields `autoMode`, `fan`, `light`, `pump`. No code
  in any branch reads or writes them; leave them alone and use the new field
  names below. The Pi's `FIRESTORE_DEVICE_ID` is not set in its environment, so
  it uses the default `AA:BB:CC:DD:EE:FF` (that document exists).
- Pump: switched by **GPIO 23** (`board.D23`, PCB "J5 pin 6"), active-high
  (`True` = on), via Blinka `digitalio` — the same library the program uses for
  the LED on `board.D17`. RPi.GPIO must not be used (see the header of
  `hardware_program.py`).
- Soil moisture comes from `SoilMonitor` in `soil_sensor.py` (median-smoothed %,
  `status` DRY/OK/WET/UNKNOWN, `error` text). It runs in its own thread and
  shares `i2c_lock`; read its values under its own `_lock` (or via a new small
  accessor), never touch the chip from the pump thread.
- `hardware_program.py` runs every sensor in its own thread from `main()`'s
  `tasks` list, and **stops the whole program if any thread exits**. A shared
  `stop_event` signals shutdown; the `finally` block switches the LED off.
- Firestore: the Pi uses `firebase_admin` with the service-account JSON already
  in `~/project` (never copy, print or commit it). Readings upload every 60 s to
  `sensor_data/{FIRESTORE_DEVICE_ID}/readings`.
- App settings live in `device_controls/{mac}` (collection `device_controls`,
  `DeviceControlManager`, model `DeviceControlModel`). The app's `mac` equals the
  Pi's `FIRESTORE_DEVICE_ID`. If the document is missing, the app creates it
  with `set(DeviceControlModel)` defaults.
- App: Java, minSdk 31, Material 3, English + French strings, portrait and
  landscape layouts for Control Panel. Control Panel already has a live camera
  card at the end of its list.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | New watering thread inside `hardware_program.py`; Firestore real-time listener (`on_snapshot`) on `device_controls/{id}`; reads moisture from the in-process `SoilMonitor`; writes status back to the same document | Settings and "Water now" arrive in 1–2 s; fresh moisture; fits the one-thread-per-job design. One more long-lived connection (Firebase reconnects it). |
| B | Same thread, but polls `device_controls` every 10 s | Slightly less code; up to 10 s lag and ~8,600 extra reads/day |
| C | Separate pump script | Can't safely share the I2C soil sensor with the main program; would read up-to-60-s-old moisture from Firestore and react late or water twice |

The user chose **A**.

## Watering rules (user-approved values)

| Setting | Value |
|---|---|
| Threshold (default) | **30 %** (the existing `SOIL_DRY_BELOW`) |
| Threshold range in app | 10–60 %, step 1 |
| Must stay below threshold for | **60 s** continuously before auto watering |
| Pump run per watering | **3 s** (hard maximum, auto and manual) |
| Wait after any watering (soak) | **10 min** before the next watering of any kind |

Additional safety (my calls, see "Calls made"):

- **Daily cap: 12 waterings per rolling 24 h** (36 s of pumping). When reached,
  auto watering pauses and the status says so; "Water now" is also refused.
- Auto watering only when the soil reading is valid: `SoilMonitor.error` is
  empty, `percent` is not None, and the reading is fresh (updated within the
  last 30 s).
- **Watering history survives restarts:** the time of each watering in the
  last 24 h is saved to `watering_state.json` next to the script (written after
  every watering, read at start-up). So a crash/restart loop or reboot cannot
  reset the soak wait or the daily cap. If the file is missing or unreadable,
  start-up assumes a watering just happened (a full soak wait before the first
  watering) rather than "never watered".
- At start-up the Pi writes `pumpRunning = false` and ignores any "Water now"
  request that already existed or is dated in the future.
- "Water now" also respects the soak wait and daily cap, and also requires a
  valid soil reading (so a broken sensor can't hide a flooded pot). It does
  **not** require the soil to be dry.
- **Pump safety if the Pi program crashes, freezes or is killed** (user asked
  for this; unknown whether the PCB has a pull-down on the pump driver):
  - The main program **never holds GPIO 23 itself**. Each watering runs a tiny
    separate process, `pump_pulse.py SECONDS`, which turns the pump on, waits
    (clamped to at most 3 s), turns it off, then leaves the pin as an **input
    with the Pi's internal pull-down**, so the pin is held low after it exits.
  - Because the pulse is its own process, it still switches the pump off on time
    if the main program freezes, crashes or is killed mid-watering.
  - The main program runs `pump_pulse.py 0` ("force off") at start-up and in
    `main()`'s shutdown `finally`.
  - The main program waits for the pulse with a timeout (e.g. 10 s) and logs an
    error if it does not finish; it never starts a second pulse while one runs.
  - `pump_test.py` must not run at the same time as `hardware_program.py`.

## Firestore fields (`device_controls/{id}`)

Written by the **app**:

| Field | Type | Default if missing | Meaning |
|---|---|---|---|
| `autoWatering` | boolean | `true` | Auto watering on/off |
| `moistureThreshold` | number (int %) | `30` | Water when below this |
| `waterNowRequestedAt` | number (Unix ms) | absent | Set to "now" when "Water now" is pressed |

Written by the **Pi** (the app only reads them):

| Field | Type | Meaning |
|---|---|---|
| `pumpRunning` | boolean | True for the 3 s the pump is on |
| `lastWateredAt` | number (Unix ms) | End of the last watering |
| `lastWaterSeconds` | number | Seconds the last watering ran |
| `lastWaterReason` | string | `auto` or `manual` |
| `waterNowHandledAt` | number (Unix ms) | The `waterNowRequestedAt` value last acted on (or refused) |
| `wateringStatus` | string | Short machine code: `ready`, `soaking`, `waiting_dry`, `daily_limit`, `sensor_unavailable`, `disabled`, `watering` |

Pi writes use `set(..., merge=True)` on only its own fields, so they work even
if the document does not exist yet and never overwrite the app's settings. The app's existing listener already receives the
whole document.

**Water-now handshake:** the Pi acts on a request only if
`waterNowRequestedAt > waterNowHandledAt` **and** the request is less than
2 minutes old (so an old press is never acted on at start-up). Either way it
writes `waterNowHandledAt = waterNowRequestedAt`. The Pi keeps the last handled
value in memory too, so it never repeats a request even if its own write fails.

Pi-side clock: `time.time()` (NTP on the Pi). The app writes its phone's clock
in ms; the 2-minute freshness check tolerates small clock differences.

## Pi design

New file `hardware/firmware/watering.py` (copied to `~/project` next to
`hardware_program.py`):

- **`WateringRules`** — pure logic, no hardware, no Firestore: given settings,
  the current soil reading, time, and watering history, decides
  `water_auto`, `water_manual`, or nothing, and the `wateringStatus` code.
  Unit-tested on the PC with `unittest` (no Pi needed).
- **`pump_pulse.py`** — stand-alone script (see "Pump safety"): opens
  `board.D23` as output low, on for `min(SECONDS, 3)` s, off in `finally`, then
  `switch_to_input(pull=Pull.DOWN)`; never calls `GPIO.cleanup()`.
- **`Pump`** (in `watering.py`) — runs `pump_pulse.py` with `subprocess`
  (same Python interpreter, path next to the script): `run(seconds)` and
  `force_off()`. Never imports `digitalio` for GPIO 23 itself.
- **`watering_worker(soil, pump, stop_event, controls_ref)`** — the thread
  (re-subscribes the listener if it reports an error):
  - Subscribes with `controls_ref.on_snapshot(...)`; the callback only copies the
    settings into a lock-protected holder (no pumping inside the callback).
  - Loops every 1 s: reads settings + soil, asks `WateringRules`, runs the pump
    when told, writes Pi fields with `update()` (on change, not every second).
  - Catches and logs every exception and keeps going; it must never return
    before `stop_event` is set. If Firestore is unreachable it keeps the last
    known settings (or the defaults) and keeps applying the rules.
- **`hardware_program.py`** changes: create the `Pump` (and call `force_off()`) in `main()`, add
  `(watering_worker, (...), 'Watering')` to `tasks` (needs Firestore client +
  `soil`; if soil is disabled the worker still runs and reports
  `sensor_unavailable`), and switch the pump off in the shutdown `finally`.
  The Firestore client is currently created inside `firestore_worker`; share one
  client (e.g. a small `get_firestore_client()` helper) rather than initialising
  twice.
- `pump_test.py` stays as a manual test and must not run while
  `hardware_program.py` runs (both use GPIO 23).

## App design

- **`DeviceControlModel`**: add the app-written fields with defaults
  (`autoWatering = true`, `moistureThreshold = 30`, `waterNowRequestedAt`
  nullable) and the Pi-written read-only fields (nullable), with getters/setters
  for Firestore mapping.
- **`DeviceControlManager`**: add `updateControlField(mac, field, Object value)`
  (or overloads for int/long) for the threshold and water-now writes.
- **Control Panel**: a new "Auto watering" card **above** the camera card, in
  both `layout/control_panel.xml` and `layout-land/control_panel.xml` (shared
  include, like `camera_card.xml`):

  ```
  ┌───────────────────────────────────────┐
  │ 💧 Auto watering              [ ON ]  │
  │ Water when moisture is below   30 %   │
  │        ◄──────●─────────►             │
  │ Last watered: 12 min ago (3 s)        │
  │ Status: Soaking – next check in 8 min │
  │ [ Water now ]                         │
  └───────────────────────────────────────┘
  ```

  - Switch → `autoWatering`. Slider (Material `Slider`, 10–60, step 1) writes
    `moistureThreshold` when the user lets go (not on every drag step).
  - "Last watered: X ago (N s)" from `lastWateredAt`/`lastWaterSeconds`;
    "Never" if absent. Refresh the relative time every minute while visible.
  - Status line from `wateringStatus` (translated strings).
  - "Water now" writes `waterNowRequestedAt = System.currentTimeMillis()`,
    shows "Sent to the Pi…", and is disabled while `pumpRunning` is true.
  - Disabled (greyed) when no device is selected, like the sensor switches.
- Strings in English and French.

## Testing

- **Pi logic (PC):** `hardware/firmware/test_watering.py` with `unittest`
  covering: below threshold < 60 s → no water; ≥ 60 s → water; reading recovers
  above threshold resets the 60 s timer; soak blocks for 10 min; daily cap;
  invalid/stale sensor → no auto and no manual; auto off → no auto but manual
  allowed; water-now old (> 2 min) or already handled → ignored and marked
  handled; pump run length is 3 s.
- **Pi on device:** run `hardware_program.py` over SSH with the pump outlet in a
  cup; check "Water now" runs ~3 s, the soak wait blocks a second press,
  Ctrl+C mid-run switches the pump off, and `kill -9` of the main program
  mid-run still ends the pump after ≤ 3 s.
- **App:** unit/Robolectric tests for model defaults and the card's text
  formatting ("Last watered" / status strings); full suite must stay green.

## Left to the builder

- Exact class/method names beyond those above, and log wording.
- Layout details of the card within the app's existing card style.
- How the app shows "Sent to the Pi…" (toast or inline).

## Calls made (not explicitly decided by the user)

- Auto watering defaults to **on** (the feature's point), with threshold 30 %.
- Daily cap of 12 waterings / 24 h.
- "Water now" obeys the soak wait, daily cap and a valid sensor reading.
- Water-now requests older than 2 minutes are ignored.
- Branch from `feature/live-camera-feed`.
- Watering history kept in `watering_state.json`; missing file = assume a
  watering just happened.
- Build on the firmware currently on the Pi, not `origin/firmware/sensor-failsafe`.
- Pump safety via a separate `pump_pulse.py` process + internal pull-down,
  instead of a separate watchdog the user would have to start.

## Firestore security rules (checked 2026-12-01)

`device_controls` has no rule of its own, so the catch-all applies:
`match /{document=**} { allow read, write: if request.auth != null; }`.
Any signed-in app user can write the new fields, so **no rules change is
needed**. The Pi uses the Admin SDK, which bypasses rules.

Known side effect (not changed here): any signed-in user can change any
device's controls, including pressing "Water now" on this pump. The safety
limits (3 s, 10-min soak, 12/day) bound what that can do.
