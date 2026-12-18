#!/usr/bin/env python3
#
# SPDX-FileCopyrightText: 2026 BravePipe contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Audit SKIP commits from a legacy commit list that touch translated
# res/values-*/strings.xml files. Aggregate added/updated/removed resource
# keys and check whether each key is referenced by the current legacy code
# or non-translation XML resources.
#
# Usage:
#   ./scripts/brave-legacy-translation-audit.py
#   ./scripts/brave-legacy-translation-audit.py --list commit-to-apply-doit.lst
#   ./scripts/brave-legacy-translation-audit.py --output my-report.md
#
# Exit code is 0 on success.

from __future__ import annotations

import argparse
import collections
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

SCRIPT_NAME = "scripts/brave-legacy-translation-audit.py"
DEFAULT_LIST = "commit-to-apply-doit.lst"
DEFAULT_REPORT_DIR = "doc/legacy/reports"
DEFAULT_MANIFEST = "scripts/legacy-class-manifest.tsv"
DEFAULT_BASE = "legacy-fork-base"
DEFAULT_TARGET = "dev"
LIST_LINE_RE = re.compile(
    r"^\s*\d+\.\s+([0-9a-f]{7,40})\s+([A-Z]+)\s+(.*)$"
)
REPORT_LINE_RE = re.compile(r"^Report:\s*(\S+)", re.M)
REPORT_META_RE = {
    key: re.compile(rf"^{key}: `([^`]+)`", re.M)
    for key in ("Base", "Target", "Manifest")
}
TRANSLATION_LOCALE_RE = re.compile(r"/res/(values-[^/]+)/strings\.xml$")
DEFAULT_STRINGS_PATH = "app/src/main/res/values/strings.xml"
RESOURCE_DEFINITION_ROOTS = (
    "app/src/main/res",
    "app/src/brave/res",
    "app/src/braveLegacy/res",
    "app/src/sponsorblock/res",
)
DEFAULT_VALUES_ROOTS = RESOURCE_DEFINITION_ROOTS
TRANSLATION_ROOTS = RESOURCE_DEFINITION_ROOTS
RESOURCE_KIND_BY_TAG = {
    "string": "string",
    "plurals": "plurals",
    "string-array": "array",
    "integer-array": "array",
    "array": "array",
}
PLACEHOLDER_RE = re.compile(
    r"%(?:(?P<pos>\d+)\$)?(?P<flags>[#+0,-]*)?(?P<width>\d+)?"
    r"(?:\.(?P<prec>\d+))?(?P<conv>[a-zA-Z%])"
)


@dataclass
class CommitEntry:
    short: str
    verdict: str
    subject: str


@dataclass
class AuditMeta:
    base_ref: str
    target_ref: str
    manifest_path: str
    report_path: Path | None


@dataclass
class KeyAggregate:
    tag: str
    name: str
    commits: set[str] = field(default_factory=set)
    locales: set[str] = field(default_factory=set)
    added: int = 0
    updated: int = 0
    removed: int = 0

    @property
    def display(self) -> str:
        return f"{self.tag}/{self.name}"

    def change_summary(self) -> str:
        parts = []
        if self.added:
            parts.append(f"added x{self.added}")
        if self.updated:
            parts.append(f"updated x{self.updated}")
        if self.removed:
            parts.append(f"removed x{self.removed}")
        return ", ".join(parts) if parts else "unchanged"


@dataclass
class CommitAudit:
    entry: CommitEntry
    locales: set[str] = field(default_factory=set)
    files: int = 0
    added: set[tuple[str, str]] = field(default_factory=set)
    updated: set[tuple[str, str]] = field(default_factory=set)
    removed: set[tuple[str, str]] = field(default_factory=set)


def load_triage_module() -> ModuleType:
    path = Path(__file__).resolve().with_name("legacy-triage.py")
    spec = importlib.util.spec_from_file_location("brave_legacy_triage", path)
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


def parse_commit_list(path: Path) -> tuple[str | None, list[CommitEntry]]:
    text = path.read_text(encoding="utf-8")
    report_match = REPORT_LINE_RE.search(text)
    entries: list[CommitEntry] = []
    for line in text.splitlines():
        match = LIST_LINE_RE.match(line)
        if match is None:
            continue
        entries.append(
            CommitEntry(
                match.group(1), match.group(2), match.group(3).strip()
            )
        )
    if not entries:
        raise RuntimeError(f"commit list {path} contains no commit entries")
    return report_match.group(1) if report_match else None, entries


