#!/bin/sh
# Start the webcam stream (uStreamer) and hardware_program.py in the background.
# Both survive SSH logout. Logs: ustreamer.log, hardware_program.log
cd "$(dirname "$0")"
if pgrep -f "^ustreamer " >/dev/null; then echo "camera: already running"; else
  setsid nohup ustreamer --device=/dev/video0 --host=0.0.0.0 --port=8080 \
    --resolution=1280x720 > ustreamer.log 2>&1 < /dev/null &
  echo "camera: started"; sleep 3
fi
if pgrep -f "bin/python -u hardware_program.py" >/dev/null; then echo "farm program: already running"; else
  setsid nohup venv/bin/python -u hardware_program.py > hardware_program.log 2>&1 < /dev/null &
  echo "farm program: started"
fi
