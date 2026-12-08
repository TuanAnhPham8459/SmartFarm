/** CENG-322-0CA
 * Chau Vi Cuong Nguyen N01634611
 * Hoang Tran N01613506
 * Truong An Nguyen N01639800
 * Tuan Anh Pham N01238459
 **/
package ca.iot.innovators.smart.farm.ui;

import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.format.DateUtils;
import android.util.Log;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;
import androidx.preference.PreferenceManager;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout;

import com.google.firebase.firestore.ListenerRegistration;

import java.util.ArrayList;
import java.util.LinkedList;
import java.util.List;
import java.util.Locale;

import ca.iot.innovators.smart.farm.R;
import ca.iot.innovators.smart.farm.alert.AlertAdapter;
import ca.iot.innovators.smart.farm.firestore.AlertModel;
import ca.iot.innovators.smart.farm.firestore.BaseFireStoreManager;
import ca.iot.innovators.smart.farm.firestore.DeviceControlModel;
import ca.iot.innovators.smart.farm.firestore.FireStoreService;
import ca.iot.innovators.smart.farm.firestore.RipenessModel;
import ca.iot.innovators.smart.farm.ripeness.RipenessImageDialog;
import ca.iot.innovators.smart.farm.ripeness.RipenessText;
import ca.iot.innovators.smart.farm.firestore.SensorDataModel;
import ca.iot.innovators.smart.farm.model.FruitStatus;
import ca.iot.innovators.smart.farm.model.LightSource;
import ca.iot.innovators.smart.farm.utils.UnitUtils;

public class Home extends Fragment {

    private static final String TAG = "HomeFragment";

    private static final int STABLE_READINGS_REQUIRED = 3;
    private static final String PREF_LAST_FRUIT_STATUS = "last_fruit_status_";
    private static final String PREF_LIGHT_CARD_SOURCE = "home_light_card_source";

    private TextView tvTemperatureValue;
    private TextView tvHumidityValue;
    private TextView tvLightValue;          // value of the light card (lux or light source)
    private TextView tvSoilValue;           // soil moisture card
    private TextView tvSoilDetail;
    private ColorStateList soilValueDefaultColor;

    // The light card shows the light level (lux) or the light source; tapping it switches.
    private boolean showLightSource = false;
    private ImageView ivLightIcon;          // null in landscape
    private TextView tvLightTitle;
    private TextView tvLightDetail;
    private ColorStateList lightValueDefaultColor;
    private ImageView btnRefresh;
    private SwipeRefreshLayout swipeRefreshLayout;
    private RecyclerView rvRecentAlerts;
    private AlertAdapter alertAdapter;
    private final LinkedList<AlertModel> recentAlerts = new LinkedList<>();

    // Alerts from Firestore, plus the "Fruit detected" (RFID card present) and
    // "Pump running" (auto watering active) alerts kept on top while they are current.
    private final List<AlertModel> firestoreAlerts = new ArrayList<>();
    private AlertModel fruitDetectedAlert = null;
    private String lastRfidUid = "";
    private AlertModel pumpRunningAlert = null;

    // Sensor on/off settings (all ON until Firestore says otherwise) and the latest reading
    private DeviceControlModel controls = new DeviceControlModel();
    private SensorDataModel lastData = null;

    private ListenerRegistration sensorListener;
    private ListenerRegistration deviceListener;
    private ListenerRegistration alertListener;
    private ListenerRegistration controlListener;
    private ListenerRegistration ripenessListener;

    // Camera ripeness card
    private static final String PREF_LAST_RIPE_EVENTS = "last_ripe_events_";
    private TextView tvRipenessUpdated, tvRipenessCounts, tvRipenessState;
    private ImageView ivRipenessPhoto;
    private ColorStateList ripenessUpdatedDefaultColor;
    @Nullable private RipenessModel lastRipeness;
    @Nullable private String shownImageB64;
    private final java.util.concurrent.ExecutorService imageDecoder =
            java.util.concurrent.Executors.newSingleThreadExecutor();

    private ImageView ivConnectionIcon, ivSignalIcon;
    private TextView tvDeviceName, tvOnlineStatus, tvLastUpdated;
    private long lastReceivedTimestamp = 0;
    private final Handler statusHandler = new Handler(Looper.getMainLooper());
    private Runnable statusRunnable;

