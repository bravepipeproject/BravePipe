package org.schabi.newpipe.util;

import android.content.Context;
import android.content.SharedPreferences;

import androidx.preference.PreferenceManager;

import org.schabi.newpipe.extractor.stream.AudioStream;
import org.schabi.newpipe.extractor.stream.AudioTrackType;

import java.util.Collections;
import java.util.List;
import java.util.stream.Collectors;

public final class AudioStreamSelector {
    private static final String PREFERRED_AUDIO_LANGUAGE = "preferred_audio_language";

    private AudioStreamSelector() {
    }

    public static int getDefaultAudioFormat(final Context context,
                                            final List<AudioStream> audioStreams) {
        if (audioStreams == null || audioStreams.isEmpty()) {
            return -1;
        }

        final SharedPreferences prefs =
                PreferenceManager.getDefaultSharedPreferences(context);
        final String preferred =
                prefs.getString(PREFERRED_AUDIO_LANGUAGE,
                        Localization.getPreferredLocale(context).getISO3Language());

        List<AudioStream> filtered =
                filterByLanguage(context, audioStreams, preferred);

        if (filtered.isEmpty()) {
            filtered = audioStreams;
        }

        final AudioStream best = filtered.stream()
                .max((a, b) -> Integer.compare(
                        a.getAverageBitrate(), b.getAverageBitrate()))
                .orElse(null);

        if (best == null) {
            return -1;
        }

        for (int i = 0; i < audioStreams.size(); i++) {
            if (audioStreams.get(i) == best) {
                return i;
            }
        }
        return -1;
    }

    private static List<AudioStream> filterByLanguage(
            final Context context,
            final List<AudioStream> streams,
            final String preferred) {

        if ("original".equals(preferred)) {
            final List<AudioStream> originals = streams.stream()
                    .filter(s -> s.getAudioTrackType() == AudioTrackType.ORIGINAL)
                    .collect(Collectors.toList());

            if (!originals.isEmpty()) {
                return originals;
            }

            return filterByLocale(streams,
                    Localization.getPreferredLocale(context).getISO3Language());
        }

        return filterByLocale(streams, preferred);
    }

    private static List<AudioStream> filterByLocale(
            final List<AudioStream> streams,
            final String language) {

        final List<AudioStream> matches = streams.stream()
                .filter(s -> s.getAudioLocale() != null
                        && language.equals(s.getAudioLocale().getISO3Language()))
                .collect(Collectors.toList());

        if (!matches.isEmpty()) {
            return matches;
        }

        final List<AudioStream> english = streams.stream()
                .filter(s -> s.getAudioLocale() != null
                        && "eng".equals(s.getAudioLocale().getISO3Language()))
                .collect(Collectors.toList());

        return english.isEmpty() ? Collections.emptyList() : english;
    }
}
