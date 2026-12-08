package ca.iot.innovators.smart.farm.camera;

import static org.junit.Assert.assertEquals;

import android.content.Context;
import android.view.View;
import android.widget.TextView;

import androidx.appcompat.view.ContextThemeWrapper;
import androidx.preference.PreferenceManager;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

import ca.iot.innovators.smart.farm.R;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 31)
public class CameraFeedViewTest {

    private CameraFeedView newView() {
        Context themed = new ContextThemeWrapper(
                RuntimeEnvironment.getApplication(), R.style.Theme_SmartFarm);
        return new CameraFeedView(themed);
    }

    private static int vis(View root, int id) {
        return root.findViewById(id).getVisibility();
    }

    @Test
    public void showOffline_showsMessageAndRetry_hidesBadge() {
        CameraFeedView v = newView();
        v.showState(MjpegStreamer.State.OFFLINE);
        assertEquals(View.VISIBLE, vis(v, R.id.cameraOfflineGroup));
        assertEquals(View.VISIBLE, vis(v, R.id.cameraRetryButton));
        assertEquals("Camera offline – only available on your home network",
                ((TextView) v.findViewById(R.id.cameraOfflineText)).getText().toString());
        assertEquals(View.GONE, vis(v, R.id.cameraLiveBadge));
        assertEquals(View.GONE, vis(v, R.id.cameraProgress));
    }

    @Test
    public void showConnecting_showsProgressOnly() {
        CameraFeedView v = newView();
        v.showState(MjpegStreamer.State.CONNECTING);
        assertEquals(View.VISIBLE, vis(v, R.id.cameraProgress));
        assertEquals(View.GONE, vis(v, R.id.cameraLiveBadge));
        assertEquals(View.GONE, vis(v, R.id.cameraOfflineGroup));
    }

    @Test
    public void showPlaying_showsBadgeOnly() {
        CameraFeedView v = newView();
        v.showState(MjpegStreamer.State.PLAYING);
        assertEquals(View.VISIBLE, vis(v, R.id.cameraLiveBadge));
        assertEquals(View.GONE, vis(v, R.id.cameraProgress));
        assertEquals(View.GONE, vis(v, R.id.cameraOfflineGroup));
    }

    @Test
    public void prefs_blankValue_returnsDefault() {
        Context ctx = RuntimeEnvironment.getApplication();
        PreferenceManager.getDefaultSharedPreferences(ctx).edit()
                .putString(CameraPrefs.KEY, "  ").commit();
        assertEquals("http://10.0.0.103:8080/stream", CameraPrefs.getStreamUrl(ctx));
    }

    @Test
    public void prefs_storedValue_isTrimmedAndReturned() {
        Context ctx = RuntimeEnvironment.getApplication();
        PreferenceManager.getDefaultSharedPreferences(ctx).edit()
                .putString(CameraPrefs.KEY, " http://192.168.43.20:8080/stream ").commit();
        assertEquals("http://192.168.43.20:8080/stream", CameraPrefs.getStreamUrl(ctx));
    }

    @Test
    public void prefs_urlWithoutScheme_getsHttp() {
        Context ctx = RuntimeEnvironment.getApplication();
        PreferenceManager.getDefaultSharedPreferences(ctx).edit()
                .putString(CameraPrefs.KEY, "192.168.43.20:8080/stream").commit();
        assertEquals("http://192.168.43.20:8080/stream", CameraPrefs.getStreamUrl(ctx));
    }
}
