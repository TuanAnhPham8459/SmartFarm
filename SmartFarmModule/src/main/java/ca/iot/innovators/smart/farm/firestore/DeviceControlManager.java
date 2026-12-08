package ca.iot.innovators.smart.farm.firestore;

import android.util.Log;

import com.google.firebase.firestore.ListenerRegistration;
import com.google.firebase.firestore.SetOptions;

import java.util.HashMap;
import java.util.Map;

/**
 * Manager class for handling real-time device controls.
 */
public class DeviceControlManager extends BaseFireStoreManager {
    private static final String COLLECTION_CONTROLS = "device_controls";
    private static final String TAG = "DeviceControlManager";

    public DeviceControlManager() {
        super(COLLECTION_CONTROLS);
    }

    /**
     * Listens for real-time updates to controls for a specific device.
     */
    public ListenerRegistration listenToControls(String macAddress, FireStoreCallbackWthData<DeviceControlModel> callback) {
        return db.collection(collectionName)
                .document(macAddress)
                .addSnapshotListener((snapshot, e) -> {
                    if (e != null) {
                        Log.w(TAG, "Listen failed.", e);
                        if (callback != null) callback.onFailure(e.getMessage());
                        return;
                    }

                    if (snapshot != null && snapshot.exists()) {
                        DeviceControlModel controls = snapshot.toObject(DeviceControlModel.class);
                        if (callback != null) callback.onSuccess(controls);
                    } else {
                        // Create default controls only when the server confirms the document is
                        // missing (an offline cache miss must not overwrite real settings), and
                        // merge only the app's own fields so the Pi's watering fields survive.
                        boolean fromCache = snapshot != null && snapshot.getMetadata().isFromCache();
                        if (shouldCreateDefaults(false, fromCache)) {
                            db.collection(collectionName)
                                    .document(macAddress)
                                    .set(defaultFields(), SetOptions.merge())
                                    .addOnFailureListener(err -> Log.e(TAG, "Error creating default controls", err));
                        }
                        if (callback != null) callback.onSuccess(new DeviceControlModel());
                    }
                });
    }

    /** Create defaults only for a document the server says does not exist. */
    static boolean shouldCreateDefaults(boolean exists, boolean fromCache) {
        return !exists && !fromCache;
    }

    /** App-owned default settings; never the Pi-written watering fields. */
    static Map<String, Object> defaultFields() {
        Map<String, Object> d = new HashMap<>();
        d.put("colorSensor", true);
        d.put("humiditySensor", true);
        d.put("temperatureSensor", true);
        d.put("lightSensor", true);
        d.put("autoWatering", true);
        d.put("moistureThreshold", 30);
        return d;
    }

    /**
     * Updates a single control field in Firestore.
     */
    public void updateControlField(String macAddress, String field, boolean value) {
        db.collection(collectionName)
                .document(macAddress)
                .update(field, value)
                .addOnFailureListener(e -> Log.e(TAG, "Error updating field: " + field, e));
    }

    /**
     * Updates a single control field with any Firestore value (number, string, ...).
     */
    public void updateControlValue(String macAddress, String field, Object value) {
        db.collection(collectionName)
                .document(macAddress)
                .update(field, value)
                .addOnFailureListener(e -> Log.e(TAG, "Error updating field: " + field, e));
    }

    /**
     * Updates all control fields at once.
     */
    public void updateAllControls(String macAddress, DeviceControlModel controls) {
        db.collection(collectionName)
                .document(macAddress)
                .set(controls)
                .addOnFailureListener(e -> Log.e(TAG, "Error setting controls", e));
    }
}
