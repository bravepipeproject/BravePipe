package org.schabi.newpipe.util;

import okhttp3.OkHttpClient;

/**
 * No-op stand-in for the plain brave flavor, which ships without
 * Conscrypt and relies on the platform TLS stack. The real
 * implementation lives in the braveConscrypt flavor.
 */
public final class BraveOkHttpTlsHelper {

    private BraveOkHttpTlsHelper() {
    }

    public static OkHttpClient.Builder enableModernTLS(final OkHttpClient.Builder builder) {
        return builder;
    }
}
