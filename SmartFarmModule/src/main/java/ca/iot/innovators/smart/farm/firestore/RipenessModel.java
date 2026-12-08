package ca.iot.innovators.smart.farm.firestore;

import java.util.List;
import java.util.Map;

/**
 * Latest camera ripeness check, written by the Pi to ripeness/{mac}.
 * fruits: [{stage, confidence, box}], counts: {unripe, half_ripe, ripe},
 * imageJpeg: base64 JPEG of the photo with boxes drawn on it.
 */
public class RipenessModel {
    private Long checkedAt;
    private String status;
    private String crop;
    private List<Map<String, Object>> fruits;
    private Map<String, Long> counts;
    private String imageJpeg;
    private String modelVersion;
    private Long ripeEvents;

    public RipenessModel() {}

    public Long getCheckedAt() { return checkedAt; }
    public void setCheckedAt(Long checkedAt) { this.checkedAt = checkedAt; }

    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }

    public String getCrop() { return crop; }
    public void setCrop(String crop) { this.crop = crop; }

    public List<Map<String, Object>> getFruits() { return fruits; }
    public void setFruits(List<Map<String, Object>> fruits) { this.fruits = fruits; }

    public Map<String, Long> getCounts() { return counts; }
    public void setCounts(Map<String, Long> counts) { this.counts = counts; }

    public String getImageJpeg() { return imageJpeg; }
    public void setImageJpeg(String imageJpeg) { this.imageJpeg = imageJpeg; }

    public String getModelVersion() { return modelVersion; }
    public void setModelVersion(String modelVersion) { this.modelVersion = modelVersion; }

    public Long getRipeEvents() { return ripeEvents; }
    public void setRipeEvents(Long ripeEvents) { this.ripeEvents = ripeEvents; }
}
