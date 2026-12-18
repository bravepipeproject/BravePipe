# BravePipe Legacy Manual Apply Report

Generated: 2026-12-18 00:32:58  
Source list: `commit-to-apply-doit.lst`  
Triage report: `legacy-triage-report-20261217-215828.md`  
Starting legacy commit: `854674b72`  
Final applied patch commit: `fb39d7a71`  
Tooling follow-up commit: `2bcbdb1ef`  

## Summary

- Commits marked `APPLY` in the source list: **62**
- Applied successfully: **61**
- Not applied / skipped: **1**
- Build fix commits added during verification: **1** (`a7254c972`)

Every commit marked `APPLY` was processed manually with `git cherry-pick` (not with the apply script). Conflicts were resolved manually against legacy-specific code and API 19 constraints.

## Not applied

| Upstream commit | Subject | Reason |
|---|---|---|
| `10144cbf9` | Improve look of search menu "titles" (#13605) (#13738) | Legacy `SearchFragment` uses its own `R.menu.menu_search_fragment` with the `action_filter` dialog. The upstream dynamic channel-filter menu this patch styles does not exist on the legacy branch. |

## Applied with manual adjustments

| Upstream commit | Legacy commit | Adjustment |
|---|---|---|
| `a9f91e692` | `e4ee40caa` | Kept legacy `KeyboardUtil.hideKeyboard(...)` calls in `SearchFragment` and `SettingsActivity` and added the upstream `searchEditText.clearFocus()` calls. |
| `129b5c2bb` | `4e4578843` | Kept `BraveAudioReactor` inheritance and `braveDoMute(!wasMuted)` internal-volume mute handling, removed legacy manual audio-focus callbacks, and adopted upstream automatic ExoPlayer audio focus handling. |
| `f9bfd268a` | `561e86aa8` | Re-applied the mute/audio-focus fix on top of `BraveAudioReactor.braveDoMute(...)` instead of replacing internal volume control with raw `setVolume`. |
| `9ff614f2f` | `4df7a97c0` | Dropped manual audio-focus request/abandon code; final `toggleMute()` keeps `braveDoMute(!wasMuted)` and sets ExoPlayer audio attributes `handleAudioFocus=wasMuted`. |
| `219324d9d` | `13e20b148` | Kept legacy `teamnewpipe-newpipe-extractor = "v0.26.3"` in `gradle/libs.versions.toml`; applied the `Description` record-class app changes. |
| `906bd0868` | `fb39d7a71` | Adapted to the unofficial OkHttp `3.12.14.1-unofficial` fork with backported Brotli support. Installed `BrotliInterceptor.INSTANCE` in `DownloaderImpl` instead of the OkHttp 5 `CompressionInterceptor`/`Gzip`/`Brotli` API; committed the fork dependency/substitution in `app/build.gradle.kts`. |
| `ebd71388f` | `59815588c` | Kept legacy `FilterItem`-based `ChannelTabHelper` API and added `ChannelTabs.COURSES` cases. Merged duplicate podcast entries with the existing BravePipe podcast tab feature and added courses entries. Applied `SettingMigrations` 8 -> 9 courses/podcasts preference migration. |
| `b4003d641` | `74ca2e40a` | Kept legacy extractor version pin; applied YouTube data source and PoToken removal adaptations. |
| `cd68d95ad` | `95bb33f7f` | Kept legacy extractor version pin; applied subtitle `trackName` support. |
| `cc79c90bc` | `81cf99c54` | Kept legacy extractor version pin; applied subtitle review follow-up. |
| `16c5de7ac` | `1fd28d5d9` | Combined chapter metadata updates with legacy SponsorBlock logic; kept `HashSet` and added `Collections` imports; kept `FocusAwareSeekBar extends MarkableSeekBar` while removing `final` so `ChaptersSeekBar` can subclass it. |
| `80682c2da` | `80884a576` | Added `lastChapterForHaptic` field on top of legacy `VideoPlayerUi` state; applied chapter gap/haptic changes. |
| `f6fa917f5` | `fd16f4127` | Kept legacy translation file content for conflicted locales and removed only `kao_dialog_warning` strings; 13 locale conflicts resolved this way (30 files changed net). |
| `f707a68bf` | `7786b7edb` | Kept API 19 `Build.VERSION.SDK_INT` branch and legacy `finish()`/`finishAndRemoveTask()` handling; replaced `NavigationHelper.restartApp(this)` with `exitProcess(0)`. |

## Database / persistence review

- `9b7263467` — **FeedDAO documentation**: legacy `FeedDAO` already has the `includePartiallyPlayed` parameter and the corresponding partial-playback SQL filter/threshold logic. The upstream KDoc addition applies as documentation only; applied cleanly.
- `ebd71388f` — **SettingMigrations 8 -> 9 (preferences database)**: adds `show_channel_tabs_courses` and `show_channel_tabs_podcasts` to an existing `show_channel_tabs_key` string set when the user customized tabs. Manually merged for legacy `FilterItem` channel tabs and applied; relevant to legacy preference storage.
- `b541f120f` — **SettingMigrations 9 -> 10 (preferences database)**: resets `kao_last_checked_key` to `0` so updated KAO dialog content appears immediately. Legacy `MainActivity` reads this key and uses the KAO dialog, so this migration applies to legacy persistence as well; applied cleanly.
- `845593cd0` / `91e21cee3` — **Subscription import worker**: applied cleanly; no Room schema change. Existing legacy Room database APIs continue to be used by the worker.

## Build verification

Remote build on the KitKat build host:

```bash
./gradlew prepareLegacyFlavor
./gradlew -I /tmp/skip-kotlin-metadata.gradle \
  -I /tmp/local-maven-repo.gradle \
  -Pandroid.aapt2FromMavenOverride=/home/opencode/bin/aapt2 \
  assembleBraveLegacyDebug
./gradlew unPrepareLegacyFlavor
```

- `prepareLegacyFlavor`: successful.
- `assembleBraveLegacyDebug`: successful after two compile fixes, and successful again after adding Brotli support with the OkHttp 3.12.14.1-unofficial fork.
- `unPrepareLegacyFlavor`: successful.

Brotli build note: the fork artifacts exist in the GitHub maven repo, but its parent POM (`com.github.evermind-zz.okhttp3:parent:3.12.14.1-unofficial`) is currently only in the local `maven-repo` clone commit `a238bf6` (local `master` is ahead 1 of `origin/master`). Verification used a temporary remote-only local Maven repository; push `maven-repo` so clean builds resolve the fork remotely.

Two build fixes were required and committed as `a7254c972`:

1. `BraveServiceHelper.kt`: added the missing exhaustive `LibraryStringIds.CHANNEL_TAB_COURSES` branch exposed by the updated extractor.
2. `TextLinkifier.java`: changed qualified enum switch labels (`Description.Type.HTML` etc.) to unqualified `HTML`/`MARKDOWN`/`PLAIN_TEXT`, which Java requires.

The build needed a temporary remote-only Kotlin metadata skip flag because the local `BravePipeExtractor` checkout uses Kotlin 2.5.0 metadata while this legacy branch's app Kotlin plugin is 2.3.20; no project files were changed for that workaround. D8 emitted Kotlin metadata-version warnings from the same mismatch, but the APK assembled successfully.

## Lessons captured in tooling

Updated `scripts/brave-legacy-apply.py` and `scripts/legacy-triage.py` after the manual run:

- `brave-legacy-apply.py --list FILE [--yes]` applies entries marked `APPLY` from a list file, skips blocked entries, and records successful commits in the ledger.
- Raw upstream patches using the OkHttp 5-only brotli/compression API are still classified `SKIP` by triage and blocked by the apply helper unless manually adapted or forced; the legacy fork exposes `okhttp3.brotli.BrotliInterceptor.INSTANCE`.
- Build hint now uses three separate Gradle invocations instead of one combined invocation, because Gradle task validation rejects combining prepare/assemble/unprepare in a single invocation.
