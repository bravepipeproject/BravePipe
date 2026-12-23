package org.schabi.newpipe.util

import android.util.Log
import java.io.IOException
import java.net.URLDecoder
import java.net.URLEncoder
import java.util.Timer
import java.util.TimerTask
import java.util.concurrent.TimeUnit
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject

data class MuxCutMediaSource(
    val platform: String,
    val externalId: String,
    val canonicalUrl: String?,
    val identifierKind: String,
    val oEmbedExternalId: String? = null
)

data class MuxCutSegment(
    val category: String,
    val start: Double,
    val end: Double,
    val endIsOpen: Boolean
)

data class MuxCutSegmentSet(
    val id: String,
    val title: String?,
    val show: String?,
    val platform: String,
    val sourceUrl: String?,
    val variant: String?,
    val externalId: String?,
    val channelName: String?,
    val segments: List<MuxCutSegment>
)

data class MuxCutVariant(
    val id: String,
    val platform: String,
    val externalId: String,
    val variant: Int,
    val variantDescription: String?,
    val segmentCount: Int,
    val durationSeconds: Double?,
    val segmentedDurationSeconds: Double?,
    val status: String,
    val createdAt: String?
)

/**
 * Port of SponsorCut's MegaCutClient.
 *
 * URL parsing, request retries, Render cold-start handling, and response
 * normalization intentionally match the battle-tested reference client.
 */
