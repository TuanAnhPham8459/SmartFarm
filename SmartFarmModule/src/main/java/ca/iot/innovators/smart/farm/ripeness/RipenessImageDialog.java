package ca.iot.innovators.smart.farm.ripeness;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Bundle;
import android.util.Base64;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.ImageView;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.DialogFragment;

import ca.iot.innovators.smart.farm.R;

/** Full-screen view of the latest annotated ripeness photo. */
public class RipenessImageDialog extends DialogFragment {

    public static final String TAG = "RipenessImageDialog";
    private static final String ARG_IMAGE = "image";

    public static RipenessImageDialog newInstance(@NonNull String imageBase64) {
        RipenessImageDialog d = new RipenessImageDialog();
        Bundle args = new Bundle();
        args.putString(ARG_IMAGE, imageBase64);
        d.setArguments(args);
        return d;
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
        FrameLayout root = new FrameLayout(requireContext());
        root.setBackgroundColor(0xFF000000);

        ImageView image = new ImageView(requireContext());
        image.setScaleType(ImageView.ScaleType.FIT_CENTER);
        image.setContentDescription(getString(R.string.ripeness_photo_desc));
        String b64 = requireArguments().getString(ARG_IMAGE, "");
        try {
            byte[] bytes = Base64.decode(b64, Base64.DEFAULT);
            Bitmap bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.length);
            if (bmp != null) image.setImageBitmap(bmp);
        } catch (IllegalArgumentException ignored) {
            // bad data: show an empty screen with the close button
        }
        root.addView(image, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        ImageButton close = new ImageButton(requireContext());
        close.setImageResource(R.drawable.ic_close);
        close.setColorFilter(0xFFFFFFFF);
        close.setBackgroundResource(android.R.color.transparent);
        close.setContentDescription(getString(R.string.camera_close_desc));
        close.setOnClickListener(v -> dismiss());
        int size = (int) (48 * getResources().getDisplayMetrics().density);
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(size, size);
        lp.gravity = android.view.Gravity.TOP | android.view.Gravity.END;
        lp.setMargins(size / 4, size / 4, size / 4, size / 4);
        root.addView(close, lp);
        return root;
    }

    @Override
    public void onStart() {
        super.onStart();
        Window w = getDialog() != null ? getDialog().getWindow() : null;
        if (w != null) w.setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT);
    }
}
