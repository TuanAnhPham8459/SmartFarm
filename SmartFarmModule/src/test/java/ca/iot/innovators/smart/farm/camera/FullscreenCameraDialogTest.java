package ca.iot.innovators.smart.farm.camera;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.robolectric.Shadows.shadowOf;

import android.app.Dialog;
import android.os.Looper;

import androidx.fragment.app.testing.FragmentScenario;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

import java.util.concurrent.atomic.AtomicBoolean;

import ca.iot.innovators.smart.farm.R;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 31)
public class FullscreenCameraDialogTest {

    private static final String URL = "http://10.0.0.103:8080/stream";

    private FragmentScenario<FullscreenCameraDialog> launch() {
        FullscreenCameraDialog d = FullscreenCameraDialog.newInstance(URL);
        return FragmentScenario.launch(FullscreenCameraDialog.class, d.getArguments(),
                R.style.Theme_SmartFarm, (androidx.fragment.app.FragmentFactory) null);
    }

    @Test
    public void newInstance_storesUrlArgument() {
        assertEquals(URL, FullscreenCameraDialog.newInstance(URL).getArguments().getString("url"));
    }

    @Test
    public void closeButton_dismissesDialog() {
        AtomicBoolean showingAfter = new AtomicBoolean(true);
        launch().onFragment(f -> {
            Dialog dialog = f.requireDialog();
            assertTrue(dialog.isShowing());
            dialog.findViewById(R.id.fullscreenClose).performClick();
            f.getParentFragmentManager().executePendingTransactions();
            shadowOf(Looper.getMainLooper()).idle();
            showingAfter.set(dialog.isShowing());
        });
        assertFalse(showingAfter.get());
    }

    @Test
    public void dismiss_postsFragmentResult() {
        AtomicBoolean gotResult = new AtomicBoolean(false);
        launch().onFragment(f -> {
            f.getParentFragmentManager().setFragmentResultListener(
                    FullscreenCameraDialog.TAG, f.requireActivity(), (key, b) -> gotResult.set(true));
            f.dismiss();
            f.getParentFragmentManager().executePendingTransactions();
            shadowOf(Looper.getMainLooper()).idle();
        });
        assertTrue("result delivered", gotResult.get());
    }

    /** Home resumes its card on this result only if the dialog no longer counts as open. */
    @Test
    public void dismiss_resultArrivesWhenDialogNoLongerOpen() {
        AtomicBoolean openAtResult = new AtomicBoolean(true);
        AtomicBoolean gotResult = new AtomicBoolean(false);

        // Show it the way Home does: in an activity, under the real TAG.
        org.robolectric.android.controller.ActivityController<androidx.fragment.app.FragmentActivity> c =
                org.robolectric.Robolectric.buildActivity(androidx.fragment.app.FragmentActivity.class);
        c.get().setTheme(R.style.Theme_SmartFarm);
        androidx.fragment.app.FragmentActivity activity = c.setup().get();
        androidx.fragment.app.FragmentManager fm = activity.getSupportFragmentManager();
        fm.setFragmentResultListener(FullscreenCameraDialog.TAG, activity, (key, b) -> {
            gotResult.set(true);
            openAtResult.set(FullscreenCameraDialog.isOpen(fm));
        });
        FullscreenCameraDialog d = FullscreenCameraDialog.newInstance(URL);
        d.show(fm, FullscreenCameraDialog.TAG);
        fm.executePendingTransactions();
        shadowOf(Looper.getMainLooper()).idle();
        assertTrue(FullscreenCameraDialog.isOpen(fm));

        d.requireDialog().findViewById(R.id.fullscreenClose).performClick();
        shadowOf(Looper.getMainLooper()).idle();

        assertTrue("result delivered", gotResult.get());
        assertFalse("dialog still counted as open when result arrived", openAtResult.get());
    }
}
