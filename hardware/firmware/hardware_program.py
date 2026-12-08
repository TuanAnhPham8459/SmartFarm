#!/usr/bin/env python3
"""BME688 + VEML7700 + OPT4048 color + RFID + soil moisture + Cloud Firestore.

Merged from pcb_sensors_oled_firestore.py and TruongAnNguyen-OPT4048.py.
Also decides the light source (SUNLIGHT / ARTIFICIAL / MIXED / DARK) from
VEML7700 brightness + OPT4048 color temperature and mains flicker.
The STEMMA soil sensor lives in soil_sensor.py (keep it in the same folder).

    python3 test_main.py            # run everything
    python3 test_main.py calibrate  # color calibration only
                                    # (stop the normal run first)

Python 3.7+ compatible. No Sense HAT. All GPIO goes through Blinka (digitalio),
so RPi.GPIO is NOT used (do not mix it with digitalio or call GPIO.cleanup()).
"""
import json
import math
import os
import signal
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import board
import busio
import digitalio
import adafruit_bme680
import adafruit_veml7700
from smbus2 import SMBus

from watering import (HistoryStore, Pump, SoilReading, WateringController,
                      WateringRules, watering_worker)
from ripeness import TrackerStore
from ripeness_worker import ripeness_worker

# The color sensor is optional: if its library is missing or the chip is not
# found, everything else keeps running.
try:
    import adafruit_opt4048
    from adafruit_opt4048 import ConversionTime, Mode, Range
    OPT_IMPORT_ERROR = ''
except ImportError as _exc:
    adafruit_opt4048 = None
    OPT_IMPORT_ERROR = str(_exc)

# The soil sensor is optional too (needs adafruit-circuitpython-seesaw and
# soil_sensor.py in this folder). If it cannot start, the reason is uploaded.
try:
    from soil_sensor import SoilMonitor, disabled_snapshot
    SOIL_DISABLED_REASON = ''
except ImportError as _exc:
    SoilMonitor = None
    SOIL_DISABLED_REASON = 'soil_sensor.py not importable: %s' % _exc

    def disabled_snapshot(reason):
        return {'status': 'DISABLED', 'read_error': True, 'error': reason}
soil = None   # SoilMonitor once started in main()

# ---------------- Addresses / timing (unchanged from PCB script) ----------------
RFID_ADDR = 0x15
BME_ADDR = 0x77       # Change to 0x76 if detected there
VEML_ADDR = 0x10
BME_SECONDS = 2.0
VEML_SECONDS = 0.2
RFID_SECONDS = 0.15
FIREBASE_SECONDS = 60.0
RFID_ABSENT_READS = 3     # empty reads in a row before "tag removed" (debounce)
RFID_ERROR_READS = 5      # failed reads in a row before the tag state is cleared
MIN_EVENT_GAP = 1.0       # seconds; coalesces bursts of RFID changes into one upload

# ---------------- Color sensor / LED config (from OPT4048 script) ----------------
LED_PIN = board.D17            # BCM 17, same pin as before
LED_BLINK_BELOW = 300          # blink LED when OPT4048 lux is below this
CAL_FILE = str(Path(__file__).resolve().parent / 'color_calibration_v4.json')
COLORS = ['GREEN', 'YELLOW', 'BROWN', 'RED']
POSITIONS = 3
COLOR_SECONDS = 1.0
COLOR_DEBUG = False            # set True for the old per-second [DEBUG] prints

# Points: [G/R, B/R, log10(lux+1)]
DEFAULT_REFS = {
    'GREEN':  [[0.7915, 0.4123, 2.389]],
    'YELLOW': [[0.7354, 0.2960, 2.569]],
    'BROWN':  [[0.7273, 0.3955, 2.444]],
    'RED':    [[0.6522, 0.3696, 2.324]],
}
MIN_LUX = 20
MAX_LUX = 1000
LUX_WEIGHT = 0.10   # how much brightness counts in the match
MAX_DIST = 0.05     # farther than this from every point -> UNKNOWN
SAMPLES = 12

