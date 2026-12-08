package ca.iot.innovators.smart.farm.camera;

import android.content.DialogInterface;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.DialogFragment;
import androidx.fragment.app.FragmentManager;

import ca.iot.innovators.smart.farm.R;

/**
 * Full-screen live camera. Streams while visible. On dismiss it posts a
 * fragment result under TAG so the caller can resume its own feed.
 */
public class FullscreenCameraDialog extends DialogFragment {

    public static final String TAG = "FullscreenCameraDialog";
    private static final String ARG_URL = "url";

    private CameraFeedView feed;
    /** Set on dismiss; the fragment stays registered a little longer than the dialog is visible. */
    private boolean dismissed;

    public static FullscreenCameraDialog newInstance(@NonNull String url) {
        FullscreenCameraDialog d = new FullscreenCameraDialog();
        Bundle args = new Bundle();
        args.putString(ARG_URL, url);
        d.setArguments(args);
        return d;
    }

    /** True while a full-screen camera dialog is open in this fragment manager. */
    public static boolean isOpen(@NonNull FragmentManager fm) {
        androidx.fragment.app.Fragment f = fm.findFragmentByTag(TAG);
        return f instanceof FullscreenCameraDialog && !((FullscreenCameraDialog) f).dismissed;
    }

    @Override
    public void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setStyle(STYLE_NO_TITLE, R.style.Theme_SmartFarm_FullscreenCamera);
    }

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container,
                             @Nullable Bundle savedInstanceState) {
        View root = inflater.inflate(R.layout.dialog_camera_fullscreen, container, false);
        feed = root.findViewById(R.id.fullscreenFeed);
        root.findViewById(R.id.fullscreenClose).setOnClickListener(v -> dismiss());
        return root;
    }

    @Override
    public void onStart() {
        super.onStart();
        Window w = getDialog() != null ? getDialog().getWindow() : null;
        if (w != null) {
            w.setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT);
        }
        String url = requireArguments().getString(ARG_URL);
        if (feed != null && url != null) feed.start(url);
    }

    @Override
    public void onStop() {
        if (feed != null) feed.stop();
        super.onStop();
    }

    @Override
    public void onDestroyView() {
        feed = null;
        super.onDestroyView();
    }

    @Override
    public void onDismiss(@NonNull DialogInterface dialog) {
        dismissed = true;
        super.onDismiss(dialog);
        if (isAdded()) getParentFragmentManager().setFragmentResult(TAG, Bundle.EMPTY);
    }
}
