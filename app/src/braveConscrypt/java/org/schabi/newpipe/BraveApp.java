package org.schabi.newpipe;

import android.app.Application;
import android.content.Context;
import android.os.Build;

import org.conscrypt.Conscrypt;
import org.schabi.newpipe.util.BraveTLSSocketFactory;

import java.security.Security;

public class BraveApp extends Application {

    private static Context appContext;

    @Override
    public void onCreate() {
        super.onCreate();
        Security.insertProviderAt(Conscrypt.newProvider(), 1);
        appContext = getApplicationContext();

        // Below Android 7.0 (API 24) there is no network security config,
        // so HttpsURLConnection based clients (ExoPlayer, Coil) would only
        // use the frozen system trust store. Point them at the bundled
        // TLS socket factory with our custom CAs instead.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) {
            BraveTLSSocketFactory.setAsDefault();
        }
    }

    public static Context getAppContext() {
        return appContext;
    }
}
