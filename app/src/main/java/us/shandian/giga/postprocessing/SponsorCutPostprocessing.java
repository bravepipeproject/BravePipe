package us.shandian.giga.postprocessing;

import android.content.Context;
import android.content.ContentValues;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.MediaMetadataRetriever;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.system.Os;
import android.system.OsConstants;
import android.util.Log;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import com.arthenica.ffmpegkit.FFmpegKit;
import com.arthenica.ffmpegkit.FFmpegSession;
import com.arthenica.ffmpegkit.ReturnCode;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.schabi.newpipe.streams.io.SharpStream;
import org.schabi.newpipe.util.VideoSegment;

import java.io.BufferedWriter;
import java.io.File;
import java.io.FileWriter;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

import us.shandian.giga.get.DownloadMission;

/**
 * Removes a set of intervals from a completed download using ffmpeg stream copy.
 *
 * <p>This is a port of the PipePipe SponsorCut prototype. FFmpegKit performs the
 * stream-copy cuts and supports cancellation while a part is running.</p>
 */
public final class SponsorCutPostprocessing extends Postprocessing {
    private static final String TAG = "SponsorCutPostprocessing";
    private static final String PAYLOAD_VERSION = "sponsorcut-v1";
    private static final int MAX_PAYLOAD_BYTES = 8 * 1024;
    private static final int COPY_BUFFER_SIZE = 64 * 1024;
    private static final double MIN_DURATION_SECONDS = 0.1;
    private static final String WORK_DIRECTORY_PREFIX = "sponsorcut_";

    private final String videoId;
    private final String streamKind;
    private final List<Interval> intervals;
    private final Postprocessing delegate;

    private transient File workDirectory;
    private transient File temporalRoot;
    private transient boolean cancelRequested;
    private transient volatile boolean cutting;

    private static void logDebug(final String message) {
        if (org.schabi.newpipe.BuildConfig.DEBUG) {
            Log.i(TAG, message);
        }
    }

    public SponsorCutPostprocessing(@NonNull final String[] algorithmArgs) {
        super(false, false, ALGORITHM_SPONSOR_CUT);
        if (algorithmArgs.length < 2) {
            throw new IllegalArgumentException("SponsorCut arguments are incomplete");
        }

        final String delegateName = algorithmArgs[0];
        final String payload = algorithmArgs[1];
        final String[] delegateArgs = Arrays.copyOfRange(algorithmArgs, 2, algorithmArgs.length);
        delegate = delegateName.isEmpty()
                ? null
                : getAlgorithm(delegateName, delegateArgs, null);

        try {
            if (payload.getBytes(StandardCharsets.UTF_8).length > MAX_PAYLOAD_BYTES) {
                throw new IllegalArgumentException("SponsorBlock payload exceeds size limit");
            }
            final JSONObject object = new JSONObject(payload);
            if (object.optInt("version", -1) != 1
                    || !PAYLOAD_VERSION.equals(object.optString("marker"))) {
                throw new IllegalArgumentException("Unsupported SponsorCut payload version");
            }
            videoId = object.getString("video");
            streamKind = object.getString("kind");
            if (videoId.isEmpty() || videoId.length() > 256
                    || !Arrays.asList("audio", "video", "both").contains(streamKind)) {
                throw new IllegalArgumentException("Invalid SponsorCut payload metadata");
            }

            final JSONArray values = object.getJSONArray("segments");
            final ArrayList<Interval> decoded = new ArrayList<>(values.length());
            for (int i = 0; i < values.length(); i++) {
                final JSONArray pair = values.getJSONArray(i);
                final long start = pair.getLong(0);
                final long end = pair.getLong(1);
                if (start < 0 || end <= start) {
                    throw new IllegalArgumentException("Invalid SponsorBlock interval");
                }
                decoded.add(new Interval(start, end));
            }
            intervals = normalize(decoded);
            if (intervals.isEmpty()) {
                throw new IllegalArgumentException("SponsorBlock payload has no SKIP intervals");
            }
        } catch (JSONException e) {
            throw new IllegalArgumentException("Invalid SponsorCut payload", e);
        }

        if (delegate != null) {
            reserveSpace = delegate.reserveSpace;
        }
    }

    public static List<Interval> fromVideoSegments(@NonNull final VideoSegment[] segments) {
        final ArrayList<Interval> cuts = new ArrayList<>(segments.length);
        for (final VideoSegment segment : segments) {
            cuts.add(new Interval(
                    Math.max(0, (long) segment.startTime),
                    Math.max(0, (long) segment.endTime)));
        }
        return cuts;
    }

