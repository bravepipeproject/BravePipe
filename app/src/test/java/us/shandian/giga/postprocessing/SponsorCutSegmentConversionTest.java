package us.shandian.giga.postprocessing;

import static org.junit.Assert.assertEquals;

import org.junit.Test;
import org.schabi.newpipe.util.VideoSegment;

import java.util.List;

public class SponsorCutSegmentConversionTest {
    @Test
    public void videoSegmentMillisecondsAreNotConvertedAgain() {
        final VideoSegment[] segments = {
                new VideoSegment(15000.0, 30000.0, "sponsor")
        };

        final List<SponsorCutPostprocessing.Interval> cuts =
                SponsorCutPostprocessing.fromVideoSegments(segments);

        assertEquals(1, cuts.size());
        assertEquals(15000L, (long) cuts.get(0).startMs);
        assertEquals(30000L, (long) cuts.get(0).endMs);
    }

    @Test
    public void muxCutSecondsConvertToMilliseconds() {
        final VideoSegment[] segments = {
                new VideoSegment(Math.round(131.0 * 1000.0),
                        Math.round(152.0 * 1000.0), "sponsor"),
                new VideoSegment(Math.round(641.0 * 1000.0),
                        Math.round(656.0 * 1000.0), "sponsor")
        };

        final List<SponsorCutPostprocessing.Interval> cuts =
                SponsorCutPostprocessing.fromVideoSegments(segments);

        assertEquals(131000L, (long) cuts.get(0).startMs);
        assertEquals(152000L, (long) cuts.get(0).endMs);
        assertEquals(641000L, (long) cuts.get(1).startMs);
        assertEquals(656000L, (long) cuts.get(1).endMs);
    }
}
