[Original NewPipe Readme](../README.md)

## About this fork
Due to restrictive project policy, the NewPipeTeam refuses to add platforms that they
find offensive. This fork (BravePipe) will not be as restrictive. As long as the
platforms work in the spirit of free speech, they could be integrated.

Nevertheless, platforms that promote pornography or other degrading things will
__NOT__ be included here.

## APK variants
Currently there are 3 variants:
- `BravePipe_v${TAG}.apk`: version most people want to install.
- `BravePipe_conscrypt_v${TAG}.apk`: like the first but with latest TLS library aka conscrypt.
- `BravePipe_legacy_v${BRAVE_VERSION}-legacy.apk`: built from the `legacy` branch with some checks to
  make it work on SDK 19 aka KitKat. The separate BraveNewPipeLegacy repository was dropped in favor
  of this approach.

### APK Info
This is the SHA fingerprint of BravePipe's signing key to verify downloaded APKs.
```
2F:0C:31:D0:7F:70:14:16:B2:94:33:76:49:1C:B1:6E:BB:71:81:56:DE:FC:2B:12:69:AA:C0:4B:94:39:6C:85
```

## Versioning
Modern releases are tagged `v<upstream>-<brave>` (e.g. `v0.29.4-2.8.4`): the first part is the
upstream NewPipe version this release is synced with, the second is BravePipe's own version.
The legacy build of the same release is tagged `v<brave>-legacy` (e.g. `v2.8.4-legacy`) instead
of reusing the upstream number, because the legacy branch stays on its frozen upstream base
(currently `0.28.8`) and only receives cherry-picked changes — calling it `0.29.4` would imply
it contains that upstream release. Both variants of a release share the same versionCode; the
release workflow passes the modern build's versionCode to the legacy build as an override (see
`braveVersionCodeOverride` in `app/build.gradle.kts`).

## Contribute
This fork will focus only on integrating other platforms. Unrelated patches will
be rejected for now.

Feel free to suggest which alternative platforms should be included. Any contribution
(development/testing/bug report) is greatly appreciated.

## Which additional platforms are supported?
- Bitchute
- Rumble

## Other features not found in NewPipe
- merged NewPipe x Sponsorblock into this fork. [NewPipe x Sponsorblock Readme](../README.md)
- searchfilters: in the action menu of the search page you can now change
  the search behavior for the actual search. The supported content/sort
  filters depend on the service. More information [PR TeamNewPipe#8837](https://github.com/TeamNewPipe/NewPipe/pull/8837)
- Integrated updater feature. BravePipe will download a new version and act as an installer
  source (you have to allow that). To enable that feature go to:
  `Settings -> 'BravePipe Settings' -> 'Update Behaviour'`
- option to only scroll comments with fixed video player
- Debug: Option to collect the Logcat output and share it as a logfile
- find more in `Settings -> 'BravePipe Settings'`

## Reporting bugs
Most problems with BravePipe should be reported to the BravePipeExtractor
project, as platform support is developed there.
[Issues](https://github.com/bravepipeproject/BravePipeExtractor/issues)

## Building the project
Before building any flavor you should (if you want everything to be named BravePipe) call the
gradle task:
```
gradle bravify
```
For the `brave` and `braveConscrypt` flavor there is nothing special you have to do. But for the
flavor `braveLegacy` you should also call before building:
```
gradle prepareLegacyFlavor
```
It will move duplicated files from 'main' to a temp directory, alter DAO source files for the older
Room version used on SDK 19 and generate drawable-night icons.
Later if you want to restore the files after the Legacy flavor build (in case you want to build
another flavor) run:
```
gradle unPrepareLegacyFlavor
```
