#!/usr/bin/env python3
#
# SPDX-FileCopyrightText: 2026 BravePipe contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Apply referenced translation additions/updates from SKIP translation commits
# in a legacy commit list. The merge is key-based, preserving legacy resource
# layout and avoiding whole-file translation conflicts.
#
# Default is a dry run. Use --apply to write files and --commit to create one
# aggregated commit containing only the changed translation files.
#
# Usage:
#   ./scripts/brave-legacy-translation-apply.py
#   ./scripts/brave-legacy-translation-apply.py --apply
#   ./scripts/brave-legacy-translation-apply.py --apply --commit
#
# Exit code is 0 on success.

from __future__ import annotations

import argparse
import datetime
import importlib.util
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

sys.dont_write_bytecode = True

DEFAULT_LIST = "commit-to-apply-doit.lst"
DEFAULT_LEDGER = "legacy-triage-ledger.tsv"
LEGACY_OVERRIDE_PREFIX = "app/src/braveLegacy/res/"
MAIN_RES_PREFIX = "app/src/main/res/"
RESOURCES_CLOSING_TAG = "</resources>"


def load_module(name: str, filename: str) -> ModuleType:
    path = Path(__file__).resolve().with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run_git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed ({result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout


@dataclass
class ApplyStats:
    source_commits: int = 0
    changed_files: set[str] = field(default_factory=set)
    override_files: set[str] = field(default_factory=set)
    main_files: set[str] = field(default_factory=set)
    applied_keys: set[tuple[str, str]] = field(default_factory=set)
    added_keys: set[tuple[str, str]] = field(default_factory=set)
    updated_keys: set[tuple[str, str]] = field(default_factory=set)
    unreferenced_ignored: set[tuple[str, str]] = field(default_factory=set)
    removals_ignored: set[tuple[str, str]] = field(default_factory=set)
    placeholder_mismatches: set[str] = field(default_factory=set)
    per_commit: dict[str, int] = field(default_factory=dict)
    per_commit_locales: dict[str, set[str]] = field(default_factory=dict)


def find_key_span(
    triage_mod: ModuleType,
    text: str,
    key: tuple[str, str],
) -> tuple[int, int, str] | None:
    for match in triage_mod.TRANSLATION_RESOURCE_BLOCK_RE.finditer(text):
        if (match.group("tag"), match.group("name")) == key:
            return match.start(), match.end(), match.group(0).strip()
    return None


def new_file_text() -> str:
    return "<resources>\n</resources>\n"


def apply_block_to_text(
    triage_mod: ModuleType,
    text: str,
    key: tuple[str, str],
    new_block: str,
) -> tuple[str, bool]:
    span = find_key_span(triage_mod, text, key)
    if span is not None:
        start, end, existing_block = span
        if existing_block == new_block:
            return text, False
        return text[:start] + new_block + text[end:], True

    closing = text.rfind(RESOURCES_CLOSING_TAG)
    if closing < 0:
        raise RuntimeError("target strings.xml is missing </resources>")
    prefix = text[:closing]
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    block = "\n".join(
        ("    " + line if index == 0 else line)
        for index, line in enumerate(new_block.splitlines())
    )
    return prefix + block + "\n" + text[closing:], True


def target_path_for_key(
    triage_mod: ModuleType,
    locale: str,
    key: tuple[str, str],
    file_texts: dict[str, str | None],
) -> tuple[str, bool]:
    override = f"{LEGACY_OVERRIDE_PREFIX}{locale}/strings.xml"
    main = f"{MAIN_RES_PREFIX}{locale}/strings.xml"
    override_text = read_working_file(override, file_texts)
    if override_text and find_key_span(triage_mod, override_text, key):
        return override, True
    main_text = read_working_file(main, file_texts)
    if main_text and find_key_span(triage_mod, main_text, key):
        return main, False
    return main, False


def read_working_file(path: str, file_texts: dict[str, str | None]) -> str | None:
    if path not in file_texts:
        file_path = Path(path)
        file_texts[path] = (
            file_path.read_text(encoding="utf-8") if file_path.exists() else None
        )
    return file_texts[path]


def merge_translations(
    audit_mod: ModuleType,
    triage_mod: ModuleType,
    entries: list,
    referenced_keys: set[str],
    apply_changes: bool,
) -> tuple[ApplyStats, dict[str, str | None], dict[str, list[str]]]:
    stats = ApplyStats()
    file_texts: dict[str, str | None] = {}
    commit_details: dict[str, list[str]] = {}
    default_defs = audit_mod.parse_definition_blocks(
        audit_mod.read_path_text(Path(audit_mod.DEFAULT_STRINGS_PATH))
    )
    for entry in entries:
        if entry.verdict != "SKIP":
            continue
        translation_files: list[tuple[str, str, str]] = []
        for status, old_path, new_path in triage_mod.parse_name_status(entry.short):
            path = old_path if status.startswith("D") else new_path
            if triage_mod.is_translation_strings_path(path):
                translation_files.append((old_path, new_path, path))
        if not translation_files:
            continue
        stats.source_commits += 1
        commit_keys: set[str] = set()
        commit_locales: set[str] = set()
        for old_path, new_path, source_path in translation_files:
            locale_match = audit_mod.TRANSLATION_LOCALE_RE.search(source_path)
            if locale_match is None:
                continue
            locale = locale_match.group(1)
            before, after = audit_mod.changed_resource_blocks(
                triage_mod, entry.short, old_path, new_path
            )
            for key in set(before) | set(after):
                if key[1] not in referenced_keys:
                    stats.unreferenced_ignored.add(key)
                    continue
                if key not in after:
                    stats.removals_ignored.add(key)
                    continue
                new_block = after[key]
                if before.get(key) == new_block:
                    continue
                if key[0] == "string" and key in default_defs:
                    if audit_mod.placeholder_signature(
                        default_defs[key]
                    ) != audit_mod.placeholder_signature(new_block):
                        stats.placeholder_mismatches.add(key[1])
                        continue
                target, is_override = target_path_for_key(
                    triage_mod, locale, key, file_texts
                )
                target_text = read_working_file(target, file_texts)
                if target_text is None:
                    target_text = new_file_text()
                updated_text, changed = apply_block_to_text(
                    triage_mod, target_text, key, new_block
                )
                if not changed:
                    continue
                file_texts[target] = updated_text
                stats.changed_files.add(target)
                if is_override:
                    stats.override_files.add(target)
                else:
                    stats.main_files.add(target)
                stats.applied_keys.add(key)
                if key in before:
                    stats.updated_keys.add(key)
                else:
                    stats.added_keys.add(key)
                commit_keys.add(f"{key[0]}/{key[1]}")
                commit_locales.add(locale)
        if commit_keys:
            stats.per_commit[entry.short] = len(commit_keys)
            stats.per_commit_locales[entry.short] = commit_locales
            commit_details[entry.short] = sorted(commit_keys)
    if not apply_changes:
        return stats, file_texts, commit_details
    for path, text in file_texts.items():
        if path in stats.changed_files and text is not None:
            file_path = Path(path)
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(text, encoding="utf-8")
    return stats, file_texts, commit_details


def write_report(
    path: Path,
    list_path: Path,
    meta,
    stats: ApplyStats,
    commit_details: dict[str, list[str]],
    applied: bool,
    commit_hash: str | None,
) -> None:
    lines: list[str] = []
    lines.append("# BravePipe Legacy Translation Apply Report\n\n")
    lines.append(
        f"Generated: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  \n"
    )
    lines.append(f"Commit list: `{list_path}`  \n")
    lines.append(f"Mode: {'applied' if applied else 'dry run'}  \n")
    if commit_hash:
        lines.append(f"Applied commit: `{commit_hash}`  \n")
    lines.append(
        "Reference scan: `app/src/main`, `app/src/brave`, `app/src/braveLegacy` "
        "Java/Kotlin and XML resources; all `strings.xml` files excluded.\n\n"
    )
    lines.append("## Summary\n\n")
    lines.append(f"- Skipped translation commits scanned: **{stats.source_commits}**\n")
    lines.append(f"- Files changed: **{len(stats.changed_files)}**\n")
    lines.append(f"- `braveLegacy` override files updated: **{len(stats.override_files)}**\n")
    lines.append(f"- Main resource files updated: **{len(stats.main_files)}**\n")
    lines.append(
        f"- Referenced keys applied: **{len(stats.applied_keys)}** "
        f"(added: {len(stats.added_keys)}, updated: {len(stats.updated_keys)})\n"
    )
    lines.append(
        f"- Unreferenced keys ignored: **{len(stats.unreferenced_ignored)}**\n"
    )
    lines.append(
        f"- Referenced removals preserved (not deleted): **{len(stats.removals_ignored)}**\n"
    )
    lines.append(
        f"- Translations skipped due to placeholder mismatch: "
        f"**{len(stats.placeholder_mismatches)}**\n\n"
    )
    lines.append(
        "Only referenced additions and updates are applied. Existing legacy "
        "translations are preserved when an upstream commit removed a key.\n\n"
    )
    lines.append("## Updated files\n\n")
    lines.append("| File | Kind |\n")
    lines.append("|------|------|\n")
    for changed_path in sorted(stats.changed_files):
        kind = (
            "braveLegacy override"
            if changed_path in stats.override_files
            else "main"
        )
        lines.append(f"| `{changed_path}` | {kind} |\n")
    lines.append("\n## Source commits\n\n")
    lines.append("| Commit | Applied keys | Locales |\n")
    lines.append("|--------|--------------|---------|\n")
    for short, count in stats.per_commit.items():
        locales = ", ".join(sorted(stats.per_commit_locales[short]))
        lines.append(f"| `{short}` | {count} | {locales} |\n")
    if commit_details:
        lines.append("\n## Applied keys per commit\n\n")
        for short, keys in commit_details.items():
            lines.append(f"- `{short}`: {', '.join(keys)}\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines), encoding="utf-8")


def create_aggregated_commit(stats: ApplyStats, applied: bool) -> str | None:
    if not applied or not stats.changed_files:
        return None
    paths = sorted(stats.changed_files)
    run_git("add", "--", *paths)
    message = (
        "BravePipe: Apply skipped translation updates\n\n"
        f"Merge referenced translation additions and updates from "
        f"{stats.source_commits} skipped translation commits into legacy "
        f"resources ({len(stats.applied_keys)} keys: {len(stats.added_keys)} "
        f"added, {len(stats.updated_keys)} updated). Unreferenced keys are "
        "ignored and existing legacy translations removed upstream are preserved."
    )
    run_git("commit", "-m", message)
    return run_git("rev-parse", "--short", "HEAD").strip()


def record_ledger(
    triage_mod: ModuleType,
    ledger_path: Path,
    entries: list,
    stats: ApplyStats,
    applied: bool,
) -> int:
    if not applied:
        return 0
    ledger = triage_mod.load_ledger(ledger_path)
    recorded = 0
    for entry in entries:
        if entry.verdict != "SKIP" or entry.short not in stats.per_commit:
            continue
        if triage_mod.ledger_matches(ledger, entry.short):
            continue
        triage_mod.record_decision(
            ledger_path,
            entry.short,
            "applied",
            "applied via translation merge in aggregated commit",
        )
        recorded += 1
    return recorded


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--list",
        default=DEFAULT_LIST,
        help=f"commit list file (default: {DEFAULT_LIST})",
    )
    parser.add_argument(
        "--report",
        default=None,
        help="triage report for Base/Target/Manifest metadata",
    )
    parser.add_argument("--base", default=None, help="override legacy base ref")
    parser.add_argument("--target", default=None, help="override modern target ref")
    parser.add_argument("--manifest", default=None, help="override manifest path")
    parser.add_argument(
        "--ledger",
        default=DEFAULT_LEDGER,
        help=f"ledger TSV for recording applied commits (default: {DEFAULT_LEDGER})",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="output markdown report path",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write translation changes to the working tree",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="create one aggregated commit (implies --apply)",
    )
    args = parser.parse_args()

    try:
        audit_mod = load_module(
            "brave_legacy_translation_audit",
            "brave-legacy-translation-audit.py",
        )
        triage_mod = audit_mod.load_triage_module()
        root = Path(run_git("rev-parse", "--show-toplevel").strip())
        os.chdir(root)
        list_path = Path(args.list)
        meta = audit_mod.resolve_meta(
            list_path,
            args.report,
            args.base,
            args.target,
            args.manifest,
        )
        _, entries = audit_mod.parse_commit_list(list_path)
        triage = triage_mod.Triage(
            meta.base_ref, meta.target_ref, Path(meta.manifest_path)
        )
        referenced_keys = triage.referenced_resource_keys()
        apply_changes = args.apply or args.commit
        stats, _, commit_details = merge_translations(
            audit_mod,
            triage_mod,
            entries,
            referenced_keys,
            apply_changes,
        )
        commit_hash = None
        if args.commit:
            commit_hash = create_aggregated_commit(stats, apply_changes)
        if args.apply or args.commit:
            record_ledger(
                triage_mod,
                Path(args.ledger),
                entries,
                stats,
                applied=apply_changes,
            )

        timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        output = (
            Path(args.output)
            if args.output
            else Path(audit_mod.DEFAULT_REPORT_DIR)
            / f"legacy-translation-apply-report-{timestamp}.md"
        )
        write_report(
            output,
            list_path,
            meta,
            stats,
            commit_details,
            apply_changes,
            commit_hash,
        )
        print(f"Report: {output}")
        print(
            f"Mode: {'applied' if apply_changes else 'dry run'}; "
            f"source commits: {stats.source_commits}, files: {len(stats.changed_files)}, "
            f"keys: {len(stats.applied_keys)} "
            f"(added: {len(stats.added_keys)}, updated: {len(stats.updated_keys)})"
        )
        print(
            f"Overrides updated: {len(stats.override_files)}; "
            f"main files updated: {len(stats.main_files)}; "
            f"ignored unreferenced keys: {len(stats.unreferenced_ignored)}; "
            f"preserved removals: {len(stats.removals_ignored)}; "
            f"placeholder mismatches skipped: {len(stats.placeholder_mismatches)}"
        )
        if commit_hash:
            print(f"Commit: {commit_hash}")
        return 0
    except (RuntimeError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
