package org.schabi.newpipe.download;

import android.os.Handler;
import android.os.Looper;

import org.schabi.newpipe.R;

import android.content.Context;
import android.view.MenuItem;
import android.view.View;

import org.schabi.newpipe.databinding.DownloadDialogBinding;
import org.schabi.newpipe.extractor.ServiceList;
import org.schabi.newpipe.extractor.stream.Stream;
import org.schabi.newpipe.extractor.stream.StreamInfo;
import org.schabi.newpipe.extractor.stream.VideoStream;
import org.schabi.newpipe.streams.io.StoredFileHelper;
import org.schabi.newpipe.util.MuxCutClient;
import org.schabi.newpipe.util.MuxCutMediaSource;
import org.schabi.newpipe.util.MuxCutSegment;
import org.schabi.newpipe.util.MuxCutSegmentSet;
import org.schabi.newpipe.util.SponsorBlockUtils;
import org.schabi.newpipe.util.VideoSegment;

import java.util.ArrayList;
import java.util.List;

import androidx.appcompat.widget.TooltipCompat;
import androidx.fragment.app.DialogFragment;
import io.reactivex.rxjava3.android.schedulers.AndroidSchedulers;
import io.reactivex.rxjava3.core.Single;
import io.reactivex.rxjava3.disposables.Disposable;
import io.reactivex.rxjava3.schedulers.Schedulers;
import us.shandian.giga.get.MissionRecoveryInfo;
import us.shandian.giga.service.DownloadManagerService;

import static org.schabi.newpipe.extractor.stream.DeliveryMethod.HLS;
import static org.schabi.newpipe.ktx.ViewUtils.animate;
import static org.schabi.newpipe.util.ListHelper.getStreamsOfSpecifiedDelivery;

public abstract class BraveDownloadDialog extends DialogFragment {

    private VideoSegment[] segments;
    protected VideoSegment[] muxCutSegments;

    private final Handler segmentFetchHandler = new Handler(Looper.getMainLooper());
    private DownloadDialogBinding segmentFetchBinding;
    private int segmentFetchLabelRes;
    private int segmentFetchDotCount;
    private boolean segmentFetchRunning;

    private final Runnable segmentFetchTicker = new Runnable() {
        @Override
        public void run() {
            if (!segmentFetchRunning || segmentFetchBinding == null
                    || !isAdded() || getContext() == null) {
                segmentFetchRunning = false;
                segmentFetchHandler.removeCallbacks(this);
                segmentFetchBinding = null;
                return;
            }

            segmentFetchDotCount = (segmentFetchDotCount + 1) % 3;
            final String dots = "...".substring(0, segmentFetchDotCount + 1);
            segmentFetchBinding.sponsorCutCheckbox.setText(
                    getString(
                            R.string.segment_fetching_with_dots,
                            getString(segmentFetchLabelRes),
                            dots));
            segmentFetchHandler.postDelayed(this, 400);
        }
    };

    private void startSegmentFetching(
            final DownloadDialogBinding dialogBinding,
            final int labelRes
    ) {
        segmentFetchBinding = dialogBinding;
        segmentFetchLabelRes = labelRes;
        segmentFetchRunning = true;
        segmentFetchDotCount = 0;

        dialogBinding.sponsorCutCheckbox.setVisibility(View.VISIBLE);
        dialogBinding.sponsorCutCheckbox.setEnabled(false);
        dialogBinding.sponsorCutCheckbox.setAlpha(0.5f);
        dialogBinding.sponsorCutCheckbox.setChecked(false);
        dialogBinding.sponsorCutCheckbox.setText(labelRes);
        segmentFetchHandler.postDelayed(segmentFetchTicker, 400);
    }

    private void stopSegmentFetching() {
        segmentFetchRunning = false;
        segmentFetchHandler.removeCallbacks(segmentFetchTicker);
        if (segmentFetchBinding != null) {
            segmentFetchBinding.sponsorCutCheckbox.setAlpha(1f);
        }
    }

    private Disposable youtubeVideoSegmentsDisposable;

    protected List<VideoStream> braveAddHlsStreams(
            final StreamInfo info,
            final List<VideoStream> videoStreams) {
        videoStreams.addAll(getStreamsOfSpecifiedDelivery(info.getVideoStreams(), HLS));

        return videoStreams;
    }

