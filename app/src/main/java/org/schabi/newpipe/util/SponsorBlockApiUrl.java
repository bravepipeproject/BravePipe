package org.schabi.newpipe.util;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

public final class SponsorBlockApiUrl {
    private SponsorBlockApiUrl() {
    }

    @NonNull
    public static String normalize(@Nullable final String raw, @NonNull final String fallback) {
        String value = raw == null ? "" : raw.trim();
        if (value.isEmpty()) {
            value = fallback.trim();
        }

        while (value.endsWith("/")) {
            value = value.substring(0, value.length() - 1);
        }
        if (!value.endsWith("/api")) {
            value += "/api";
        }
        return value + "/";
    }

    @NonNull
    public static String requestUrl(@NonNull final String normalizedBase,
                                    @NonNull final String params) {
        return normalizedBase + params;
    }
}
