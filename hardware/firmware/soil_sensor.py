#!/usr/bin/env python3
"""Adafruit STEMMA Soil Sensor (I2C capacitive moisture, seesaw chip).

Library:  pip install adafruit-circuitpython-seesaw
Address:  0x36 by default (0x36-0x39 with the AD0/AD1 jumpers).
Reading:  moisture about 200 (very dry) to 2000 (very wet); in soil usually
          about 300-500, depending on how packed the soil is.
          Temperature comes from the chip itself, only good to about +/-2 C.

Used by test_main.py (SoilMonitor runs in its own thread and shares the
I2C bus and lock). Run this file alone to see live readings and pick
SOIL_DRY_RAW / SOIL_WET_RAW for your own soil:

    python3 soil_sensor.py
"""
import threading
import time
from collections import deque

# ---------------- Config ----------------
SOIL_ADDR = 0x36
SOIL_SECONDS = 2.0       # time between readings
SOIL_MEDIAN = 5          # median of the last N readings (smooths noise)
SOIL_ERROR_READS = 3     # failed reads in a row before the value is cleared
SOIL_LOG_SECONDS = 30.0  # print the reading to the console this often

# Calibration: the guide says the sensor gives a capacitive value, not true
# water content, so the % is a relative scale between these two readings.
# Run this file with the probe in dry soil, then in freshly watered soil,
# and put the two numbers here.
SOIL_DRY_RAW = 350       # reading in dry soil
SOIL_WET_RAW = 1000      # reading in freshly watered soil
SOIL_DRY_BELOW = 30      # % below this -> DRY (needs water)
SOIL_WET_ABOVE = 75      # % above this -> WET (too much water)


def moisture_percent(raw, dry=SOIL_DRY_RAW, wet=SOIL_WET_RAW):
    """Raw capacitive reading -> 0..100 % on the calibrated dry..wet scale."""
    if raw is None or wet <= dry:
        return None
    pct = 100.0 * (raw - dry) / (wet - dry)
    return max(0.0, min(100.0, pct))


def moisture_status(pct):
    """DRY / OK / WET / UNKNOWN from the moisture %."""
    if pct is None:
        return 'UNKNOWN'
    if pct < SOIL_DRY_BELOW:
        return 'DRY'
    if pct > SOIL_WET_ABOVE:
        return 'WET'
    return 'OK'


class SoilMonitor:
    """Reads the soil sensor in a background thread and keeps the latest values."""

    def __init__(self, i2c, i2c_lock, addr=SOIL_ADDR):
        from adafruit_seesaw.seesaw import Seesaw   # imported here so test_main can
        self._i2c_lock = i2c_lock                   # run without the library
        self._lock = threading.Lock()
        self._history = deque(maxlen=SOIL_MEDIAN)
        self.raw = None
        self.percent = None
        self.temperature = None
        self.status = 'UNKNOWN'
        self.error = 'Waiting for soil sensor'
        self.updated_at = None   # time.time() of the last good reading

        # 1. Is anything answering at the address? (clear message instead of a vague error)
        found = scan_i2c(i2c, i2c_lock)
        if found is not None and addr not in found:
            raise RuntimeError('no device at 0x%02X; I2C devices found: %s. Check the '
                               'STEMMA cable / address jumpers.'
                               % (addr, ', '.join('0x%02X' % a for a in found) or 'none'))
        # 2. Start the seesaw chip
        with i2c_lock:
            self._ss = Seesaw(i2c, addr=addr)
        # 3. First reading now, so the very first Firestore upload already has soil data
        try:
            self._update(*self.read_once())
            print('Soil sensor OK at 0x%02X: %.0f%% (raw %d, %.1f C)'
                  % (addr, self.percent, self.raw, self.temperature))
        except Exception as exc:
            self.error = str(exc)
            print('Soil sensor found but first read failed (will keep trying):', exc)

    def read_once(self):
        """One reading straight from the chip: (raw moisture, temperature C)."""
        with self._i2c_lock:
            raw = int(self._ss.moisture_read())
            temp = float(self._ss.get_temp())
        return raw, temp

    def _update(self, raw, temp):
        """Add a reading to the median filter and publish the new values."""
        self._history.append(raw)
        smooth = sorted(self._history)[len(self._history) // 2]
        pct = moisture_percent(smooth)
        with self._lock:
            self.raw, self.percent = smooth, pct
            self.temperature, self.status = temp, moisture_status(pct)
            self.error = ''
            self.updated_at = time.time()

    def run(self, stop_event):
        """Thread body: read every SOIL_SECONDS until stop_event is set."""
        errors = 0
        next_log = 0.0
        while not stop_event.is_set():
            try:
                self._update(*self.read_once())
                errors = 0
                if time.monotonic() >= next_log:      # regular sign of life in the console
                    next_log = time.monotonic() + SOIL_LOG_SECONDS
                    with self._lock:
                        print('Soil: %s %.0f%% (raw %d, %.1f C)'
                              % (self.status, self.percent, self.raw, self.temperature))
            except Exception as exc:      # bad read / bus error: keep going
                errors += 1
                if errors >= SOIL_ERROR_READS:
                    with self._lock:
                        self.raw = self.percent = self.temperature = None
                        self.updated_at = None
                        self.status = 'UNKNOWN'
                        self.error = str(exc)
                    self._history.clear()
                if errors == 1 or errors % 30 == 0:   # report, but do not flood the console
                    print('Soil sensor read error (%d in a row): %s' % (errors, exc))
            stop_event.wait(SOIL_SECONDS)

    def reading(self):
        """(percent, error, updated_at) for the watering thread."""
        with self._lock:
            return self.percent, self.error, self.updated_at

    def snapshot(self, rnd):
        """Firestore map; rnd is the rounding helper from test_main."""
        with self._lock:
            return {
                'moisture_raw': self.raw,
                'moisture_pct': rnd(self.percent, 1),
                'temperature': rnd(self.temperature, 1),
                'status': self.status,                 # DRY / OK / WET / UNKNOWN
                'read_error': bool(self.error),
                'error': self.error,
            }


def disabled_snapshot(reason):
    """Firestore map used when the sensor could not be started, so the
    reason is visible in the database instead of the field just missing."""
    return {'moisture_raw': None, 'moisture_pct': None, 'temperature': None,
            'status': 'DISABLED', 'read_error': True, 'error': reason}


def scan_i2c(i2c, i2c_lock):
    """List of I2C addresses that answer, or None if the bus could not be scanned."""
    with i2c_lock:
        for _ in range(50):
            if i2c.try_lock():
                try:
                    return i2c.scan()
                finally:
                    i2c.unlock()
            time.sleep(0.01)
    return None


# ---------------- Stand-alone test / calibration helper ----------------
if __name__ == '__main__':
    import board
    import busio

    i2c = busio.I2C(board.SCL, board.SDA)
    found = scan_i2c(i2c, threading.Lock())
    print('I2C devices found:', ', '.join('0x%02X' % a for a in (found or [])) or 'none')
    monitor = SoilMonitor(i2c, threading.Lock())
    print('Soil sensor at 0x%02X. Ctrl+C to stop.' % SOIL_ADDR)
    print('Note the raw value in dry soil and in wet soil, then set')
    print('SOIL_DRY_RAW and SOIL_WET_RAW at the top of this file.\n')
    try:
        while True:
            try:
                raw, temp = monitor.read_once()
                pct = moisture_percent(raw)
                print('raw: %4d   moisture: %5.1f%%   %-7s   temp: %.1f C'
                      % (raw, pct, moisture_status(pct), temp))
            except Exception as exc:
                print('read error:', exc)
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        i2c.deinit()
