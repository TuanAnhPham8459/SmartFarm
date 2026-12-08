package ca.iot.innovators.smart.farm.camera;

import android.content.Context;
import android.transition.AutoTransition;
import android.transition.TransitionManager;
import android.util.AttributeSet;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import ca.iot.innovators.smart.farm.R;

/**
 * "Camera live feed" card: a header that opens and closes, and the live feed
 * below it. It starts closed. Opening slides the feed down; it does not stream
 * by itself, the screen hosting it starts/stops the feed from the listener.
 */
public class CameraCardView extends LinearLayout {

    /** Called when the card is opened (true) or closed (false). */
    public interface OnExpandedChangeListener {
        void onExpandedChanged(boolean expanded);
    }

    private static final long ANIM_MS = 250;

    private final View header;
    private final View chevron;
    private final View body;
    private final CameraFeedView feed;

    private boolean expanded;
    @Nullable private OnExpandedChangeListener expandedListener;

    public CameraCardView(@NonNull Context context) {
        this(context, null);
    }

    public CameraCardView(@NonNull Context context, @Nullable AttributeSet attrs) {
        super(context, attrs);
        setOrientation(VERTICAL);
        LayoutInflater.from(context).inflate(R.layout.view_camera_card, this, true);
        header = findViewById(R.id.cameraHeader);
        chevron = findViewById(R.id.cameraChevron);
        body = findViewById(R.id.cameraBody);
        feed = findViewById(R.id.cameraFeed);
        header.setOnClickListener(v -> setExpanded(!expanded, true));
        applyState(false);
    }

    public boolean isExpanded() {
        return expanded;
    }

    public void setExpanded(boolean expand, boolean animate) {
        if (expand == expanded) return;
        expanded = expand;
        applyState(animate && isLaidOut());
        if (expandedListener != null) expandedListener.onExpandedChanged(expand);
    }

    public void setOnExpandedChangeListener(@Nullable OnExpandedChangeListener l) {
        expandedListener = l;
    }

    /** Tapping the video itself (e.g. to open full screen). */
    public void setOnFeedClickListener(@Nullable OnClickListener l) {
        feed.setOnClickListener(l);
    }

    @NonNull
    public CameraFeedView getFeed() {
        return feed;
    }

    private void applyState(boolean animate) {
        float rotation = expanded ? 180f : 0f;
        if (animate) {
            // Animate the whole screen's layout so the card grows downward and siblings move with it.
            View root = getRootView();
            if (root instanceof ViewGroup) {
                AutoTransition t = new AutoTransition();
                t.setDuration(ANIM_MS);
                TransitionManager.beginDelayedTransition((ViewGroup) root, t);
            }
            chevron.animate().rotation(rotation).setDuration(ANIM_MS).start();
        } else {
            chevron.animate().cancel();
            chevron.setRotation(rotation);
        }
        body.setVisibility(expanded ? VISIBLE : GONE);
        header.setContentDescription(getContext().getString(
                expanded ? R.string.camera_collapse_desc : R.string.camera_expand_desc));
    }
}