def resolve_meta(
    list_path: Path,
    report_override: str | None,
    base_override: str | None,
    target_override: str | None,
    manifest_override: str | None,
) -> AuditMeta:
    report_ref, _ = parse_commit_list(list_path)
    report_path: Path | None = None
    if report_override:
        report_path = Path(report_override)
    elif report_ref:
        candidate = Path(report_ref)
        if not candidate.exists():
            fallback = Path(DEFAULT_REPORT_DIR) / candidate.name
            if fallback.exists():
                candidate = fallback
        if candidate.exists():
            report_path = candidate

    meta = {
        "Base": DEFAULT_BASE,
        "Target": DEFAULT_TARGET,
        "Manifest": DEFAULT_MANIFEST,
    }
    if report_path and report_path.exists():
        text = report_path.read_text(encoding="utf-8")
        for key, pattern in REPORT_META_RE.items():
            match = pattern.search(text)
            if match:
                meta[key] = match.group(1)
    if base_override:
        meta["Base"] = base_override
    if target_override:
        meta["Target"] = target_override
    if manifest_override:
        meta["Manifest"] = manifest_override
    return AuditMeta(
        base_ref=meta["Base"],
        target_ref=meta["Target"],
        manifest_path=meta["Manifest"],
        report_path=report_path,
    )


def changed_resource_blocks(
    triage_mod: ModuleType,
    commit: str,
    old_path: str,
    new_path: str,
) -> tuple[dict[tuple[str, str], str], dict[tuple[str, str], str]]:
    """Return (before, after) parsed resource blocks for a changed file."""
    parent = run_git("rev-parse", f"{commit}^").strip()
    before_text = ""
    after_text = ""
    if parent:
        try:
            before_text = triage_mod.read_blob(parent, old_path)
        except RuntimeError:
            before_text = ""
    try:
        after_text = triage_mod.read_blob(commit, new_path)
    except RuntimeError:
        after_text = ""
    before = {}
    for key, block in triage_mod.parse_translation_resource_blocks(before_text).items():
        tag, name = key.split("/", 1)
        before[(tag, name)] = block
    after = {}
    for key, block in triage_mod.parse_translation_resource_blocks(after_text).items():
        tag, name = key.split("/", 1)
        after[(tag, name)] = block
    return before, after


def collect_audits(
    triage_mod: ModuleType,
    entries: list[CommitEntry],
) -> tuple[list[CommitAudit], int]:
    audits: list[CommitAudit] = []
    skipped_without_translation = 0
    for entry in entries:
        if entry.verdict != "SKIP":
            continue
        translation_files: list[tuple[str, str, str]] = []
        for status, old_path, new_path in triage_mod.parse_name_status(entry.short):
            path = old_path if status.startswith("D") else new_path
            if triage_mod.is_translation_strings_path(path):
                translation_files.append((status, old_path, new_path))
        if not translation_files:
            skipped_without_translation += 1
            continue

        audit = CommitAudit(entry=entry, files=len(translation_files))
        for status, old_path, new_path in translation_files:
            path = old_path if status.startswith("D") else new_path
            locale_match = TRANSLATION_LOCALE_RE.search(path)
            if locale_match:
                audit.locales.add(locale_match.group(1))
            before, after = changed_resource_blocks(
                triage_mod, entry.short, old_path, new_path
            )
            for key in set(before) | set(after):
                before_block = before.get(key)
                after_block = after.get(key)
                if before_block is None and after_block is not None:
                    audit.added.add(key)
                elif before_block is not None and after_block is None:
                    audit.removed.add(key)
                elif before_block != after_block:
                    audit.updated.add(key)
        if audit.added or audit.updated or audit.removed:
            audits.append(audit)
    return audits, skipped_without_translation


def aggregate_keys(
    audits: list[CommitAudit],
) -> dict[tuple[str, str], KeyAggregate]:
    aggregates: dict[tuple[str, str], KeyAggregate] = {}
    for audit in audits:
        for key in audit.added | audit.updated | audit.removed:
            agg = aggregates.setdefault(
                key, KeyAggregate(tag=key[0], name=key[1])
            )
            agg.commits.add(audit.entry.short)
            agg.locales.update(audit.locales)
            if key in audit.added:
                agg.added += 1
            if key in audit.updated:
                agg.updated += 1
            if key in audit.removed:
                agg.removed += 1
    return aggregates


def format_key_list(keys: set[tuple[str, str]]) -> str:
    if not keys:
        return "-"
    return ", ".join(sorted(f"{tag}/{name}" for tag, name in keys))