class MuxCutClient(
    private val baseUrl: String = DEFAULT_API_URL
) {
    companion object {
        const val DEFAULT_API_URL = "https://megacut-web.onrender.com/api/"
    }

    private val client = OkHttpClient.Builder()
        .connectTimeout(30, TimeUnit.SECONDS)
        .readTimeout(180, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .callTimeout(240, TimeUnit.SECONDS)
        .build()

    private val tag = "MuxCutClient"

    fun parseMediaSource(rawInput: String): MuxCutMediaSource? {
        val input = rawInput.trim()
        if (input.isBlank()) return null

        val decoded = runCatching { URLDecoder.decode(input, "UTF-8") }
            .getOrDefault(input)

        val youtubePatterns = listOf(
            Regex("[?&]v=([a-zA-Z0-9_-]{11})"),
            Regex("youtu\\.be/([a-zA-Z0-9_-]{11})"),
            Regex("youtube\\.com/shorts/([a-zA-Z0-9_-]{11})"),
            Regex("youtube\\.com/live/([a-zA-Z0-9_-]{11})"),
            Regex("youtube\\.com/embed/([a-zA-Z0-9_-]{11})")
        )
        for (pattern in youtubePatterns) {
            pattern.find(decoded)?.let { match ->
                val id = match.groupValues[1]
                return MuxCutMediaSource(
                    platform = "youtube",
                    externalId = id,
                    canonicalUrl = "https://www.youtube.com/watch?v=$id",
                    identifierKind = "youtube"
                )
            }
        }

        if (decoded.length == 11 &&
            decoded.all { it.isLetterOrDigit() || it == '_' || it == '-' }
        ) {
            return MuxCutMediaSource(
                platform = "youtube",
                externalId = decoded,
                canonicalUrl = "https://www.youtube.com/watch?v=$decoded",
                identifierKind = "youtube"
            )
        }

        val spotifyUrl = Regex(
            "^(?:https?://)?open\\.spotify\\.com/episode/([A-Za-z0-9]+)(?:[?#/].*)?$",
            RegexOption.IGNORE_CASE
        )
        spotifyUrl.find(decoded)?.let { match ->
            val id = match.groupValues[1]
            return MuxCutMediaSource(
                platform = "spotify",
                externalId = id,
                canonicalUrl = "https://open.spotify.com/episode/$id",
                identifierKind = "episode"
            )
        }

        val rumblePage = Regex(
            "^(?:https?://)?(?:www\\.)?rumble\\.com/(v[A-Za-z0-9]+)(?:-([^/?#\\s]+?))?(?:\\.html)?(?:[?#/].*)?$",
            RegexOption.IGNORE_CASE
        )
        rumblePage.find(decoded)?.let { match ->
            val pageId = match.groupValues[1]
            val slug = match.groupValues[2]
            return MuxCutMediaSource(
                platform = "rumble",
                externalId = pageId,
                canonicalUrl = if (slug.isBlank()) {
                    "https://rumble.com/$pageId"
                } else {
                    "https://rumble.com/$pageId-$slug.html"
                },
                identifierKind = "rumble-page"
            )
        }

        val rumbleEmbed = Regex(
            "^(?:https?://)?(?:www\\.)?rumble\\.com/embed/(v[A-Za-z0-9]+)/?(?:[?#/].*)?$",
            RegexOption.IGNORE_CASE
        )
        rumbleEmbed.find(decoded)?.let { match ->
            return MuxCutMediaSource(
                platform = "rumble",
                externalId = match.groupValues[1],
                canonicalUrl = null,
                identifierKind = "rumble-embed"
            )
        }

        return MuxCutMediaSource(
            platform = "unknown",
            externalId = decoded,
            canonicalUrl = null,
            identifierKind = "generic-fallback"
        )
    }

    fun verifyOEmbed(
        source: MuxCutMediaSource,
        canonicalUrl: String? = source.canonicalUrl
    ): JSONObject? {
        if (source.platform != "rumble" && source.platform != "spotify") return null

        val url = canonicalUrl ?: return null
        val endpoint = when (source.platform) {
            "rumble" ->
                "https://rumble.com/api/Media/oembed.json?url=" +
                    URLEncoder.encode(url, "UTF-8")

            "spotify" ->
                "https://open.spotify.com/oembed?url=" +
                    URLEncoder.encode(url, "UTF-8")

            else -> return null
        }

        val request = Request.Builder().url(endpoint).build()
        client.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                Log.w(tag, "oEmbed failed: platform=${source.platform} code=${response.code}")
                return null
            }

            val body = response.body.string()
            return runCatching { JSONObject(body) }.getOrNull()
        }
    }

    private fun executeApiRequest(
        request: Request,
        label: String,
        maxAttempts: Int = 3,
        onWaiting: ((attempt: Int) -> Unit)? = null
    ): String? {
        val waitTimer = Timer("MuxCutColdStartWait", true)

        try {
            waitTimer.schedule(
                object : TimerTask() {
                    override fun run() {
                        onWaiting?.invoke(1)
                    }
                },
                5_000L
            )

            for (attempt in 1..maxAttempts) {
                try {
                    client.newCall(request).execute().use { response ->
                        if (response.isSuccessful) {
                            return response.body.string()
                        }

                        Log.w(tag, "$label failed: attempt=$attempt code=${response.code}")

                        if (response.code == 502 ||
                            response.code == 503 ||
                            response.code == 504
                        ) {
                            if (attempt < maxAttempts) {
                                Thread.sleep(5_000L)
                                continue
                            }
                        }

                        throw IOException(
                            "$label failed: HTTP ${response.code}"
                        )
                    }
                } catch (exception: IOException) {
                    Log.w(
                        tag,
                        "$label connection failed: attempt=$attempt error=${exception.message}"
                    )

                    if (attempt < maxAttempts) {
                        Thread.sleep(5_000L)
                    }
                }
            }

            Log.w(tag, "$label failed after $maxAttempts attempts")
            throw IOException("$label failed after $maxAttempts attempts")
        } finally {
            waitTimer.cancel()
        }
    }

    fun fetchMuxCutVariants(
        platform: String,
        externalId: String,
        onWaiting: ((attempt: Int) -> Unit)? = null
    ): List<MuxCutVariant> {
        val url = baseUrl.toHttpUrlOrNull()
            ?.newBuilder()
            ?.addPathSegment("segment-sets")
            ?.addPathSegment("variants")
            ?.addQueryParameter("platform", platform)
            ?.addQueryParameter("externalId", externalId)
            ?.build()
            ?: return emptyList()

        val request = Request.Builder().url(url).build()

        val body = executeApiRequest(
            request = request,
            label = "MuxCut variants lookup",
            onWaiting = onWaiting
        ) ?: return emptyList()

        val root = runCatching { JSONArray(body) }.getOrNull() ?: return emptyList()
        val variants = mutableListOf<MuxCutVariant>()

        for (i in 0 until root.length()) {
            val item = root.optJSONObject(i) ?: continue
            val id = item.optString("id")
            if (id.isBlank()) continue

            variants += MuxCutVariant(
                id = id,
                platform = item.optString("platform"),
                externalId = item.optString("externalId"),
                variant = item.optInt("variant", 1),
                variantDescription = item.optString("variantDescription").ifBlank { null },
                segmentCount = item.optInt("segmentCount", 0),
                durationSeconds = if (item.isNull("durationSeconds")) {
                    null
                } else {
                    item.optDouble("durationSeconds")
                },
                segmentedDurationSeconds = if (item.isNull("segmentedDurationSeconds")) {
                    null
                } else {
                    item.optDouble("segmentedDurationSeconds")
                },
                status = item.optString("status", "approved"),
                createdAt = item.optString("createdAt").ifBlank { null }
            )
        }

        return variants
    }

    fun fetchRecentSegmentSummaries(
        limit: Int = 20,
        offset: Int = 0,
        query: String? = null,
        platform: String? = null,
        variant: Int? = null,
        submittedFrom: String? = null,
        submittedTo: String? = null,
        onWaiting: ((attempt: Int) -> Unit)? = null
    ): JSONArray? {
        val urlBuilder = baseUrl.toHttpUrlOrNull()?.newBuilder() ?: return null

        urlBuilder.addPathSegment("segment-sets")
        urlBuilder.addQueryParameter("limit", limit.toString())
        urlBuilder.addQueryParameter("offset", offset.toString())

        val normalizedQuery = query?.trim().orEmpty()
        if (normalizedQuery.isNotEmpty()) {
            urlBuilder.addQueryParameter("q", normalizedQuery)
        }

        val normalizedPlatform = platform?.trim().orEmpty()
        if (normalizedPlatform.isNotEmpty()) {
            urlBuilder.addQueryParameter("platform", normalizedPlatform)
        }

        if (variant != null) {
            urlBuilder.addQueryParameter("variant", variant.toString())
        }

        val normalizedFrom = submittedFrom?.trim().orEmpty()
        if (normalizedFrom.isNotEmpty()) {
            urlBuilder.addQueryParameter("submittedFrom", normalizedFrom)
        }

        val normalizedTo = submittedTo?.trim().orEmpty()
        if (normalizedTo.isNotEmpty()) {
            urlBuilder.addQueryParameter("submittedTo", normalizedTo)
        }

        val request = Request.Builder().url(urlBuilder.build()).build()

        val body = executeApiRequest(
            request = request,
            label = "MuxCut recent summaries",
            onWaiting = onWaiting
        ) ?: return null

        return runCatching { JSONArray(body) }.getOrNull()
    }

    fun fetchSegmentSetDetail(
        id: String,
        onWaiting: ((attempt: Int) -> Unit)? = null
    ): MuxCutSegmentSet? {
        val url = baseUrl.toHttpUrlOrNull()
            ?.newBuilder()
            ?.addPathSegment("segment-sets")
            ?.addPathSegment(id)
            ?.build()
            ?: return null

        val request = Request.Builder().url(url).build()

        val body = executeApiRequest(
            request = request,
            label = "MuxCut detail",
            onWaiting = onWaiting
        ) ?: return null

        val root = runCatching { JSONObject(body) }.getOrNull() ?: return null
        return parseSegmentSet(root)
    }

    /**
     * Handles entries where MuxCut's stored externalId differs from the Rumble
     * page ID. Otherwise variants-by-externalId remains the primary lookup.
     */

    private fun normalizeSourceUrl(value: String): String = value.trim().trimEnd('/')

    private fun rumblePageId(value: String): String? = Regex("rumble\\.com/(v[A-Za-z0-9]+)", RegexOption.IGNORE_CASE)
        .find(value)
        ?.groupValues
        ?.get(1)

    private fun rumbleEmbedIdFromOEmbed(oembed: JSONObject?): String? {
        val html = oembed?.optString("html").orEmpty()
        if (html.isBlank()) return null

        return Regex("/embed/(v[A-Za-z0-9]+)", RegexOption.IGNORE_CASE)
            .find(html)
            ?.groupValues
            ?.get(1)
    }

    fun fetchSegmentSetBySourceUrl(
        sourceUrl: String,
        onWaiting: ((attempt: Int) -> Unit)? = null,
        expectedExternalId: String? = null
    ): MuxCutSegmentSet? {
        val url = baseUrl.toHttpUrlOrNull()
            ?.newBuilder()
            ?.addPathSegment("segment-sets")
            ?.addQueryParameter("platform", "rumble")
            ?.addQueryParameter("sourceUrl", sourceUrl)
            ?.build()
            ?: return null

        val request = Request.Builder().url(url).build()

        val body = executeApiRequest(
            request = request,
            label = "MuxCut sourceUrl lookup",
            onWaiting = onWaiting
        ) ?: return null

        val root = runCatching { JSONArray(body) }.getOrNull() ?: return null

        for (i in 0 until root.length()) {
            val item = root.optJSONObject(i) ?: continue

            if (item.optString("platform") != "rumble") continue
            if (item.optString("status", "approved") != "approved") continue
            if (item.optInt("variant", 1) != 1) continue
            val itemSourceUrl = item.optString("sourceUrl")
            val itemPageId = rumblePageId(itemSourceUrl)
            val requestedPageId = rumblePageId(sourceUrl)
            val itemExternalId = item.optString("externalId")

            val matchesPageId = itemPageId != null &&
                requestedPageId != null &&
                itemPageId.equals(requestedPageId, ignoreCase = true)
            val matchesExternalId = expectedExternalId != null &&
                itemExternalId.equals(expectedExternalId, ignoreCase = true)
            val normalizedSourceUrl = normalizeSourceUrl(sourceUrl)
            val normalizedItemUrl = normalizeSourceUrl(itemSourceUrl)

            val matchesUrl = normalizedItemUrl == normalizedSourceUrl
            val matchesPrefix = normalizedItemUrl.startsWith(
                normalizedSourceUrl,
                ignoreCase = true
            )

            if (!matchesPageId && !matchesExternalId &&
                !matchesUrl && !matchesPrefix
            ) {
                continue
            }

            val id = item.optString("id")
            if (id.isBlank()) continue

            return fetchSegmentSetDetail(id, onWaiting)
        }

        return null
    }

    private fun fetchSegmentSetByExternalId(
        externalId: String,
        onWaiting: ((attempt: Int) -> Unit)? = null
    ): MuxCutSegmentSet? {
        val variants = fetchMuxCutVariants(
            platform = "rumble",
            externalId = externalId,
            onWaiting = onWaiting
        )

        for (variant in variants) {
            if (variant.status != "approved") continue
            if (variant.variant != 1) continue

            fetchSegmentSetDetail(variant.id, onWaiting)?.let { return it }
        }

        return null
    }

    fun fetchBestSegmentSet(
        source: MuxCutMediaSource,
        onWaiting: ((attempt: Int) -> Unit)? = null,
        knownExternalId: String? = null
    ): MuxCutSegmentSet? {
        if (source.platform != "rumble") return null

        val canonicalUrl = source.canonicalUrl

        // Priority 1: oEmbed exposes Rumble's embedded media ID.
        val oembed = verifyOEmbed(source)
        val embedId = rumbleEmbedIdFromOEmbed(oembed)
        if (embedId != null) {
            fetchSegmentSetByExternalId(embedId, onWaiting)?.let { return it }
        }

        // Priority 2: exact lookup when a full slug URL is available.
        if (canonicalUrl != null) {
            val slug = canonicalUrl.substringAfter("rumble.com/", "")
            val hasSlug = slug.contains("-")

            if (hasSlug) {
                fetchSegmentSetBySourceUrl(
                    canonicalUrl,
                    onWaiting,
                    knownExternalId ?: source.externalId
                )?.let { return it }
            }
        }

        // Priority 3: partial page-ID search. The page ID is the shared prefix
        // of the full slug, so query it directly and verify sourceUrl matches.
        val pageId = canonicalUrl?.let(::rumblePageId) ?: source.externalId
        if (pageId.startsWith("v", ignoreCase = true)) {
            val summaries = fetchRecentSegmentSummaries(
                limit = 50,
                query = pageId,
                platform = "rumble",
                onWaiting = onWaiting
            )

            if (summaries != null) {
                for (i in 0 until summaries.length()) {
                    val item = summaries.optJSONObject(i) ?: continue
                    if (item.optString("platform") != "rumble") continue
                    if (item.optString("status", "approved") != "approved") continue
                    if (item.optInt("variant", 1) != 1) continue

                    val itemId = item.optString("id")
                    if (itemId.isBlank()) continue

                    val itemSourceUrl = item.optString("sourceUrl")
                    val itemPageId = rumblePageId(itemSourceUrl)

                    val matches = itemSourceUrl.contains(pageId, ignoreCase = true) ||
                        itemPageId.equals(pageId, ignoreCase = true)

                    if (!matches) continue

                    fetchSegmentSetDetail(itemId, onWaiting)?.let { return it }
                }
            }
        }

        return null
    }

    private fun parseSegmentSet(root: JSONObject): MuxCutSegmentSet? {
        val id = root.optString("id")
        if (id.isBlank()) return null

        val segmentsJson = root.optJSONArray("segments") ?: return null
        val segments = mutableListOf<MuxCutSegment>()

        for (i in 0 until segmentsJson.length()) {
            val segment = segmentsJson.optJSONObject(i) ?: continue

            val category = segment.optString("category")
                .ifBlank { "sponsor" }
                .lowercase()

            val start: Double
            val endValue: Any?

            val interval = segment.optJSONArray("segment")
            if (interval != null && interval.length() >= 2) {
                start = interval.optDouble(0, Double.NaN)
                endValue = interval.opt(1)
            } else {
                start = segment.optDouble("start", Double.NaN)
                endValue = segment.opt("end")
            }

            if (start.isNaN()) continue

            if (endValue == "end") {
                segments += MuxCutSegment(
                    category = category,
                    start = start,
                    end = start,
                    endIsOpen = true
                )
                continue
            }

            val end = when (endValue) {
                is Number -> endValue.toDouble()
                is String -> endValue.toDoubleOrNull() ?: continue
                else -> continue
            }

            if (end > start) {
                segments += MuxCutSegment(
                    category = category,
                    start = start,
                    end = end,
                    endIsOpen = false
                )
            }
        }

        return MuxCutSegmentSet(
            id = id,
            title = root.optString("title").ifBlank { null },
            show = root.optString("show").ifBlank { null },
            platform = root.optString("platform").ifBlank { "unknown" },
            sourceUrl = root.optString("sourceUrl").ifBlank { null },
            variant = root.optString("variant").ifBlank { null },
            externalId = root.optString("externalId").ifBlank { null },
            channelName = root.optString("channelName").ifBlank { null },
            segments = segments
        )
    }
}
