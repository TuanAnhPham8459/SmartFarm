#!/usr/bin/env python3
"""Automatic watering: when to water, the pump, and the watering thread.

Pure logic here imports only the standard library, so the tests run on any PC:

    python -m unittest test_watering -v

The pump itself is only ever switched by pump_pulse.py, a separate short
process (see Pump), so a frozen or killed main program cannot leave it on.

Python 3.9 compatible (runs on the Pi's Raspberry Pi OS 11).
"""
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

# ---------------- Rules (values agreed with the user) ----------------
DRY_HOLD_S = 60          # soil must stay below the threshold this long
PUMP_S = 3.0             # one watering = this many seconds of pumping (max)
SOAK_S = 600             # wait after any watering before the next one
DAILY_CAP = 12           # at most this many waterings ...
WINDOW_S = 86400         # ... per rolling 24 h
FRESH_S = 30             # a soil reading older than this is not trusted
REQUEST_MAX_AGE_S = 120  # "Water now" presses older than this are ignored
FUTURE_SLACK_S = 30      # ... and presses dated up to this far ahead are fine (phone clock ahead)
MIN_THRESHOLD = 10
MAX_THRESHOLD = 60
DEFAULT_THRESHOLD = 30

# Status codes written to Firestore (the app translates them)
READY = 'ready'
SOAKING = 'soaking'
WAITING_DRY = 'waiting_dry'
DAILY_LIMIT = 'daily_limit'
SENSOR_UNAVAILABLE = 'sensor_unavailable'
DISABLED = 'disabled'
WATERING = 'watering'


def _int_or_none(value):
    """Firestore numbers may arrive as int or float; anything else -> None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


@dataclass(frozen=True)
class Settings:
    """What the app asked for (device_controls/{id})."""
    auto: bool = True
    threshold: int = DEFAULT_THRESHOLD
    water_now_requested_at_ms: Optional[int] = None
    water_now_handled_at_ms: Optional[int] = None

    @staticmethod
    def from_doc(data):
        """Firestore document dict -> Settings; missing or wrong types -> defaults."""
        data = data or {}
        auto = data.get('autoWatering')
        auto = auto if isinstance(auto, bool) else True
        threshold = data.get('moistureThreshold')
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            threshold = DEFAULT_THRESHOLD
        threshold = max(MIN_THRESHOLD, min(MAX_THRESHOLD, int(round(threshold))))
        return Settings(auto, threshold,
                        _int_or_none(data.get('waterNowRequestedAt')),
                        _int_or_none(data.get('waterNowHandledAt')))


@dataclass(frozen=True)
class SoilReading:
    percent: Optional[float]
    error: str
    updated_at: Optional[float]   # epoch seconds of the reading


@dataclass(frozen=True)
class Decision:
    action: str                   # 'none' | 'auto' | 'manual'
    status: str                   # one of the status codes above
    handled_request_ms: Optional[int] = None   # write as waterNowHandledAt


class WateringRules:
    """Decides when to water. No hardware, no Firestore, no clock of its own."""

    def __init__(self, history):
        self._history = sorted(float(t) for t in history)
        self._dry_since = None        # type: Optional[float]
        self._handled_ms = None       # type: Optional[int]

    @property
    def history(self):
        return list(self._history)

    def prime(self, settings):
        """Mark any request that already exists (e.g. at start-up) as handled."""
        known = [v for v in (settings.water_now_requested_at_ms,
                             settings.water_now_handled_at_ms,
                             self._handled_ms) if v is not None]
        if known:
            self._handled_ms = max(known)

    def record_watering(self, at):
        self._history.append(float(at))
        self._prune(at)
        self._dry_since = None

    def _prune(self, now):
        self._history = [t for t in self._history if now - t < WINDOW_S]

    def decide(self, now, settings, soil):
        valid = (soil.error == '' and soil.percent is not None
                 and soil.updated_at is not None and now - soil.updated_at <= FRESH_S)
        recent = [t for t in self._history if now - t < WINDOW_S]
        soaking = bool(recent) and now - recent[-1] < SOAK_S
        capped = len(recent) >= DAILY_CAP

        if valid and soil.percent < settings.threshold:
            if self._dry_since is None:
                self._dry_since = now
        else:
            self._dry_since = None

        handled = None
        req = settings.water_now_requested_at_ms
        if (req is not None and req > (self._handled_ms or 0)
                and req > (settings.water_now_handled_at_ms or 0)):
            self._handled_ms = req
            age_ms = now * 1000 - req
            fresh = -FUTURE_SLACK_S * 1000 <= age_ms <= REQUEST_MAX_AGE_S * 1000
            if fresh and valid and not soaking and not capped:
                return Decision('manual', WATERING, req)
            handled = req       # refused, but acknowledged so it is never retried

        if not valid:
            status = SENSOR_UNAVAILABLE
        elif not settings.auto:
            status = DISABLED
        elif capped:
            status = DAILY_LIMIT
        elif soaking:
            status = SOAKING
        elif self._dry_since is not None:
            status = WAITING_DRY
        else:
            status = READY

        if status == WAITING_DRY and now - self._dry_since >= DRY_HOLD_S:
            return Decision('auto', WATERING, handled)
        return Decision('none', status, handled)


class HistoryStore:
    """Watering times (epoch s) kept in a small JSON file, so restarts can't reset limits."""

    def __init__(self, path):
        self.path = path

    def load(self, now):
        """Saved history; if missing or unreadable, assume a watering just happened."""
        try:
            with open(self.path) as f:
                data = json.load(f)
            history = data['history']
            if not isinstance(history, list) or not all(
                    isinstance(t, (int, float)) and not isinstance(t, bool) for t in history):
                raise ValueError('bad history')
            return [float(t) for t in history]
        except Exception as exc:
            print('Watering history unavailable (%s): assuming a watering just happened' % exc)
            return [float(now)]

    def save(self, history):
        tmp = self.path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump({'history': list(history)}, f)
        os.replace(tmp, self.path)


