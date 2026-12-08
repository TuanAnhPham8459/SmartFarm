package ca.iot.innovators.smart.farm.camera;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.AttributeSet;
import android.view.LayoutInflater;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.ImageView;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import java.util.concurrent.atomic.AtomicBoolean;

import ca.iot.innovators.smart.farm.R;

/**
 * Shows a live MJPEG camera feed with connecting / live / offline states.
 * Call start(url) when it becomes visible and stop() when it is hidden.
 */
public class CameraFeedView extends FrameLayout {

    private static final int TIMEOUT_MS = 5000;

    private final MjpegStreamer streamer = new MjpegStreamer(TIMEOUT_MS, TIMEOUT_MS);
    private final AtomicBoolean framePending = new AtomicBoolean(false);

    private ImageView image;
    private View progress;
    private View liveBadge;
    private View offlineGroup;

    @Nullable private String lastUrl;
    /** Bumped on every start/stop so runnables posted by an older run do nothing. */
    private int viewGeneration;

    public CameraFeedView(@NonNull Context context) {
        this(context, null);
    }

    public CameraFeedView(@NonNull Context context, @Nullable AttributeSet attrs) {
        super(context, attrs);
        LayoutInflater.from(context).inflate(R.layout.view_camera_feed, this, true);
        image = findViewById(R.id.cameraImage);
        progress = findViewById(R.id.cameraProgress);
        liveBadge = findViewById(R.id.cameraLiveBadge);
        offlineGroup = findViewById(R.id.cameraOfflineGroup);
        findViewById(R.id.cameraRetryButton).setOnClickListener(v -> {
            if (lastUrl != null) start(lastUrl);
        });
    }

    public void start(@NonNull String url) {
        lastUrl = url;
        final int gen = ++viewGeneration;
        framePending.set(false);
        streamer.start(url, new MjpegStreamer.Listener() {
            @Override
            public void onState(MjpegStreamer.State state) {
                post(() -> {
                    if (gen == viewGeneration) showState(state);
                });
            }

            @Override
            public void onFrame(byte[] jpeg) {
                // Drop this frame if the previous one hasn't been drawn yet.
                if (!framePending.compareAndSet(false, true)) return;
                Bitmap bmp = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length);
                if (bmp == null) { // corrupt frame: skip it, keep streaming
                    framePending.set(false);
                    return;
                }
                post(() -> {
                    framePending.set(false);
                    if (gen == viewGeneration) image.setImageBitmap(bmp);
                });
            }
        });
    }

    public void stop() {
        viewGeneration++;
        streamer.stop();
        liveBadge.setVisibility(GONE);
        progress.setVisibility(GONE);
    }

    public boolean isRunning() {
        return streamer.isRunning();
    }

    void showState(MjpegStreamer.State state) {
        progress.setVisibility(state == MjpegStreamer.State.CONNECTING ? VISIBLE : GONE);
        liveBadge.setVisibility(state == MjpegStreamer.State.PLAYING ? VISIBLE : GONE);
        offlineGroup.setVisibility(state == MjpegStreamer.State.OFFLINE ? VISIBLE : GONE);
        if (state == MjpegStreamer.State.OFFLINE) image.setImageDrawable(null);
    }

    @Override
    protected void onDetachedFromWindow() {
        stop();
        super.onDetachedFromWindow();
    }
}
