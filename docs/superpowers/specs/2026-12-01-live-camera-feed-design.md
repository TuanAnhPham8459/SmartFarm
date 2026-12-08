# Live camera feed in Control Panel — design

Date: 2026-12-01
Revised: 2026-12-01 — the user moved the camera card from Home to the end of the
Control Panel list.
Size: small change (short design)

## Intent

Show the live webcam feed from the Pi (uStreamer 3.16, MJPEG at
`http://10.0.0.103:8080/stream`) inside the SmartFarm app, so the user can see
the one tomato plant they are growing. This is step one of three:

1. Live feed in the app (this doc)
2. Camera-based ripeness analysis — runs on the Pi, writes results to Firestore
3. Harvest-date prediction from ripeness stage + sensor history — runs on the Pi

Steps 2 and 3 are out of scope here and get their own designs.

## Goals

- A camera card at the end of the **Control Panel** list showing the live feed.
- The card is a "Camera live feed" header that opens and closes. It is closed
  by default (no video, no streaming). Tapping the header slides the feed down
  and starts streaming; tapping it again closes it and stops streaming. Tapping
  the video opens full screen. Open/closed survives tab switches and rotation,
  not an app restart.
- Tap the card to view the feed full screen.
- Stream only while it is on screen: Control Panel visible and app in the foreground.
- A clear offline state ("Camera offline – only available on your home
  network") with a Retry button when the Pi can't be reached.
- Stream URL editable in **Settings**, default `http://10.0.0.103:8080/stream`.

## Non-goals

- Any ripeness or AI analysis in the app (that runs on the Pi, step 2).
- Viewing the camera from outside the home network (no tunnel or relay).
- Recording, snapshots saved to the phone, or multi-camera support.
- Per-device camera addresses in Firestore (single plant, single Pi for now).

## Anti-goals

- Streaming in the background or while another tab is shown (battery/Wi-Fi drain).
- A blank or frozen card with no explanation when the Pi is unreachable.
- Opening plain-HTTP access to the whole internet. Cleartext stays limited to
  the local network.

## Constraints

- targetSdk 37 blocks cleartext HTTP by default, and there's no network security
  config yet. Add `res/xml/network_security_config.xml` that permits cleartext
  for the Pi's address (and other private LAN ranges if practical), and
  reference it from the manifest.
- `10.0.0.103` is a private address: reachable only on the home Wi-Fi.
- The stream is `multipart/x-mixed-replace;boundary=boundarydonotcross`
  (verified with curl on 2026-12-01).
- Control Panel is a fragment kept alive by show/hide in `MainActivity`. It already uses
  `onHiddenChanged` to start/stop Firestore listeners. The stream must follow the
  same hook, plus `onPause`/`onResume` for app background/foreground (which
  `onHiddenChanged` doesn't cover).
- Both `layout/control_panel.xml` and `layout-land/control_panel.xml` exist and
  both need the card (shared via `layout/camera_card.xml`).
- No new dependencies.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Custom MJPEG reader: background thread reads the multipart stream with `HttpURLConnection`, splits frames on the boundary/JPEG markers, decodes with `BitmapFactory`, posts to an `ImageView` | Smooth, low latency, precise start/stop, clean error states. ~150 lines we own. |
| B | `WebView` loading the stream URL | Least code, but unreliable offline detection (blank/error page), heavy, awkward to pause |
| C | Poll `/snapshot` with Glide (~200 ms) | Simple and robust, but choppy (3–5 fps), one HTTP request per frame |

The user chose **A**. C is the fallback if A causes trouble.

## Design

- **`MjpegStreamView`** (new, `ui/camera/` or `utils/`): wraps an `ImageView`
  plus states `CONNECTING`, `PLAYING`, `OFFLINE`. API: `start(url)`, `stop()`,
  state-change callback. A single background thread does the reading. Frames are
  posted to the main thread, and a frame is dropped if the previous one hasn't
  been drawn yet. Connect/read timeouts (~5 s) move it to `OFFLINE`. `stop()`
  closes the connection and ends the thread.
- **Control Panel camera card**: a `MaterialCardView` at the end of the
  Control Panel list, after the four sensor switches. It has a 16:9 frame area, a
  "● LIVE" badge while playing, a spinner while connecting, and the offline
  message + Retry button when offline. Tap opens full screen.
- **Full screen**: a full-screen dialog (or small activity) with its own
  `MjpegStreamView`. The Control Panel stream stops while it's open and resumes on close.
- **Lifecycle**: start in `onResume` when not hidden and in
  `onHiddenChanged(false)`. Stop in `onPause`, `onHiddenChanged(true)`, and
  `onDestroyView`.
- **Settings**: an `EditTextPreference` with key `camera_stream_url` under a new
  "Camera" category, default `http://10.0.0.103:8080/stream`. Control Panel reads it each
  time the stream starts.
- **Network security config**: allow cleartext for the LAN, keep HTTPS-only
  elsewhere.

Note: the first version put the card at the top of Home. The user asked for it
in the Control Panel's scrolling list instead.

## Left to the builder

- Exact package/class names and the frame-parsing details (boundary header vs.
  scanning for JPEG SOI/EOI markers).
- Whether full screen is a `DialogFragment` or an activity.
- Strings/colors following the app's existing resources and dark theme.
- Tests: unit-test the frame parser against a recorded multipart sample; manual
  check on device for on/off Wi-Fi, tab switching, and backgrounding.
