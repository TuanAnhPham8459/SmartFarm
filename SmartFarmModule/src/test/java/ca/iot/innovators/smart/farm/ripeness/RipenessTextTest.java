package ca.iot.innovators.smart.farm.ripeness;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import android.content.Context;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import ca.iot.innovators.smart.farm.R;
import ca.iot.innovators.smart.farm.firestore.RipenessModel;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 31)
public class RipenessTextTest {

    private final Context ctx = RuntimeEnvironment.getApplication();
    private final long now = 1_700_000_000_000L;

    private static Map<String, Long> counts(long ripe, long half, long unripe) {
        Map<String, Long> m = new HashMap<>();
        m.put("ripe", ripe);
        m.put("half_ripe", half);
        m.put("unripe", unripe);
        return m;
    }

    private static RipenessModel model(String status, int fruits) {
        RipenessModel m = new RipenessModel();
        m.setStatus(status);
        List<Map<String, Object>> list = new ArrayList<>();
        for (int i = 0; i < fruits; i++) list.add(Collections.singletonMap("stage", (Object) "ripe"));
        m.setFruits(list);
        return m;
    }

    @Test public void countsLineOrderAndSkipsZero() {
        assertEquals("1 Ripe · 2 Unripe", RipenessText.countsLine(ctx, counts(1, 0, 2)));
        assertEquals("1 Ripe · 1 Half-ripe · 1 Unripe", RipenessText.countsLine(ctx, counts(1, 1, 1)));
    }

    @Test public void countsLineEmpty() {
        assertEquals("", RipenessText.countsLine(ctx, null));
        assertEquals("", RipenessText.countsLine(ctx, counts(0, 0, 0)));
    }

    @Test public void updatedText() {
        assertEquals("Updated just now", RipenessText.updatedText(ctx, now - 30_000, now));
        assertEquals("Updated 12 min ago", RipenessText.updatedText(ctx, now - 12 * 60_000L, now));
        assertEquals("Updated 2 h ago", RipenessText.updatedText(ctx, now - 2 * 3_600_000L, now));
        assertEquals("Updated 3 d ago", RipenessText.updatedText(ctx, now - 3 * 86_400_000L, now));
        assertEquals("", RipenessText.updatedText(ctx, null, now));
    }

    @Test public void stale() {
        assertTrue(RipenessText.isStale(null, now));
        assertTrue(RipenessText.isStale(now - 31 * 60_000L, now));
        assertFalse(RipenessText.isStale(now - 29 * 60_000L, now));
    }

    @Test public void stateTexts() {
        assertEquals(R.string.ripeness_waiting, RipenessText.stateText(null));
        assertEquals(R.string.ripeness_no_chilis, RipenessText.stateText(model("ok", 0)));
        assertEquals(R.string.ripeness_too_dark, RipenessText.stateText(model("too_dark", 0)));
        assertEquals(R.string.ripeness_camera_unavailable, RipenessText.stateText(model("camera_unavailable", 0)));
        assertEquals(R.string.ripeness_model_unavailable, RipenessText.stateText(model("model_unavailable", 0)));
        assertEquals(0, RipenessText.stateText(model("ok", 1)));
    }

    @Test public void alertRule() {
        assertFalse(RipenessText.shouldAlert(null, 5L));
        assertFalse(RipenessText.shouldAlert(5L, 5L));
        assertTrue(RipenessText.shouldAlert(5L, 6L));
        assertFalse(RipenessText.shouldAlert(5L, null));
    }
}
