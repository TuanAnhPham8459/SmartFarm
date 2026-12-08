package ca.iot.innovators.smart.farm.firestore;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.util.Map;

/** The app must never overwrite device_controls with defaults from a cache miss, nor touch Pi fields. */
public class DeviceControlDefaultsTest {

    @Test
    public void createsDefaultsOnlyWhenServerSaysMissing() {
        assertTrue(DeviceControlManager.shouldCreateDefaults(false, false));
        assertFalse(DeviceControlManager.shouldCreateDefaults(false, true));  // offline cache miss
        assertFalse(DeviceControlManager.shouldCreateDefaults(true, false));
        assertFalse(DeviceControlManager.shouldCreateDefaults(true, true));
    }

    @Test
    public void defaultFieldsAreAppOwnedOnly() {
        Map<String, Object> d = DeviceControlManager.defaultFields();
        assertEquals(true, d.get("colorSensor"));
        assertEquals(true, d.get("humiditySensor"));
        assertEquals(true, d.get("temperatureSensor"));
        assertEquals(true, d.get("lightSensor"));
        assertEquals(true, d.get("autoWatering"));
        assertEquals(30, d.get("moistureThreshold"));
        for (String piField : new String[]{"pumpRunning", "lastWateredAt", "lastWaterSeconds",
                "lastWaterReason", "waterNowHandledAt", "wateringStatus", "waterNowRequestedAt"}) {
            assertFalse(piField, d.containsKey(piField));
        }
    }
}
