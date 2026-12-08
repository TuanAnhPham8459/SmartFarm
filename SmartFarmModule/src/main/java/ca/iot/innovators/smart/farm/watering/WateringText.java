package ca.iot.innovators.smart.farm.watering;

import android.content.Context;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.annotation.StringRes;

import ca.iot.innovators.smart.farm.R;

/** Text for the Auto watering card: "Last watered" and the Pi's status codes. */
public final class WateringText {

    private static final long MINUTE = 60_000L;
    private static final long HOUR = 60 * MINUTE;
    private static final long DAY = 24 * HOUR;

    private WateringText() {}

    /** "Never", "Just now (3 s)", "12 min ago (3 s)", "2 h ago", "3 d ago (3 s)". */
    @NonNull
    public static String lastWatered(@NonNull Context ctx, @Nullable Long lastWateredAtMs,
                                     @Nullable Double seconds, long nowMs) {
        if (lastWateredAtMs == null) return ctx.getString(R.string.watering_never);
        long ago = Math.max(0, nowMs - lastWateredAtMs);
        String when;
        if (ago < MINUTE) {
            when = ctx.getString(R.string.watering_just_now);
        } else if (ago < HOUR) {
            when = ctx.getString(R.string.watering_min_ago, (int) (ago / MINUTE));
        } else if (ago < DAY) {
            when = ctx.getString(R.string.watering_h_ago, (int) (ago / HOUR));
        } else {
            when = ctx.getString(R.string.watering_d_ago, (int) (ago / DAY));
        }
        if (seconds == null || Math.round(seconds) <= 0) return when;
        return ctx.getString(R.string.watering_seconds_suffix, when, (int) Math.round(seconds));
    }

    /** String resource for a wateringStatus code written by the Pi. */
    @StringRes
    public static int statusText(@Nullable String code) {
        if (code == null) return R.string.watering_status_unknown;
        switch (code) {
            case "ready": return R.string.watering_status_ready;
            case "waiting_dry": return R.string.watering_status_waiting_dry;
            case "soaking": return R.string.watering_status_soaking;
            case "daily_limit": return R.string.watering_status_daily_limit;
            case "sensor_unavailable": return R.string.watering_status_sensor_unavailable;
            case "disabled": return R.string.watering_status_disabled;
            case "watering": return R.string.watering_status_watering;
            default: return R.string.watering_status_unknown;
        }
    }
}