    private FruitStatus pendingStatus = FruitStatus.UNKNOWN;
    private int pendingCount = 0;

    @Override
    public View onCreateView(LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        return inflater.inflate(R.layout.home, container, false);
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        super.onViewCreated(view, savedInstanceState);
        initializeViews(view);
        startListeningToControls();
        startListeningToSensors();
        startListeningToAlerts();
        startListeningToRipeness();
    }

    private void initializeViews(View view) {
        tvTemperatureValue = view.findViewById(R.id.tvTemperatureValue);
        tvHumidityValue = view.findViewById(R.id.tvHumidityValue);
        tvLightValue = view.findViewById(R.id.tvLightValue);
        tvSoilValue = view.findViewById(R.id.tvSoilValue);
        tvSoilDetail = view.findViewById(R.id.tvSoilDetail);
        soilValueDefaultColor = tvSoilValue.getTextColors();
        ivLightIcon = view.findViewById(R.id.ivLightIcon);
        tvLightTitle = view.findViewById(R.id.tvLightTitle);
        tvLightDetail = view.findViewById(R.id.tvLightDetail);
        lightValueDefaultColor = tvLightValue.getTextColors();

        showLightSource = PreferenceManager.getDefaultSharedPreferences(requireContext())
                .getBoolean(PREF_LIGHT_CARD_SOURCE, false);
        applyLightCardMode();
        View lightCard = view.findViewById(R.id.cardLight);
        if (lightCard != null) lightCard.setOnClickListener(v -> toggleLightCardMode());

        ivConnectionIcon = view.findViewById(R.id.ivConnectionIcon);
        ivSignalIcon = view.findViewById(R.id.ivSignalIcon);
        tvDeviceName = view.findViewById(R.id.tvDeviceName);
        tvOnlineStatus = view.findViewById(R.id.tvOnlineStatus);
        tvLastUpdated = view.findViewById(R.id.tvSub);

        tvRipenessUpdated = view.findViewById(R.id.tvRipenessUpdated);
        if (tvRipenessUpdated != null) ripenessUpdatedDefaultColor = tvRipenessUpdated.getTextColors();
        tvRipenessCounts = view.findViewById(R.id.tvRipenessCounts);
        tvRipenessState = view.findViewById(R.id.tvRipenessState);
        ivRipenessPhoto = view.findViewById(R.id.ivRipenessPhoto);
        if (ivRipenessPhoto != null) {
            ivRipenessPhoto.setOnClickListener(v -> {
                RipenessModel m = lastRipeness;
                if (m != null && m.getImageJpeg() != null && isAdded()) {
                    RipenessImageDialog.newInstance(m.getImageJpeg())
                            .show(getParentFragmentManager(), RipenessImageDialog.TAG);
                }
            });
        }

        rvRecentAlerts = view.findViewById(R.id.rvRecentAlerts);
        rvRecentAlerts.setLayoutManager(new LinearLayoutManager(getContext(), LinearLayoutManager.VERTICAL, false));
        alertAdapter = new AlertAdapter(requireContext(), recentAlerts);
        rvRecentAlerts.setAdapter(alertAdapter);
        rvRecentAlerts.setNestedScrollingEnabled(false);

        swipeRefreshLayout = view.findViewById(R.id.swipeRefreshLayout);
        swipeRefreshLayout.setOnRefreshListener(() -> {
            new Handler(Looper.getMainLooper()).postDelayed(() -> {
                swipeRefreshLayout.setRefreshing(false);
                Toast.makeText(getContext(), "Dashboard Updated", Toast.LENGTH_SHORT).show();
            }, 1000);
        });

        btnRefresh = view.findViewById(R.id.btnRefresh);
        btnRefresh.setOnClickListener(v -> {
            swipeRefreshLayout.setRefreshing(true);
            new Handler(Looper.getMainLooper()).postDelayed(() -> {
                swipeRefreshLayout.setRefreshing(false);
                Toast.makeText(getContext(), "Refreshing data...", Toast.LENGTH_SHORT).show();
            }, 1000);
        });

        startStatusChecker();
        listenToDeviceMetadata();
    }

