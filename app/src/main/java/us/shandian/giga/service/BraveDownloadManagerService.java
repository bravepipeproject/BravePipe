package us.shandian.giga.service;

import android.app.Service;
import android.util.Log;

import us.shandian.giga.preprocessing.BraveHlsPreProcessor;
import us.shandian.giga.preprocessing.BravePreprocessing;
import us.shandian.giga.get.DownloadMission;

public abstract class BraveDownloadManagerService extends Service {

    protected static final String EXTRA_SEGMENTS = "DownloadManagerService.extra.segments";

    protected void braveLaunchHlsPreProcessor(
            final DownloadMission mission,
            final DownloadManager mManager) {
        final Thread prepareHlsDownload = new Thread(() -> { // own thread as we have network I/O
            final BravePreprocessing preProcessor = new BraveHlsPreProcessor();
            try {
                preProcessor.modifyMission(mission);
                mManager.startMission(mission);
            } catch (RuntimeException e) {
                Log.e("BraveDownloadManagerService", "HLS preprocessing failed", e);
                // notifyError(Exception) is package private in DownloadMission
                mission.notifyError(DownloadMission.ERROR_UNKNOWN_EXCEPTION, e);
            }
        });
        prepareHlsDownload.setName("PrepareHls");
        prepareHlsDownload.start();
    }

}
