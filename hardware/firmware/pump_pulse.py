#!/usr/bin/env python3
"""Run the water pump once, then leave it off. Usage: python3 pump_pulse.py SECONDS

hardware_program.py runs this as a separate process for every watering, so the
pump still switches off on time if the main program freezes, crashes or is
killed. SECONDS is capped at 3; 0 just forces the pump off.

Pump: GPIO 23 (board.D23, PCB J5 pin 6), active-high. Blinka only: never
RPi.GPIO / GPIO.cleanup(). After the pulse the pin is left as an input with the
Pi's internal pull-down, so it is held low after this process exits.
Do not run this while pump_test.py is running.
"""
import signal
import sys
import time

MAX_SECONDS = 3.0

# Every way this process can be asked to stop must still switch the pump off.
STOP_SIGNALS = tuple(getattr(signal, name) for name in ('SIGTERM', 'SIGINT', 'SIGHUP', 'SIGQUIT')
                     if hasattr(signal, name))


def parse_seconds(argv):
    if len(argv) != 2:
        return None
    try:
        value = float(argv[1])
    except ValueError:
        return None
    if value != value:          # NaN
        return None
    return max(0.0, min(MAX_SECONDS, value))


def _stop(signum, frame):
    raise SystemExit(1)         # so the finally block below always runs


def install_signal_handlers():
    for sig in STOP_SIGNALS:
        signal.signal(sig, _stop)


def _block_stop_signals():
    """While switching off, a second signal must not interrupt the cleanup."""
    if hasattr(signal, 'pthread_sigmask'):
        signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)


def main(argv):
    seconds = parse_seconds(argv)
    if seconds is None:
        print('usage: pump_pulse.py SECONDS (0-3)')
        return 2
    install_signal_handlers()

    import board
    import digitalio

    pump = digitalio.DigitalInOut(board.D23)
    try:
        pump.direction = digitalio.Direction.OUTPUT
        pump.value = False
        if seconds > 0:
            print('Pump ON for %.1f s' % seconds)
            pump.value = True
            time.sleep(seconds)
    finally:
        _block_stop_signals()
        pump.value = False
        pump.switch_to_input(pull=digitalio.Pull.DOWN)
        print('Pump OFF')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