    protected boolean braveIsHlsStream(
            final Stream selectedStream) {
        return selectedStream.getDeliveryMethod() == HLS;
    }

    @Override
    public void onDestroyView() {
        if (youtubeVideoSegmentsDisposable != null) {
            youtubeVideoSegmentsDisposable.dispose();
            youtubeVideoSegmentsDisposable = null;
        }

        segmentFetchRunning = false;
        segmentFetchHandler.removeCallbacks(segmentFetchTicker);
        segmentFetchBinding = null;

        super.onDestroyView();
    }

    // SponsorBlock related methods
    protected void braveSponsorBlockCheckForYoutubeVideoSegments(
            final StreamInfo currentInfo,
            final MenuItem okButton,
            final DownloadDialogBinding dialogBinding
    ) {
        final boolean rumble = currentInfo.getUrl() != null
                && currentInfo.getUrl().contains("rumble.com");

        if (!rumble && currentInfo.getServiceId() != ServiceList.YouTube.getServiceId()) {
            return;
        }

        startSegmentFetching(
                dialogBinding,
                rumble
                        ? R.string.muxcut_fetching_segments
                        : R.string.sponsorblock_fetching_segments
        );
        showLoading(dialogBinding);
        okButton.setEnabled(false);

        youtubeVideoSegmentsDisposable = Single.fromCallable(
                        () -> rumble
                                ? fetchMuxCutSegments(currentInfo)
                                : fetchSponsorBlockSegments(currentInfo))
                .subscribeOn(Schedulers.io())
                .observeOn(AndroidSchedulers.mainThread())
                .subscribe(
                        result -> applySegmentResult(
                                currentInfo, okButton, dialogBinding, result),
                        ignored -> applySegmentError(
                                okButton, dialogBinding, rumble)
                );
    }

    private static final class SegmentFetchResult {
        final VideoSegment[] segments;
        final boolean muxCut;
        final boolean success;

        SegmentFetchResult(
                final VideoSegment[] segments,
                final boolean muxCut
        ) {
            this(segments, muxCut, true);
        }

        SegmentFetchResult(
                final VideoSegment[] segments,
                final boolean muxCut,
                final boolean success
        ) {
            this.segments = segments;
            this.muxCut = muxCut;
            this.success = success;
        }
    }

    private SegmentFetchResult fetchMuxCutSegments(final StreamInfo info) {
        try {
            final MuxCutClient client = new MuxCutClient();
            final MuxCutMediaSource source =
                    client.parseMediaSource(info.getUrl());
            if (source == null) {
                return new SegmentFetchResult(new VideoSegment[0], true);
            }

            final MuxCutSegmentSet segmentSet =
                    client.fetchBestSegmentSet(source, null, info.getId());
            if (segmentSet == null) {
                return new SegmentFetchResult(new VideoSegment[0], true);
            }

            final List<VideoSegment> converted = new ArrayList<>();
            for (final MuxCutSegment segment : segmentSet.getSegments()) {
                if (segment.getEndIsOpen()
                        || segment.getEnd() <= segment.getStart()) {
                    continue;
                }

                converted.add(new VideoSegment(
                        Math.round(segment.getStart() * 1000.0),
                        Math.round(segment.getEnd() * 1000.0),
                        segment.getCategory()));
            }

            return new SegmentFetchResult(
                    converted.toArray(new VideoSegment[0]), true);
        } catch (final Exception ignored) {
            return new SegmentFetchResult(new VideoSegment[0], true, false);
        }
    }

    private SegmentFetchResult fetchSponsorBlockSegments(final StreamInfo info) {
        try {
            final VideoSegment[] fetched = SponsorBlockUtils
                    .getYouTubeVideoSegments(getContext(), info);
            return new SegmentFetchResult(
                    fetched == null ? new VideoSegment[0] : fetched,
                    false);
        } catch (final Exception ignored) {
            return new SegmentFetchResult(new VideoSegment[0], false, false);
        }
    }

