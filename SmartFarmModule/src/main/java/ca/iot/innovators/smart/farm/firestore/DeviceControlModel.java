package ca.iot.innovators.smart.farm.firestore;

/**
 * Model class for sensor on/off settings (Color, Humidity, Temperature, Light).
 * Defaults to ON so documents without these fields behave as "all sensors on".
 */
public class DeviceControlModel {
    private boolean colorSensor = true;
    private boolean humiditySensor = true;
    private boolean temperatureSensor = true;
    private boolean lightSensor = true;

    // Auto watering, written by the app
    private boolean autoWatering = true;
    private int moistureThreshold = 30;
    private Long waterNowRequestedAt;

    // Auto watering, written by the Pi (read-only in the app)
    private Boolean pumpRunning;
    private Long lastWateredAt;
    private Double lastWaterSeconds;
    private String lastWaterReason;
    private Long waterNowHandledAt;
    private String wateringStatus;

    // Required no-argument constructor for Firestore
    public DeviceControlModel() {}

    public DeviceControlModel(boolean colorSensor, boolean humiditySensor,
                              boolean temperatureSensor, boolean lightSensor) {
        this.colorSensor = colorSensor;
        this.humiditySensor = humiditySensor;
        this.temperatureSensor = temperatureSensor;
        this.lightSensor = lightSensor;
    }

    public boolean isColorSensor() { return colorSensor; }
    public void setColorSensor(boolean colorSensor) { this.colorSensor = colorSensor; }

    public boolean isHumiditySensor() { return humiditySensor; }
    public void setHumiditySensor(boolean humiditySensor) { this.humiditySensor = humiditySensor; }

    public boolean isTemperatureSensor() { return temperatureSensor; }
    public void setTemperatureSensor(boolean temperatureSensor) { this.temperatureSensor = temperatureSensor; }

    public boolean isLightSensor() { return lightSensor; }
    public void setLightSensor(boolean lightSensor) { this.lightSensor = lightSensor; }

    public boolean isAutoWatering() { return autoWatering; }
    public void setAutoWatering(boolean autoWatering) { this.autoWatering = autoWatering; }

    public int getMoistureThreshold() { return moistureThreshold; }
    public void setMoistureThreshold(int moistureThreshold) { this.moistureThreshold = moistureThreshold; }

    public Long getWaterNowRequestedAt() { return waterNowRequestedAt; }
    public void setWaterNowRequestedAt(Long waterNowRequestedAt) { this.waterNowRequestedAt = waterNowRequestedAt; }

    public Boolean getPumpRunning() { return pumpRunning; }
    public void setPumpRunning(Boolean pumpRunning) { this.pumpRunning = pumpRunning; }

    public Long getLastWateredAt() { return lastWateredAt; }
    public void setLastWateredAt(Long lastWateredAt) { this.lastWateredAt = lastWateredAt; }

    public Double getLastWaterSeconds() { return lastWaterSeconds; }
    public void setLastWaterSeconds(Double lastWaterSeconds) { this.lastWaterSeconds = lastWaterSeconds; }

    public String getLastWaterReason() { return lastWaterReason; }
    public void setLastWaterReason(String lastWaterReason) { this.lastWaterReason = lastWaterReason; }

    public Long getWaterNowHandledAt() { return waterNowHandledAt; }
    public void setWaterNowHandledAt(Long waterNowHandledAt) { this.waterNowHandledAt = waterNowHandledAt; }

    public String getWateringStatus() { return wateringStatus; }
    public void setWateringStatus(String wateringStatus) { this.wateringStatus = wateringStatus; }
}