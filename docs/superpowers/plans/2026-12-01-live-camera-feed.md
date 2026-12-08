# Live Camera Feed on Home Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show the Pi's live MJPEG webcam feed in a card at the top of the Home tab, with full-screen viewing, an offline state, and a configurable stream URL.

**Architecture:** A pure-Java `MjpegFrameReader` splits the multipart stream into JPEG frames. `MjpegStreamer` runs it on a background thread over `HttpURLConnection` and reports state and frames. `CameraFeedView`, a reusable `FrameLayout`, decodes frames to bitmaps and renders the connecting, live, and offline states. Home and a full-screen `DialogFragment` both use that view, and Home starts and stops it from its existing lifecycle hooks.

**Tech Stack:** Java, Android SDK (minSdk 31, targetSdk 37), Material Components, AndroidX Preference, JUnit 4 + Robolectric (already in `SmartFarmModule/build.gradle`). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-01-live-camera-feed-design.md`

## Global Constraints

- No new dependencies.
- Default stream URL: `http://10.0.0.103:8080/stream`.
- Preference key: `camera_stream_url`, in a new "Camera" `PreferenceCategory` in `res/xml/settings.xml`.
- Stream format: `multipart/x-mixed-replace;boundary=boundarydonotcross` (uStreamer 3.16).
- Connect and read timeout: 5000 ms each.
- Offline copy: "Camera offline – only available on your home network". Button: "Retry".
- Streaming only while Home is visible and the app is in the foreground.
- All new code goes in package `ca.iot.innovators.smart.farm.camera`.
- Cleartext/LAN rule (implementer's call, recorded here): Android's network security config can't express IP ranges, and the user can change the camera IP in Settings. So `network_security_config.xml` sets `cleartextTrafficPermitted="true"` in `base-config`. `MjpegStreamer` enforces the LAN-only rule itself: it refuses any host that isn't loopback or a private address (`InetAddress.isSiteLocalAddress()` / `isLoopbackAddress()` / `isLinkLocalAddress()`) and goes `OFFLINE`.

## Review Focus

1. **Pi stops mid-stream** (unplugged, Wi-Fi drops): the card must switch to the offline state within ~5 s, not freeze on the last frame. → Task 2 test `serverClosesMidStream_goesOffline`.
2. **Bad URL in Settings** (empty, `abc`, `https://...` to a public host): no crash, just the offline state. → Task 2 tests `malformedUrl_goesOffline`, `publicHost_refused`.
3. **Fast tab switching** (start/stop/start): an old thread must never deliver frames or state after `stop()` or a newer `start()`. → Task 2 test `stop_suppressesFurtherCallbacks`.
4. **Corrupt or truncated frame**: skip it and keep streaming. → Task 1 test `garbageBetweenFrames_isSkipped`. In Task 3, a null `BitmapFactory.decodeByteArray` result is ignored.
5. **Stream with no JPEG end marker** (wrong endpoint, e.g. the `/` HTML page): bounded memory, then offline. → Task 1 test `frameExceedingMax_throws`.

---

### Task 1: MJPEG frame reader

**Files:**
- Create: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/camera/MjpegFrameReader.java`
- Test: `SmartFarmModule/src/test/java/ca/iot/innovators/smart/farm/camera/MjpegFrameReaderTest.java`

**Interfaces:**
- Produces:
  - `public MjpegFrameReader(InputStream in, int maxFrameBytes)`
  - `public byte[] readFrame() throws IOException`: the next complete JPEG (from SOI `FF D8` through EOI `FF D9`, inclusive), or `null` at clean EOF.
  - `public static final int DEFAULT_MAX_FRAME_BYTES = 5 * 1024 * 1024`
  - `public static class FrameTooLargeException extends IOException`

Approach: scan bytes for SOI and ignore everything outside SOI…EOI (boundary lines, headers). This is independent of the boundary string. Wrap the input in a `BufferedInputStream`.

- [ ] **Step 1: Write the failing tests**

Helper `multipart(byte[]... jpegs)` builds `--boundarydonotcross\r\nContent-Type: image/jpeg\r\nContent-Length: N\r\n\r\n<jpeg>\r\n` per frame. Fake JPEGs are `{FF,D8, payload..., FF,D9}`.

```java
@Test public void readsTwoFramesThenNull() {
    // readFrame() == jpegA, then jpegB, then null
}
@Test public void garbageBetweenFrames_isSkipped() {
    // stream: "junk\r\n" + jpegA + "\xFF\x00more junk" + jpegB → returns jpegA, jpegB
}
@Test public void payloadContainingFF_isKeptIntact() {
    // jpeg {FF,D8, 01, FF, 00, FF, C0, 02, FF,D9} returned byte-for-byte
}
@Test(expected = MjpegFrameReader.FrameTooLargeException.class)
public void frameExceedingMax_throws() {
    // maxFrameBytes = 16; SOI followed by 100 bytes, no EOI
}
@Test public void truncatedFrameAtEof_returnsNull() {
    // SOI + 10 bytes then EOF → null
}
```

- [ ] **Step 2: Run, expect a compile failure**

Run: `./gradlew :SmartFarmModule:testDebugUnitTest --tests "*MjpegFrameReaderTest"`
Expected: FAIL (`MjpegFrameReader` not found)

- [ ] **Step 3: Implement `MjpegFrameReader`** per the Interfaces above.

- [ ] **Step 4: Run the tests again**

Expected: 5 tests PASS

- [ ] **Step 5: Commit**

```bash
git add SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/camera/MjpegFrameReader.java SmartFarmModule/src/test/java/ca/iot/innovators/smart/farm/camera/MjpegFrameReaderTest.java
git commit -m "feat(camera): add MJPEG frame reader"
```

---

### Task 2: MJPEG streamer (connection, thread, states)

**Files:**
- Create: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/camera/MjpegStreamer.java`
- Test: `SmartFarmModule/src/test/java/ca/iot/innovators/smart/farm/camera/MjpegStreamerTest.java`

**Interfaces:**
- Consumes: `MjpegFrameReader(InputStream, int)`, `readFrame()`
- Produces:
  - `public enum State { CONNECTING, PLAYING, OFFLINE }` (nested: `MjpegStreamer.State`)
  - `public interface Listener { void onState(State state); void onFrame(byte[] jpeg); }`. Both callbacks are called **on the streamer's background thread**.
  - `public MjpegStreamer(int connectTimeoutMs, int readTimeoutMs)`
  - `public void start(String url, Listener listener)`: stops any previous run, emits `CONNECTING`, then `PLAYING` on the first frame, then `onFrame` per frame. Any error, EOF, malformed URL, or non-LAN host emits `OFFLINE` and ends the thread.
  - `public void stop()`: disconnects and interrupts the thread. After it returns, no callback from that run may fire (use a generation counter checked before every callback).
  - `public boolean isRunning()`
  - `static boolean isLanHost(String host)`: package-private, used by tests.

- [ ] **Step 1: Write the failing tests**

Use a `ServerSocket` on `127.0.0.1:0` in the test that writes an HTTP 200 header with the uStreamer content type, then the frames. The test listener records states and frames into a `LinkedBlockingQueue`. Use `poll(3, SECONDS)` to wait.

```java
@Test public void servesFrames_reportsConnectingPlayingAndFrames() {
    // states: CONNECTING, PLAYING; frames: jpegA, jpegB (byte-equal)
}
@Test public void serverClosesMidStream_goesOffline() {
    // one frame then socket close → last state OFFLINE
}
@Test public void connectionRefused_goesOffline() {
    // URL to a closed local port → CONNECTING then OFFLINE
}
@Test public void malformedUrl_goesOffline() {
    // start("abc", l) and start("", l) → OFFLINE, no exception
}
@Test public void publicHost_refused() {
    // isLanHost("8.8.8.8") == false; isLanHost("10.0.0.103") == true;
    // isLanHost("192.168.1.5") == true; isLanHost("127.0.0.1") == true
}
@Test public void stop_suppressesFurtherCallbacks() {
    // server streams frames endlessly; after first frame call stop();
    // drain queue; wait 500 ms; queue stays empty; isRunning() == false
}
```

- [ ] **Step 2: Run, expect a compile failure**

Run: `./gradlew :SmartFarmModule:testDebugUnitTest --tests "*MjpegStreamerTest"`
Expected: FAIL (`MjpegStreamer` not found)

- [ ] **Step 3: Implement `MjpegStreamer`** per the Interfaces above. Resolve the host with `InetAddress.getByName` on the background thread, never on the caller's.

- [ ] **Step 4: Run the tests again**

Expected: 6 tests PASS

- [ ] **Step 5: Commit**

```bash
git add SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/camera/MjpegStreamer.java SmartFarmModule/src/test/java/ca/iot/innovators/smart/farm/camera/MjpegStreamerTest.java
git commit -m "feat(camera): add background MJPEG streamer with LAN-only guard"
```

---

### Task 3: Camera feed view, settings, network config, Home card

**Files:**
- Create: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/camera/CameraFeedView.java`
- Create: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/camera/CameraPrefs.java`
- Create: `SmartFarmModule/src/main/res/layout/view_camera_feed.xml`
- Create: `SmartFarmModule/src/main/res/xml/network_security_config.xml`
- Modify: `SmartFarmModule/src/main/AndroidManifest.xml` (`<application android:networkSecurityConfig="@xml/network_security_config">`)
- Modify: `SmartFarmModule/src/main/res/xml/settings.xml` (new "Camera" category with an `EditTextPreference`)
- Modify: `SmartFarmModule/src/main/res/values/strings.xml` (new strings)
- Modify: `SmartFarmModule/src/main/res/layout/home.xml` and `layout-land/home.xml` (card as first child of the scroll content's `LinearLayout`)
- Modify: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/ui/Home.java` (lifecycle wiring)
- Test: `SmartFarmModule/src/test/java/ca/iot/innovators/smart/farm/camera/CameraFeedViewTest.java` (Robolectric)

**Interfaces:**
- Consumes: `MjpegStreamer`, `MjpegStreamer.State`, `MjpegStreamer.Listener`
- Produces:
  - `CameraPrefs.DEFAULT_STREAM_URL = "http://10.0.0.103:8080/stream"`, `CameraPrefs.KEY = "camera_stream_url"`, `static String getStreamUrl(Context)`. A blank stored value returns the default.
  - `public class CameraFeedView extends FrameLayout` with `start(String url)`, `stop()`, `isRunning()`, `void showState(MjpegStreamer.State)` (package-private, for tests). Child ids: `cameraImage`, `cameraProgress`, `cameraLiveBadge`, `cameraOfflineGroup`, `cameraOfflineText`, `cameraRetryButton`.
  - Home card id: `cameraCard` (a `MaterialCardView` wrapping a `CameraFeedView` with id `cameraFeed`, 16:9 via `ConstraintLayout` `dimensionRatio`).

`CameraFeedView` decodes `onFrame` bytes with `BitmapFactory.decodeByteArray` on the streamer thread, ignores a null result, then `post()`s to set the image. State changes are also `post()`ed. Retry calls `start(lastUrl)`.

Home wiring: start the feed in `onResume()` when `!isHidden()` and in `onHiddenChanged(false)`. Stop it in `onPause()`, `onHiddenChanged(true)`, and `onDestroyView()`. Tapping `cameraCard` opens Task 4's dialog. Until Task 4 lands, leave the click listener out.

- [ ] **Step 1: Write the failing Robolectric tests**

```java
@Test public void showOffline_showsMessageAndRetry_hidesBadge() {
    // offlineGroup VISIBLE, offlineText == "Camera offline – only available on your home network",
    // liveBadge GONE, progress GONE
}
@Test public void showConnecting_showsProgressOnly() { /* progress VISIBLE, badge GONE, offline GONE */ }
@Test public void showPlaying_showsBadgeOnly() { /* badge VISIBLE, progress GONE, offline GONE */ }
@Test public void prefs_blankValue_returnsDefault() {
    // put "" under camera_stream_url → getStreamUrl == "http://10.0.0.103:8080/stream"
}
```

- [ ] **Step 2: Run, expect a failure**

Run: `./gradlew :SmartFarmModule:testDebugUnitTest --tests "*CameraFeedViewTest"`
Expected: FAIL (classes missing)

- [ ] **Step 3: Implement `CameraPrefs`, `view_camera_feed.xml`, and `CameraFeedView`, plus the strings.**

- [ ] **Step 4: Run the tests again**

Expected: 4 tests PASS

- [ ] **Step 5: Add the network security config, manifest attribute, Settings category, Home card (both orientations), and Home lifecycle wiring.**

- [ ] **Step 6: Build and run the full unit test suite**

Run: `./gradlew :SmartFarmModule:assembleDebug :SmartFarmModule:testDebugUnitTest`
Expected: BUILD SUCCESSFUL, all tests pass

- [ ] **Step 7: Check on a device on the home Wi-Fi**
  - The card shows the live feed within ~2 s.
  - Switch to the Analytics tab: the stream stops (the "LIVE" badge isn't visible when you return until it reconnects).
  - Background the app, then return: the stream reconnects.
  - Turn Wi-Fi off: the offline message appears within ~5 s. Turn Wi-Fi back on and tap Retry: the feed returns.
  - Settings shows the Camera URL, and changing it to a wrong port shows the offline state.

- [ ] **Step 8: Commit**

```bash
git add SmartFarmModule/src
git commit -m "feat(camera): live camera card on Home with offline state and URL setting"
```

---

### Task 4: Full-screen viewer

**Files:**
- Create: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/camera/FullscreenCameraDialog.java`
- Create: `SmartFarmModule/src/main/res/layout/dialog_camera_fullscreen.xml`
- Modify: `SmartFarmModule/src/main/java/ca/iot/innovators/smart/farm/ui/Home.java` (click listener on `cameraCard`)
- Test: `SmartFarmModule/src/test/java/ca/iot/innovators/smart/farm/camera/FullscreenCameraDialogTest.java` (Robolectric + fragment-testing)

**Interfaces:**
- Consumes: `CameraFeedView`, `CameraPrefs.getStreamUrl(Context)`
- Produces:
  - `public class FullscreenCameraDialog extends DialogFragment`
  - `public static FullscreenCameraDialog newInstance(String url)` (arg key `"url"`), and `TAG = "FullscreenCameraDialog"`
  - Full-screen theme with a black background. A `CameraFeedView` with id `fullscreenFeed` fills the screen, and a close button (`ic_close`, id `fullscreenClose`) sits in the top-right corner.

The dialog starts its feed in `onStart` and stops it in `onStop`. Home stops its own card's feed before showing the dialog. It resumes the card on dismiss by setting a `FragmentResultListener` on `TAG`, or by the dialog calling `getParentFragmentManager().setFragmentResult(TAG, Bundle.EMPTY)` in `onDismiss`.

- [ ] **Step 1: Write the failing tests**

```java
@Test public void newInstance_storesUrlArgument() {
    // getArguments().getString("url") == "http://10.0.0.103:8080/stream"
}
@Test public void closeButton_dismissesDialog() {
    // launch, click fullscreenClose → dialog no longer showing
}
@Test public void dismiss_postsFragmentResult() {
    // listener on TAG receives a result after dismiss
}
```

- [ ] **Step 2: Run, expect a failure**

Run: `./gradlew :SmartFarmModule:testDebugUnitTest --tests "*FullscreenCameraDialogTest"`
Expected: FAIL

- [ ] **Step 3: Implement the dialog, its layout, and the Home click and resume wiring.**

- [ ] **Step 4: Run the full suite and build**

Run: `./gradlew :SmartFarmModule:assembleDebug :SmartFarmModule:testDebugUnitTest`
Expected: BUILD SUCCESSFUL, all tests pass

- [ ] **Step 5: Check on a device**
  - Tap the card: the full-screen feed plays.
  - Close it: the Home card resumes.
  - Rotate in full screen with portrait lock off: the feed reconnects without a crash.

- [ ] **Step 6: Commit**

```bash
git add SmartFarmModule/src
git commit -m "feat(camera): full-screen camera viewer"
```
