package org.schabi.newpipe.util;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

public final class MuxCutApiUrl {
    public static final String DEFAULT_API_URL = "https://megacut-web.onrender.com/api/";

    private MuxCutApiUrl() {
    }

    @NonNull
    public static String normalize(@Nullable final String rawValue) {
        String value = rawValue == null ? "" : rawValue.trim();
        if (value.isEmpty()) {
            value = DEFAULT_API_URL;
        }

        while (value.endsWith("/")) {
            value = value.substring(0, value.length() - 1);
        }

        if (value.endsWith("/api")) {
            return value + "/";
        }
        return value + "/api/";
    }
}
