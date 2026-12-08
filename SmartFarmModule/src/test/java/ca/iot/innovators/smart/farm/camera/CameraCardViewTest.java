package ca.iot.innovators.smart.farm.camera;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import android.content.Context;
import android.view.View;

import androidx.appcompat.view.ContextThemeWrapper;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

import ca.iot.innovators.smart.farm.R;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 31)
public class CameraCardViewTest {

    private CameraCardView newCard() {
        Context themed = new ContextThemeWrapper(
                RuntimeEnvironment.getApplication(), R.style.Theme_SmartFarm);
        return new CameraCardView(themed);
    }

    @Test
    public void startsClosed_feedHidden() {
        CameraCardView card = newCard();
        assertFalse(card.isExpanded());
        assertEquals(View.GONE, card.findViewById(R.id.cameraBody).getVisibility());
        assertEquals("Camera live feed",
                ((android.widget.TextView) card.findViewById(R.id.cameraHeaderTitle)).getText().toString());
    }

    @Test
    public void headerClick_opensThenCloses_andReportsEachChange() {
        CameraCardView card = newCard();
        List<Boolean> changes = new ArrayList<>();
        card.setOnExpandedChangeListener(changes::add);

        card.findViewById(R.id.cameraHeader).performClick();
        assertTrue(card.isExpanded());
        assertEquals(View.VISIBLE, card.findViewById(R.id.cameraBody).getVisibility());
        assertEquals(180f, card.findViewById(R.id.cameraChevron).getRotation(), 0.01f);

        card.findViewById(R.id.cameraHeader).performClick();
        assertFalse(card.isExpanded());
        assertEquals(View.GONE, card.findViewById(R.id.cameraBody).getVisibility());
        assertEquals(0f, card.findViewById(R.id.cameraChevron).getRotation(), 0.01f);

        assertEquals(List.of(true, false), changes);
    }

    @Test
    public void setExpanded_sameState_doesNotNotify() {
        CameraCardView card = newCard();
        AtomicInteger calls = new AtomicInteger();
        card.setOnExpandedChangeListener(open -> calls.incrementAndGet());
        card.setExpanded(false, false);
        assertEquals(0, calls.get());
    }

    @Test
    public void setExpandedWithoutAnimation_showsBody() {
        CameraCardView card = newCard();
        card.setExpanded(true, false);
        assertTrue(card.isExpanded());
        assertEquals(View.VISIBLE, card.findViewById(R.id.cameraBody).getVisibility());
    }

    @Test
    public void feedClick_callsFeedClickListener() {
        CameraCardView card = newCard();
        AtomicInteger clicks = new AtomicInteger();
        card.setOnFeedClickListener(v -> clicks.incrementAndGet());
        card.setExpanded(true, false);
        card.getFeed().performClick();
        assertEquals(1, clicks.get());
    }
}