# ---------------- Light source (sunlight vs artificial) ----------------
# VEML7700 gives brightness; OPT4048 gives the light's color (CCT / Duv) and flicker.
OPT_SEES_AMBIENT = True    # set False if the OPT4048 only ever faces the fruit or a wall:
                           # its color is then not the light's color, so only flicker is used
LIGHT_SOURCE_SECONDS = 1.0
FLICKER_SECONDS = 10.0     # how often to run a fast flicker burst on the OPT4048
FLICKER_WINDOW = 0.2       # seconds of fast sampling per burst
FLICKER_MIN_SAMPLES = 30
FLICKER_MIN_LUX = 20       # below this a 1 ms reading is mostly noise
FLICKER_STALE = 3 * FLICKER_SECONDS
FLICKER_ARTIFICIAL = 10.0  # % flicker; mains lamps flicker at 100/120 Hz, the sun does not
DARK_LUX = 10
SUN_LUX = 10000            # lamps rarely reach this at plant level; the sun easily does
DAYLIGHT_LUX = 500         # dimmer light still counts as sun if its color looks like daylight
DAY_CCT_MIN = 4500
DAY_CCT_MAX = 7500
DAY_MAX_DUV = 0.010        # daylight sits close to the black-body line
COLORED_DUV = 0.020        # far from it = colored lamp (e.g. purple/pink grow LED)
LIGHT_VOTES = 5            # majority vote over the last N decisions (stops flapping)

# ---------------- Firestore destination ----------------
# collection / document / subcollection / document
FIRESTORE_DEVICE_ID = os.getenv('FIRESTORE_DEVICE_ID', 'AA:BB:CC:DD:EE:FF')
SERVICE_ACCOUNT_FILE = os.getenv(
    'GOOGLE_APPLICATION_CREDENTIALS',
    str(Path(__file__).resolve().parent / 'smartfarm-ceng322-8-firebase-adminsdk-fbsvc-2f310ee9ae.json')
)

stop_event = threading.Event()
i2c_lock = threading.Lock()   # ONE lock for every device on the I2C bus
upload_now = threading.Event()  # set by the RFID worker to trigger an immediate upload
led_hold = threading.Event()    # set during a flicker burst: the LED must not toggle


@dataclass
class State:
    lock: threading.Lock = field(default_factory=threading.Lock)
    temperature: Optional[float] = None
    humidity: Optional[float] = None
    pressure: Optional[float] = None
    gas: Optional[float] = None
    lux: Optional[float] = None
    ambient: Optional[float] = None
    white: Optional[float] = None
    light_mode: str = 'ERROR'
    bme_error: str = 'Waiting for BME688'
    veml_error: str = 'Waiting for VEML7700'
    rfid_error: str = ''
    tag_present: bool = False
    uid: str = ''
    # OPT4048 color sensor
    color_r: Optional[float] = None
    color_g: Optional[float] = None
    color_b: Optional[float] = None
    color_lux: Optional[float] = None
    color: str = 'UNKNOWN'
    color_error: str = 'Waiting for OPT4048'
    cie_x: Optional[float] = None
    cie_y: Optional[float] = None
    cct: Optional[float] = None          # Kelvin, from the OPT4048 color
    duv: Optional[float] = None          # distance from the black-body line
    flicker_pct: Optional[float] = None  # last flicker burst result
    flicker_time: Optional[float] = None # time.monotonic() of that burst
    # Light source decision (what was actually used for it)
    light_source: str = 'UNKNOWN'
    ls_cct: Optional[float] = None
    ls_duv: Optional[float] = None
    ls_flicker: Optional[float] = None


state = State()


def rnd(value, digits=2):
    return None if value is None else round(value, digits)


# ---------------- Color helpers ----------------
def feat(r, g, b, lux):
    if r <= 0:
        return None
    return (g / r, b / r, math.log10(lux + 1))


def dist(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 +
                     (a[1] - b[1]) ** 2 +
                     (LUX_WEIGHT * (a[2] - b[2])) ** 2)


