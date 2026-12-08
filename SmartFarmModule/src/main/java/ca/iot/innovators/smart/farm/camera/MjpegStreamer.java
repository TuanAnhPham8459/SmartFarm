package ca.iot.innovators.smart.farm.camera;

import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.URL;

/**
 * Reads an MJPEG stream on a background thread and reports state and frames.
 *
 * Only hosts on the local network are allowed (private, loopback or
 * link-local addresses). Anything else goes straight to OFFLINE.
 *
 * Both Listener callbacks run on the streamer's background thread. Once
 * stop() returns, or a newer start() begins, the old run never calls the
 * listener again.
 */
public class MjpegStreamer {

    public enum State { CONNECTING, PLAYING, OFFLINE }

    public interface Listener {
        void onState(State state);
        void onFrame(byte[] jpeg);
    }

    private final int connectTimeoutMs;
    private final int readTimeoutMs;

    /** Guards generation; callbacks are made while holding it. */
    private final Object lock = new Object();
    private int generation;

    private Thread thread;
    private volatile HttpURLConnection connection;
    private volatile boolean running;

    public MjpegStreamer(int connectTimeoutMs, int readTimeoutMs) {
        this.connectTimeoutMs = connectTimeoutMs;
        this.readTimeoutMs = readTimeoutMs;
    }

    public void start(String url, Listener listener) {
        stop();
        final int gen;
        synchronized (lock) {
            gen = ++generation;
        }
        running = true;
        thread = new Thread(() -> run(gen, url, listener), "mjpeg-streamer");
        thread.setDaemon(true);
        thread.start();
    }

    public void stop() {
        synchronized (lock) {
            generation++;
        }
        running = false;
        Thread t = thread;
        thread = null;
        if (t != null) t.interrupt();
        HttpURLConnection c = connection;
        connection = null;
        if (c != null) {
            // Closing the socket can touch the network; keep it off the caller's thread.
            new Thread(c::disconnect, "mjpeg-disconnect").start();
        }
    }

    public boolean isRunning() {
        return running;
    }

    /** True for private (10/8, 172.16/12, 192.168/16), loopback and link-local addresses. */
    static boolean isLanHost(String host) {
        try {
            return isLanAddress(InetAddress.getByName(host));
        } catch (IOException | RuntimeException e) {
            return false;
        }
    }

    private static boolean isLanAddress(InetAddress a) {
        return a.isSiteLocalAddress() || a.isLoopbackAddress() || a.isLinkLocalAddress();
    }

    private void run(int gen, String url, Listener listener) {
        emitState(gen, listener, State.CONNECTING);
        HttpURLConnection c = null;
        try {
            URL u = new URL(url);
            String protocol = u.getProtocol();
            if (!"http".equals(protocol) && !"https".equals(protocol)) {
                throw new IOException("Unsupported protocol: " + protocol);
            }
            if (u.getHost() == null || u.getHost().isEmpty()
                    || !isLanAddress(InetAddress.getByName(u.getHost()))) {
                throw new IOException("Camera host is not on the local network: " + u.getHost());
            }

            c = (HttpURLConnection) u.openConnection();
            c.setConnectTimeout(connectTimeoutMs);
            c.setReadTimeout(readTimeoutMs);
            c.setUseCaches(false);
            // A redirect could lead off the LAN past the host check above; cameras don't need them.
            c.setInstanceFollowRedirects(false);
            connection = c;
            if (!isCurrent(gen)) return;

            if (c.getResponseCode() != HttpURLConnection.HTTP_OK) {
                throw new IOException("HTTP " + c.getResponseCode());
            }

            try (InputStream in = c.getInputStream()) {
                MjpegFrameReader reader =
                        new MjpegFrameReader(in, MjpegFrameReader.DEFAULT_MAX_FRAME_BYTES);
                boolean playing = false;
                byte[] frame;
                while (isCurrent(gen) && (frame = reader.readFrame()) != null) {
                    if (!playing) {
                        playing = true;
                        emitState(gen, listener, State.PLAYING);
                    }
                    emitFrame(gen, listener, frame);
                }
            }
        } catch (IOException | RuntimeException e) {
            // Malformed URL, refused, timed out, dropped, bad host: all end as OFFLINE below.
        } finally {
            if (c != null) c.disconnect();
            synchronized (lock) {
                if (gen == generation) {
                    running = false;
                    connection = null;
                    listener.onState(State.OFFLINE);
                }
            }
        }
    }

    private boolean isCurrent(int gen) {
        synchronized (lock) {
            return gen == generation;
        }
    }

    private void emitState(int gen, Listener listener, State state) {
        synchronized (lock) {
            if (gen == generation) listener.onState(state);
        }
    }

    private void emitFrame(int gen, Listener listener, byte[] frame) {
        synchronized (lock) {
            if (gen == generation) listener.onFrame(frame);
        }
    }
}
