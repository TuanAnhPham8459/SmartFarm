package ca.iot.innovators.smart.farm.ui;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.View;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.annotation.StringRes;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;

import com.google.android.material.button.MaterialButton;
import com.google.android.material.materialswitch.MaterialSwitch;
import com.google.android.material.slider.Slider;
import com.google.firebase.firestore.ListenerRegistration;

import ca.iot.innovators.smart.farm.R;
import ca.iot.innovators.smart.farm.camera.CameraCardView;
import ca.iot.innovators.smart.farm.camera.CameraFeedView;
import ca.iot.innovators.smart.farm.camera.CameraPrefs;
import ca.iot.innovators.smart.farm.camera.FullscreenCameraDialog;
import ca.iot.innovators.smart.farm.firestore.BaseFireStoreManager;
import ca.iot.innovators.smart.farm.firestore.DeviceControlModel;
import ca.iot.innovators.smart.farm.firestore.FireStoreService;
import ca.iot.innovators.smart.farm.watering.WateringText;

public class ControlPanel extends Fragment {

    private static final String TAG = "ControlPanel";

    // Firestore field names in device_controls/{mac}
    private static final String FIELD_COLOR = "colorSensor";
    private static final String FIELD_HUMIDITY = "humiditySensor";
    private static final String FIELD_TEMPERATURE = "temperatureSensor";
    private static final String FIELD_LIGHT = "lightSensor";
    private static final String FIELD_AUTO_WATERING = "autoWatering";
    private static final String FIELD_THRESHOLD = "moistureThreshold";
    private static final String FIELD_WATER_NOW = "waterNowRequestedAt";
    private static final int MIN_THRESHOLD = 10;
    private static final int MAX_THRESHOLD = 60;
    private static final long WATERING_REFRESH_MS = 60_000L;

    private MaterialSwitch switchColor;
    private MaterialSwitch switchHumidity;
    private MaterialSwitch switchTemperature;
    private MaterialSwitch switchLight;

    private TextView colorStatus;
    private TextView humidityStatus;
    private TextView temperatureStatus;
    private TextView lightStatus;

    private ListenerRegistration controlListener;

    private static final String STATE_CAMERA_OPEN = "camera_card_open";

    private CameraCardView cameraCard;
    private CameraFeedView cameraFeed;

    // Auto watering card
    private MaterialSwitch switchAutoWatering;
    private Slider sliderThreshold;
    private TextView tvThreshold;
    private TextView tvLastWatered;
    private TextView tvWateringStatus;
    private MaterialButton btnWaterNow;
    @Nullable private DeviceControlModel lastControls;
    private boolean controlsEnabled = true;
    private boolean sliderTouching = false;
    private final Handler wateringHandler = new Handler(Looper.getMainLooper());
    private final Runnable wateringRefresh = new Runnable() {
        @Override public void run() {
            refreshWateringTexts();
            wateringHandler.postDelayed(this, WATERING_REFRESH_MS);
        }
    };

    public ControlPanel() {
        super(R.layout.control_panel);
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        super.onViewCreated(view, savedInstanceState);
        initializeViews(view);
        if (savedInstanceState != null && cameraCard != null) {
            cameraCard.setExpanded(savedInstanceState.getBoolean(STATE_CAMERA_OPEN, false), false);
        }
        setupSwitches();
        setupWatering();
        startListeningToControls();
    }

    /** Called by MainActivity when the selected device changes. */
    public void refreshForNewDevice() {
        if (!isAdded() || colorStatus == null) return;

        // Reset UI labels
        String none = getString(R.string.sensor_value_none);
        colorStatus.setText(none);
        humidityStatus.setText(none);
        temperatureStatus.setText(none);
        lightStatus.setText(none);
        lastControls = null;
        refreshWateringTexts();

        // Restart listener
        startListeningToControls();
    }

