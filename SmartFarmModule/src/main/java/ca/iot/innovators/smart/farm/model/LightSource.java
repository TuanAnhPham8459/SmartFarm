package ca.iot.innovators.smart.farm.model;

import androidx.annotation.ColorRes;
import androidx.annotation.DrawableRes;
import androidx.annotation.StringRes;

import ca.iot.innovators.smart.farm.R;

/**
 * Where the light comes from, as decided on the Pi from VEML7700 brightness +
 * OPT4048 color temperature and flicker (Firestore field light_source.source).
 * Only the constants below exist; the constructor is private.
 */
public class LightSource {

    public static final LightSource SUNLIGHT = new LightSource(
            "SUNLIGHT", R.string.light_source_sunlight, R.drawable.ic_sun, R.color.light_sun);

    public static final LightSource ARTIFICIAL = new LightSource(
            "ARTIFICIAL", R.string.light_source_artificial, R.drawable.ic_bulb, R.color.light_artificial);

    public static final LightSource MIXED = new LightSource(
            "MIXED", R.string.light_source_mixed, R.drawable.ic_sun_bulb, R.color.light_mixed);

    public static final LightSource DARK = new LightSource(
            "DARK", R.string.light_source_dark, R.drawable.ic_moon, R.color.light_dark);

    public static final LightSource UNKNOWN = new LightSource(
            "UNKNOWN", R.string.fruit_unknown, R.drawable.ic_light, R.color.text_secondary);

    private static final LightSource[] ALL = {SUNLIGHT, ARTIFICIAL, MIXED, DARK};

    private final String key;
    @StringRes private final int labelRes;
    @DrawableRes private final int iconRes;
    @ColorRes private final int colorRes;

    private LightSource(String key, int labelRes, int iconRes, int colorRes) {
        this.key = key;
        this.labelRes = labelRes;
        this.iconRes = iconRes;
        this.colorRes = colorRes;
    }

    /** Maps the Firestore string to a constant; anything unrecognised is UNKNOWN. */
    public static LightSource fromKey(String key) {
        if (key != null) {
            for (LightSource source : ALL) {
                if (source.key.equalsIgnoreCase(key)) return source;
            }
        }
        return UNKNOWN;
    }

    public String getKey() { return key; }
    @StringRes public int getLabelRes() { return labelRes; }
    @DrawableRes public int getIconRes() { return iconRes; }
    @ColorRes public int getColorRes() { return colorRes; }

    @Override
    public String toString() { return key; }
}
