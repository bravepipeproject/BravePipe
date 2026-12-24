package org.schabi.newpipe.util;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class SponsorBlockApiUrlTest {
    private static final String DEFAULT = "https://sponsor.ajay.app/api/";

    @Test
    public void defaultUrlIsNormalized() {
        assertEquals(DEFAULT, SponsorBlockApiUrl.normalize(null, DEFAULT));
        assertEquals(DEFAULT, SponsorBlockApiUrl.normalize("", DEFAULT));
        assertEquals(DEFAULT, SponsorBlockApiUrl.normalize("   ", DEFAULT));
    }

    @Test
    public void allHostVariantsBecomeApiBase() {
        assertEquals(DEFAULT, SponsorBlockApiUrl.normalize(
                "https://sponsor.ajay.app", DEFAULT));
        assertEquals(DEFAULT, SponsorBlockApiUrl.normalize(
                "https://sponsor.ajay.app/", DEFAULT));
        assertEquals(DEFAULT, SponsorBlockApiUrl.normalize(
                "https://sponsor.ajay.app/api", DEFAULT));
        assertEquals(DEFAULT, SponsorBlockApiUrl.normalize(
                "https://sponsor.ajay.app/api/", DEFAULT));
    }

    @Test
    public void requestUrlUsesApiBaseAndParams() {
        assertEquals("https://sponsor.ajay.app/api/skipSegments/abcd?categories=[]",
                SponsorBlockApiUrl.requestUrl(DEFAULT,
                        "skipSegments/abcd?categories=[]"));
    }
}
