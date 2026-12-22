# Legacy reports policy

Generated reports are **not committed** to this repository. They are
output artifacts of the scripts in `scripts/` (see `scripts/README.md`
for how to run them) and can be regenerated at any time with the
commands logged below. This file is the append-only regeneration log:
every time a report is generated for a legacy sync, append a row with
the date and the exact command line used.

## Exceptions (kept in tree)

Two historical reports are kept because their content cannot be
regenerated from the scripts alone:

- `reports/legacy-manual-apply-report-20261218-003258.md` — human
  notes on conflict adjustments for the 61 manual cherry-picks of
  Dec 18, 2026.
- `reports/legacy-translation-apply-report-20261218-183452.md` — the
  keys-per-source-commit mapping for the large Dec 18, 2026
  translation aggregate commit.

Everything else under `reports/` is ignored by git (see
`reports/.gitignore`) and stays a local artifact only.

## Regeneration log

| Date | Command | Former report |
|---|---|---|
| 2026-12-17 | `python3 scripts/legacy-triage.py` (base `legacy-fork-base`, target `dev` at the time) | `legacy-triage-report-20261217-215828.md` (wiped from history 2026-12-22; regenerate with `--no-diffs`) |
| 2026-12-18 | `python3 scripts/brave-legacy-translation-audit.py --list commit-to-apply-doit.lst` | `legacy-translation-audit-report-20261218-132447.md` (wiped 2026-12-22) |
| 2026-12-22 | `python3 scripts/legacy-triage.py --base cd7d49d17 --target dev` | `legacy-triage-report-20261222-202620.md` (wiped 2026-12-22; regenerate with `--no-diffs`) |
| 2026-12-22 | `python3 scripts/brave-legacy-translation-audit.py --list <0294-lst> --output doc/legacy/reports/legacy-translation-audit-20261222-0294.md` | `legacy-translation-audit-20261222-0294.md` (wiped 2026-12-22) |
| 2026-12-22 | `python3 scripts/brave-legacy-translation-apply.py --list <0294-lst> --apply --commit` | `legacy-translation-apply-report-20261222-202635.md` (wiped 2026-12-22; a dry run reproduces the key statistics) |
| 2026-12-22 | `python3 scripts/check-dex-references-for-braveLegacy.py --write-baseline <file>` (needs `platforms;android-19` installed) | API 19 dex baseline (local artifact, not committed) |

Append new rows here (date, command, output) whenever a report is
generated for a legacy sync. Do not commit the generated report
files themselves.