def median(values):
    v = sorted(values)
    return v[len(v) // 2]


def load_refs():
    try:
        with open(CAL_FILE) as fh:
            print('Color: using saved calibration.')
            return json.load(fh)
    except FileNotFoundError:
        print('Color: using built-in default values.')
        return DEFAULT_REFS


def classify(r, g, b, lux, refs):
    if lux < MIN_LUX or lux > MAX_LUX:
        return 'UNKNOWN', {}
    f = feat(r, g, b, lux)
    if f is None:
        return 'UNKNOWN', {}
    dists = {name: min(dist(f, p) for p in pts) for name, pts in refs.items()}
    best = min(dists, key=dists.get)
    if dists[best] > MAX_DIST:
        return 'UNKNOWN', dists
    return best, dists


def init_opt4048(i2c):
    if adafruit_opt4048 is None:
        raise RuntimeError('adafruit_opt4048 not available: ' + OPT_IMPORT_ERROR)
    sensor = adafruit_opt4048.OPT4048(i2c)
    sensor.range = Range.AUTO
    sensor.conversion_time = ConversionTime.TIME_100MS
    sensor.mode = Mode.CONTINUOUS
    time.sleep(1)
    return sensor


# ---------------- Light-mode helper (VEML7700) ----------------
def light_mode(lux):
    if lux is None:
        return 'ERROR'
    if lux > 300:
        return 'FLASHLIGHT'
    if lux < 5:
        return 'DARK'
    if lux > 50:
        return 'NORMAL'
    return 'HEARTBEAT'


# ---------------- Light-source helpers (VEML7700 + OPT4048) ----------------
def cct_duv(x, y):
    """CIE 1931 x,y -> (CCT in K or None, Duv or None).
    CCT uses McCamy's formula. Duv is the distance from the black-body line in
    CIE 1960 uv (Krystek approximation): + = greenish, - = pink/purple."""
    if x is None or y is None or x <= 0 or y <= 0:
        return None, None
    d = -2 * x + 12 * y + 3
    if d <= 0 or abs(0.1858 - y) < 1e-6:
        return None, None
    u, v = 4 * x / d, 6 * y / d
    n = (x - 0.3320) / (0.1858 - y)
    cct = 449 * n ** 3 + 3525 * n ** 2 + 6823.3 * n + 5520.33
    t = min(max(cct, 1000.0), 15000.0)
    up = ((0.860117757 + 1.54118254e-4 * t + 1.28641212e-7 * t * t) /
          (1 + 8.42420235e-4 * t + 7.08145163e-7 * t * t))
    vp = ((0.317398726 + 4.22806245e-5 * t + 4.20481691e-8 * t * t) /
          (1 - 2.89741816e-5 * t + 1.61456053e-7 * t * t))
    duv = math.copysign(math.hypot(u - up, v - vp), v - vp)
    return (cct if 1000 <= cct <= 15000 else None), duv


def percent_flicker(samples):
    """100 * (max - min) / (max + min), using the 5th/95th percentiles so one
    noisy read does not count as flicker."""
    s = sorted(samples)
    lo = s[len(s) * 5 // 100]
    hi = s[len(s) * 95 // 100]
    return 0.0 if hi + lo <= 0 else 100.0 * (hi - lo) / (hi + lo)


def measure_flicker(sensor):
    """Sample the OPT4048 very fast for FLICKER_WINDOW s and return % flicker,
    or None. Mains lamps flicker at 100/120 Hz; sunlight is steady. Sample
    timing is uneven (Python + shared I2C bus), but the spread of many 1 ms
    snapshots still shows how deeply the light is modulated."""
    samples = []
    led_hold.set()
    try:
        with i2c_lock:
            sensor.conversion_time = ConversionTime.TIME_1MS
        stop_event.wait(0.25)                 # let the running 100 ms conversion finish
        end = time.monotonic() + FLICKER_WINDOW
        while time.monotonic() < end and not stop_event.is_set():
            try:
                with i2c_lock:
                    samples.append(sum(sensor.all_channels))
            except (RuntimeError, OSError):   # CRC / bus error on one read: skip it
                pass
    finally:
        with i2c_lock:
            sensor.conversion_time = ConversionTime.TIME_100MS
        led_hold.clear()
    stop_event.wait(0.15)                     # first full 100 ms conversion again
    if len(samples) < FLICKER_MIN_SAMPLES:
        return None
    return percent_flicker(samples)


def classify_light_source(lux, cct, duv, flicker):
    """SUNLIGHT / ARTIFICIAL / MIXED / DARK / UNKNOWN.
    lux: brightness (VEML7700). cct, duv: color of the light (OPT4048, None if
    unusable). flicker: % flicker from the OPT4048 burst (None if not measured)."""
    if lux is None:
        return 'UNKNOWN'
    if lux < DARK_LUX:
        return 'DARK'
    bright = lux >= SUN_LUX
    flickers = flicker is not None and flicker >= FLICKER_ARTIFICIAL
    colored = duv is not None and abs(duv) > COLORED_DUV
    daylike = (cct is not None and duv is not None
               and DAY_CCT_MIN <= cct <= DAY_CCT_MAX and abs(duv) <= DAY_MAX_DUV)
    if flickers or colored:
        return 'MIXED' if bright else 'ARTIFICIAL'   # a lamp, plus the sun if very bright
    if bright or (daylike and lux >= DAYLIGHT_LUX):
        return 'SUNLIGHT'
    if flicker is None and cct is None:
        return 'UNKNOWN'                             # not enough information yet
    return 'ARTIFICIAL'                              # steady but not daylight (good LED driver)


# ---------------- Workers ----------------
def bme_worker(sensor):
    while not stop_event.is_set():
        try:
            with i2c_lock:
                t = float(sensor.temperature)
                h = float(sensor.relative_humidity)
                p = float(sensor.pressure)
                g = float(sensor.gas)
            with state.lock:
                state.temperature, state.humidity = t, h
                state.pressure, state.gas = p, g
                state.bme_error = ''
            print('BME688: %.1f C | %.1f%% | %.1f hPa | %.0f ohm' % (t, h, p, g))
        except Exception as exc:
            with state.lock:
                state.bme_error = str(exc)
            print('BME688 error:', exc)
        stop_event.wait(BME_SECONDS)


def veml_worker(sensor):
    count = 0
    previous_mode = None
    while not stop_event.is_set():
        try:
            with i2c_lock:
                lux = float(sensor.lux)
                ambient = float(sensor.light)
                white = float(sensor.white)
            mode = light_mode(lux)
            with state.lock:
                state.lux = lux
                state.ambient = ambient
                state.white = white
                state.light_mode = mode
                state.veml_error = ''
            if mode != previous_mode:
                print('VEML7700 mode:', mode)
                previous_mode = mode
            count += 1
            if count % 5 == 0:
                print('VEML7700: %.2f lux | ambient %.0f | %s' % (lux, ambient, mode))
            if count % 100 == 0:
                try:
                    with open('veml7700_debug_log.txt', 'a') as log:
                        log.write('%s, %.2f, %.0f, %s\n' %
                                  (time.strftime('%Y-%m-%d %H:%M:%S'), lux, ambient, mode))
                except OSError as exc:
                    print('VEML7700 log error:', exc)
        except Exception as exc:
            with state.lock:
                state.lux = None
                state.ambient = None
                state.white = None
                state.light_mode = 'ERROR'
                state.veml_error = str(exc)
            if previous_mode != 'ERROR':
                print('VEML7700 error:', exc)
            previous_mode = 'ERROR'
        stop_event.wait(VEML_SECONDS)


def color_worker(sensor, refs):
    """Read the OPT4048, median-filter the last 5 samples, classify the color.
    Every FLICKER_SECONDS also run a short fast burst to measure flicker."""
    history = deque(maxlen=5)
    previous = None
    next_flicker = time.monotonic() + 3.0
    while not stop_event.is_set():
        try:
            with i2c_lock:
                r, g, b, lux = sensor.rgb
                cx, cy, _ = sensor.cie
            cct, duv = cct_duv(cx, cy)
            with state.lock:
                state.cie_x, state.cie_y = cx, cy
                state.cct, state.duv = cct, duv
            if time.monotonic() >= next_flicker:
                next_flicker = time.monotonic() + FLICKER_SECONDS
                flicker = measure_flicker(sensor) if lux >= FLICKER_MIN_LUX else None
                with state.lock:
                    state.flicker_pct = flicker
                    state.flicker_time = time.monotonic()
            history.append((r, g, b, lux))
            mr = median([x[0] for x in history])
            mg = median([x[1] for x in history])
            mb = median([x[2] for x in history])
            ml = median([x[3] for x in history])
            condition, dists = classify(mr, mg, mb, ml, refs)
            with state.lock:
                state.color_r, state.color_g, state.color_b = r, g, b
                state.color_lux = lux
                state.color = condition
                state.color_error = ''
            if COLOR_DEBUG:
                d = ' '.join('%s=%.3f' % (k, v) for k, v in dists.items())
                print('[DEBUG] lux=%.1f %s -> %s' % (ml, d, condition))
            elif condition != previous:
                print('Color:', condition)
            previous = condition
        except Exception as exc:
            with state.lock:
                state.color = 'UNKNOWN'
                state.color_lux = None      # LED goes off while the sensor is bad
                state.color_error = str(exc)
                state.cie_x = state.cie_y = state.cct = state.duv = None
            print('OPT4048 error:', exc)
            history.clear()
            previous = None
            stop_event.wait(2)
            try:
                with i2c_lock:
                    sensor.conversion_time = ConversionTime.TIME_100MS
                    sensor.mode = Mode.CONTINUOUS
            except Exception as exc2:
                print('OPT4048 restart failed:', exc2)
        stop_event.wait(COLOR_SECONDS)


def led_worker(led):
    """Blink the LED while the OPT4048 sees less than LED_BLINK_BELOW lux."""
    blink = False
    try:
        while not stop_event.is_set():
            if led_hold.is_set():           # flicker burst running: keep the LED steady
                stop_event.wait(0.1)
                continue
            with state.lock:
                lux = state.color_lux
            if lux is not None and lux < LED_BLINK_BELOW:
                blink = not blink
                led.value = blink
            else:
                led.value = False
                blink = False
            stop_event.wait(0.5)
    finally:
        try:
            led.value = False
        except Exception:
            pass


def light_source_worker():
    """Combine VEML7700 lux with OPT4048 color + flicker into one light-source
    decision, smoothed by a majority vote over the last LIGHT_VOTES decisions."""
    votes = deque(maxlen=LIGHT_VOTES)
    previous = None
    while not stop_event.is_set():
        now = time.monotonic()
        with state.lock:
            lux = state.lux if state.lux is not None else state.color_lux
            # A tomato in front of the OPT4048 tints its color, so ignore color then.
            use_color = (OPT_SEES_AMBIENT and not state.tag_present
                         and not state.color_error)
            cct = state.cct if use_color else None
            duv = state.duv if use_color else None
            fresh = (state.flicker_time is not None
                     and now - state.flicker_time < FLICKER_STALE)
            flicker = state.flicker_pct if fresh else None
        votes.append(classify_light_source(lux, cct, duv, flicker))
        counts = {s: votes.count(s) for s in votes}
        best = max(counts.values())
        source = next(s for s in reversed(votes) if counts[s] == best)  # tie -> newest
        with state.lock:
            state.light_source = source
            state.ls_cct, state.ls_duv, state.ls_flicker = cct, duv, flicker
        if source != previous:
            print('Light source: %s (lux=%s cct=%s duv=%s flicker=%s%%)' % (
                source, fmt(lux, 0), fmt(cct, 0), fmt(duv, 4), fmt(flicker, 1)))
            previous = source
        stop_event.wait(LIGHT_SOURCE_SECONDS)


def rfid_worker(bus):
    """Poll the RFID reader. Any change in tag/UID wakes the Firestore uploader."""
    empty = 0
    errors = 0

    def publish(present, uid, error):
        with state.lock:
            changed = (state.tag_present, state.uid) != (present, uid)
            state.tag_present, state.uid = present, uid
            state.rfid_error = error
        if changed:
            print('RFID tag detected:' if present else 'RFID tag removed', uid)
            upload_now.set()

    while not stop_event.is_set():
        try:
            with i2c_lock:
                data = bus.read_i2c_block_data(RFID_ADDR, 0x00, 16)
            errors = 0
            uid_bytes = data[:6]
            if len(uid_bytes) == 6 and any(uid_bytes):
                empty = 0
                publish(True, ''.join('%02X' % x for x in uid_bytes), '')
            else:
                empty += 1
                if empty >= RFID_ABSENT_READS:      # debounce brief dropouts
                    publish(False, '', '')
        except OSError as exc:
            errors += 1
            with state.lock:
                state.rfid_error = str(exc)
            if errors == RFID_ERROR_READS:
                # Reader keeps failing: do not keep reporting a stale tag.
                publish(False, '', str(exc))
        stop_event.wait(RFID_SECONDS)


def wait_for_upload(deadline):
    """Block until an RFID change, the deadline, or shutdown.
    Returns 'rfid_change', 'periodic', or None when stopping."""
    while not stop_event.is_set():
        if upload_now.is_set():
            upload_now.clear()
            return 'rfid_change'
        if time.monotonic() >= deadline:
            return 'periodic'
        stop_event.wait(0.2)
    return None


_firestore_lock = threading.Lock()
_firestore_client = None


def get_firestore_client():
    """The one Firestore client for all threads; None if the key file is missing."""
    global _firestore_client
    with _firestore_lock:
        if _firestore_client is None:
            import firebase_admin
            from firebase_admin import credentials, firestore
            if not os.path.isfile(SERVICE_ACCOUNT_FILE):
                print('Firestore disabled: service account JSON not found:',
                      SERVICE_ACCOUNT_FILE)
                return None
            if not firebase_admin._apps:
                firebase_admin.initialize_app(credentials.Certificate(SERVICE_ACCOUNT_FILE))
            _firestore_client = firestore.client()
        return _firestore_client


def firestore_worker():
    """Upload readings every FIREBASE_SECONDS and immediately on RFID changes."""
    try:
        from firebase_admin import firestore

        client = get_firestore_client()
        if client is None:
            return
        readings_ref = (client.collection('sensor_data')
                              .document(FIRESTORE_DEVICE_ID)
                              .collection('readings'))

        print('Firestore upload thread started')
        print('Collection:', 'sensor_data/{}/readings'.format(FIRESTORE_DEVICE_ID))

        deadline = time.monotonic()          # first upload right away
        while not stop_event.is_set():
            trigger = wait_for_upload(deadline)
            if trigger is None:
                break
            retry_in = FIREBASE_SECONDS
            try:
                with state.lock:
                    snapshot = {
                        'bme688': {
                            'temperature': rnd(state.temperature),
                            'humidity': rnd(state.humidity),
                            'pressure': rnd(state.pressure),
                            'gas_resistance': rnd(state.gas),
                        },
                        'veml7700': {
                            'lux': rnd(state.lux),
                            'ambient': rnd(state.ambient),
                            'white': rnd(state.white),                # NEW, additive
                            'light_mode': state.light_mode,
                        },
                        'rfid': {
                            'tag_present': state.tag_present,
                            'uid': state.uid,
                            'read_error': bool(state.rfid_error),   # NEW, additive
                        },
                        'opt4048': {                                # NEW, additive
                            'r': rnd(state.color_r),
                            'g': rnd(state.color_g),
                            'b': rnd(state.color_b),
                            'lux': rnd(state.color_lux),
                            'color': state.color,
                            'cie_x': rnd(state.cie_x, 4),           # NEW, additive
                            'cie_y': rnd(state.cie_y, 4),           # NEW, additive
                            'cct': rnd(state.cct, 0),               # NEW, additive
                        },
                        'light_source': {                           # NEW, additive
                            'source': state.light_source,   # SUNLIGHT/ARTIFICIAL/MIXED/DARK/UNKNOWN
                            'cct': rnd(state.ls_cct, 0),
                            'duv': rnd(state.ls_duv, 4),
                            'flicker_pct': rnd(state.ls_flicker, 1),
                        },
                    }
                    ready = (
                        not state.bme_error
                        and not state.veml_error
                        and state.temperature is not None
                        and state.humidity is not None
                        and state.pressure is not None
                        and state.gas is not None
                        and state.lux is not None
                        and state.ambient is not None
                    )
                snapshot['soil'] = (soil.snapshot(rnd) if soil is not None  # NEW, additive
                                    else disabled_snapshot(SOIL_DISABLED_REASON))

                if ready:
                    timestamp = int(time.time() * 1000)   # Unix ms as document ID
                    snapshot['timestamp'] = timestamp
                    snapshot['trigger'] = trigger          # NEW: 'periodic' / 'rfid_change'
                    snapshot['updated_at'] = firestore.SERVER_TIMESTAMP
                    doc_ref = readings_ref.document(str(timestamp))
                    doc_ref.set(snapshot, timeout=8)
                    print('Firestore upload successful! (%s)' % trigger)
                    print('Document:', doc_ref.path)
                else:
                    print('Firestore: waiting for valid sensor readings')
                    retry_in = 5.0                         # do not lose an RFID change

            except Exception as exc:
                print('Firestore upload error:', exc)
                retry_in = 5.0

            deadline = time.monotonic() + retry_in
            stop_event.wait(MIN_EVENT_GAP)                 # coalesce bursts

    except Exception as exc:
        print('Firestore setup error:', exc)


def fmt(value, digits=1):
    return 'N/A' if value is None else ('%.*f' % (digits, value))


# ---------------- Calibration mode (run alone, no other threads) ----------------
def calibrate():
    i2c = busio.I2C(board.SCL, board.SDA)
    led = digitalio.DigitalInOut(LED_PIN)
    led.direction = digitalio.Direction.OUTPUT
    led.value = False
    try:
        sensor = init_opt4048(i2c)
        refs = {}
        print('CALIBRATION - vary the distance a little for each point.')
        for name in COLORS:
            refs[name] = []
            for k in range(1, POSITIONS + 1):
                input('\n%s - point %d/%d: place it, press Enter...' % (name, k, POSITIONS))
                vals = []
                for _ in range(SAMPLES):
                    r, g, b, lux = sensor.rgb
                    f = feat(r, g, b, lux)
                    if f and lux >= MIN_LUX:
                        vals.append(f)
                    time.sleep(0.4)
                if not vals:
                    print('  No valid readings, skipped.')
                    continue
                p = [round(sum(v[i] for v in vals) / len(vals), 4) for i in range(3)]
                refs[name].append(p)
                print('  G/R=%s  B/R=%s  lux~%.0f' % (p[0], p[1], 10 ** p[2] - 1))

        names = [n for n in refs if refs[n]]
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                d = min(dist(a, b) for a in refs[names[i]] for b in refs[names[j]])
                print('Closest %s vs %s: %.3f' % (names[i], names[j], d))

        with open(CAL_FILE, 'w') as fh:
            json.dump(refs, fh, indent=2)
        print('\nSaved to %s.' % CAL_FILE)
    finally:
        led.value = False
        led.deinit()
        i2c.deinit()


# ---------------- Normal run ----------------
WATERING_STATE_FILE = str(Path(__file__).resolve().parent / 'watering_state.json')


def watering_controls_ref():
    """device_controls/{FIRESTORE_DEVICE_ID}, or None without Firestore."""
    try:
        client = get_firestore_client()
    except Exception as exc:
        print('Watering: Firestore unavailable:', exc)
        return None
    if client is None:
        return None
    return client.collection('device_controls').document(FIRESTORE_DEVICE_ID)


def make_watering_controller(pump):
    store = HistoryStore(WATERING_STATE_FILE)
    rules = WateringRules(store.load(time.time()))

    def soil_reading():
        if soil is None:
            return SoilReading(None, SOIL_DISABLED_REASON or 'soil sensor disabled', None)
        percent, error, updated_at = soil.reading()
        return SoilReading(percent, error, updated_at)

    def write(fields):
        ref = watering_controls_ref()
        if ref is None:
            raise IOError('Firestore unavailable')
        ref.set(fields, merge=True, timeout=8)

    return WateringController(rules, pump, store, soil_reading, write)


RIPENESS_STATE_FILE = str(Path(__file__).resolve().parent / 'ripeness_state.json')


def ripeness_ref():
    """ripeness/{FIRESTORE_DEVICE_ID}, or None without Firestore."""
    client = get_firestore_client()
    if client is None:
        return None
    return client.collection('ripeness').document(FIRESTORE_DEVICE_ID)


def ripeness_write_latest(payload):
    ref = ripeness_ref()
    if ref is None:
        raise IOError('Firestore unavailable')
    ref.set(payload, merge=True, timeout=8)


def ripeness_write_history(doc):
    ref = ripeness_ref()
    if ref is None:
        raise IOError('Firestore unavailable')
    ref.collection('history').document(str(doc['checkedAt'])).set(doc, timeout=8)


def ripeness_read_ripe_events():
    ref = ripeness_ref()
    if ref is None:
        return None
    snap = ref.get(timeout=8)
    data = snap.to_dict() if snap.exists else None
    value = (data or {}).get('ripeEvents')
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def current_lux():
    with state.lock:
        return state.lux


def main():
    signal.signal(signal.SIGINT, lambda *_: stop_event.set())
    signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
    signal.signal(signal.SIGHUP, lambda *_: stop_event.set())    # SSH session dropped: shut down cleanly
    bus = None
    i2c = None
    led = None
    opt = None
    pump = Pump()
    threads = []
    try:
        pump.force_off()                         # pump off before anything else starts
        i2c = busio.I2C(board.SCL, board.SDA)      # the only busio.I2C instance
        bus = SMBus(1)
        with i2c_lock:
            bme = adafruit_bme680.Adafruit_BME680_I2C(i2c, address=BME_ADDR)
            veml = adafruit_veml7700.VEML7700(i2c)
            try:
                opt = init_opt4048(i2c)
            except Exception as exc:
                opt = None
                with state.lock:
                    state.color_error = 'init failed: %s' % exc
                print('OPT4048 disabled, continuing without color:', exc)

        global soil, SOIL_DISABLED_REASON
        if SoilMonitor is not None:
            try:
                soil = SoilMonitor(i2c, i2c_lock)   # takes i2c_lock itself: keep outside the block above
            except ImportError as exc:
                SOIL_DISABLED_REASON = ('library missing, run: pip install '
                                        'adafruit-circuitpython-seesaw (%s)' % exc)
            except Exception as exc:
                SOIL_DISABLED_REASON = 'init failed: %s' % exc
        if soil is None:
            print('*** SOIL SENSOR DISABLED:', SOIL_DISABLED_REASON)

        tasks = [(bme_worker, (bme,), 'BME688'),
                 (veml_worker, (veml,), 'VEML7700'),
                 (rfid_worker, (bus,), 'RFID'),
                 (light_source_worker, (), 'LightSource'),
                 (firestore_worker, (), 'Firestore')]
        if soil is not None:
            tasks.append((soil.run, (stop_event,), 'Soil'))
        tasks.append((watering_worker, (make_watering_controller(pump),
                                        watering_controls_ref(), stop_event), 'Watering'))
        tasks.append((ripeness_worker, (stop_event, current_lux, ripeness_write_latest,
                                        ripeness_write_history, ripeness_read_ripe_events,
                                        TrackerStore(RIPENESS_STATE_FILE)), 'Ripeness'))
        if opt is not None:
            led = digitalio.DigitalInOut(LED_PIN)
            led.direction = digitalio.Direction.OUTPUT
            led.value = False
            tasks += [(color_worker, (opt, load_refs()), 'Color'),
                      (led_worker, (led,), 'LED')]

        for target, args, name in tasks:
            thread = threading.Thread(target=target, args=args, name=name)
            thread.start()
            threads.append(thread)
        print('BME688 + VEML7700 + OPT4048 + RFID + Soil + Watering + Ripeness + Firestore running. Ctrl+C to stop.')
        while not stop_event.wait(0.5):
            if not all(thread.is_alive() for thread in threads):
                print('Worker exited unexpectedly; stopping.')
                break
    finally:
        stop_event.set()
        try:
            pump.force_off()                     # before waiting for the threads
        except Exception as exc:
            print('Pump force-off failed:', exc)
        for thread in threads:
            thread.join(timeout=4)
        if led is not None:
            try:
                led.value = False
            except Exception:
                pass
        if any(thread.is_alive() for thread in threads):
            print('WARNING: worker still running; restart Pi before rerunning.')
        else:
            if led is not None:
                led.deinit()
            if bus is not None:
                bus.close()
            if i2c is not None:
                i2c.deinit()
        print('Shutdown complete.')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'calibrate':
        calibrate()
    else:
        main()
