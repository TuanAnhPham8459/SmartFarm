#!/usr/bin/env python3
"""Tests for watering.py. Run on the PC or the Pi:  python -m unittest test_watering -v"""
import os
import shutil
import tempfile
import unittest

from watering import (Decision, HistoryStore, Settings, SoilReading, WateringRules)

T = 1000000.0


def soil(pct, now, error=''):
    return SoilReading(pct, error, now)


def ms(seconds):
    return int(seconds * 1000)


class RulesTest(unittest.TestCase):

    def setUp(self):
        self.rules = WateringRules([])
        self.s = Settings()

    def decide(self, now, pct=20.0, settings=None, error=''):
        return self.rules.decide(now, settings or self.s, soil(pct, now, error))

    def test_settings_defaults_and_clamp(self):
        self.assertEqual(Settings.from_doc(None), Settings(True, 30, None, None))
        self.assertEqual(Settings.from_doc({'moistureThreshold': 5}).threshold, 10)
        self.assertEqual(Settings.from_doc({'moistureThreshold': 99}).threshold, 60)
        self.assertEqual(Settings.from_doc({'moistureThreshold': 'x', 'autoWatering': 'yes'}),
                         Settings())

    def test_dry_less_than_60s_no_water(self):
        self.assertEqual(self.decide(T), Decision('none', 'waiting_dry', None))
        self.assertEqual(self.decide(T + 59), Decision('none', 'waiting_dry', None))

    def test_dry_60s_waters_auto(self):
        self.decide(T)
        self.assertEqual(self.decide(T + 60), Decision('auto', 'watering', None))

    def test_moist_is_ready(self):
        self.assertEqual(self.decide(T, pct=35.0), Decision('none', 'ready', None))

    def test_recovery_above_threshold_resets_hold(self):
        self.decide(T)
        self.decide(T + 30, pct=35.0)
        self.decide(T + 40)
        self.assertEqual(self.decide(T + 99).action, 'none')
        self.assertEqual(self.decide(T + 100).action, 'auto')

    def test_invalid_reading_resets_dry_hold(self):
        self.decide(T)
        self.assertEqual(self.decide(T + 30, error='bus').status, 'sensor_unavailable')
        self.decide(T + 40)
        self.assertEqual(self.decide(T + 99).action, 'none')

    def test_stale_reading_is_sensor_unavailable(self):
        d = self.rules.decide(T, self.s, SoilReading(20.0, '', T - 31))
        self.assertEqual(d, Decision('none', 'sensor_unavailable', None))

    def test_missing_percent_is_sensor_unavailable(self):
        d = self.rules.decide(T, self.s, SoilReading(None, '', T))
        self.assertEqual(d.status, 'sensor_unavailable')

    def test_soak_blocks_for_600s(self):
        self.rules = WateringRules([T])
        for t in range(1, 599, 30):
            self.decide(T + t)
        self.assertEqual(self.decide(T + 599), Decision('none', 'soaking', None))
        self.assertEqual(self.decide(T + 600).action, 'auto')

    def test_daily_cap(self):
        history = [T - 3600 * (i + 1) for i in range(12)]
        self.rules = WateringRules(sorted(history))
        self.decide(T)
        self.assertEqual(self.decide(T + 60), Decision('none', 'daily_limit', None))
        self.rules = WateringRules(sorted(history[:11]))
        self.decide(T)
        self.assertEqual(self.decide(T + 60).action, 'auto')

    def test_auto_off_no_auto_but_manual_allowed(self):
        off = Settings(auto=False)
        self.decide(T, settings=off)
        self.assertEqual(self.decide(T + 60, settings=off), Decision('none', 'disabled', None))
        req = Settings(auto=False, water_now_requested_at_ms=ms(T + 60))
        self.assertEqual(self.decide(T + 61, settings=req),
                         Decision('manual', 'watering', ms(T + 60)))

    def test_manual_needs_valid_sensor(self):
        req = Settings(water_now_requested_at_ms=ms(T))
        self.assertEqual(self.decide(T, settings=req, error='bus'),
                         Decision('none', 'sensor_unavailable', ms(T)))

    def test_manual_refused_while_soaking_but_handled(self):
        self.rules = WateringRules([T])
        req = Settings(water_now_requested_at_ms=ms(T + 10))
        self.assertEqual(self.decide(T + 10, pct=50.0, settings=req),
                         Decision('none', 'soaking', ms(T + 10)))

    def test_manual_does_not_need_dry_soil(self):
        req = Settings(water_now_requested_at_ms=ms(T))
        self.assertEqual(self.decide(T, pct=80.0, settings=req).action, 'manual')

    def test_old_request_ignored_and_handled(self):
        req = Settings(water_now_requested_at_ms=ms(T - 121))
        self.assertEqual(self.decide(T, pct=50.0, settings=req), Decision('none', 'ready', ms(T - 121)))
        self.assertEqual(self.decide(T + 1, pct=50.0, settings=req).handled_request_ms, None)

    def test_future_request_ignored_and_handled(self):
        req = Settings(water_now_requested_at_ms=ms(T + 60))
        self.assertEqual(self.decide(T, pct=50.0, settings=req), Decision('none', 'ready', ms(T + 60)))
        d = self.decide(T + 60, pct=50.0, settings=req)
        self.assertEqual((d.action, d.handled_request_ms), ('none', None))

    def test_future_request_within_30s_is_accepted(self):
        # phone clock up to 30 s ahead of the Pi: the press must still work
        req = Settings(water_now_requested_at_ms=ms(T + 20))
        self.assertEqual(self.decide(T, pct=50.0, settings=req),
                         Decision('manual', 'watering', ms(T + 20)))

    def test_request_already_handled_by_pi_is_ignored(self):
        req = Settings(water_now_requested_at_ms=ms(T), water_now_handled_at_ms=ms(T))
        self.assertEqual(self.decide(T, pct=50.0, settings=req), Decision('none', 'ready', None))

    def test_prime_ignores_existing_request(self):
        req = Settings(water_now_requested_at_ms=ms(T))
        self.rules.prime(req)
        self.assertEqual(self.decide(T, pct=50.0, settings=req), Decision('none', 'ready', None))

    def test_record_watering_prunes_old(self):
        rules = WateringRules([T - 90000, T - 10])
        rules.record_watering(T)
        self.assertEqual(rules.history, [T - 10, T])

    def test_record_watering_clears_dry_hold(self):
        self.decide(T)
        self.rules.record_watering(T + 60)
        # soak would block anyway; after soak the hold must start again from scratch
        self.decide(T + 660)
        self.assertEqual(self.decide(T + 700).action, 'none')
        self.assertEqual(self.decide(T + 720).action, 'auto')


class HistoryStoreTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, 'watering_state.json')

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_history_store_roundtrip(self):
        store = HistoryStore(self.path)
        store.save([1.0, 2.0])
        self.assertEqual(store.load(5.0), [1.0, 2.0])

    def test_missing_history_file_means_just_watered(self):
        self.assertEqual(HistoryStore(self.path).load(T), [T])

    def test_corrupt_history_file_means_just_watered(self):
        with open(self.path, 'w') as f:
            f.write('{"half')
        self.assertEqual(HistoryStore(self.path).load(T), [T])

    def test_wrong_shape_history_file_means_just_watered(self):
        with open(self.path, 'w') as f:
            f.write('{"history": ["a"]}')
        self.assertEqual(HistoryStore(self.path).load(T), [T])


STUB = '''import sys, time
args = sys.argv[1:]
mode = %r
with open(%r, 'a') as f:
    f.write(' '.join(args) + '\\n')
if mode == 'fail':
    sys.exit(1)
if mode == 'slow':
    time.sleep(5)
'''


class PumpTest(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.log = os.path.join(self.dir, 'calls.txt')

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def stub(self, mode='ok'):
        path = os.path.join(self.dir, 'stub_%s.py' % mode)
        with open(path, 'w') as f:
            f.write(STUB % (mode, self.log))
        return path

    def calls(self):
        with open(self.log) as f:
            return [line.strip() for line in f]

    def test_pump_run_passes_seconds_and_returns_true(self):
        self.assertTrue(Pump(script=self.stub()).run(3))
        self.assertEqual(self.calls(), ['3'])

    def test_pump_nonzero_exit_returns_false(self):
        self.assertFalse(Pump(script=self.stub('fail')).run(3))

    def test_failed_pulse_is_followed_by_force_off(self):
        Pump(script=self.stub('fail')).run(3)
        self.assertEqual(self.calls(), ['3', '0'])

    def test_pump_timeout_returns_false(self):
        self.assertFalse(Pump(script=self.stub('slow'), timeout_s=0.5).run(3))

    def test_timed_out_pulse_is_followed_by_force_off(self):
        Pump(script=self.stub('slow'), timeout_s=0.5).run(3)
        self.assertEqual(self.calls()[0], '3')
        self.assertEqual(self.calls()[-1], '0')

    @unittest.skipUnless(os.name == 'posix', 'sessions are POSIX only (runs on the Pi)')
    def test_pulse_runs_in_its_own_session(self):
        # A hang-up of the terminal (SIGHUP to the process group) must not reach the pulse.
        log = os.path.join(self.dir, 'sid.txt')
        path = os.path.join(self.dir, 'sid.py')
        with open(path, 'w') as f:
            f.write('import os\nopen(%r, "w").write(str(os.getsid(0)))\n' % log)
        self.assertTrue(Pump(script=path).run(0))
        with open(log) as f:
            self.assertNotEqual(int(f.read()), os.getsid(0))

    def test_pump_missing_script_returns_false(self):
        self.assertFalse(Pump(script=os.path.join(self.dir, 'nope.py')).run(3))

    def test_force_off_runs_zero(self):
        self.assertTrue(Pump(script=self.stub()).force_off())
        self.assertEqual(self.calls(), ['0'])


class FakePump:
    def __init__(self, result=True):
        self.calls = []
        self.result = result

    def run(self, seconds):
        self.calls.append(seconds)
        return self.result

    def force_off(self):
        return self.run(0)


class FakeStore:
    def __init__(self):
        self.saved = []

    def save(self, history):
        self.saved.append(list(history))


class ControllerTest(unittest.TestCase):

    def setUp(self):
        self.now = [T]
        self.pct = [20.0]
        self.writes = []
        self.fail_writes = [0]
        self.pump = FakePump()
        self.store = FakeStore()
        self.rules = WateringRules([])
        self.c = self.make()

    def make(self):
        def write(fields):
            if self.fail_writes[0] > 0:
                self.fail_writes[0] -= 1
                raise IOError('offline')
            self.writes.append(dict(fields))

        return WateringController(
            self.rules, self.pump, self.store,
            soil_reading=lambda: SoilReading(self.pct[0], '', self.now[0]),
            write=write, clock=lambda: self.now[0])

    def merged(self):
        out = {}
        for w in self.writes:
            out.update(w)
        return out

    def test_start_writes_pump_not_running(self):
        self.c.start()
        self.assertEqual(self.writes[0], {'pumpRunning': False})

    def test_auto_watering_writes_and_saves(self):
        self.c.on_settings({})
        self.c.tick()
        self.now[0] = T + 60
        self.c.tick()
        self.assertEqual(self.pump.calls, [3.0])
        self.assertEqual(self.store.saved[-1], self.rules.history)
        self.assertIn({'pumpRunning': True, 'wateringStatus': 'watering'}, self.writes)
        last = self.merged()
        self.assertEqual(last['pumpRunning'], False)
        self.assertEqual(last['lastWateredAt'], ms(T + 60))
        self.assertEqual(last['lastWaterSeconds'], 3.0)
        self.assertEqual(last['lastWaterReason'], 'auto')

    def test_failed_pulse_still_counts_as_watering(self):
        self.pump.result = False
        self.c.on_settings({})
        self.c.tick()
        self.now[0] = T + 60
        self.c.tick()
        self.assertEqual(len(self.rules.history), 1)
        self.assertEqual(self.merged()['lastWaterSeconds'], 0.0)

    def test_manual_request_waters_and_acknowledges(self):
        self.pct[0] = 50.0
        self.c.on_settings({})
        self.c.tick()
        self.c.on_settings({'waterNowRequestedAt': ms(T)})
        self.c.tick()
        self.assertEqual(self.pump.calls, [3.0])
        self.assertTrue(any(w.get('waterNowHandledAt') == ms(T) for w in self.writes))
        self.assertEqual(self.merged()['lastWaterReason'], 'manual')

    def test_same_request_twice_waters_once(self):
        self.pct[0] = 50.0
        self.c.on_settings({})
        doc = {'waterNowRequestedAt': ms(T)}
        self.c.on_settings(doc)
        self.c.tick()
        self.c.on_settings(doc)
        self.now[0] = T + 1
        self.c.tick()
        self.assertEqual(self.pump.calls, [3.0])

    def test_request_present_at_first_snapshot_is_ignored(self):
        self.pct[0] = 50.0
        self.c.on_settings({'waterNowRequestedAt': ms(T)})
        self.c.tick()
        self.assertEqual(self.pump.calls, [])

    def test_status_written_only_on_change(self):
        self.pct[0] = 50.0
        self.c.on_settings({})
        for i in range(3):
            self.now[0] = T + i
            self.c.tick()
        status_writes = [w for w in self.writes if 'wateringStatus' in w]
        self.assertEqual(status_writes, [{'wateringStatus': 'ready'}])

    def test_defaults_before_first_snapshot(self):
        self.c.tick()
        self.now[0] = T + 60
        self.c.tick()
        self.assertEqual(self.pump.calls, [3.0])

    def test_write_failure_does_not_stop_watering(self):
        self.fail_writes[0] = 2
        self.c.on_settings({})
        self.c.tick()                 # status write fails
        self.now[0] = T + 60
        self.c.tick()                 # pumpRunning True write fails; still waters
        self.assertEqual(self.pump.calls, [3.0])
        self.assertEqual(self.merged()['lastWaterReason'], 'auto')
        self.now[0] = T + 61
        self.c.tick()
        self.assertIn('wateringStatus', self.merged())


class PumpPulseArgsTest(unittest.TestCase):

    def test_seconds_capped_at_3_and_validated(self):
        import pump_pulse
        p = pump_pulse.parse_seconds
        self.assertEqual(p(['x', '3']), 3.0)
        self.assertEqual(p(['x', '60']), 3.0)
        self.assertEqual(p(['x', '-5']), 0.0)
        self.assertEqual(p(['x', '0']), 0.0)
        self.assertIsNone(p(['x']))
        self.assertIsNone(p(['x', 'abc']))
        self.assertIsNone(p(['x', 'nan']))
        self.assertEqual(pump_pulse.main(['x']), 2)


class PumpPulseSignalsTest(unittest.TestCase):

    @unittest.skipUnless(os.name == 'posix', 'SIGHUP/SIGQUIT are POSIX only (runs on the Pi)')
    def test_hangup_and_quit_switch_the_pump_off(self):
        import signal
        import pump_pulse
        saved = {s: signal.getsignal(s) for s in pump_pulse.STOP_SIGNALS}
        try:
            pump_pulse.install_signal_handlers()
            for name in ('SIGTERM', 'SIGINT', 'SIGHUP', 'SIGQUIT'):
                self.assertIs(signal.getsignal(getattr(signal, name)), pump_pulse._stop, name)
        finally:
            for sig, handler in saved.items():
                signal.signal(sig, handler)

    def test_stop_signals_listed(self):
        import pump_pulse
        names = {s.name for s in pump_pulse.STOP_SIGNALS}
        self.assertTrue({'SIGTERM', 'SIGINT'} <= names)
        if os.name == 'posix':
            self.assertTrue({'SIGHUP', 'SIGQUIT'} <= names)


class SoilReadingTest(unittest.TestCase):

    def test_soil_monitor_reading(self):
        import threading
        import time as _time
        from collections import deque
        import soil_sensor
        m = object.__new__(soil_sensor.SoilMonitor)
        m._lock = threading.Lock()
        m._history = deque(maxlen=soil_sensor.SOIL_MEDIAN)
        m.raw = m.percent = m.temperature = m.updated_at = None
        m.status, m.error = 'UNKNOWN', 'Waiting'
        before = _time.time()
        m._update(700, 21.0)
        pct, error, updated_at = m.reading()
        self.assertEqual(pct, soil_sensor.moisture_percent(700))
        self.assertEqual(error, '')
        self.assertGreaterEqual(updated_at, before)


class FakeController:
    def __init__(self, fail_first_tick=False):
        self.ticks = 0
        self.started = False
        self.settings_seen = []
        self.fail_first_tick = fail_first_tick

    def start(self):
        self.started = True

    def on_settings(self, data):
        self.settings_seen.append(data)

    def tick(self):
        self.ticks += 1
        if self.fail_first_tick and self.ticks == 1:
            raise RuntimeError('boom')


class FakeDoc:
    def __init__(self, data, exists=True):
        self._data = data
        self.exists = exists

    def to_dict(self):
        return dict(self._data)


class FakeRef:
    def __init__(self, fail_subscribe=False):
        self.cb = None
        self.unsubscribed = False
        self.fail_subscribe = fail_subscribe

    def on_snapshot(self, cb):
        if self.fail_subscribe:
            raise IOError('offline')
        self.cb = cb
        ref = self

        class Watch:
            def unsubscribe(self):
                ref.unsubscribed = True
        return Watch()


class WorkerTest(unittest.TestCase):

    def run_worker(self, controller, ref, seconds=0.15, during=None):
        import threading
        import time as _time
        stop = threading.Event()
        t = threading.Thread(target=watering_worker, args=(controller, ref, stop),
                             kwargs={'tick_s': 0.01})
        t.start()
        _time.sleep(0.05)
        if during:
            during()
        _time.sleep(seconds)
        stop.set()
        t.join(1)
        self.assertFalse(t.is_alive())

    def test_worker_ticks_and_stops(self):
        c, ref = FakeController(), FakeRef()
        self.run_worker(c, ref, during=lambda: ref.cb([FakeDoc({'autoWatering': False})], [], None))
        self.assertTrue(c.started)
        self.assertGreater(c.ticks, 3)
        self.assertIs(c.settings_seen[-1]['autoWatering'], False)
        self.assertTrue(ref.unsubscribed)

    def test_missing_document_passes_none(self):
        c, ref = FakeController(), FakeRef()
        self.run_worker(c, ref, during=lambda: ref.cb([FakeDoc({}, exists=False)], [], None))
        self.assertEqual(c.settings_seen[-1], None)

    def test_worker_survives_tick_exception(self):
        c = FakeController(fail_first_tick=True)
        self.run_worker(c, FakeRef())
        self.assertGreater(c.ticks, 3)

    def test_worker_without_firestore(self):
        c = FakeController()
        self.run_worker(c, None)
        self.assertGreater(c.ticks, 3)

    def test_worker_keeps_ticking_when_subscribe_fails(self):
        c = FakeController()
        self.run_worker(c, FakeRef(fail_subscribe=True))
        self.assertGreater(c.ticks, 3)


from watering import Pump, WateringController, watering_worker  # noqa: E402

if __name__ == '__main__':
    unittest.main()
