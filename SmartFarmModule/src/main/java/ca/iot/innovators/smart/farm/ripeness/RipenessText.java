package ca.iot.innovators.smart.farm.ripeness;

import android.content.Context;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.annotation.StringRes;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import ca.iot.innovators.smart.farm.R;
import ca.iot.innovators.smart.farm.firestore.RipenessModel;

/** Text and rules for the Home "Ripeness" card. */
public final class RipenessText {

    private static final long MINUTE = 60_000L;
    private static final long HOUR = 60 * MINUTE;
    private static final long DAY = 24 * HOUR;
    public static final long STALE_MS = 30 * MINUTE;

    private RipenessText() {}

    /** "1 Ripe · 1 Half-ripe · 2 Unripe" (ripest first, zero stages left out); "" if none. */
    @NonNull
    public static String countsLine(@NonNull Context ctx, @Nullable Map<String, Long> counts) {
        if (counts == null) return "";
        List<String> parts = new ArrayList<>();
        add(ctx, parts, counts.get("ripe"), R.string.ripeness_count_ripe);
        add(ctx, parts, counts.get("half_ripe"), R.string.ripeness_count_half_ripe);
        add(ctx, parts, counts.get("unripe"), R.string.ripeness_count_unripe);
        return String.join(" · ", parts);
    }

    private static void add(Context ctx, List<String> parts, @Nullable Long n, @StringRes int res) {
        if (n != null && n > 0) parts.add(ctx.getString(res, n.intValue()));
    }

    /** "Updated just now" / "Updated 12 min ago" / "Updated 2 h ago" / "Updated 3 d ago"; "" if never. */
    @NonNull
    public static String updatedText(@NonNull Context ctx, @Nullable Long checkedAt, long nowMs) {
        if (checkedAt == null) return "";
        long ago = Math.max(0, nowMs - checkedAt);
        String when;
        if (ago < MINUTE) when = ctx.getString(R.string.ripeness_just_now);
        else if (ago < HOUR) when = ctx.getString(R.string.ripeness_min_ago, (int) (ago / MINUTE));
        else if (ago < DAY) when = ctx.getString(R.string.ripeness_h_ago, (int) (ago / HOUR));
        else when = ctx.getString(R.string.ripeness_d_ago, (int) (ago / DAY));
        return ctx.getString(R.string.ripeness_updated, when);
    }

    /** No result yet, or older than 30 minutes. */
    public static boolean isStale(@Nullable Long checkedAt, long nowMs) {
        return checkedAt == null || nowMs - checkedAt > STALE_MS;
    }

    /** Message for the card's state line, or 0 when there is a normal result with fruits. */
    @StringRes
    public static int stateText(@Nullable RipenessModel m) {
        if (m == null) return R.string.ripeness_waiting;
        String status = m.getStatus() != null ? m.getStatus() : "";
        switch (status) {
            case "too_dark": return R.string.ripeness_too_dark;
            case "camera_unavailable": return R.string.ripeness_camera_unavailable;
            case "model_unavailable": return R.string.ripeness_model_unavailable;
            case "ok":
                return (m.getFruits() == null || m.getFruits().isEmpty()) ? R.string.ripeness_no_chilis : 0;
            default: return R.string.ripeness_waiting;
        }
    }

    /** Alert when the Pi's ripe-event counter grew since the app last saw it (never on first sight). */
    public static boolean shouldAlert(@Nullable Long lastSeen, @Nullable Long current) {
        return lastSeen != null && current != null && current > lastSeen;
    }
}
