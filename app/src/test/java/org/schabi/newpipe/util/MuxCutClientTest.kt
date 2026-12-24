package org.schabi.newpipe.util

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MuxCutClientTest {
    private val client = MuxCutClient()

    @Test
    fun canonicalizesRumblePageUrlAndUsesPageId() {
        val source = client.parseMediaSource(
            "https://rumble.com/v7jw8xq-obama-cranks-the-woke-engine-back-up-episode-428-121426-vince.html?e=abc"
        )

        assertEquals("rumble", source?.platform)
        assertEquals("v7jw8xq", source?.externalId)
        assertEquals(
            "https://rumble.com/v7jw8xq-obama-cranks-the-woke-engine-back-up-episode-428-121426-vince.html",
            source?.canonicalUrl
        )
        assertEquals("rumble-page", source?.identifierKind)
    }

    @Test
    fun keepsRumbleEmbedIdSeparateFromPageId() {
        val source = client.parseMediaSource("https://rumble.com/embed/v7hpw08/")

        assertEquals("rumble", source?.platform)
        assertEquals("v7hpw08", source?.externalId)
        assertNull(source?.canonicalUrl)
        assertEquals("rumble-embed", source?.identifierKind)
    }
}
