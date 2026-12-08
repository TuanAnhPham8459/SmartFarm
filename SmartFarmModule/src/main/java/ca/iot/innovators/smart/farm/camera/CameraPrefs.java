package ca.iot.innovators.smart.farm.camera;

import android.content.Context;

import androidx.preference.PreferenceManager;

/** Where the app reads the camera stream address (Settings → Camera). */
public final class CameraPrefs {

    public static final String KEY = "camera_stream_url";
    public static final String DEFAULT_STREAM_URL = "http://10.0.0.103:8080/stream";

    private CameraPrefs() {}

    /**
     * The saved stream URL, trimmed, with "http://" added if no scheme was typed;
     * the default when nothing (or only spaces) is saved.
     */
    public static String getStreamUrl(Context context) {
        String url = PreferenceManager.getDefaultSharedPreferences(context)
                .getString(KEY, DEFAULT_STREAM_URL);
        if (url == null || url.trim().isEmpty()) return DEFAULT_STREAM_URL;
        url = url.trim();
        return url.contains("://") ? url : "http://" + url;
    }
}