    public static String[] createArguments(@Nullable final String delegateName,
                                           final String[] delegateArgs,
                                           @NonNull final String videoId,
                                           @NonNull final String streamKind,
                                           @NonNull final List<Interval> inputIntervals) {
        if (videoId.isEmpty() || videoId.length() > 256
                || !Arrays.asList("audio", "video", "both").contains(streamKind)) {
            throw new IllegalArgumentException("Invalid SponsorCut payload metadata");
        }
        final JSONObject object = new JSONObject();
        final JSONArray segments = new JSONArray();
        try {
            for (Interval interval : normalize(inputIntervals)) {
                final JSONArray pair = new JSONArray();
                pair.put(interval.startMs);
                pair.put(interval.endMs);
                segments.put(pair);
            }
            object.put("version", 1);
            object.put("marker", PAYLOAD_VERSION);
            object.put("video", videoId);
            object.put("kind", streamKind);
            object.put("segments", segments);
        } catch (JSONException e) {
            throw new IllegalArgumentException("Could not encode SponsorCut payload", e);
        }

        final String payload = object.toString();
        if (payload.getBytes(StandardCharsets.UTF_8).length > MAX_PAYLOAD_BYTES) {
            throw new IllegalArgumentException("SponsorBlock payload exceeds size limit");
        }

        final String[] tail = delegateArgs == null ? new String[0] : delegateArgs;
        final String[] result = new String[2 + tail.length];
        result[0] = delegateName == null ? "" : delegateName;
        result[1] = payload;
        System.arraycopy(tail, 0, result, 2, tail.length);
        return result;
    }

    public static boolean canEncodePayload(@NonNull final String videoId,
                                           @NonNull final String streamKind,
                                           @NonNull final List<Interval> intervals) {
        try {
            createArguments(null, null, videoId, streamKind, intervals);
            return true;
        } catch (IllegalArgumentException e) {
            return false;
        }
    }

    public static boolean isPreflightCompatible(@NonNull final String extension,
                                                @NonNull final String streamKind,
                                                final String videoCodec,
                                                final String audioCodec) {
        final String ext = extension.toLowerCase(Locale.ROOT);
        final String video = normalizeCodec(videoCodec);
        final String audio = normalizeCodec(audioCodec);

        if ("audio".equals(streamKind)) {
            if ("mp4".equals(ext) || "m4a".equals(ext)) {
                return "aac".equals(audio);
            }
            if ("mp3".equals(ext)) {
                return "mp3".equals(audio);
            }
            if ("ogg".equals(ext) || "opus".equals(ext)) {
                return "opus".equals(audio) || "vorbis".equals(audio);
            }
            return "webm".equals(ext) && ("opus".equals(audio) || "vorbis".equals(audio));
        }

        if ("mp4".equals(ext)) {
            return "h264".equals(video)
                    && (!"both".equals(streamKind)
                        || audio == null
                        || audio.isEmpty()
                        || "aac".equals(audio));
        }
        if ("webm".equals(ext)) {
            return isWebmVideo(video)
                    && (!"both".equals(streamKind)
                        || audio == null
                        || audio.isEmpty()
                        || isWebmAudio(audio));
        }
        return false;
    }

    public boolean isCutting() {
        return cutting;
    }

    public boolean hasHlsDelegate() {
        return delegate instanceof BraveFromHlsRemuxer;
    }

    @Override
    int process(final SharpStream out, final SharpStream... sources) {
        throw new UnsupportedOperationException("SponsorCut uses its staged-file pipeline");
    }

    @Override
    public void setTemporalDir(@NonNull final File directory) {
        super.setTemporalDir(directory);
        if (delegate != null) {
            delegate.setTemporalDir(directory);
        }
        temporalRoot = directory;
        workDirectory = new File(directory, WORK_DIRECTORY_PREFIX + UUID.randomUUID());
    }

    @Override
    public void cleanupTemporalDir() {
        cleanupWorkDirectory();
        super.cleanupTemporalDir();
        if (delegate != null) {
            delegate.cleanupTemporalDir();
        }
    }

    public void cancel() {
        FFmpegKit.cancel();
        cancelRequested = true;
    }

