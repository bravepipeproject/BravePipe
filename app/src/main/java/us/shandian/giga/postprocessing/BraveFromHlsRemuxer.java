package us.shandian.giga.postprocessing;

import android.content.Context;

import com.github.evermindzz.hlsdownloader.FFmpegSegmentCombiner;
import com.github.evermindzz.hlsdownloader.HlsMediaProcessor;
import com.github.evermindzz.hlsdownloader.parser.HlsParser;
import com.github.evermindzz.slimhls.converter.RunFFmpeg;

import org.schabi.newpipe.App;
import org.schabi.newpipe.streams.io.SharpInputStream;
import org.schabi.newpipe.streams.io.SharpOutputStream;
import org.schabi.newpipe.streams.io.SharpStream;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.util.ArrayList;
import java.util.List;

import okio.BufferedSink;
import okio.BufferedSource;
import okio.Okio;
import okio.Sink;
import okio.Source;
import us.shandian.giga.get.DownloadMission;

public class BraveFromHlsRemuxer extends Postprocessing {

    BraveFromHlsRemuxer() {
        super(false, true, ALGORITHM_BRAVE_HLS_REMUXER);
    }


    @Override
    int process(SharpStream out, SharpStream... sources) throws IOException {
        try {
            BraveHlsConverterToMp4 converterToMp4 = new BraveHlsConverterToMp4(this.mission);
            converterToMp4.convert(sources, out);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IOException("HLS conversion interrupted", e);
        }
        return OK_RESULT;
    }

    /**
     * Provide the hls segment based on the index.
     */
    static final class SegmentInputStreamProvider implements HlsMediaProcessor.InputStreamProvider {
        final SharpStream[] segmentStreams;
        private final List<HlsParser.MapInfo> maps;
        private final int segmentStreamOffset;
        private int nextMapIndex = 0;

        private SegmentInputStreamProvider(SharpStream[] segmentStreams,
                                           List<HlsParser.Segment> segments) {
            this.segmentStreams = segmentStreams;
            this.maps = new ArrayList<>();
            for (HlsParser.Segment segment : segments) {
                HlsParser.MapInfo map = segment.getMap();
                if (map != null && !maps.contains(map)) {
                    maps.add(map);
                }
            }
            this.segmentStreamOffset = maps.size();
        }

        @Override
        public synchronized InputStream get(URI uri, int i) throws IOException {
            if (i == HlsMediaProcessor.INITIALIZATION_SEGMENT_INDEX) {
                if (nextMapIndex >= maps.size() || nextMapIndex >= segmentStreams.length) {
                    throw new IOException("No HLS initialization segment stream for "
                            + uri);
                }
                HlsParser.MapInfo map = maps.get(nextMapIndex);
                if (map.getUri() != null && !map.getUri().equals(uri)) {
                    throw new IOException("Unexpected HLS initialization segment URI "
                            + uri + ", expected " + map.getUri());
                }
                SharpStream stream = segmentStreams[nextMapIndex++];
                return new SharpInputStream(stream);
            }
            int sourceIndex = i + segmentStreamOffset;
            if (i < 0 || sourceIndex >= segmentStreams.length) {
                throw new IOException("No HLS segment stream for index " + i
                        + " (" + uri + ")");
            }
            return new SharpInputStream(segmentStreams[sourceIndex]);
        }
    }

    private static class BraveHlsConverterToMp4 {

        private static final String TEMP_DIR_PREFIX = "hls_remux_";
        private static final int MAX_TEMP_NAME_LENGTH = 48;

        private final File tempDirRoot;
        private File tempDir;
        private final DownloadMission mission;

        BraveHlsConverterToMp4(DownloadMission mission) {
            this.mission = mission;
            final Context context = App.getInstance().getApplicationContext();
            this.tempDirRoot = context.getExternalFilesDir(null);
        }

        private FFmpegSegmentCombiner createCombiner() {
            RunFFmpeg runFFmpeg = new RunFFmpeg(App.getInstance().getApplicationContext());
            return new FFmpegSegmentCombiner(args -> {
                try {
                    return runFFmpeg.execute(args);
                } catch (IOException e) {
                    throw new RuntimeException(e);
                }
            });
        }

