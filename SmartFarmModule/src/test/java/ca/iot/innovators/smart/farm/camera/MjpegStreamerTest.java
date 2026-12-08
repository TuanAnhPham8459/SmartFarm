package ca.iot.innovators.smart.farm.camera;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.After;
import org.junit.Test;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

public class MjpegStreamerTest {

    private static final String HEADER = "HTTP/1.0 200 OK\r\n"
            + "Content-Type: multipart/x-mixed-replace;boundary=boundarydonotcross\r\n\r\n";

    /** Records every callback; State and byte[] go into one queue in order. */
    static class Recorder implements MjpegStreamer.Listener {
        final BlockingQueue<Object> events = new LinkedBlockingQueue<>();
        @Override public void onState(MjpegStreamer.State state) { events.add(state); }
        @Override public void onFrame(byte[] jpeg) { events.add(jpeg); }
        Object next() throws InterruptedException { return events.poll(3, TimeUnit.SECONDS); }
    }

    /** Serves one connection: header, the given frames, then (if endless) repeats the last frame forever. */
    static class FakeCamera implements AutoCloseable {
        final ServerSocket server;
        final Thread thread;

        FakeCamera(boolean endless, byte[]... frames) throws IOException {
            server = new ServerSocket(0, 1, InetAddress.getByName("127.0.0.1"));
            thread = new Thread(() -> {
                try (Socket s = server.accept()) {
                    // Read the request first; closing with unread input resets the connection.
                    java.io.BufferedReader req = new java.io.BufferedReader(
                            new java.io.InputStreamReader(s.getInputStream(), StandardCharsets.US_ASCII));
                    String line;
                    while ((line = req.readLine()) != null && !line.isEmpty()) { /* headers */ }
                    OutputStream out = s.getOutputStream();
                    out.write(HEADER.getBytes(StandardCharsets.US_ASCII));
                    out.write(MjpegFrameReaderTest.multipart(frames));
                    out.flush();
                    while (endless) {
                        out.write(MjpegFrameReaderTest.multipart(frames[frames.length - 1]));
                        out.flush();
                        Thread.sleep(20);
                    }
                } catch (IOException | InterruptedException ignored) {
                }
            });
            thread.setDaemon(true);
            thread.start();
        }

        String url() { return "http://127.0.0.1:" + server.getLocalPort() + "/stream"; }

        @Override public void close() throws IOException { server.close(); }
    }

    private final MjpegStreamer streamer = new MjpegStreamer(1000, 1000);

    @After
    public void tearDown() { streamer.stop(); }

    @Test
    public void servesFrames_reportsConnectingPlayingAndFrames() throws Exception {
        byte[] a = MjpegFrameReaderTest.jpeg(1);
        byte[] b = MjpegFrameReaderTest.jpeg(2);
        try (FakeCamera cam = new FakeCamera(false, a, b)) {
            Recorder r = new Recorder();
            streamer.start(cam.url(), r);
            assertEquals(MjpegStreamer.State.CONNECTING, r.next());
            assertEquals(MjpegStreamer.State.PLAYING, r.next());
            assertArrayEquals(a, (byte[]) r.next());
            assertArrayEquals(b, (byte[]) r.next());
        }
    }

    @Test
    public void serverClosesMidStream_goesOffline() throws Exception {
        try (FakeCamera cam = new FakeCamera(false, MjpegFrameReaderTest.jpeg(1))) {
            Recorder r = new Recorder();
            streamer.start(cam.url(), r);
            assertEquals(MjpegStreamer.State.CONNECTING, r.next());
            assertEquals(MjpegStreamer.State.PLAYING, r.next());
            assertNotNull(r.next()); // the one frame
            assertEquals(MjpegStreamer.State.OFFLINE, r.next());
            assertFalse(streamer.isRunning());
        }
    }

    @Test
    public void connectionRefused_goesOffline() throws Exception {
        int port;
        try (ServerSocket s = new ServerSocket(0)) { port = s.getLocalPort(); }
        Recorder r = new Recorder();
        streamer.start("http://127.0.0.1:" + port + "/stream", r);
        assertEquals(MjpegStreamer.State.CONNECTING, r.next());
        assertEquals(MjpegStreamer.State.OFFLINE, r.next());
    }

    @Test
    public void malformedUrl_goesOffline() throws Exception {
        for (String bad : new String[]{"abc", ""}) {
            Recorder r = new Recorder();
            streamer.start(bad, r);
            Object last = null;
            Object e;
            while ((e = r.events.poll(1, TimeUnit.SECONDS)) != null) last = e;
            assertEquals(MjpegStreamer.State.OFFLINE, last);
        }
    }

    /** A redirect could send cleartext off the LAN past the host check, so none are followed. */
    @Test
    public void redirect_isNotFollowed() throws Exception {
        try (FakeCamera target = new FakeCamera(false, MjpegFrameReaderTest.jpeg(1));
             ServerSocket redirector = new ServerSocket(0, 1, InetAddress.getByName("127.0.0.1"))) {
            Thread t = new Thread(() -> {
                try (Socket s = redirector.accept()) {
                    java.io.BufferedReader req = new java.io.BufferedReader(
                            new java.io.InputStreamReader(s.getInputStream(), StandardCharsets.US_ASCII));
                    String line;
                    while ((line = req.readLine()) != null && !line.isEmpty()) { /* headers */ }
                    s.getOutputStream().write(("HTTP/1.0 302 Found\r\nLocation: " + target.url()
                            + "\r\nContent-Length: 0\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                } catch (IOException ignored) {
                }
            });
            t.setDaemon(true);
            t.start();

            Recorder r = new Recorder();
            streamer.start("http://127.0.0.1:" + redirector.getLocalPort() + "/stream", r);
            assertEquals(MjpegStreamer.State.CONNECTING, r.next());
            assertEquals(MjpegStreamer.State.OFFLINE, r.next());
        }
    }

    @Test
    public void publicHost_refused() {
        assertFalse(MjpegStreamer.isLanHost("8.8.8.8"));
        assertTrue(MjpegStreamer.isLanHost("10.0.0.103"));
        assertTrue(MjpegStreamer.isLanHost("192.168.1.5"));
        assertTrue(MjpegStreamer.isLanHost("127.0.0.1"));
    }

    @Test
    public void stop_suppressesFurtherCallbacks() throws Exception {
        try (FakeCamera cam = new FakeCamera(true, MjpegFrameReaderTest.jpeg(1))) {
            Recorder r = new Recorder();
            streamer.start(cam.url(), r);
            assertEquals(MjpegStreamer.State.CONNECTING, r.next());
            assertEquals(MjpegStreamer.State.PLAYING, r.next());
            assertNotNull(r.next());
            streamer.stop();
            r.events.clear();
            Thread.sleep(500);
            assertNull(r.events.poll());
            assertFalse(streamer.isRunning());
        }
    }
}