    @Override
    public void run(final DownloadMission mission) throws IOException {
        if (delegate != null) {
            runDelegate(mission);
        }
        cancelRequested = false;
        final Context context = requireContext(mission);
        final File internalCache = context.getCacheDir();
        if (workDirectory == null
                || !workDirectory.getAbsolutePath()
                .startsWith(internalCache.getAbsolutePath() + File.separator)) {
            setTemporalDir(internalCache);
        }

        File input = null;
        try {
            initializeWorkDirectory();
            checkCancelled();

            final String extension = getExtension(mission.storage.getName());
            input = new File(workDirectory, "original." + extension);
            final File staged = new File(workDirectory, "cleaned." + extension);

            cutting = true;
            copyStorageToFile(mission, input);
            logDebug("Staged original: " + input.length() + " bytes");

            writeValidationReport(context,
                    "SponsorCut postprocessing started"
                            + "\nrumble=" + isRumbleMission(mission)
                            + "\nurls=" + java.util.Arrays.toString(mission.urls));
            final RawMediaInfo sourceInfo = probe(input, extension);
            validateSource(sourceInfo, extension);

            final List<Interval> cuts = clampIntervals(sourceInfo.durationSeconds);
            final List<Interval> retained = retainedIntervals(cuts, sourceInfo.durationSeconds);
            final long removedMillis = cuts.stream()
                    .mapToLong(interval -> interval.endMs - interval.startMs)
                    .sum();
            final double removedSeconds = removedMillis / 1000.0;
            writeValidationReport(context,
                    "SponsorCut decisions"
                            + "\nrumble=" + isRumbleMission(mission)
                            + "\ncuts=" + cuts.size()
                            + "\nremovedSeconds=" + removedSeconds
                            + "\nintervals=" + formatIntervals(cuts)
                            + "\nretained=" + retained.size()
                            + "\nurls=" + java.util.Arrays.toString(mission.urls));

            if (retained.isEmpty()) {
                throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_VALIDATION,
                        "SponsorBlock intervals remove the complete media duration");
            }

            runCut(mission, input, staged, retained);
            checkCancelled();

            final RawMediaInfo outputInfo = probe(staged, extension);
            try {
                validateOutput(outputInfo, sourceInfo, retained, sourceInfo.durationSeconds,
                        extension, streamKind);
            } catch (SponsorCutException validationError) {
                mission.sponsorCutFailed = true;
                Log.w(TAG, validationError.getMessage(), validationError);

                final File report = writeValidationReport(
                        context,
                        validationError.getMessage()
                );

                showUserMessage(context,
                        "SponsorCut failed. Details saved to: " + report.getAbsolutePath());
                mission.length = mission.storage.length();
                mission.done = mission.length;
                return;
            }

            logDebug("Validation passed: outDuration=" + outputInfo.durationSeconds
                    + ", sourceDuration=" + sourceInfo.durationSeconds
                    + ", expected=" + (retained.stream()
                    .mapToDouble(interval -> interval.endMs - interval.startMs).sum() / 1000.0)
                    + ", retained=" + retained.size()
                    + ", stagedBytes=" + staged.length()
                    + ", storageBytes=" + mission.storage.length());


            copyFileToStorage(mission, staged, true);
            mission.length = mission.storage.length();
            logDebug("Copied cleaned media: storageBytes=" + mission.storage.length());
            showUserMessage(context, context.getString(
                    org.schabi.newpipe.R.string.sponsor_cut_removed_duration,
                    formatHms(removedMillis)));
            mission.done = mission.length;
        } catch (IOException e) {
            if (cancelRequested) {
                throw cancelled(e);
            }
            if (e instanceof SponsorCutException) {
                writeValidationReport(context, e.getMessage());
                throw e;
            }
            if (input != null && input.isFile() && input.length() > 0) {
                try {
                    copyFileToStorage(mission, input);
                } catch (IOException restoreError) {
                    e.addSuppressed(restoreError);
                    throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_RESTORE,
                            "SponsorCut failed and the original could not be restored", e);
                }
            }
            throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_FFMPEG,
                    "Fast stream-copy cutting failed", e);
        } finally {
            cutting = false;
            cleanupWorkDirectory();
        }
    }

    private void runCut(final DownloadMission mission, final File input, final File staged,
                        final List<Interval> retained) throws IOException {
        final ArrayList<File> parts = new ArrayList<>(retained.size());
        for (int i = 0; i < retained.size(); i++) {
            checkCancelled();
            final Interval range = retained.get(i);
            final File part = new File(workDirectory,
                    String.format(Locale.ROOT, "part-%04d.%s", i,
                            getExtension(staged.getName())));
            // Slow seek is intentionally unwired for Rumble; fast seek is used.
            final List<String> command = buildPartCommand(range, input.getAbsolutePath(),
                    part.getAbsolutePath(), streamKind, false);
            execute(mission, command, (double) (i + 1) / retained.size());
            if (!part.isFile() || part.length() == 0) {
                throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_FFMPEG,
                        "FFmpeg produced an empty cut segment");
            }
            parts.add(part);
        }

        checkCancelled();
        final File concatList = new File(workDirectory, "concat.txt");
        try (BufferedWriter writer = new BufferedWriter(new OutputStreamWriter(
                new FileOutputStream(concatList), StandardCharsets.UTF_8))) {
            for (File part : parts) {
                writer.write("file '" + part.getAbsolutePath().replace("'", "'\\''") + "'");
                writer.newLine();
            }
        }

        final List<String> concatCommand = new ArrayList<>(Arrays.asList(
                "-hide_banner", "-loglevel", "error", "-y",
                "-f", "concat", "-safe", "0", "-i", concatList.getAbsolutePath()));
        addMaps(concatCommand);
        concatCommand.addAll(Arrays.asList("-c", "copy", "-avoid_negative_ts", "make_zero",
                staged.getAbsolutePath()));
        execute(mission, concatCommand, 1.0);
    }

    static List<String> buildPartCommand(final Interval range, final String inputPath,
                                         final String outputPath, final String streamKind) {
        return buildPartCommand(range, inputPath, outputPath, streamKind,
                inputPath.toLowerCase(Locale.ROOT).endsWith(".ts"));
    }

    static List<String> buildPartCommand(final Interval range, final String inputPath,
                                         final String outputPath, final String streamKind,
                                         final boolean slowSeek) {
        final ArrayList<String> command = new ArrayList<>(Arrays.asList(
                "-hide_banner", "-loglevel", "error", "-y"));

        if (slowSeek) {
            command.addAll(Arrays.asList(
                    "-i", inputPath,
                    "-ss", seconds(range.startMs),
                    "-t", seconds(range.endMs - range.startMs)));
        } else {
            command.addAll(Arrays.asList(
                    "-ss", seconds(range.startMs),
                    "-i", inputPath,
                    "-t", seconds(range.endMs - range.startMs)));
        }

        if ("video".equals(streamKind) || "both".equals(streamKind)) {
            command.addAll(Arrays.asList("-map", "0:v:0"));
        }
        if ("audio".equals(streamKind) || "both".equals(streamKind)) {
            command.addAll(Arrays.asList("-map", "0:a:0"));
        }
        command.addAll(Arrays.asList("-c", "copy", "-avoid_negative_ts", "make_zero",
                outputPath));
        return command;
    }

    private static boolean isRumbleMission(final DownloadMission mission) {
        if (mission.urls == null) {
            return false;
        }
        for (String url : mission.urls) {
            if (url != null) {
                final String lower = url.toLowerCase(Locale.ROOT);
                if (lower.contains("rumble.com") || lower.contains("rumble.cloud")) {
                    return true;
                }
            }
        }
        return false;
    }

    private void execute(final DownloadMission mission, final List<String> command,
                         final double progressEnd) throws IOException {
        checkCancelled();
        final long expectedBytes = Math.max(1, mission.storage.length());

        final FFmpegSession session = FFmpegKit.executeWithArguments(
                command.toArray(new String[0]));
        final ReturnCode returnCode = session.getReturnCode();

        if (ReturnCode.isCancel(returnCode) || cancelRequested) {
            throw cancelled(null);
        }
        if (!ReturnCode.isSuccess(returnCode)) {
            requireSuccessfulFfmpeg(false, ffmpegFailureDetails(session, returnCode));
        }

        mission.done = (long) (expectedBytes * Math.min(1.0, Math.max(0.0, progressEnd)));
        checkCancelled();
    }

    private static String ffmpegFailureDetails(final FFmpegSession session,
                                               @Nullable final ReturnCode returnCode) {
        final int value = returnCode == null ? -1 : returnCode.getValue();
        String output = session.getOutput();
        if (output == null) {
            output = "";
        }
        output = output.trim();
        if (output.length() > 1200) {
            output = output.substring(output.length() - 1200);
        }
        return "exit code " + value + (output.isEmpty() ? "" : ": " + output);
    }

    private void addMaps(final List<String> command) {
        if ("video".equals(streamKind) || "both".equals(streamKind)) {
            command.addAll(Arrays.asList("-map", "0:v:0"));
        }
        if ("audio".equals(streamKind) || "both".equals(streamKind)) {
            command.addAll(Arrays.asList("-map", "0:a:0"));
        }
    }

    private RawMediaInfo probe(final File file, final String extension) throws IOException {
        if (!file.isFile() || file.length() == 0) {
            throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_VALIDATION,
                    "Media file is missing or empty");
        }

        final ArrayList<String> videoCodecs = new ArrayList<>();
        final ArrayList<String> audioCodecs = new ArrayList<>();
        final MediaExtractor extractor = new MediaExtractor();
        try {
            extractor.setDataSource(file.getAbsolutePath());
            for (int i = 0; i < extractor.getTrackCount(); i++) {
                final MediaFormat format = extractor.getTrackFormat(i);
                final String mime = format.getString(MediaFormat.KEY_MIME);
                if (mime == null) {
                    continue;
                }
                if (mime.startsWith("video/")) {
                    videoCodecs.add(normalizeCodec(mime));
                } else if (mime.startsWith("audio/")) {
                    audioCodecs.add(normalizeCodec(mime));
                }
            }
        } finally {
            extractor.release();
        }

        final MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        final double duration;
        try {
            retriever.setDataSource(file.getAbsolutePath());
            final String value = retriever.extractMetadata(
                    MediaMetadataRetriever.METADATA_KEY_DURATION);
            duration = value == null ? Double.NaN : Double.parseDouble(value) / 1000.0;
        } catch (RuntimeException e) {
            throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_INCOMPATIBLE,
                    "Could not probe media duration", e);
        } finally {
            retriever.release();
        }

        return new RawMediaInfo(extension, duration, videoCodecs, audioCodecs);
    }

    private void validateSource(final RawMediaInfo info, final String extension)
            throws SponsorCutException {
        if (!Double.isFinite(info.durationSeconds) || info.durationSeconds <= MIN_DURATION_SECONDS) {
            throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_VALIDATION,
                    "Source media duration is invalid");
        }
        final String video = firstExpectedCodec(info.videoCodecs, "video");
        final String audio = firstExpectedCodec(info.audioCodecs, "audio");
        if (!isPreflightCompatible(extension, streamKind, video, audio)
                || !hasExpectedStreams(info, streamKind)) {
            throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_INCOMPATIBLE,
                    "Selected media format is not supported by Fast cutting");
        }
    }

    static void validateOutput(final RawMediaInfo output, final RawMediaInfo source,
                               final List<Interval> retained, final double sourceDuration,
                               final String extension, final String streamKind)
            throws SponsorCutException {
        final double expectedDuration = retained.stream()
                .mapToDouble(interval -> interval.endMs - interval.startMs).sum() / 1000.0;
        final double tolerance = Math.max(3.0, expectedDuration * 0.12);
        if (!Double.isFinite(output.durationSeconds)
                || output.durationSeconds <= MIN_DURATION_SECONDS
                || Math.abs(output.durationSeconds - expectedDuration) > tolerance
                || !hasExpectedStreams(output, streamKind)
                || !expectedCodecs(output, streamKind).equals(expectedCodecs(source, streamKind))
                || (sourceDuration - expectedDuration > 1.0
                && output.durationSeconds >= sourceDuration - 0.5)) {
            throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_VALIDATION,
                    "Cleaned media failed validation"
                            + " [outDuration=" + output.durationSeconds
                            + ", expected=" + expectedDuration
                            + ", sourceDuration=" + sourceDuration
                            + ", outVideo=" + output.videoCodecs
                            + ", srcVideo=" + source.videoCodecs
                            + ", outAudio=" + output.audioCodecs
                            + ", srcAudio=" + source.audioCodecs
                            + ", kind=" + streamKind + "]");
        }
    }

    private static boolean hasExpectedStreams(final RawMediaInfo info,
                                              final String streamKind) {
        final boolean hasVideo = !info.videoCodecs.isEmpty();
        final boolean hasAudio = !info.audioCodecs.isEmpty();
        return (!("video".equals(streamKind) || "both".equals(streamKind)) || hasVideo)
                && (!("audio".equals(streamKind) || "both".equals(streamKind)) || hasAudio);
    }

    private String firstExpectedCodec(final List<String> codecs, final String type) {
        final boolean expected = "video".equals(type)
                ? "video".equals(streamKind) || "both".equals(streamKind)
                : "audio".equals(streamKind) || "both".equals(streamKind);
        return expected && !codecs.isEmpty() ? codecs.get(0) : null;
    }

    private static List<String> expectedCodecs(final RawMediaInfo info,
                                               final String streamKind) {
        final ArrayList<String> expected = new ArrayList<>(2);
        if ("video".equals(streamKind) || "both".equals(streamKind)) {
            expected.add(info.videoCodecs.isEmpty() ? "" : info.videoCodecs.get(0));
        }
        if ("audio".equals(streamKind) || "both".equals(streamKind)) {
            expected.add(info.audioCodecs.isEmpty() ? "" : info.audioCodecs.get(0));
        }
        return expected;
    }

    private List<Interval> clampIntervals(final double durationSeconds) {
        final long durationMs = (long) (durationSeconds * 1000.0);
        final ArrayList<Interval> clamped = new ArrayList<>();
        for (Interval interval : intervals) {
            final long start = Math.min(durationMs, interval.startMs);
            final long end = Math.min(durationMs, interval.endMs);
            if (end > start) {
                clamped.add(new Interval(start, end));
            }
        }
        return normalize(clamped);
    }

    static List<Interval> retainedIntervals(final List<Interval> cuts,
                                            final double durationSeconds) {
        final long durationMs = (long) (durationSeconds * 1000.0);
        final ArrayList<Interval> retained = new ArrayList<>();
        long cursor = 0;
        for (Interval interval : cuts) {
            if (interval.startMs > cursor) {
                retained.add(new Interval(cursor, interval.startMs));
            }
            cursor = Math.max(cursor, interval.endMs);
        }
        if (durationMs > cursor) {
            retained.add(new Interval(cursor, durationMs));
        }
        return retained;
    }

    static List<Interval> normalize(final List<Interval> input) {
        final ArrayList<Interval> sorted = new ArrayList<>();
        for (Interval interval : input) {
            if (interval != null && interval.startMs >= 0 && interval.endMs > interval.startMs) {
                sorted.add(interval);
            }
        }
        sorted.sort(Comparator.comparingLong(interval -> interval.startMs));
        final ArrayList<Interval> result = new ArrayList<>();
        for (Interval interval : sorted) {
            if (!result.isEmpty() && interval.startMs <= result.get(result.size() - 1).endMs) {
                final Interval previous = result.remove(result.size() - 1);
                result.add(new Interval(previous.startMs, Math.max(previous.endMs, interval.endMs)));
            } else {
                result.add(interval);
            }
        }
        return result;
    }

    private void copyStorageToFile(final DownloadMission mission, final File target)
            throws IOException {
        if (isSymlink(target) || isSymlink(workDirectory)
                || !workDirectory.getCanonicalFile().getParentFile()
                .equals(temporalRoot.getCanonicalFile())) {
            throw new IOException("SponsorCut staging path is not a safe owned path");
        }
        try (SharpStream input = mission.storage.getStream();
             FileOutputStream output = new FileOutputStream(target)) {
            input.rewind();
            final byte[] buffer = new byte[COPY_BUFFER_SIZE];
            int read;
            while ((read = input.read(buffer)) != -1) {
                checkCancelled();
                output.write(buffer, 0, read);
            }
            output.getFD().sync();
        }
    }

    private void copyFileToStorage(final DownloadMission mission, final File source)
            throws IOException {
        copyFileToStorage(mission, source, false);
    }

    private void copyFileToStorage(final DownloadMission mission, final File source,
                                   final boolean cancellable) throws IOException {
        final Uri uri = mission.storage.getUri();
        final Context context = mission.storage.getContext();

        try (FileInputStream input = new FileInputStream(source)) {
            if (mission.storage.isDirect()) {
                final File directFile = new File(uri.getPath());
                try (FileOutputStream output = new FileOutputStream(directFile, false)) {
                    copyStream(input, output, cancellable);
                }
            } else {
                if (context == null) {
                    throw new IOException("SponsorCut storage context is unavailable");
                }
                try (OutputStream output = context.getContentResolver()
                        .openOutputStream(uri, "rwt")) {
                    if (output == null) {
                        throw new IOException("Could not open the destination for truncating write");
                    }
                    copyStream(input, output, cancellable);
                }
            }
        }
    }

    private void copyStream(final FileInputStream input, final OutputStream output,
                            final boolean cancellable) throws IOException {
        final byte[] buffer = new byte[COPY_BUFFER_SIZE];
        int read;
        while ((read = input.read(buffer)) != -1) {
            if (cancellable) {
                checkCancelled();
            }
            output.write(buffer, 0, read);
        }
        output.flush();
    }


    private static void showUserMessage(final Context context, final String message) {
        new Handler(Looper.getMainLooper()).post(
                () -> Toast.makeText(context, message, Toast.LENGTH_LONG).show());
    }

    private static Context requireContext(final DownloadMission mission) {
        final Context context = mission.storage.getContext();
        if (context == null) {
            throw new IllegalStateException("SponsorCut requires an application context");
        }
        return context;
    }

    private void checkCancelled() throws SponsorCutException {
        throwIfCancelled(cancelRequested || Thread.currentThread().isInterrupted());
    }

    static void throwIfCancelled(final boolean cancelled) throws SponsorCutException {
        if (cancelled) {
            throw cancelled(null);
        }
    }

    private void runDelegate(final DownloadMission mission) throws IOException {
        checkCancelled();
        delegate.run(mission);
        if (mission.errCode != DownloadMission.ERROR_NOTHING) {
            throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_DELEGATE,
                    "The required muxing or demuxing step failed");
        }
        checkCancelled();
    }

    static void requireSupportedDestination(final boolean direct, @Nullable final File ioFile)
            throws IOException {
        if (!direct) {
            return;
        }
        if (ioFile == null) {
            throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_UNSUPPORTED_TARGET,
                    "SponsorCut requires a directly accessible file destination");
        }
        if (isSymlink(ioFile)) {
            throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_SYMLINK,
                    "SponsorCut cannot process a symbolic-link destination");
        }
    }

    static void requireSuccessfulFfmpeg(final boolean success, @Nullable final String details)
            throws SponsorCutException {
        if (!success) {
            throw new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_FFMPEG,
                    "FFmpeg cutting failed" + (details == null || details.isEmpty()
                            ? "" : ": " + details));
        }
    }

    private static SponsorCutException cancelled(final Throwable cause) {
        return new SponsorCutException(DownloadMission.ERROR_SPONSORCUT_CANCELLED,
                "SponsorCut was cancelled", cause);
    }

    private static String seconds(final long milliseconds) {
        return String.format(Locale.US, "%.3f", milliseconds / 1000.0);
    }

    private static String formatHms(final long milliseconds) {
        final long totalSeconds = milliseconds / 1000;
        return String.format(
                Locale.US,
                "%02d:%02d:%02d",
                totalSeconds / 3600,
                (totalSeconds % 3600) / 60,
                totalSeconds % 60
        );
    }

    private static String normalizeCodec(final String codec) {
        if (codec == null) {
            return "";
        }
        final String value = codec.toLowerCase(Locale.ROOT);
        if (value.contains("avc") || value.contains("h264")) return "h264";
        if (value.contains("vp09") || value.contains("vp9")) return "vp9";
        if (value.contains("vp08") || value.contains("vp8")) return "vp8";
        if (value.contains("av01") || value.contains("av1")) return "av1";
        if (value.contains("mp4a") || value.contains("aac")) return "aac";
        if (value.contains("vorbis")) return "vorbis";
        if (value.contains("opus")) return "opus";
        if (value.contains("mpeg") || value.contains("mp3")) return "mp3";
        return value;
    }

    private static boolean isWebmVideo(final String codec) {
        return "vp8".equals(codec) || "vp9".equals(codec) || "av1".equals(codec);
    }

    private static boolean isWebmAudio(final String codec) {
        return "opus".equals(codec) || "vorbis".equals(codec);
    }

    private static String getExtension(final String name) {
        final int dot = name.lastIndexOf('.');
        if (dot < 0 || dot == name.length() - 1) {
            throw new IllegalArgumentException("Downloaded filename has no supported media extension");
        }
        final String extension = name.substring(dot + 1).toLowerCase(Locale.ROOT);
        if (!Arrays.asList("mp4", "m4a", "webm", "mp3", "ogg", "opus").contains(extension)) {
            throw new IllegalArgumentException("Unsupported media extension: " + extension);
        }
        return extension;
    }

    private static boolean isSymlink(final File file) {
        if (file == null) {
            return false;
        }
        try {
            return OsConstants.S_ISLNK(Os.lstat(file.getAbsolutePath()).st_mode);
        } catch (Exception e) {
            return false;
        }
    }

    private void initializeWorkDirectory() throws IOException {
        if (!workDirectory.exists() && !workDirectory.mkdirs()) {
            throw new IOException("Could not create SponsorCut work directory");
        }
    }

    private void cleanupWorkDirectory() {
        deleteRecursively(workDirectory);
    }

    private static void deleteRecursively(final File file) {
        if (file == null || !file.exists()) {
            return;
        }
        final File[] children = file.listFiles();
        if (children != null) {
            for (File child : children) {
                deleteRecursively(child);
            }
        }
        if (!file.delete()) {
            Log.w(TAG, "Could not delete " + file);
        }
    }

    public static final class Interval implements java.io.Serializable {
        private static final long serialVersionUID = 1L;

        public final long startMs;
        public final long endMs;

        public Interval(final long startMs, final long endMs) {
            this.startMs = startMs;
            this.endMs = endMs;
        }
    }

    static final class RawMediaInfo {
        final String format;
        final double durationSeconds;
        final List<String> videoCodecs;
        final List<String> audioCodecs;

        RawMediaInfo(final String format, final double durationSeconds,
                     final List<String> videoCodecs, final List<String> audioCodecs) {
            this.format = format;
            this.durationSeconds = durationSeconds;
            this.videoCodecs = videoCodecs;
            this.audioCodecs = audioCodecs;
        }
    }

    static final class SponsorCutException extends IOException {
        private final int errorCode;

        SponsorCutException(final int errorCode, final String message) {
            super(message);
            this.errorCode = errorCode;
        }

        SponsorCutException(final int errorCode, final String message, final Throwable cause) {
            super(message, cause);
            this.errorCode = errorCode;
        }

        int getErrorCode() {
            return errorCode;
        }
    }

    private static File writeValidationReport(final Context context,
                                              final String message) {
        final String fileName = "SponsorCut-last-error.txt";
        final byte[] bytes = (message + "\n")
                .getBytes(java.nio.charset.StandardCharsets.UTF_8);

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            try {
                final ContentValues values = new ContentValues();
                values.put(MediaStore.MediaColumns.DISPLAY_NAME, fileName);
                values.put(MediaStore.MediaColumns.MIME_TYPE, "text/plain");
                values.put(
                        MediaStore.MediaColumns.RELATIVE_PATH,
                        Environment.DIRECTORY_DOWNLOADS
                );

                final Uri uri = context.getContentResolver().insert(
                        MediaStore.Downloads.EXTERNAL_CONTENT_URI,
                        values
                );

                if (uri != null) {
                    try (OutputStream stream =
                                 context.getContentResolver().openOutputStream(uri)) {
                        if (stream != null) {
                            stream.write(bytes);
                            return new File(
                                    Environment.getExternalStoragePublicDirectory(
                                            Environment.DIRECTORY_DOWNLOADS),
                                    fileName
                            );
                        }
                    }
                }
            } catch (Throwable ignored) {
                // Fall through.
            }
        }

        try {
            final File report = new File(
                    Environment.getExternalStoragePublicDirectory(
                            Environment.DIRECTORY_DOWNLOADS),
                    fileName
            );
            try (FileWriter writer = new FileWriter(report, false)) {
                writer.write(message);
                writer.write("\n");
            }
            return report;
        } catch (Throwable ignored) {
            // Fall through.
        }

        File directory = context.getExternalFilesDir(null);
        if (directory == null) {
            directory = context.getFilesDir();
        }

        final File report = new File(directory, fileName);
        try (FileWriter writer = new FileWriter(report, false)) {
            writer.write(message);
            writer.write("\n");
        } catch (Throwable ignored) {
            // Keep original media safe.
        }
        return report;
    }

    private static String formatIntervals(final List<Interval> intervals) {
        final StringBuilder builder = new StringBuilder("[");
        for (int i = 0; i < intervals.size(); i++) {
            if (i > 0) {
                builder.append(", ");
            }
            final Interval interval = intervals.get(i);
            builder.append(interval.startMs)
                    .append('-')
                    .append(interval.endMs);
        }
        return builder.append(']').toString();
    }
}
