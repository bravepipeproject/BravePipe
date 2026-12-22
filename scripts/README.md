# BravePipe legacy scripts

How to run the legacy-branch sync workflow, in order. Generated
reports go to `doc/legacy/reports/` but are **not committed** — see
`doc/legacy/README-reports.md` for the policy and regeneration log.
`settings.gradle.kts` local includeBuild edits are likewise never
committed.

## 1. Triage new dev commits

```bash
python3 scripts/legacy-triage.py --base <pre-merge-dev-ref> --target dev --no-diffs
```

Classify every commit in the range as APPLY / MIXED / PORT / REVIEW /
SKIP (shared/KMP paths are always SKIP for the SDK 19 branch). Use a
narrow base — the dev commit before the last upstream merge — not the
whole fork history. Record manual decisions in the ledger:

```bash
python3 scripts/legacy-triage.py --record <commit> applied|skipped "<reason>"
```

The ledger is `legacy-triage-ledger.tsv` in the repo root; triage
skips commits already recorded there. Add `--update-manifest` after
renames/moves between `main` and the `braveLegacy` override paths.

## 2. Apply APPLY commits

```bash
python3 scripts/brave-legacy-apply.py [--report <triage-report>] [--allow-review] [--force]
```

Must run on the `legacy` branch with a clean index (only local
`settings.gradle.kts` and ledger changes allowed). Applies APPLY
verdicts from the triage report, stops at the first conflict, and
records successes in the ledger. Triage buckets are file-based only —
override semantically unsafe APPLYs (SDK checks, Room major versions,
callers that only exist on legacy) by recording a `skipped` decision
in step 1 instead of applying them.

## 3. Audit skipped translations

```bash
python3 scripts/brave-legacy-translation-audit.py --list <commit-list>
```

A commit list is a text file with numbered lines
`<n>. <short-sha> <VERDICT> <subject>`; translation commits that are
aggregated by key (rather than cherry-picked whole) carry verdict
`SKIP`. The audit reports referenced-key coverage and placeholder
mismatches on the legacy branch.

## 4. Aggregate translations

```bash
python3 scripts/brave-legacy-translation-apply.py --list <commit-list>             # dry run
python3 scripts/brave-legacy-translation-apply.py --list <commit-list> --apply --commit
```

Applies only referenced additions/updates key-by-key into the legacy
resources as one aggregated commit, and records the source commits
in the ledger. Afterwards wrap the generated commit message to
80-column lines if needed.

## 5. Verify the legacy build

```bash
./gradlew prepareLegacyFlavor
./gradlew assembleBraveLegacyDebug
./gradlew unPrepareLegacyFlavor
python3 scripts/check-dex-references-for-braveLegacy.py --baseline <baseline-file>
```

The dex check needs the API 19 platform installed
(`sdkmanager "platforms;android-19"`). Regenerate a baseline after
intentional dependency changes with `--write-baseline <file>`; keep
baseline files as local artifacts unless a deliberate baseline change
is being committed.

## Auxiliary scripts

- `check-android-libraries-minSdk-for-braveLegacy.py` — library of
  `inspect_min_sdk*` checks at the bottom of the file; add calls for
  candidate AARs and run it to find libraries whose minSdk exceeds
  19, i.e. where a `substitute(...)` pin is needed.
- `diff-upstream-vs-brave.sh [output] [upstream-ref] [brave-ref]` —
  diff a fixed file list between two refs (defaults: upstream
  `v0.28.8` vs Brave `v0.28.8-2.8.3`); pass `dev legacy` to compare
  branches.
- `diffs_for_BraveNewPipeLEGACY.sh` — older tag-to-tag diff helper
  mapping `main` paths to `braveLegacy` paths.
