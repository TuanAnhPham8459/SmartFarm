package ca.iot.innovators.smart.farm.camera;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;

/**
 * Pulls JPEG frames out of an MJPEG (multipart/x-mixed-replace) stream.
 *
 * It looks for the JPEG start marker (FF D8) and end marker (FF D9) and
 * ignores everything in between frames (boundary lines, part headers), so it
 * does not depend on the boundary string the server uses.
 */
public class MjpegFrameReader {

    public static final int DEFAULT_MAX_FRAME_BYTES = 5 * 1024 * 1024;

    /** Thrown when a frame grows past the limit without an end marker. */
    public static class FrameTooLargeException extends IOException {
        public FrameTooLargeException(int limit) {
            super("MJPEG frame exceeded " + limit + " bytes without an end marker");
        }
    }

    private static final int MARKER = 0xFF;
    private static final int SOI = 0xD8;
    private static final int EOI = 0xD9;

    private final InputStream in;
    private final int maxFrameBytes;

    public MjpegFrameReader(InputStream in, int maxFrameBytes) {
        this.in = new BufferedInputStream(in);
        this.maxFrameBytes = maxFrameBytes;
    }

    /**
     * Returns the next complete JPEG, start and end markers included, or
     * null if the stream ends first.
     */
    public byte[] readFrame() throws IOException {
        if (!skipToStartMarker()) return null;

        ByteArrayOutputStream frame = new ByteArrayOutputStream(64 * 1024);
        frame.write(MARKER);
        frame.write(SOI);

        int prev = -1;
        int b;
        while ((b = in.read()) != -1) {
            frame.write(b);
            if (prev == MARKER && b == EOI) return frame.toByteArray();
            if (frame.size() > maxFrameBytes) throw new FrameTooLargeException(maxFrameBytes);
            prev = b;
        }
        return null; // stream ended mid-frame
    }

    /** Skips to the next start marker; gives up after maxFrameBytes of non-JPEG data. */
    private boolean skipToStartMarker() throws IOException {
        int prev = -1;
        int b;
        int skipped = 0;
        while ((b = in.read()) != -1) {
            if (prev == MARKER && b == SOI) return true;
            if (++skipped > maxFrameBytes) throw new FrameTooLargeException(maxFrameBytes);
            prev = b;
        }
        return false;
    }
}