    private void initializeViews(View view) {
        switchColor = view.findViewById(R.id.switchColorSensor);
        switchHumidity = view.findViewById(R.id.switchHumiditySensor);
        switchTemperature = view.findViewById(R.id.switchTemperatureSensor);
        switchLight = view.findViewById(R.id.switchLightSensor);

        colorStatus = view.findViewById(R.id.tvColorSensorStatus);
        humidityStatus = view.findViewById(R.id.tvHumiditySensorStatus);
        temperatureStatus = view.findViewById(R.id.tvTemperatureSensorStatus);
        lightStatus = view.findViewById(R.id.tvLightSensorStatus);

        switchAutoWatering = view.findViewById(R.id.switchAutoWatering);
        sliderThreshold = view.findViewById(R.id.sliderWateringThreshold);
        tvThreshold = view.findViewById(R.id.tvWateringThreshold);
        tvLastWatered = view.findViewById(R.id.tvLastWatered);
        tvWateringStatus = view.findViewById(R.id.tvWateringStatus);
        btnWaterNow = view.findViewById(R.id.btnWaterNow);

        // Camera card: closed by default; streams only while open.
        cameraCard = view.findViewById(R.id.cameraCardView);
        if (cameraCard != null) {
            cameraFeed = cameraCard.getFeed();
            cameraCard.setOnFeedClickListener(v -> openFullscreenCamera());
            cameraCard.setOnExpandedChangeListener(open -> {
                if (open) {
                    startCamera();
                    scrollCameraIntoView(view);
                } else {
                    stopCamera();
                }
            });
        }
        // The full-screen viewer reports back when it closes; resume the card then.
        getParentFragmentManager().setFragmentResultListener(
                FullscreenCameraDialog.TAG, getViewLifecycleOwner(), (key, result) -> startCamera());
    }

    @Override
    public void onResume() {
        super.onResume();
        if (!isHidden()) {
            startCamera();
            startWateringRefresh();
        }
    }

    @Override
    public void onPause() {
        stopCamera();
        stopWateringRefresh();
        super.onPause();
    }

    @Override
    public void onSaveInstanceState(@NonNull Bundle outState) {
        super.onSaveInstanceState(outState);
        if (cameraCard != null) outState.putBoolean(STATE_CAMERA_OPEN, cameraCard.isExpanded());
    }

    /** After opening, scroll so the whole card (header + video) is on screen. */
    private void scrollCameraIntoView(View root) {
        View card = root.findViewById(R.id.cameraCard);
        if (!(root instanceof android.widget.ScrollView) || card == null) return;
        android.widget.ScrollView scroll = (android.widget.ScrollView) root;
        scroll.post(() -> {
            View list = (View) card.getParent(); // the ScrollView's content
            int target = list.getTop() + card.getBottom() + list.getPaddingBottom()
                    - scroll.getHeight();
            if (target > scroll.getScrollY()) scroll.smoothScrollTo(0, target);
        });
    }

    private void openFullscreenCamera() {
        if (FullscreenCameraDialog.isOpen(getParentFragmentManager())) return;
        stopCamera();
        FullscreenCameraDialog.newInstance(CameraPrefs.getStreamUrl(requireContext()))
                .show(getParentFragmentManager(), FullscreenCameraDialog.TAG);
    }

    /**
     * Streams only while the camera card is open, Control Panel is on screen,
     * the app is in the foreground, and full screen is closed.
     */
    private void startCamera() {
        if (cameraFeed != null && cameraCard != null && cameraCard.isExpanded()
                && isResumed() && !isHidden()
                && !FullscreenCameraDialog.isOpen(getParentFragmentManager())) {
            cameraFeed.start(CameraPrefs.getStreamUrl(requireContext()));
        }
    }

    private void stopCamera() {
        if (cameraFeed != null) cameraFeed.stop();
    }

    private void startListeningToControls() {
        if (controlListener != null) {
            controlListener.remove();
            controlListener = null;
        }

        String deviceId = FireStoreService.getInstance().getSelectedDeviceId();
        if (deviceId == null) {
            Log.d(TAG, "No device selected for controls");
            setControlsEnabled(false);
            return;
        }

        setControlsEnabled(true);
        controlListener = FireStoreService.getInstance().getDeviceControlManager()
                .listenToControls(deviceId, new BaseFireStoreManager.FireStoreCallbackWthData<DeviceControlModel>() {
                    @Override
                    public void onSuccess(DeviceControlModel data) {
                        if (data != null && isAdded()) {
                            updateUIFromModel(data);
                        }
                    }

                    @Override
                    public void onFailure(String errorMessage) {
                        Log.e(TAG, "Error listening to controls: " + errorMessage);
                    }
                });
    }

