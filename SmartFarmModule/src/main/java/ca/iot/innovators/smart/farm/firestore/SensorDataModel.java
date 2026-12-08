package ca.iot.innovators.smart.farm.firestore;

/**
 * Model class for sensor data fetched from Firestore.
 * Matches the data structure from the Python simulator.
 * A value that is missing from the document (sensor turned off) reports has...() == false.
 */
public class SensorDataModel {
    private double temperature;
    private double humidity;
    private double light;
    private long timestamp;
    private String macAddress;
    private String deviceName; // Device name from Python script
    private int sequence;      // Sequence number from Python script

    // Fruit color (OPT4048 CIE chromaticity + brightness)
    private double cieX;
    private double cieY;
    private double colorLux;

    // Light source decided on the Pi (SUNLIGHT, ARTIFICIAL, MIXED, DARK, UNKNOWN; null if not sent)
    private String lightSource;
    private Double lightCct;      // Kelvin, null if unknown
    private Double flickerPct;    // %, null if not measured

    // STEMMA soil sensor (null if the reading has no soil data)
    private Double soilMoisturePct;   // 0-100 %, relative to the Pi's dry/wet calibration
    private Double soilTemperature;   // Celsius, chip temperature (about +/-2 C)
    private String soilStatus;        // DRY, OK, WET, UNKNOWN

    // RFID card / fruit detection
    private boolean rfidTagPresent;
    private String rfidUid;

    // Set to true only when Firestore actually provides the value
    private boolean temperaturePresent;
    private boolean humidityPresent;
    private boolean lightPresent;

    // Required no-argument constructor for Firestore serialization
    public SensorDataModel() {}

    public SensorDataModel(double temperature, double humidity, double light) {
        setTemperature(temperature);
        setHumidity(humidity);
        setLight(light);
        this.timestamp = System.currentTimeMillis();
    }

    public double getTemperature() { return temperature; }
    public void setTemperature(double temperature) {
        this.temperature = temperature;
        this.temperaturePresent = true;
    }

    public double getHumidity() { return humidity; }
    public void setHumidity(double humidity) {
        this.humidity = humidity;
        this.humidityPresent = true;
    }

    public double getLight() { return light; }
    public void setLight(double light) {
        this.light = light;
        this.lightPresent = true;
    }

    public boolean hasTemperature() { return temperaturePresent; }
    public boolean hasHumidity() { return humidityPresent; }
    public boolean hasLight() { return lightPresent; }

    public long getTimestamp() { return timestamp; }
    public void setTimestamp(long timestamp) { this.timestamp = timestamp; }

    public String getMacAddress() { return macAddress; }
    public void setMacAddress(String macAddress) { this.macAddress = macAddress; }

    public String getDeviceName() { return deviceName; }
    public void setDeviceName(String deviceName) { this.deviceName = deviceName; }

    public int getSequence() { return sequence; }
    public void setSequence(int sequence) { this.sequence = sequence; }

    public double getCieX() { return cieX; }
    public void setCieX(double cieX) { this.cieX = cieX; }

    public double getCieY() { return cieY; }
    public void setCieY(double cieY) { this.cieY = cieY; }

    public double getColorLux() { return colorLux; }
    public void setColorLux(double colorLux) { this.colorLux = colorLux; }

    public String getLightSource() { return lightSource; }
    public void setLightSource(String lightSource) { this.lightSource = lightSource; }

    public Double getLightCct() { return lightCct; }
    public void setLightCct(Double lightCct) { this.lightCct = lightCct; }

    public Double getFlickerPct() { return flickerPct; }
    public void setFlickerPct(Double flickerPct) { this.flickerPct = flickerPct; }

    public Double getSoilMoisturePct() { return soilMoisturePct; }
    public void setSoilMoisturePct(Double soilMoisturePct) { this.soilMoisturePct = soilMoisturePct; }

    public Double getSoilTemperature() { return soilTemperature; }
    public void setSoilTemperature(Double soilTemperature) { this.soilTemperature = soilTemperature; }

    public String getSoilStatus() { return soilStatus; }
    public void setSoilStatus(String soilStatus) { this.soilStatus = soilStatus; }

    public boolean isRfidTagPresent() { return rfidTagPresent; }
    public void setRfidTagPresent(boolean rfidTagPresent) { this.rfidTagPresent = rfidTagPresent; }

    public String getRfidUid() { return rfidUid; }
    public void setRfidUid(String rfidUid) { this.rfidUid = rfidUid; }
}