    /** Called by MainActivity when the selected device changes. */
    public void refreshForNewDevice() {
        if (getView() == null || tvTemperatureValue == null) return; // view not created yet

        // Clear old device state
        if (deviceListener != null) {
            deviceListener.remove();
            deviceListener = null;
        }
        firestoreAlerts.clear();
        fruitDetectedAlert = null;
        lastRfidUid = "";
        pumpRunningAlert = null;
        pendingStatus = FruitStatus.UNKNOWN;
        pendingCount = 0;
        lastReceivedTimestamp = 0;
        lastData = null;
        controls = new DeviceControlModel();

        String none = getString(R.string.sensor_value_none);
        tvTemperatureValue.setText(none);
        tvHumidityValue.setText(none);
        showLightValue(none);
        showSoilNoReading();
        refreshRecentAlerts();
        lastRipeness = null;
        shownImageB64 = null;
        showRipeness(null);

        // Start listening to the newly selected device
        startListeningToControls();
        startListeningToSensors();
        listenToDeviceMetadata();
        startListeningToAlerts();
        startListeningToRipeness();
    }

    // ---------------- Camera ripeness card ----------------

    private void startListeningToRipeness() {
        String deviceId = FireStoreService.getInstance().getSelectedDeviceId();
        if (ripenessListener != null) ripenessListener.remove();
        ripenessListener = null;
        if (deviceId == null) return;
        ripenessListener = FireStoreService.getInstance().getRipenessManager()
                .listen(deviceId, new BaseFireStoreManager.FireStoreCallbackWthData<RipenessModel>() {
                    @Override
                    public void onSuccess(RipenessModel data) {
                        if (!isAdded() || getView() == null) return;
                        lastRipeness = data;
                        showRipeness(data);
                        handleRipenessAlert(deviceId, data);
                    }

                    @Override
                    public void onFailure(String errorMessage) {
                        Log.e(TAG, "Error listening to ripeness: " + errorMessage);
                    }
                });
    }

