package ca.iot.innovators.smart.farm.firestore;

import android.util.Log;

import com.google.firebase.firestore.ListenerRegistration;

/** Listens to the latest camera ripeness result in ripeness/{mac}. */
public class RipenessManager extends BaseFireStoreManager {
    private static final String COLLECTION_RIPENESS = "ripeness";
    private static final String TAG = "RipenessManager";

    public RipenessManager() {
        super(COLLECTION_RIPENESS);
    }

    /** Calls onSuccess(null) while the Pi hasn't written a result yet. */
    public ListenerRegistration listen(String deviceId, FireStoreCallbackWthData<RipenessModel> callback) {
        return db.collection(collectionName)
                .document(deviceId)
                .addSnapshotListener((snapshot, e) -> {
                    if (e != null) {
                        Log.w(TAG, "Listen failed.", e);
                        if (callback != null) callback.onFailure(e.getMessage());
                        return;
                    }
                    RipenessModel model = (snapshot != null && snapshot.exists())
                            ? snapshot.toObject(RipenessModel.class) : null;
                    if (callback != null) callback.onSuccess(model);
                });
    }
}