        /**
         * Actually convert the hls stream to the output stream
         *
         * @param segmentStreams        the hls input segment streams
         * @param outputStream          the result of the conversion will be written there
         * @throws IOException          on I/O problems. eg writing to disk etc.
         * @throws InterruptedException could happen from {@link HlsMediaProcessor} but
         *                              not likely here as we do not interrupt it.
         */
        public void convert(
                SharpStream[] segmentStreams,
                SharpStream outputStream)
                throws IOException, InterruptedException {
            if (!(mission.braveArbitraryData instanceof List<?>)) {
                throw new IOException("Missing HLS segment data for remuxing");
            }
            @SuppressWarnings("unchecked") final List<HlsParser.Segment> segments =
                    (List<HlsParser.Segment>) mission.braveArbitraryData;
            tempDir = createTempDir();
            File remuxedFile = new File(tempDir, "output.mp4");
            try {
                SegmentInputStreamProvider segmentInputStreamProvider =
                        new SegmentInputStreamProvider(segmentStreams, segments);
                HlsMediaProcessor hlsMediaProcessor = new HlsMediaProcessor(null, tempDir.getAbsolutePath(), remuxedFile.getAbsolutePath(),
                        null,
                        null,
                        1, null,
                        createCombiner(),
                        (progress, total) -> {
                        },
                        (state, message) -> {
                        },
                        true
                );

                hlsMediaProcessor.setSegments(segments);
                hlsMediaProcessor.processSegments(segmentInputStreamProvider);
                hlsMediaProcessor.finalizeDownload();

                copyFileToStream(remuxedFile, outputStream);
            } finally {
                cleanupTempFiles(remuxedFile);
            }
        }

        private void copyFileToStream(
                File inFile,
                SharpStream outStream) throws IOException {
            Source source = Okio.source(inFile);
            BufferedSource bufferedSource = Okio.buffer(source);
            try {
                SharpOutputStream sharpOutputStream = new SharpOutputStream(outStream);
                Sink sink = Okio.sink(sharpOutputStream);
                BufferedSink bufferedSink = Okio.buffer(sink);

                // Read all data from source to sink
                bufferedSource.readAll(bufferedSink);

                // Flush the buffered sink to ensure all data is pushed through
                bufferedSink.flush();
            } finally {
                // close only the source. The 'out' stream will be properly closed by the
                // Postprocessing framework in CircularFileWriter.finalizeFile().
                // If we close it here the framework would crash as it can no longer finalize it
                bufferedSource.close();
            }
        }

        private File createTempDir() throws IOException {
            if (tempDirRoot == null) {
                throw new IOException("External files directory is unavailable");
            }
            if (!tempDirRoot.exists() && !tempDirRoot.mkdirs()) {
                throw new IOException("Failed to create directory: " + tempDirRoot);
            }
            File dir = new File(tempDirRoot, buildTempDirName()).getAbsoluteFile();
            deleteRecursively(dir);
            if (!dir.mkdirs()) {
                throw new IOException("Failed to create temporary directory: " + dir);
            }
            return dir;
        }

        private String buildTempDirName() {
            StringBuilder name = new StringBuilder(TEMP_DIR_PREFIX);
            name.append(mission.timestamp);
            if (mission.storage != null) {
                String storageName = mission.storage.getName();
                if (storageName != null && !storageName.isEmpty()) {
                    name.append('_');
                    for (int i = 0; i < storageName.length() && name.length() < MAX_TEMP_NAME_LENGTH; i++) {
                        char c = storageName.charAt(i);
                        if (Character.isLetterOrDigit(c) || c == '.' || c == '-' || c == '_') {
                            name.append(c);
                        } else {
                            name.append('_');
                        }
                    }
                }
            }
            return name.toString();
        }

        private void cleanupTempFiles(
                final File outputFile) {
            outputFile.delete();
            if (tempDir == null) {
                return;
            }
            deleteRecursively(tempDir);
        }

        private static void deleteRecursively(File file) {
            if (file == null) {
                return;
            }
            File[] children = file.listFiles();
            if (children != null) {
                for (File child : children) {
                    deleteRecursively(child);
                }
            }
            file.delete();
        }
    }
}