    private void updateUIFromModel(DeviceControlModel data) {
        switchColor.setChecked(data.isColorSensor());
        switchHumidity.setChecked(data.isHumiditySensor());
        switchTemperature.setChecked(data.isTemperatureSensor());
        switchLight.setChecked(data.isLightSensor());

        setStatus(colorStatus, data.isColorSensor());
        setStatus(humidityStatus, data.isHumiditySensor());
        setStatus(temperatureStatus, data.isTemperatureSensor());
        setStatus(lightStatus, data.isLightSensor());

        updateWateringUI(data);
    }

    // ---------------- Auto watering card ----------------

    private void setupWatering() {
        if (switchAutoWatering == null) return;
        setThresholdLabel(30);
        refreshWateringTexts();

        switchAutoWatering.setOnClickListener(v -> {
            String deviceId = FireStoreService.getInstance().getSelectedDeviceId();
            if (deviceId == null) return;
            warnIfOffline();
            FireStoreService.getInstance().getDeviceControlManager()
                    .updateControlField(deviceId, FIELD_AUTO_WATERING, switchAutoWatering.isChecked());
        });

        sliderThreshold.addOnChangeListener((slider, value, fromUser) -> setThresholdLabel((int) value));
        sliderThreshold.addOnSliderTouchListener(new Slider.OnSliderTouchListener() {
            @Override public void onStartTrackingTouch(@NonNull Slider slider) {
                sliderTouching = true;
            }

            @Override public void onStopTrackingTouch(@NonNull Slider slider) {
                sliderTouching = false;
                String deviceId = FireStoreService.getInstance().getSelectedDeviceId();
                if (deviceId == null) return;
                warnIfOffline();
                FireStoreService.getInstance().getDeviceControlManager()
                        .updateControlValue(deviceId, FIELD_THRESHOLD, (int) slider.getValue());
            }
        });

        btnWaterNow.setOnClickListener(v -> {
            String deviceId = FireStoreService.getInstance().getSelectedDeviceId();
            if (deviceId == null) return;
            warnIfOffline();
            FireStoreService.getInstance().getDeviceControlManager()
                    .updateControlValue(deviceId, FIELD_WATER_NOW, System.currentTimeMillis());
            Toast.makeText(requireContext(), R.string.watering_sent, Toast.LENGTH_SHORT).show();
        });
    }

    private void updateWateringUI(DeviceControlModel data) {
        if (switchAutoWatering == null) return;
        lastControls = data;
        switchAutoWatering.setChecked(data.isAutoWatering());
        if (!sliderTouching) {
            int threshold = Math.max(MIN_THRESHOLD, Math.min(MAX_THRESHOLD, data.getMoistureThreshold()));
            sliderThreshold.setValue(threshold);
            setThresholdLabel(threshold);
        }
        refreshWateringTexts();
        updateWaterNowEnabled();
    }

    private void setThresholdLabel(int threshold) {
        if (tvThreshold != null) tvThreshold.setText(getString(R.string.watering_threshold, threshold));
    }

    private void refreshWateringTexts() {
        if (tvLastWatered == null || !isAdded()) return;
        DeviceControlModel c = lastControls;
        String last = WateringText.lastWatered(requireContext(),
                c != null ? c.getLastWateredAt() : null,
                c != null ? c.getLastWaterSeconds() : null,
                System.currentTimeMillis());
        tvLastWatered.setText(getString(R.string.watering_last, last));
        tvWateringStatus.setText(WateringText.statusText(c != null ? c.getWateringStatus() : null));
    }

    private void updateWaterNowEnabled() {
        if (btnWaterNow == null) return;
        boolean pumpRunning = lastControls != null && Boolean.TRUE.equals(lastControls.getPumpRunning());
        btnWaterNow.setEnabled(controlsEnabled && !pumpRunning);
    }

