package org.schabi.newpipe.util;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class MuxCutApiUrlTest {
    @Test
    public void defaultUrlIsValidApiBase() {
        assertEquals("https://megacut-web.onrender.com/api/",
                MuxCutApiUrl.normalize(null));
        assertEquals("https://megacut-web.onrender.com/api/",
                MuxCutApiUrl.normalize("   "));
    }

    @Test
    public void normalizesAllSupportedVariants() {
        assertEquals("https://example.org/api/",
                MuxCutApiUrl.normalize("https://example.org"));
        assertEquals("https://example.org/api/",
                MuxCutApiUrl.normalize("https://example.org/"));
        assertEquals("https://example.org/api/",
                MuxCutApiUrl.normalize("https://example.org/api"));
        assertEquals("https://example.org/api/",
                MuxCutApiUrl.normalize("https://example.org/api/"));
    }
}
