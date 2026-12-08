# Week 11 Troubleshooting – Smart Farm

## Problems

### P1. Soil moisture sensor not integrated
The new Adafruit STEMMA soil sensor (I²C, 0x36) was not yet connected inside the case, and its readings were not being sent to Firebase.

### P2. Colour-based ripeness detection not reliable
Using the OPT4048 to classify fruit colour was not accurate enough for ripeness detection.

### P3. Camera live feed
The Logitech C920 needs a live view that can be opened through a link.

## Solutions

| # | Solution approach | Timeline | Current status |
|---|-------------------|----------|----------------|
| P1 | Daisy-chained the soil sensor into the existing Qwiic/I²C chain inside the case, updated the firmware ([soil_sensor.py](/hardware/firmware/soil_sensor.py)) to read it, and updated Firebase to store the soil readings. | Week 11 | **Done** |
| P2 | Repurposed the OPT4048: combined with the VEML7700, it now detects whether the light is natural or artificial instead of checking colour. | Week 11 | **Done** |
| P3 | Stream the C920 with µStreamer so the feed can be opened in a browser through a link. | Before Capstone Expo (Dec 4, 2026) | **In progress** |