    private void showRipeness(@Nullable RipenessModel m) {
        if (tvRipenessState == null || !isAdded()) return;
        updateRipenessUpdatedText();

        String counts = RipenessText.countsLine(requireContext(), m != null ? m.getCounts() : null);
        boolean okWithFruits = m != null && "ok".equals(m.getStatus());
        tvRipenessCounts.setText(counts);
        tvRipenessCounts.setVisibility(okWithFruits && !counts.isEmpty() ? View.VISIBLE : View.GONE);

        int state = RipenessText.stateText(m);
        tvRipenessState.setVisibility(state == 0 ? View.GONE : View.VISIBLE);
        if (state != 0) tvRipenessState.setText(state);

        String b64 = m != null ? m.getImageJpeg() : null;
        if (b64 == null) {
            shownImageB64 = null;
            ivRipenessPhoto.setImageDrawable(null);
            ivRipenessPhoto.setVisibility(View.GONE);
        } else if (!b64.equals(shownImageB64)) {
            shownImageB64 = b64;
            imageDecoder.execute(() -> {
                android.graphics.Bitmap bmp = null;
                try {
                    byte[] bytes = android.util.Base64.decode(b64, android.util.Base64.DEFAULT);
                    bmp = android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.length);
                } catch (IllegalArgumentException e) {
                    Log.w(TAG, "Bad ripeness image", e);
                }
                final android.graphics.Bitmap result = bmp;
                ImageView target = ivRipenessPhoto;
                if (target == null) return;
                target.post(() -> {
                    if (ivRipenessPhoto == null || !b64.equals(shownImageB64)) return;
                    ivRipenessPhoto.setImageBitmap(result);
                    ivRipenessPhoto.setVisibility(result != null ? View.VISIBLE : View.GONE);
                });
            });
        }
    }

    private void updateRipenessUpdatedText() {
        if (tvRipenessUpdated == null || !isAdded()) return;
        Long checkedAt = lastRipeness != null ? lastRipeness.getCheckedAt() : null;
        long now = System.currentTimeMillis();
        tvRipenessUpdated.setText(RipenessText.updatedText(requireContext(), checkedAt, now));
        if (checkedAt != null && RipenessText.isStale(checkedAt, now)) {
            tvRipenessUpdated.setTextColor(ContextCompat.getColor(requireContext(), R.color.status_warning));
        } else if (ripenessUpdatedDefaultColor != null) {
            tvRipenessUpdated.setTextColor(ripenessUpdatedDefaultColor);
        }
    }

    /** One "Chili ready to harvest" alert each time the Pi's ripe-event counter grows. */
    private void handleRipenessAlert(String deviceId, @Nullable RipenessModel m) {
        if (m == null || m.getRipeEvents() == null) return;
        SharedPreferences prefs = PreferenceManager.getDefaultSharedPreferences(requireContext());
        String key = PREF_LAST_RIPE_EVENTS + deviceId;
        Long lastSeen = prefs.contains(key) ? prefs.getLong(key, 0) : null;
        long current = m.getRipeEvents();
        if (lastSeen != null && current == lastSeen) return;
        prefs.edit().putLong(key, current).apply();
        if (!RipenessText.shouldAlert(lastSeen, current)) return;

        AlertModel alert = new AlertModel(getString(R.string.ripeness_alert_title),
                getString(R.string.ripeness_alert_msg), "Warning");
        FireStoreService.getInstance().getAlertManager().saveAlert(deviceId, alert,
                new BaseFireStoreManager.FireStoreCallback() {
                    @Override public void onSuccess() { Log.d(TAG, "Ripeness alert saved"); }
                    @Override public void onFailure(String errorMessage) {
                        Log.e(TAG, "Failed to save ripeness alert: " + errorMessage);
                    }
                });
    }

    /** The camera is the main ripeness source: mute color-sensor alerts while its result is fresh. */
    private boolean cameraRipenessIsFresh() {
        RipenessModel m = lastRipeness;
        return m != null && "ok".equals(m.getStatus())
                && !RipenessText.isStale(m.getCheckedAt(), System.currentTimeMillis());
    }

    private void startStatusChecker() {
        statusRunnable = new Runnable() {
            @Override
            public void run() {
                long currentTime = System.currentTimeMillis();
                if (lastReceivedTimestamp > 0 && currentTime - lastReceivedTimestamp > 60000) {
                    updateConnectionUI(false);
                }
                updateLastUpdatedTime();
                updateRipenessUpdatedText();
                statusHandler.postDelayed(this, 30000);
            }
        };
        statusHandler.post(statusRunnable);
    }

    private void updateLastUpdatedTime() {
        if (lastReceivedTimestamp > 0 && tvLastUpdated != null) {
            CharSequence relativeTime = DateUtils.getRelativeTimeSpanString(
                    lastReceivedTimestamp,
                    System.currentTimeMillis(),
                    DateUtils.MINUTE_IN_MILLIS
            );
            tvLastUpdated.setText("Last updated: " + relativeTime);
        }
    }

    private void listenToDeviceMetadata() {
        String deviceId = FireStoreService.getInstance().getSelectedDeviceId();
        if (deviceId == null) return;

        if (deviceListener != null) deviceListener.remove();

        deviceListener = FireStoreService.getInstance().getDeviceManager().getDb()
                .collection("devices")
                .document(deviceId)
                .addSnapshotListener((snapshot, e) -> {
                    if (e != null || snapshot == null || !snapshot.exists()) return;
                    String name = snapshot.getString("deviceName");
                    if (name != null && tvDeviceName != null) {
                        tvDeviceName.setText(name);
                    }
                });
    }

    private void updateConnectionUI(boolean isOnline) {
        if (tvOnlineStatus == null || ivConnectionIcon == null || ivSignalIcon == null) return;

        if (isOnline) {
            tvOnlineStatus.setText(R.string.online);
            tvOnlineStatus.setTextColor(ContextCompat.getColor(requireContext(), R.color.status_ok));
            ivSignalIcon.setColorFilter(ContextCompat.getColor(requireContext(), R.color.status_ok));
            ivConnectionIcon.setAlpha(1.0f);
        } else {
            tvOnlineStatus.setText(R.string.offline);
            tvOnlineStatus.setTextColor(ContextCompat.getColor(requireContext(), R.color.text_secondary));
            ivSignalIcon.setColorFilter(ContextCompat.getColor(requireContext(), R.color.text_secondary));
            ivConnectionIcon.setAlpha(0.5f);
        }
    }

    // ============================================================
    // SENSOR ON/OFF SETTINGS
    // ============================================================

    private void startListeningToControls() {
        String deviceId = FireStoreService.getInstance().getSelectedDeviceId();
        if (deviceId == null || deviceId.isEmpty()) return;

        if (controlListener != null) {
            controlListener.remove();
        }

        controlListener = FireStoreService.getInstance().getDeviceControlManager()
                .listenToControls(deviceId, new BaseFireStoreManager.FireStoreCallbackWthData<DeviceControlModel>() {
                    @Override
                    public void onSuccess(DeviceControlModel data) {
                        if (!isAdded() || getContext() == null || data == null) return;
                        controls = data;
                        updatePumpRunningAlert(deviceId, data);
                        if (lastData != null) {
                            renderSensorData(lastData, false);
                        } else {
                            showOffLabels();
                        }
                    }

                    @Override
                    public void onFailure(String errorMessage) {
                        Log.e(TAG, "Error fetching sensor controls: " + errorMessage);
                    }
                });
    }

    /** Shows "Off" on every card whose sensor is switched off (used before any reading arrives). */
    private void showOffLabels() {
        if (!controls.isTemperatureSensor()) tvTemperatureValue.setText(R.string.sensor_off);
        if (!controls.isHumiditySensor()) tvHumidityValue.setText(R.string.sensor_off);
        if (!controls.isLightSensor()) showLightValue(getString(R.string.sensor_off));
        if (!controls.isColorSensor()) resetFruitPending();
    }

    private void resetFruitPending() {
        pendingStatus = FruitStatus.UNKNOWN;
        pendingCount = 0;
    }

    // ============================================================
    // LIGHT CARD: LIGHT LEVEL (lux) <-> LIGHT SOURCE
    // ============================================================

    private void toggleLightCardMode() {
        showLightSource = !showLightSource;
        PreferenceManager.getDefaultSharedPreferences(requireContext()).edit()
                .putBoolean(PREF_LIGHT_CARD_SOURCE, showLightSource).apply();
        if (lastData != null) {
            renderLight(lastData);
        } else {
            showLightValue(getString(controls.isLightSensor()
                    ? R.string.sensor_value_none : R.string.sensor_off));
        }
    }

    /** Sets the light card title and default icon for the current mode, hides the detail line. */
    private void applyLightCardMode() {
        if (tvLightTitle != null) {
            tvLightTitle.setText(showLightSource ? R.string.light_source : R.string.light);
        }
        if (ivLightIcon != null) {
            ivLightIcon.setImageResource(R.drawable.ic_light);
            ivLightIcon.setContentDescription(
                    showLightSource ? getString(R.string.light_source_icon) : null);
        }
        if (tvLightDetail != null) tvLightDetail.setVisibility(View.GONE);
    }

    /** Plain text in the light card (a lux value, "--" or "Off") with the default style. */
    private void showLightValue(String text) {
        applyLightCardMode();
        tvLightValue.setText(text);
        tvLightValue.setTextColor(lightValueDefaultColor);
    }

    private void renderLight(SensorDataModel data) {
        if (!controls.isLightSensor()) {
            showLightValue(getString(R.string.sensor_off));
        } else if (showLightSource) {
            updateLightSourceUI(data);
        } else if (!data.hasLight()) {
            showLightValue(getString(R.string.sensor_value_none));
        } else {
            showLightValue(String.format(Locale.getDefault(), "%.0f lx", data.getLight()));
        }
    }

    private void updateLightSourceUI(SensorDataModel data) {
        applyLightCardMode();
        LightSource source = LightSource.fromKey(data.getLightSource());
        int color = ContextCompat.getColor(requireContext(), source.getColorRes());

        tvLightValue.setText(source.getLabelRes());
        tvLightValue.setTextColor(color);
        if (ivLightIcon != null) ivLightIcon.setImageResource(source.getIconRes());

        if (tvLightDetail == null) return;
        // e.g. "5600 K · flicker 2%"; hidden when there is nothing useful to add
        StringBuilder detail = new StringBuilder();
        if (source != LightSource.DARK && source != LightSource.UNKNOWN) {
            if (data.getLightCct() != null) {
                detail.append(getString(R.string.light_source_cct,
                        (int) Math.round(data.getLightCct())));
            }
            if (data.getFlickerPct() != null) {
                if (detail.length() > 0) detail.append(" · ");
                detail.append(getString(R.string.light_source_flicker,
                        (int) Math.round(data.getFlickerPct())));
            }
        }
        tvLightDetail.setText(detail);
        tvLightDetail.setVisibility(detail.length() > 0 ? View.VISIBLE : View.GONE);
    }

    // ============================================================
    // SENSOR DATA
    // ============================================================

    private void startListeningToSensors() {
        String deviceId = FireStoreService.getInstance().getSelectedDeviceId();

        if (deviceId == null || deviceId.isEmpty()) {
            String none = getString(R.string.sensor_value_none);
            tvTemperatureValue.setText(none);
            tvHumidityValue.setText(none);
            showLightValue(none);
            showSoilNoReading();
            return;
        }

        if (sensorListener != null) {
            sensorListener.remove();
        }

        sensorListener = FireStoreService.getInstance().getSensorDataManager()
                .listenToSensorData(deviceId, new BaseFireStoreManager.FireStoreCallbackWthData<SensorDataModel>() {
                    @Override
                    public void onSuccess(SensorDataModel data) {
                        if (!isAdded() || getContext() == null) return;

                        if (data != null) {
                            lastData = data;
                            lastReceivedTimestamp = System.currentTimeMillis();
                            updateConnectionUI(true);
                            updateLastUpdatedTime();

                            renderSensorData(data, true);
                            updateFruitDetectedAlert(deviceId, data);
                        }
                    }

                    @Override
                    public void onFailure(String errorMessage) {
                        Log.e(TAG, "Error fetching sensor data: " + errorMessage);
                    }
                });
    }

    /**
     * Draws the four cards. A switched-off sensor shows "Off"; a sensor that is on but
     * missing from the reading shows "--".
     * @param newReading true when this is a fresh Firestore reading (alerts are only counted then)
     */
    private void renderSensorData(SensorDataModel data, boolean newReading) {
        String none = getString(R.string.sensor_value_none);

        // Temperature
        if (!controls.isTemperatureSensor()) {
            tvTemperatureValue.setText(R.string.sensor_off);
        } else if (!data.hasTemperature()) {
            tvTemperatureValue.setText(none);
        } else {
            boolean useFahrenheit = UnitUtils.isFahrenheit(requireContext());
            double temp = UnitUtils.convertTemperature(data.getTemperature(), useFahrenheit);
            String unit = UnitUtils.getTemperatureUnit(useFahrenheit);
            tvTemperatureValue.setText(String.format(Locale.getDefault(), "%.1f%s", temp, unit));
        }

        // Humidity
        if (!controls.isHumiditySensor()) {
            tvHumidityValue.setText(R.string.sensor_off);
        } else if (!data.hasHumidity()) {
            tvHumidityValue.setText(none);
        } else {
            tvHumidityValue.setText(String.format(Locale.getDefault(), "%.1f%%", data.getHumidity()));
        }

        // Light level or light source (tap the card to switch)
        renderLight(data);

        // Soil moisture card
        renderSoil(data);

        // Fruit ripeness has no card any more, but its alerts still run (color sensor)
        if (!controls.isColorSensor()) {
            resetFruitPending();
        } else if (newReading) {
            FruitStatus fruitStatus = FruitStatus.fromCie(
                    data.getCieX(), data.getCieY(), data.getColorLux());
            handleFruitAlert(FireStoreService.getInstance().getSelectedDeviceId(), fruitStatus);
        }
    }

    /** "45%" coloured by status, with "Dry · 21.4°C" underneath. */
    private void renderSoil(SensorDataModel data) {
        Double pct = data.getSoilMoisturePct();
        if (pct == null) {
            showSoilNoReading();
            return;
        }
        tvSoilValue.setText(String.format(Locale.getDefault(), "%.0f%%", pct));

        int labelRes;
        int colorRes;
        String status = data.getSoilStatus() != null ? data.getSoilStatus() : "";
        switch (status) {
            case "DRY": labelRes = R.string.soil_dry; colorRes = R.color.status_warning; break;
            case "WET": labelRes = R.string.soil_wet; colorRes = R.color.soil_wet; break;
            case "OK":  labelRes = R.string.soil_ok;  colorRes = R.color.status_ok; break;
            default:    labelRes = 0;                 colorRes = R.color.text_secondary; break;
        }
        tvSoilValue.setTextColor(ContextCompat.getColor(requireContext(), colorRes));

        if (tvSoilDetail == null) return;
        StringBuilder detail = new StringBuilder();
        if (labelRes != 0) detail.append(getString(labelRes));
        if (data.getSoilTemperature() != null) {
            boolean useFahrenheit = UnitUtils.isFahrenheit(requireContext());
            double temp = UnitUtils.convertTemperature(data.getSoilTemperature(), useFahrenheit);
            if (detail.length() > 0) detail.append(" · ");
            detail.append(String.format(Locale.getDefault(), "%.1f%s",
                    temp, UnitUtils.getTemperatureUnit(useFahrenheit)));
        }
        tvSoilDetail.setText(detail);
        tvSoilDetail.setVisibility(detail.length() > 0 ? View.VISIBLE : View.GONE);
    }

    private void showSoilNoReading() {
        tvSoilValue.setText(R.string.sensor_value_none);
        tvSoilValue.setTextColor(soilValueDefaultColor);
        if (tvSoilDetail != null) tvSoilDetail.setVisibility(View.GONE);
    }

    /**
     * Saves an alert only after the same status is seen STABLE_READINGS_REQUIRED times in a row,
     * and only if it differs from the last status already alerted for this device.
     */
    private void handleFruitAlert(String deviceId, FruitStatus status) {
        if (deviceId == null) return;
        if (cameraRipenessIsFresh()) return;   // camera result is the main source now

        if (status == pendingStatus) {
            pendingCount++;
        } else {
            pendingStatus = status;
            pendingCount = 1;
        }
        if (pendingCount != STABLE_READINGS_REQUIRED || status == FruitStatus.UNKNOWN) return;

        SharedPreferences prefs = PreferenceManager.getDefaultSharedPreferences(requireContext());
        String key = PREF_LAST_FRUIT_STATUS + deviceId;
        if (status.getKey().equals(prefs.getString(key, ""))) return;
        prefs.edit().putString(key, status.getKey()).apply();

        if (!status.needsAlert()) return;

        AlertModel alert = new AlertModel(
                getString(status.getAlertTitleRes()),
                getString(status.getAlertMessageRes()),
                status.getSeverity());

        FireStoreService.getInstance().getAlertManager().saveAlert(deviceId, alert,
                new BaseFireStoreManager.FireStoreCallback() {
                    @Override
                    public void onSuccess() {
                        Log.d(TAG, "Fruit alert saved: " + status);
                    }

                    @Override
                    public void onFailure(String errorMessage) {
                        Log.e(TAG, "Failed to save fruit alert: " + errorMessage);
                    }
                });
    }

    /**
     * Shows a green "Keycard detected" alert on top of Recent Alerts, with the
     * RFID UID as small text, while the RFID card is present. Saved to Firestore
     * once per tag read.
     */
    private void updateFruitDetectedAlert(String deviceId, SensorDataModel data) {
        String uid = data.getRfidUid() != null ? data.getRfidUid() : "";

        if (data.isRfidTagPresent()) {
            if (fruitDetectedAlert == null || !uid.equals(lastRfidUid)) {
                AlertModel alert = new AlertModel(
                        getString(R.string.keycard_detected_title),
                        getString(R.string.keycard_detected_msg, uid),
                        "Normal");
                if (data.getTimestamp() > 0) {
                    alert.setTimestamp(data.getTimestamp());
                }
                fruitDetectedAlert = alert;
                lastRfidUid = uid;
                saveAlertToFirestore(deviceId, alert, "Keycard detected");
            }
        } else {
            fruitDetectedAlert = null;
            lastRfidUid = "";
        }
        refreshRecentAlerts();
    }

    /**
     * Shows a green "Pump running" alert on top of Recent Alerts while auto watering
     * is actively pumping, and saves it to Firestore once per watering run.
     */
    private void updatePumpRunningAlert(String deviceId, DeviceControlModel data) {
        if (Boolean.TRUE.equals(data.getPumpRunning())) {
            if (pumpRunningAlert == null) {
                AlertModel alert = new AlertModel(
                        getString(R.string.pump_running_title),
                        getString(R.string.pump_running_msg),
                        "Normal");
                pumpRunningAlert = alert;
                saveAlertToFirestore(deviceId, alert, "Pump running");
            }
        } else {
            pumpRunningAlert = null;
        }
        refreshRecentAlerts();
    }

    /** Saves a local alert to Firestore, matching how ripeness and fruit-status alerts are saved. */
    private void saveAlertToFirestore(String deviceId, AlertModel alert, String label) {
        FireStoreService.getInstance().getAlertManager().saveAlert(deviceId, alert,
                new BaseFireStoreManager.FireStoreCallback() {
                    @Override
                    public void onSuccess() {
                        Log.d(TAG, label + " alert saved");
                    }

                    @Override
                    public void onFailure(String errorMessage) {
                        Log.e(TAG, "Failed to save " + label.toLowerCase(Locale.ROOT) + " alert: " + errorMessage);
                    }
                });
    }

    /**
     * Rebuilds the Recent Alerts list: local fruit-detected and pump-running alerts first,
     * then top 5 from Firestore.
     */
    private void refreshRecentAlerts() {
        if (alertAdapter == null || rvRecentAlerts == null) return;

        recentAlerts.clear();
        if (fruitDetectedAlert != null) {
            recentAlerts.add(fruitDetectedAlert);
        }
        if (pumpRunningAlert != null) {
            recentAlerts.add(pumpRunningAlert);
        }
        int count = Math.min(firestoreAlerts.size(), 5);
        for (int i = 0; i < count; i++) {
            recentAlerts.add(firestoreAlerts.get(i));
        }
        alertAdapter.notifyDataSetChanged();
        rvRecentAlerts.requestLayout();
    }

    private void startListeningToAlerts() {
        String deviceId = FireStoreService.getInstance().getSelectedDeviceId();
        if (deviceId == null) return;

        if (alertListener != null) alertListener.remove();

        alertListener = FireStoreService.getInstance().getAlertManager()
                .listenToAlerts(deviceId, new BaseFireStoreManager.FireStoreCallbackWthData<List<AlertModel>>() {
                    @Override
                    public void onSuccess(List<AlertModel> alerts) {
                        if (!isAdded() || getContext() == null) return;

                        rvRecentAlerts.post(() -> {
                            firestoreAlerts.clear();
                            firestoreAlerts.addAll(alerts);
                            refreshRecentAlerts();
                        });
                    }

                    @Override
                    public void onFailure(String errorMessage) {
                        Log.e(TAG, "Error fetching alerts: " + errorMessage);
                    }
                });
    }

    @Override
    public void onHiddenChanged(boolean hidden) {
        super.onHiddenChanged(hidden);
        if (!hidden) {
            startListeningToControls();
            startListeningToSensors();
            listenToDeviceMetadata();
            startListeningToAlerts();
            startListeningToRipeness();
        } else {
            if (controlListener != null) controlListener.remove();
            if (sensorListener != null) sensorListener.remove();
            if (deviceListener != null) deviceListener.remove();
            if (alertListener != null) alertListener.remove();
            if (ripenessListener != null) ripenessListener.remove();
        }
    }

    @Override
    public void onDestroyView() {
        super.onDestroyView();
        if (controlListener != null) {
            controlListener.remove();
        }
        if (sensorListener != null) {
            sensorListener.remove();
        }
        if (deviceListener != null) {
            deviceListener.remove();
        }
        if (alertListener != null) {
            alertListener.remove();
        }
        if (statusRunnable != null) {
            statusHandler.removeCallbacks(statusRunnable);
        }
        if (ripenessListener != null) {
            ripenessListener.remove();
        }
        tvRipenessUpdated = tvRipenessCounts = tvRipenessState = null;
        ivRipenessPhoto = null;
        shownImageB64 = null;
    }
}