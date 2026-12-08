package ca.iot.innovators.smart.farm.camera;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;

public class MjpegFrameReaderTest {

    static byte[] jpeg(int... payload) {
        byte[] out = new byte[payload.length + 4];
        out[0] = (byte) 0xFF;
        out[1] = (byte) 0xD8;
        for (int i = 0; i < payload.length; i++) out[i + 2] = (byte) payload[i];
        out[out.length - 2] = (byte) 0xFF;
        out[out.length - 1] = (byte) 0xD9;
        return out;
    }

    static byte[] multipart(byte[]... jpegs) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (byte[] j : jpegs) {
            out.write(("--boundarydonotcross\r\nContent-Type: image/jpeg\r\nContent-Length: "
                    + j.length + "\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
            out.write(j);
            out.write("\r\n".getBytes(StandardCharsets.US_ASCII));
        }
        return out.toByteArray();
    }

    private static MjpegFrameReader reader(byte[] data, int max) {
        return new MjpegFrameReader(new ByteArrayInputStream(data), max);
    }

    @Test
    public void readsTwoFramesThenNull() throws IOException {
        byte[] a = jpeg(1, 2, 3);
        byte[] b = jpeg(4, 5);
        MjpegFrameReader r = reader(multipart(a, b), MjpegFrameReader.DEFAULT_MAX_FRAME_BYTES);
        assertArrayEquals(a, r.readFrame());
        assertArrayEquals(b, r.readFrame());
        assertNull(r.readFrame());
    }

    @Test
    public void garbageBetweenFrames_isSkipped() throws IOException {
        byte[] a = jpeg(7);
        byte[] b = jpeg(8, 9);
        ByteArrayOutputStream s = new ByteArrayOutputStream();
        s.write("junk\r\n".getBytes(StandardCharsets.US_ASCII));
        s.write(a);
        s.write(new byte[]{(byte) 0xFF, 0x00});
        s.write("more junk".getBytes(StandardCharsets.US_ASCII));
        s.write(b);
        MjpegFrameReader r = reader(s.toByteArray(), MjpegFrameReader.DEFAULT_MAX_FRAME_BYTES);
        assertArrayEquals(a, r.readFrame());
        assertArrayEquals(b, r.readFrame());
    }

    @Test
    public void payloadContainingFF_isKeptIntact() throws IOException {
        byte[] a = jpeg(0x01, 0xFF, 0x00, 0xFF, 0xC0, 0x02);
        MjpegFrameReader r = reader(multipart(a), MjpegFrameReader.DEFAULT_MAX_FRAME_BYTES);
        assertArrayEquals(a, r.readFrame());
    }

    @Test(expected = MjpegFrameReader.FrameTooLargeException.class)
    public void frameExceedingMax_throws() throws IOException {
        byte[] data = new byte[102];
        data[0] = (byte) 0xFF;
        data[1] = (byte) 0xD8;
        reader(data, 16).readFrame();
    }

    /** Endless non-JPEG data (wrong port/service) must end the stream, not spin forever. */
    @Test(expected = MjpegFrameReader.FrameTooLargeException.class)
    public void noStartMarkerWithinMax_throws() throws IOException {
        byte[] data = "this is not a camera stream, just endless text ...".getBytes(StandardCharsets.US_ASCII);
        reader(data, 16).readFrame();
    }

    @Test
    public void truncatedFrameAtEof_returnsNull() throws IOException {
        byte[] data = new byte[12];
        data[0] = (byte) 0xFF;
        data[1] = (byte) 0xD8;
        assertNull(reader(data, MjpegFrameReader.DEFAULT_MAX_FRAME_BYTES).readFrame());
    }
}