def parse_definition_blocks(
    text: str,
) -> dict[tuple[str, str], str]:
    definitions: dict[tuple[str, str], str] = {}
    for match in re.finditer(
        r"<(?P<tag>string-array|integer-array|plurals|string|array)\b"
        r"[^>]*\bname=\"(?P<name>[^\"]+)\"[^>]*"
        r"(?:/>|>.*?</(?P=tag)\s*>)",
        text,
        re.S,
    ):
        kind = RESOURCE_KIND_BY_TAG[match.group("tag")]
        definitions[(kind, match.group("name"))] = match.group(0)
    return definitions


def read_path_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def collect_definition_index(
    paths: list[Path],
) -> dict[tuple[str, str], set[str]]:
    index: dict[tuple[str, str], set[str]] = {}
    for path in paths:
        for key in parse_definition_blocks(read_path_text(path)):
            index.setdefault(key, set()).add(str(path))
    return index


def collect_missing_default_references(
    referenced_resources: dict[tuple[str, str], set[str]],
) -> tuple[list[tuple[str, str, set[str], set[str]]], int]:
    default_defs = parse_definition_blocks(read_path_text(Path(DEFAULT_STRINGS_PATH)))
    other_paths: list[Path] = []
    for root in DEFAULT_VALUES_ROOTS:
        values_dir = Path(root) / "values"
        if values_dir.exists():
            for path in sorted(values_dir.glob("*.xml")):
                if str(path) != DEFAULT_STRINGS_PATH:
                    other_paths.append(path)
    other_defs = collect_definition_index(other_paths)
    missing: list[tuple[str, str, set[str], set[str]]] = []
    undefined_count = 0
    for key, refs in sorted(referenced_resources.items()):
        if key in default_defs:
            continue
        defined_elsewhere = other_defs.get(key, set())
        if not defined_elsewhere:
            undefined_count += 1
        missing.append((key[0], key[1], refs, defined_elsewhere))
    return missing, undefined_count


def format_paths(paths: set[str], max_items: int = 3) -> str:
    ordered = sorted(paths)
    shown = ordered[:max_items]
    suffix = f" (+{len(ordered) - len(shown)} more)" if len(ordered) > max_items else ""
    return ", ".join(f"`{path}`" for path in shown) + suffix if shown else "-"


def placeholder_signature(text: str) -> collections.Counter:
    signature: collections.Counter = collections.Counter()
    implicit_position = 1
    for match in PLACEHOLDER_RE.finditer(text):
        conversion = match.group("conv")
        if conversion == "%":
            continue
        if match.group("pos"):
            position = int(match.group("pos"))
        else:
            position = implicit_position
            implicit_position += 1
        signature[(position, conversion)] += 1
    return signature


def format_placeholder_signature(signature: collections.Counter) -> str:
    if not signature:
        return "(none)"
    return ", ".join(
        f"%{position}${conversion} x{count}"
        for (position, conversion), count in sorted(signature.items())
    )


def collect_placeholder_mismatches() -> list[tuple[str, str, str, str, str]]:
    default_defs = parse_definition_blocks(read_path_text(Path(DEFAULT_STRINGS_PATH)))
    mismatches: list[tuple[str, str, str, str, str]] = []
    seen_files: set[str] = set()
    for root in TRANSLATION_ROOTS:
        res_dir = Path(root)
        if not res_dir.exists():
            continue
        for path in sorted(res_dir.glob("values-*/strings.xml")):
            path_text = str(path)
            if path_text in seen_files:
                continue
            seen_files.add(path_text)
            translations = parse_definition_blocks(read_path_text(path))
            for key, block in sorted(translations.items()):
                if key[0] != "string":
                    continue
                default_block = default_defs.get(key)
                if default_block is None:
                    continue
                default_sig = placeholder_signature(default_block)
                translation_sig = placeholder_signature(block)
                if default_sig != translation_sig:
                    mismatches.append(
                        (
                            path_text,
                            key[1],
                            key[0],
                            format_placeholder_signature(default_sig),
                            format_placeholder_signature(translation_sig),
                        )
                    )
    return mismatches