    private void applySegmentResult(
            final StreamInfo info,
            final MenuItem okButton,
            final DownloadDialogBinding dialogBinding,
            final SegmentFetchResult result
    ) {
        stopSegmentFetching();

        if (!result.success) {
            applySegmentError(okButton, dialogBinding, result.muxCut);
            return;
        }

        final boolean usable = result.segments.length > 0;
        final int count = result.segments.length;

        if (result.muxCut) {
            muxCutSegments = result.segments;

            final String reason = usable
                    ? getString(R.string.segments_found, count)
                    : getString(R.string.muxcut_zero_segments);

            dialogBinding.sponsorCutCheckbox.setText(
                    getString(
                            R.string.segment_cut_with_reason,
                            getString(R.string.muxcut_cut_segments),
                            reason));
            TooltipCompat.setTooltipText(
                    dialogBinding.sponsorCutCheckbox,
                    usable
                            ? getString(R.string.muxcut_found_segments, count)
                            : reason);
        } else {
            setVideoSegments(result.segments);
            updateSponsorCutCheckbox(dialogBinding, info, result.segments);

            dialogBinding.sponsorCutCheckbox.setText(
                    getString(
                            R.string.segment_cut_with_reason,
                            getString(R.string.sponsorblock_cut_segments),
                            getString(R.string.segments_found, count)));
            TooltipCompat.setTooltipText(
                    dialogBinding.sponsorCutCheckbox,
                    getString(R.string.sponsorblock_found_segments, count));
        }

        dialogBinding.sponsorCutCheckbox.setEnabled(usable);
        if (!usable) {
            dialogBinding.sponsorCutCheckbox.setChecked(false);
        }

        okButton.setEnabled(true);
        hideLoading(dialogBinding);
    }

    private void applySegmentError(
            final MenuItem okButton,
            final DownloadDialogBinding dialogBinding,
            final boolean muxCut
    ) {
        stopSegmentFetching();

        final String label = muxCut
                ? getString(R.string.muxcut_cut_segments)
                + "\n"
                + getString(R.string.muxcut_service_starting)
                : getString(R.string.sponsorblock_cut_segments)
                + "\n"
                + getString(R.string.sponsorblock_fetching_segments);

        dialogBinding.sponsorCutCheckbox.setText(label);
        dialogBinding.sponsorCutCheckbox.setEnabled(false);
        dialogBinding.sponsorCutCheckbox.setChecked(false);

        okButton.setEnabled(true);
        hideLoading(dialogBinding);
    }

    protected VideoSegment[] braveGetSponsorCutSegments() {
        return segments;
    }

    private void updateSponsorCutCheckbox(final DownloadDialogBinding dialogBinding,
                                          final StreamInfo info,
                                          final VideoSegment[] videoSegments) {
        final boolean youtube = info.getServiceId() == ServiceList.YouTube.getServiceId();
        final boolean rumble = info.getUrl() != null
                && info.getUrl().contains("rumble.com");
        final boolean usable = rumble || (youtube
                && videoSegments != null
                && videoSegments.length > 0);

        dialogBinding.sponsorCutCheckbox.setVisibility(
                youtube || rumble ? View.VISIBLE : View.GONE);
        dialogBinding.sponsorCutCheckbox.setEnabled(usable);
        if (!usable) {
            dialogBinding.sponsorCutCheckbox.setChecked(false);
        }
    }

    private void setVideoSegments(final VideoSegment[] seg) {
        this.segments = seg;
    }

    private void showLoading(final DownloadDialogBinding dialogBinding) {
        animate(dialogBinding.loadingProgressBar, true, 400);
    }

    private void hideLoading(final DownloadDialogBinding dialogBinding) {
        animate(dialogBinding.loadingProgressBar, false, 0);
    }

    protected void braveDownloadStartMissionWrapper(
            final Context context,
            final String[] urls,
            final StoredFileHelper storage,
            final char kind,
            final int threads,
            final StreamInfo streamInfo,
            final String psName,
            final String[] psArgs,
            final long nearLength,
            final ArrayList<MissionRecoveryInfo> recoveryInfo) {
        DownloadManagerService.startMission(context, urls, storage, kind, threads,
                streamInfo, psName, psArgs, nearLength, new ArrayList<>(recoveryInfo),
                this.segments);
    }
}