# ---------------- Pump (separate process) ----------------
PULSE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pump_pulse.py')


class Pump:
    """Runs pump_pulse.py for each watering. This process never holds GPIO 23."""

    def __init__(self, script=PULSE_SCRIPT, python=sys.executable, timeout_s=10.0):
        self.script = script
        self.python = python
        self.timeout_s = timeout_s

    def run(self, seconds):
        """Pump for `seconds` (pump_pulse.py caps it at 3). True only if the pulse exited cleanly.

        If a pulse fails or hangs, it is stopped (SIGTERM first, so its own finally
        switches the pump off) and then a separate force-off pulse is run.
        """
        ok = self._pulse(seconds)
        if not ok and seconds > 0:
            print('Pump: forcing off after a failed pulse')
            self._pulse(0)
        return ok

    def force_off(self):
        return self._pulse(0)

    def _pulse(self, seconds):
        try:
            # Own session: a terminal hang-up (SIGHUP to our process group) or Ctrl+C
            # must not kill the pulse before it switches the pump off.
            proc = subprocess.Popen([self.python, self.script, '%g' % seconds],
                                    start_new_session=(os.name == 'posix'))
        except Exception as exc:
            print('Pump pulse could not run:', exc)
            return False
        try:
            code = proc.wait(timeout=self.timeout_s)
        except subprocess.TimeoutExpired:
            print('Pump pulse did not finish within %.0f s; stopping it' % self.timeout_s)
            proc.terminate()                    # lets pump_pulse.py run its finally
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            return False
        if code != 0:
            print('Pump pulse failed (exit %d)' % code)
        return code == 0


