package org.schabi.newpipe;

import android.content.Context;
import android.os.Build;

import org.conscrypt.Conscrypt;
import org.schabi.newpipe.settings.BraveVideoAudioSettingsBaseFragment;
import org.schabi.newpipe.util.BraveTLSSocketFactory;
import coil3.bravePipeLegacy.PicassoHelper;

import java.security.Security;

import androidx.multidex.MultiDexApplication;

public class BraveApp extends MultiDexApplication {
    private static Context appContext;

    @Override
    public void onCreate() {
        super.onCreate();
        Security.insertProviderAt(Conscrypt.newProvider(), 1);
        appContext = getApplicationContext();

        // enable TLS1.2/1.3 and our bundled CAs for older devices, to fix download
        // and play for media.ccc.de, rumble, soundcloud, peertube sources
        if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.N) {
            BraveTLSSocketFactory.setAsDefault();
        }

        PicassoHelper.init(appContext);
        PicassoHelper.setIndicatorsEnabled(MainActivity.DEBUG);

        makeConfigOptionsSuitableForFlavor();
    }

    /**
     * Get the application context.
     * <p>
     * In the {@link App} from main source set there is the static method {@link App#getInstance()}
     * from which many parts of the application get ApplicationContext. But as the class
     * {@link App} inherits from BraveApp and sets the app variable in {@link @App#onCreate()}
     * only after the {@link BraveApp#onCreate()} is called. Therefore {@link App#getInstance()}
     * has not yet an initialized return valule thus we need another way to get the
     * ApplicationContext
     *
     * @return the application context
     */
    public static Context getAppContext() {
        return appContext;
    }

    private void makeConfigOptionsSuitableForFlavor() {
        BraveVideoAudioSettingsBaseFragment.makeConfigOptionsSuitableForFlavor(getAppContext());
    }

}
