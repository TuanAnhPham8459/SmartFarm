package ca.iot.innovators.smart.farm.watering;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import android.content.Context;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

import ca.iot.innovators.smart.farm.R;
import ca.iot.innovators.smart.farm.firestore.DeviceControlModel;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 31)
public class WateringTextTest {

    private final Context ctx = RuntimeEnvironment.getApplication();
    private final long now = 1_700_000_000_000L;

    @Test public void never() {
        assertEquals("Never", WateringText.lastWatered(ctx, null, null, now));
    }

    @Test public void justNow() {
        assertEquals("Just now (3 s)", WateringText.lastWatered(ctx, now - 59_000, 3.0, now));
    }

    @Test public void minutes() {
        assertEquals("12 min ago (3 s)", WateringText.lastWatered(ctx, now - 12 * 60_000L, 3.0, now));
    }

    @Test public void hours() {
        assertEquals("2 h ago", WateringText.lastWatered(ctx, now - 2 * 3_600_000L, null, now));
    }

    @Test public void days() {
        assertEquals("3 d ago (3 s)", WateringText.lastWatered(ctx, now - 3 * 86_400_000L, 3.0, now));
    }

    @Test public void zeroSecondsOmitted() {
        assertEquals("12 min ago", WateringText.lastWatered(ctx, now - 12 * 60_000L, 0.0, now));
    }

    @Test public void futureTimeShowsJustNow() {
        // Pi clock slightly ahead of the phone
        assertEquals("Just now (3 s)", WateringText.lastWatered(ctx, now + 5_000, 3.0, now));
    }

    @Test public void statusCodes() {
        assertEquals(R.string.watering_status_soaking, WateringText.statusText("soaking"));
        assertEquals(R.string.watering_status_ready, WateringText.statusText("ready"));
        assertEquals(R.string.watering_status_waiting_dry, WateringText.statusText("waiting_dry"));
        assertEquals(R.string.watering_status_daily_limit, WateringText.statusText("daily_limit"));
        assertEquals(R.string.watering_status_sensor_unavailable, WateringText.statusText("sensor_unavailable"));
        assertEquals(R.string.watering_status_disabled, WateringText.statusText("disabled"));
        assertEquals(R.string.watering_status_watering, WateringText.statusText("watering"));
        assertEquals(R.string.watering_status_unknown, WateringText.statusText(null));
        assertEquals(R.string.watering_status_unknown, WateringText.statusText("bogus"));
    }

    @Test public void modelDefaults() {
        DeviceControlModel m = new DeviceControlModel();
        assertTrue(m.isAutoWatering());
        assertEquals(30, m.getMoistureThreshold());
        assertNull(m.getLastWateredAt());
        assertNull(m.getPumpRunning());
        assertNull(m.getWateringStatus());
    }
}