# ---------------- Controller (rules + pump + Firestore fields) ----------------
class WateringController:
    """Glue between the rules, the pump, the history file and Firestore writes."""

    def __init__(self, rules, pump, store, soil_reading, write, clock=time.time):
        self.rules = rules
        self.pump = pump
        self.store = store
        self.soil_reading = soil_reading
        self.write = write
        self.clock = clock
        self._lock = threading.Lock()
        self._settings = None          # type: Optional[Settings]
        self._queue = {}               # type: Dict[str, object]
        self._last_status = None       # type: Optional[str]

    def start(self):
        """At start-up the pump is off, whatever Firestore says."""
        self._queue['pumpRunning'] = False
        self._flush()

    def on_settings(self, data):
        """Called from the Firestore listener thread with the document dict (or None)."""
        settings = Settings.from_doc(data)
        with self._lock:
            if self._settings is None:
                self.rules.prime(settings)     # never act on a press from before start-up
            self._settings = settings

    def tick(self):
        """One step of the watering loop. Never raises."""
        try:
            with self._lock:
                settings = self._settings or Settings()
            decision = self.rules.decide(self.clock(), settings, self.soil_reading())
            if decision.handled_request_ms is not None:
                self._queue['waterNowHandledAt'] = decision.handled_request_ms
            if decision.action in ('auto', 'manual'):
                self._water(decision.action)
                return
            if decision.status != self._last_status:
                self._queue['wateringStatus'] = decision.status
                self._last_status = decision.status
            self._flush()
        except Exception as exc:
            print('Watering tick error:', exc)

    def _water(self, reason):
        print('Watering (%s) for %.0f s' % (reason, PUMP_S))
        self._queue.update({'pumpRunning': True, 'wateringStatus': WATERING})
        self._last_status = WATERING
        self._flush()
        ok = self.pump.run(PUMP_S)
        end = self.clock()
        self.rules.record_watering(end)        # counts even if the pulse failed: safer
        try:
            self.store.save(self.rules.history)
        except Exception as exc:
            print('Could not save watering history:', exc)
        self._queue.update({'pumpRunning': False,
                            'lastWateredAt': int(end * 1000),
                            'lastWaterSeconds': PUMP_S if ok else 0.0,
                            'lastWaterReason': reason})
        self._flush()

    def _flush(self):
        if not self._queue:
            return
        try:
            self.write(dict(self._queue))
            self._queue.clear()
        except Exception as exc:
            print('Watering status not sent (will retry):', exc)


# ---------------- Thread body (started from hardware_program.main) ----------------
RESUBSCRIBE_S = 30.0


def watering_worker(controller, controls_ref, stop_event, tick_s=1.0):
    """Listen to device_controls/{id} and run the watering loop until stop_event is set.

    controls_ref may be None (no Firestore): the rules then run with the defaults.
    Never returns early: hardware_program stops everything if a worker exits.
    """
    watch = None
    next_subscribe = 0.0

    def on_snapshot(docs, changes, read_time):
        try:
            doc = docs[0] if docs else None
            controller.on_settings(doc.to_dict() if doc is not None and doc.exists else None)
        except Exception as exc:
            print('Watering settings error:', exc)

    try:
        controller.start()
    except Exception as exc:
        print('Watering start error:', exc)

    print('Watering thread started')
    while not stop_event.is_set():
        if controls_ref is not None and time.monotonic() >= next_subscribe:
            listening = watch is not None and getattr(watch, 'is_active', True)
            if not listening:
                try:
                    watch = controls_ref.on_snapshot(on_snapshot)
                    print('Watering: listening to app settings')
                except Exception as exc:
                    watch = None
                    print('Watering: cannot listen to app settings (retrying):', exc)
            next_subscribe = time.monotonic() + RESUBSCRIBE_S
        try:
            controller.tick()
        except Exception as exc:
            print('Watering loop error:', exc)
        stop_event.wait(tick_s)

    if watch is not None:
        try:
            watch.unsubscribe()
        except Exception:
            pass
    print('Watering thread stopped')