    private void startWateringRefresh() {
        wateringHandler.removeCallbacks(wateringRefresh);
        wateringHandler.postDelayed(wateringRefresh, WATERING_REFRESH_MS);
    }

    private void stopWateringRefresh() {
        wateringHandler.removeCallbacks(wateringRefresh);
    }

    private void warnIfOffline() {
        if (!isNetworkAvailable()) {
            Toast.makeText(requireContext(), R.string.sensor_offline_queued, Toast.LENGTH_SHORT).show();
        }
    }

    private void setStatus(TextView statusView, boolean on) {
        statusView.setText(on ? R.string.on : R.string.off);
        statusView.setTextColor(on
                ? ContextCompat.getColor(requireContext(), R.color.status_ok)
                : ContextCompat.getColor(requireContext(), android.R.color.darker_gray));
    }

    private void setControlsEnabled(boolean enabled) {
        if (switchColor == null) return;
        switchColor.setEnabled(enabled);
        switchHumidity.setEnabled(enabled);
        switchTemperature.setEnabled(enabled);
        switchLight.setEnabled(enabled);
        controlsEnabled = enabled;
        if (switchAutoWatering != null) {
            switchAutoWatering.setEnabled(enabled);
            sliderThreshold.setEnabled(enabled);
            updateWaterNowEnabled();
        }
    }

    private void setupSwitches() {
        bindSwitch(switchColor, colorStatus, FIELD_COLOR, R.string.sensor_color);
        bindSwitch(switchHumidity, humidityStatus, FIELD_HUMIDITY, R.string.sensor_humidity);
        bindSwitch(switchTemperature, temperatureStatus, FIELD_TEMPERATURE, R.string.sensor_temperature);
        bindSwitch(switchLight, lightStatus, FIELD_LIGHT, R.string.sensor_light);
    }

    private void bindSwitch(MaterialSwitch toggle, TextView statusView,
                            String field, @StringRes int nameRes) {
        toggle.setOnClickListener(v -> {
            String deviceId = FireStoreService.getInstance().getSelectedDeviceId();
            boolean isChecked = toggle.isChecked();

            if (deviceId != null) {
                if (!isNetworkAvailable()) {
                    Toast.makeText(requireContext(), R.string.sensor_offline_queued, Toast.LENGTH_SHORT).show();
                }
                FireStoreService.getInstance().getDeviceControlManager()
                        .updateControlField(deviceId, field, isChecked);
            }

            setStatus(statusView, isChecked);
            String name = getString(nameRes);
            Toast.makeText(requireContext(),
                    getString(isChecked ? R.string.sensor_toast_on : R.string.sensor_toast_off, name),
                    Toast.LENGTH_SHORT).show();
        });
    }

    @Override
    public void onHiddenChanged(boolean hidden) {
        super.onHiddenChanged(hidden);
        if (hidden) {
            stopCamera();
            stopWateringRefresh();
        } else {
            startCamera();
            refreshWateringTexts();
            if (isResumed()) startWateringRefresh();
        }
        if (!hidden) {
            // Re-sync with Firestore when fragment becomes visible
            startListeningToControls();
        } else {
            // Stop listening when hidden to save resources
            if (controlListener != null) {
                controlListener.remove();
            }
        }
    }

    @Override
    public void onDestroyView() {
        stopCamera();
        stopWateringRefresh();
        cameraFeed = null;
        cameraCard = null;
        switchAutoWatering = null;
        sliderThreshold = null;
        tvThreshold = tvLastWatered = tvWateringStatus = null;
        btnWaterNow = null;
        super.onDestroyView();
        if (controlListener != null) {
            controlListener.remove();
        }
    }

    private boolean isNetworkAvailable() {
        ConnectivityManager connectivityManager =
                (ConnectivityManager) requireContext().getSystemService(Context.CONNECTIVITY_SERVICE);
        if (connectivityManager != null) {
            android.net.Network network = connectivityManager.getActiveNetwork();
            if (network == null) return false;
            NetworkCapabilities capabilities = connectivityManager.getNetworkCapabilities(network);
            return capabilities != null
                    && capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET);
        }
        return false;
    }
}