def write_report(
    path: Path,
    list_path: Path,
    meta: AuditMeta,
    audits: list[CommitAudit],
    skipped_without_translation: int,
    aggregates: dict[tuple[str, str], KeyAggregate],
    referenced_keys: set[str],
    missing_default: list[tuple[str, str, set[str], set[str]]],
    undefined_default_count: int,
    placeholder_mismatches: list[tuple[str, str, str, str, str]],
) -> dict[str, int]:
    total_added = sum(len(a.added) for a in audits)
    total_updated = sum(len(a.updated) for a in audits)
    total_removed = sum(len(a.removed) for a in audits)
    unique_keys = sorted(
        aggregates.values(),
        key=lambda a: (a.name not in referenced_keys, a.name, a.tag),
    )
    used = [a for a in unique_keys if a.name in referenced_keys]
    unused = [a for a in unique_keys if a.name not in referenced_keys]
    locales = sorted({loc for audit in audits for loc in audit.locales})
    total_files = sum(audit.files for audit in audits)

    lines: list[str] = []
    lines.append("# BravePipe Legacy Skipped Translation Audit\n\n")
    lines.append(
        f"Generated: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  \n"
    )
    lines.append(f"Commit list: `{list_path}`  \n")
    if meta.report_path:
        lines.append(f"Triage report: `{meta.report_path}`  \n")
    lines.append(f"Base: `{meta.base_ref}`  \n")
    lines.append(f"Target: `{meta.target_ref}`  \n")
    lines.append(f"Legacy reference: `{run_git('rev-parse', '--short', 'HEAD').strip()}`  \n")
    lines.append(
        "Reference scan: `app/src/main`, `app/src/brave`, `app/src/braveLegacy` "
        "Java/Kotlin files and XML resources; all `strings.xml` files excluded.\n\n"
    )

    lines.append("## Summary\n\n")
    lines.append(f"- Skipped commits with translation files: **{len(audits)}**\n")
    lines.append(
        f"- Skipped non-translation commits ignored: **{skipped_without_translation}**\n"
    )
    lines.append(f"- Translation files changed: **{total_files}**\n")
    lines.append(f"- Distinct locales touched: **{len(locales)}**\n")
    lines.append(f"- Unique resource keys touched: **{len(unique_keys)}**\n")
    lines.append(
        f"- Key changes across commits: added **{total_added}**, "
        f"updated **{total_updated}**, removed **{total_removed}**\n"
    )
    lines.append(
        f"- Referenced by current legacy code/resources: **{len(used)}**\n"
    )
    lines.append(f"- Not referenced by current legacy code/resources: **{len(unused)}**\n")
    lines.append(
        f"- Referenced keys missing from `{DEFAULT_STRINGS_PATH}`: "
        f"**{len(missing_default)}** "
        f"(defined in another legacy default values XML: "
        f"**{len(missing_default) - undefined_default_count}**, "
        f"not defined in any legacy default values XML: **{undefined_default_count}**)\n"
    )
    lines.append(
        f"- Format placeholder mismatches in current translations: "
        f"**{len(placeholder_mismatches)}**\n\n"
    )

    lines.append("## Referenced keys\n\n")
    if used:
        lines.append("| Key | Type | Changes | Commits | Locales |\n")
        lines.append("|-----|------|---------|---------|---------|\n")
        for agg in used:
            lines.append(
                f"| `{agg.name}` | {agg.tag} | {agg.change_summary()} | "
                f"{', '.join(sorted(agg.commits))} | {', '.join(sorted(agg.locales))} |\n"
            )
    else:
        lines.append("(none)\n")
    lines.append("\n")

    lines.append("## Unreferenced keys\n\n")
    if unused:
        lines.append("| Key | Type | Changes | Commits | Locales |\n")
        lines.append("|-----|------|---------|---------|---------|\n")
        for agg in unused:
            lines.append(
                f"| `{agg.name}` | {agg.tag} | {agg.change_summary()} | "
                f"{', '.join(sorted(agg.commits))} | {', '.join(sorted(agg.locales))} |\n"
            )
    else:
        lines.append("(none)\n")
    lines.append("\n")

    lines.append(
        f"## Referenced keys missing from `{DEFAULT_STRINGS_PATH}`\n\n"
    )
    lines.append(
        "Keys referenced by Java/Kotlin or non-strings.xml XML resources in "
        "`main`, `brave`, and `braveLegacy`, but not defined in the main "
        "default `values/strings.xml`. `Defined elsewhere` lists other legacy "
        "default `values/*.xml` files defining the same kind/key. Entries "
        "with `-` may include Gradle `resValue`/library-provided resources "
        "(for example `app_name`, appcompat/exoplayer attributes).\n\n"
    )
    if missing_default:
        lines.append("| Key | Kind | Referenced in | Defined elsewhere |\n")
        lines.append("|-----|------|---------------|-------------------|\n")
        for kind, name, refs, defined_elsewhere in missing_default:
            lines.append(
                f"| `{name}` | {kind} | {format_paths(refs)} | "
                f"{format_paths(defined_elsewhere)} |\n"
            )
    else:
        lines.append("(none)\n")
    lines.append("\n")

    lines.append("## Format placeholder mismatches\n\n")
    lines.append(
        "Compares `%` format placeholders (argument index and conversion type) "
        "in current translation `strings.xml` `<string>` entries against the default "
        "`app/src/main/res/values/strings.xml` definition for the same key. "
        "Plural entries are not compared here because plural "
        "categories can legitimately omit or add numeric placeholders. "
        "Call-site argument types still need code review/Lint.\n\n"
    )
    if placeholder_mismatches:
        lines.append(
            "| File | Key | Kind | Default placeholders | Translation placeholders |\n"
        )
        lines.append(
            "|------|-----|------|----------------------|--------------------------|\n"
        )
        for file_path, key, kind, default_sig, translation_sig in placeholder_mismatches:
            lines.append(
                f"| `{file_path}` | `{key}` | {kind} | {default_sig} | "
                f"{translation_sig} |\n"
            )
    else:
        lines.append("(none)\n")
    lines.append("\n")

    lines.append("## Commit details\n\n")
    lines.append(
        "| Commit | Subject | Files | Locales | Added | Updated | Removed | Changed keys |\n"
    )
    lines.append(
        "|--------|---------|-------|---------|-------|---------|---------|--------------|\n"
    )
    for audit in audits:
        changed = audit.added | audit.updated | audit.removed
        lines.append(
            f"| `{audit.entry.short}` | {audit.entry.subject.replace('|', '/')} | "
            f"{audit.files} | {', '.join(sorted(audit.locales))} | "
            f"{len(audit.added)} | {len(audit.updated)} | {len(audit.removed)} | "
            f"{format_key_list(changed).replace('|', '/')} |\n"
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines), encoding="utf-8")
    return {
        "commits": len(audits),
        "files": total_files,
        "locales": len(locales),
        "keys": len(unique_keys),
        "used": len(used),
        "unused": len(unused),
        "missing_default": len(missing_default),
        "undefined_default": undefined_default_count,
        "placeholder_mismatches": len(placeholder_mismatches),
    }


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
        "--output",
        default=None,
        help="output markdown report path",
    )
    args = parser.parse_args()

    try:
        triage_mod = load_triage_module()
        root = Path(run_git("rev-parse", "--show-toplevel").strip())
        os.chdir(root)
        list_path = Path(args.list)
        meta = resolve_meta(
            list_path,
            args.report,
            args.base,
            args.target,
            args.manifest,
        )
        _, entries = parse_commit_list(list_path)
        audits, skipped_without_translation = collect_audits(triage_mod, entries)
        aggregates = aggregate_keys(audits)
        triage = triage_mod.Triage(
            meta.base_ref, meta.target_ref, Path(meta.manifest_path)
        )
        referenced_resources = triage.referenced_resources()
        referenced_keys = {name for _, name in referenced_resources}
        missing_default, undefined_default_count = collect_missing_default_references(
            referenced_resources
        )
        placeholder_mismatches = collect_placeholder_mismatches()

        timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        output = (
            Path(args.output)
            if args.output
            else Path(DEFAULT_REPORT_DIR)
            / f"legacy-translation-audit-report-{timestamp}.md"
        )
        summary = write_report(
            output,
            list_path,
            meta,
            audits,
            skipped_without_translation,
            aggregates,
            referenced_keys,
            missing_default,
            undefined_default_count,
            placeholder_mismatches,
        )
        unreferenced = sorted(
            agg.name
            for agg in aggregates.values()
            if agg.name not in referenced_keys
        )
        print(f"Report: {output}")
        print(
            f"Skipped translation commits: {summary['commits']} "
            f"(files: {summary['files']}, locales: {summary['locales']})"
        )
        print(
            f"Unique keys: {summary['keys']} "
            f"(referenced: {summary['used']}, unreferenced: {summary['unused']})"
        )
        print(
            f"Missing from default strings.xml: {summary['missing_default']} "
            f"(not defined in any legacy default values XML: "
            f"{summary['undefined_default']})"
        )
        print(
            f"Placeholder mismatches in current translations: "
            f"{summary['placeholder_mismatches']}"
        )
        if unreferenced:
            if len(unreferenced) <= 20:
                print("Unreferenced keys: " + ", ".join(unreferenced))
            else:
                print(
                    f"Unreferenced keys: {len(unreferenced)} "
                    "(see report for the full list)"
                )
        return 0
    except (RuntimeError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
