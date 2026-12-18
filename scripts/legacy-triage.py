#!/usr/bin/env python3
#
# SPDX-FileCopyrightText: 2026 BravePipe contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Commit-oriented triage for changes coming from the modern BravePipe (dev)
# branch to the separate legacy (KitKat) branch.
#
# KMP awareness: the modern branch has a Kotlin Multiplatform `shared` module
# that the legacy branch does not have. All `shared/`, `iosApp/` and
# `desktopApp/` paths are treated as unsafe/SKIP for the SDK 19 legacy branch,
# as are cross-module app <-> shared moves and app changes referencing KMP
# packages/resources.
#
# Usage:
#   ./scripts/legacy-triage.py [--base REF] [--target REF] [--report FILE]
#   ./scripts/legacy-triage.py --record COMMIT DECISION REASON
#   ./scripts/brave-legacy-apply.py
#
# Exit code is 0 on success.

from __future__ import annotations

import argparse
import datetime
import difflib
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

LEGACY_JAVA_PREFIX = "app/src/braveLegacy/java/"
MAIN_JAVA_PREFIX = "app/src/main/java/"
LEGACY_RES_PREFIX = "app/src/braveLegacy/res/"
MAIN_RES_PREFIX = "app/src/main/res/"
MANIFEST_HEADER = "kind\tfqn_or_resource\tlegacy_path\tbase_main_path\tstatus\tcurrent_target_path\n"
LEDGER_HEADER = "commit\tdecision\treason\n"
CURRENT_REF = "HEAD"
DEFAULT_REPORT_DIR = "doc/legacy/reports"

TRANSLATION_STRINGS_PATH_RE = re.compile(r"/res/values-[^/]+/strings\.xml$")
TRANSLATION_RESOURCE_TAGS = r"string-array|integer-array|plurals|string|array"
TRANSLATION_RESOURCE_BLOCK_RE = re.compile(
    rf'<(?P<tag>{TRANSLATION_RESOURCE_TAGS})\b[^>]*\bname="(?P<name>[^"]+)"[^>]*'
    rf'(?:/>|>.*?</(?P=tag)\s*>)',
    re.S,
)
CODE_RESOURCE_REF_RE = re.compile(r"\bR\.(?:string|plurals|array)\.([A-Za-z0-9_]+)")
CODE_RESOURCE_REF_TYPED_RE = re.compile(
    r"\bR\.(string|plurals|array)\.([A-Za-z0-9_]+)"
)
XML_RESOURCE_REF_RE = re.compile(r"@(?:string|plurals|array)/([A-Za-z0-9_]+)")
XML_RESOURCE_REF_TYPED_RE = re.compile(
    r"@(string|plurals|array)/([A-Za-z0-9_]+)"
)
GIT_CODE_RESOURCE_REF_ERE = r"R\.(string|plurals|array)\.[A-Za-z0-9_]+"
GIT_XML_RESOURCE_REF_ERE = r"@(string|plurals|array)/[A-Za-z0-9_]+"
REFERENCE_FLAVOR_PREFIXES = (
    "app/src/main",
    "app/src/brave",
    "app/src/braveLegacy",
)
REFERENCE_CODE_PATHSPECS = tuple(
    pathspec
    for prefix in REFERENCE_FLAVOR_PREFIXES
    for pathspec in (f":(glob){prefix}/**/*.java", f":(glob){prefix}/**/*.kt")
)
REFERENCE_XML_PATHSPECS = tuple(
    f":(glob){prefix}/**/*.xml" for prefix in REFERENCE_FLAVOR_PREFIXES
) + (":(exclude,glob)**/strings.xml",)
MAX_KEYS_IN_REASON = 8

# Buckets
APPLY = "APPLY"
PORT = "PORT"
REVIEW = "REVIEW"
SKIP = "SKIP"
ORPHAN = "ORPHAN"
MIXED = "MIXED"

BUCKET_ORDER = {APPLY: 0, PORT: 1, REVIEW: 2, ORPHAN: 3, SKIP: 4}

UNSAFE_PATH_PARTS = (
    "composeResources/",
    "material3",
    "navigation3",
    "room3",
)

KMP_SHARED_PREFIX = "shared/"
KMP_DESKTOP_PREFIX = "desktopApp/"
KMP_IOS_APP_PREFIX = "iosApp/"
KMP_COMMON_CODE_PREFIXES = (
    "shared/src/commonMain/kotlin/",
    "shared/src/commonMain/java/",
)
KMP_ANDROID_CODE_PREFIXES = (
    "shared/src/androidMain/kotlin/",
    "shared/src/androidMain/java/",
)
KMP_OTHER_SOURCE_SET_MARKERS = (
    "/iosMain/",
    "/jvmMain/",
    "/commonTest/",
    "/androidDeviceTest/",
    "/androidHostTest/",
    "/jvmTest/",
    "/iosTest/",
)
KMP_CODE_TARGET_PREFIXES = KMP_COMMON_CODE_PREFIXES + KMP_ANDROID_CODE_PREFIXES
TARGET_CODE_PREFIXES = (MAIN_JAVA_PREFIX,)

KMP_REFERENCE_PATTERNS = [
    re.compile(r"\bnet\.newpipe\.app\.[A-Za-z0-9_.]*"),
    re.compile(r"\bnewpipe\.shared\.generated\.resources\b"),
    re.compile(r"\bprojects\.shared\b"),
]

KMP_PLAIN_MOVE_MIN_SIMILARITY = 0.85

UNSAFE_CONTENT_PATTERNS = [
    re.compile(r"\bimport\s+androidx\.compose\b"),
    re.compile(r"\bimport\s+androidx\.room3\b"),
    re.compile(r"\bimport\s+androidx\.navigation3\b"),
    re.compile(r"\bimport\s+org\.jetbrains\.compose\b"),
    re.compile(r"\bimport\s+androidx\.activity\.compose\b"),
    re.compile(r"\bimport\s+androidx\.lifecycle\.viewmodel\.compose\b"),
    re.compile(r"\bimport\s+androidx\.navigation\.compose\b"),
    re.compile(r"@Composable\b"),
    re.compile(r"\bsetContent\s*\("),
    re.compile(r"\bcollectAsState\b"),
    re.compile(r"\bMutableState\b"),
    re.compile(r"\bLaunchedEffect\b"),
    re.compile(r"\bSideEffect\b"),
    re.compile(r"\bHorizontalPager\b"),
    re.compile(r"\bLazyColumn\b"),
    re.compile(r"\bremember(?:LazyListState|PagerState|ScrollState|LauncherForActivityResult)?\s*[\({]"),
    re.compile(r"\bminSdk\b[^\n]*\b2[3-9]\b"),
    re.compile(r"\bcompileSdk\b[^\n]*\b3[4-9]\b"),
    re.compile(r"\bNEWPIPE_VERSION_SDK_MIN\b[^\n]*\b2[3-9]\b"),
    re.compile(r"\bandroidx\.room3\b"),
    re.compile(r"\bnavigation3\b"),
    re.compile(r"\bmaterial3\b"),
]

LEGACY_INCOMPATIBLE_DEPENDENCY_RE = re.compile(
    r"\bokhttp[-.]brotli\b|\bokhttp3\.brotli\b|"
    r"\bCompressionInterceptor\b|\bokhttp3\.Gzip\b|"
    r"okhttp\.brotli",
    re.I,
)

KMP_SPECIFIC_PATTERNS = [
    *UNSAFE_CONTENT_PATTERNS,
    re.compile(r"\bimport\s+newpipe\.shared\.generated\.resources\b"),
    re.compile(r"\bnewpipe\.shared\.generated\.resources\b"),
    re.compile(r"\bimport\s+org\.koin\."),
    re.compile(r"\bimport\s+co\.touchlab\.kermit\b"),
    re.compile(r"\bimport\s+com\.russhwolf\b"),
    re.compile(r"\bimport\s+kotlinx\.coroutines\.IO\b"),
    re.compile(r"\bkotlinx\.coroutines\.IO\b"),
    re.compile(r"\bimport\s+coil3\.compose\b"),
    re.compile(r"@KoinViewModel\b|@KoinApplication\b|@KoinExperimentalAPI\b"),
    re.compile(
        r"^\s*(?:(?:public|private|protected|internal|inline|suspend|operator|override|"
        r"open|final|abstract)\s+)*(?:expect|actual)\s+"
        r"(?:fun|class|object|interface|val|var|typealias|annotation)\b",
        re.M,
    ),
]

SAFE_CODE_HINTS = (
    "extractor",
    "downloader",
    "network",
    "okhttp",
    "jsoup",
    "streams",
    "stream",
    "player",
    "util",
    "database",
    "error",
    "linkhandler",
    "search",
    "fragment",
    "settings",
    "local",
    "views",
    "view",
)

BUILD_PATH_PREFIXES = (
    ".github/",
    "build-logic/",
    "buildSrc/",
    "gradle/",
    "fastlane/",
    "doc/",
)
BUILD_FILE_NAMES = (
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    "gradle.properties",
    "libs.versions.toml",
    "gradle-wrapper.properties",
)


def run_git(*args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed ({result.returncode}): {result.stderr.strip()}"
        )
    return result.stdout


def git_has_ref(ref: str) -> bool:
    return subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", ref],
        capture_output=True,
    ).returncode == 0


def path_exists(ref: str, path: str) -> bool:
    return subprocess.run(
        ["git", "cat-file", "-e", f"{ref}:{path}"],
        capture_output=True,
    ).returncode == 0


def read_blob(ref: str, path: str) -> str:
    return run_git("show", f"{ref}:{path}")


def list_tree(ref: str, prefix: str) -> list[str]:
    out = run_git("ls-tree", "-r", "--name-only", ref, "--", prefix)
    return [line for line in out.splitlines() if line]


PACKAGE_RE = re.compile(r"^\s*package\s+([A-Za-z0-9_.]+)\s*;?", re.M)
DECL_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|final|open|abstract|data|sealed|inner|"
    r"enum|annotation|value|expect|actual|static)\s+)*"
    r"(?:class|interface|object|record)\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.M,
)


def extract_fqns(source: str) -> list[str]:
    pkg_match = PACKAGE_RE.search(source)
    pkg = pkg_match.group(1) if pkg_match else ""
    names = DECL_RE.findall(source)
    result = []
    for name in names:
        # Ignore nested/duplicate matches caused by annotations/constructors.
        if name in result:
            continue
        result.append(f"{pkg}.{name}" if pkg else name)
    return result


def simple_name(fqn: str) -> str:
    return fqn.rsplit(".", 1)[-1]


@dataclass
class ManifestEntry:
    kind: str  # "class" or "resource"
    key: str   # FQN or resource:<relative-path>
    legacy_path: str
    base_main_path: str
    target_path: str | None = None
    status: str = "tracked"

    @property
    def expected_main_path(self) -> str:
        if self.kind == "class":
            if self.legacy_path.startswith(LEGACY_JAVA_PREFIX):
                return MAIN_JAVA_PREFIX + self.legacy_path[len(LEGACY_JAVA_PREFIX):]
            return self.legacy_path
        if self.legacy_path.startswith(LEGACY_RES_PREFIX):
            return MAIN_RES_PREFIX + self.legacy_path[len(LEGACY_RES_PREFIX):]
        return self.legacy_path


class Triage:
    def __init__(self, base_ref: str, target_ref: str, manifest_path: Path):
        self.base_ref = base_ref
        self.target_ref = target_ref
        self.manifest_path = manifest_path
        self._target_source_cache: dict[str, str] = {}
        self._target_fqn_cache: dict[str, list[str]] | None = None
        self._referenced_resource_keys: set[str] | None = None
        self._referenced_resources: dict[tuple[str, str], set[str]] | None = None
        self.entries: list[ManifestEntry] = []
        self.by_key: dict[str, ManifestEntry] = {}
        self.by_main_path: dict[str, ManifestEntry] = {}
        self.by_legacy_path: dict[str, ManifestEntry] = {}
        self.by_target_path: dict[str, ManifestEntry] = {}
        self._load_manifest()

    def _load_manifest(self) -> None:
        entries: list[ManifestEntry] = []
        for path in list_tree(self.base_ref, LEGACY_JAVA_PREFIX):
            if not path.endswith((".java", ".kt")):
                continue
            try:
                source = read_blob(self.base_ref, path)
            except RuntimeError:
                continue
            for fqn in extract_fqns(source):
                entries.append(ManifestEntry("class", fqn, path, MAIN_JAVA_PREFIX + path[len(LEGACY_JAVA_PREFIX):]))
        for path in list_tree(self.base_ref, LEGACY_RES_PREFIX):
            rel = path[len(LEGACY_RES_PREFIX):]
            entries.append(ManifestEntry("resource", f"resource:{rel}", path, MAIN_RES_PREFIX + rel))

        # De-duplicate by key, keeping first legacy path. Overrides moved back
        # into main flavor sources are no longer flavor overrides, so only keep
        # entries whose legacy path still exists on the current branch.
        dedup: dict[tuple[str, str], ManifestEntry] = {}
        for entry in entries:
            dedup.setdefault((entry.kind, entry.key), entry)
        self.entries = [
            entry
            for entry in sorted(dedup.values(), key=lambda e: (e.kind, e.key))
            if path_exists(CURRENT_REF, entry.legacy_path)
        ]
        self.by_key = {e.key: e for e in self.entries}
        self.by_legacy_path = {e.legacy_path: e for e in self.entries}
        for entry in self.entries:
            entry.target_path = None
            entry.status = self._resolve_status(entry)
            self.by_main_path[entry.base_main_path] = entry
            if entry.target_path:
                self.by_target_path[entry.target_path] = entry

    def _target_sources(self, path: str) -> str:
        if path not in self._target_source_cache:
            try:
                self._target_source_cache[path] = read_blob(self.target_ref, path)
            except RuntimeError:
                self._target_source_cache[path] = ""
        return self._target_source_cache[path]

    def _target_fqns(self) -> dict[str, list[str]]:
        if self._target_fqn_cache is None:
            fqn_map: dict[str, list[str]] = {}
            for prefix in TARGET_CODE_PREFIXES:
                for path in list_tree(self.target_ref, prefix):
                    if not path.endswith((".java", ".kt")):
                        continue
                    source = self._target_sources(path)
                    for fqn in extract_fqns(source):
                        fqn_map.setdefault(fqn, []).append(path)
            self._target_fqn_cache = fqn_map
        return self._target_fqn_cache

    def _resolve_status(self, entry: ManifestEntry) -> str:
        if entry.kind == "resource":
            if not path_exists(self.base_ref, entry.base_main_path):
                return "fork-only"
            if path_exists(self.target_ref, entry.base_main_path):
                entry.target_path = entry.base_main_path
                return "tracked"
            entry.target_path = None
            return "orphaned"

        fqn = entry.key
        if not path_exists(self.base_ref, entry.base_main_path):
            # Legacy branch has a class that main did not have at fork time.
            # If dev later introduced the same FQN, it is still a merge manually.
            target = self._find_in_target(fqn)
            if target:
                entry.target_path = target
                return "renamed" if target != entry.base_main_path else "tracked"
            return "fork-only"

        if path_exists(self.target_ref, entry.base_main_path):
            if fqn in extract_fqns(self._target_sources(entry.base_main_path)):
                entry.target_path = entry.base_main_path
                return "tracked"

        target = self._find_in_target(fqn)
        if target:
            entry.target_path = target
            return "renamed" if target != entry.base_main_path else "tracked"
        entry.target_path = None
        return "orphaned"

    def referenced_resources(self) -> dict[tuple[str, str], set[str]]:
        """Map (resource kind, key) to files referencing it in legacy code/XML.

        Scans main/brave/braveLegacy Java/Kotlin files and XML resources. All
        strings.xml files are excluded so an existing string definition is not
        treated as a reference.
        """
        if self._referenced_resources is not None:
            return self._referenced_resources
        refs: dict[tuple[str, str], set[str]] = {}
        scans = (
            (GIT_CODE_RESOURCE_REF_ERE, CODE_RESOURCE_REF_TYPED_RE, REFERENCE_CODE_PATHSPECS),
            (GIT_XML_RESOURCE_REF_ERE, XML_RESOURCE_REF_TYPED_RE, REFERENCE_XML_PATHSPECS),
        )
        for ere, typed_re, pathspecs in scans:
            out = run_git(
                "grep", "-n", "-o", "-E", ere, CURRENT_REF,
                "--", *pathspecs,
                check=False,
            )
            for line in out.splitlines():
                parts = line.split(":", 3)
                if len(parts) != 4:
                    continue
                path, match_text = parts[1], parts[3]
                for match in typed_re.finditer(match_text):
                    key = (match.group(1), match.group(2))
                    refs.setdefault(key, set()).add(path)
        self._referenced_resources = refs
        self._referenced_resource_keys = {name for _, name in refs}
        return refs

    def referenced_resource_keys(self) -> set[str]:
        """Resource key names referenced in main/brave/braveLegacy Java/Kotlin/XML."""
        if self._referenced_resource_keys is None:
            self.referenced_resources()
        return self._referenced_resource_keys

    def _find_in_target(self, fqn: str) -> str | None:
        name = simple_name(fqn)
        pattern = rf"\b(?:class|interface|object|record)\s+{re.escape(name)}\b"
        out = subprocess.run(
            ["git", "grep", "-l", "-E", pattern, self.target_ref, "--", *TARGET_CODE_PREFIXES],
            capture_output=True,
            text=True,
        )
        candidates: list[str] = []
        for line in out.stdout.splitlines():
            # format: ref:path
            _, _, path = line.partition(":")
            candidates.append(path)
        if not candidates:
            candidates = [
                path for fqn_list, paths in self._target_fqns().items()
                if fqn_list == fqn for path in paths
            ]
        for path in sorted(set(candidates)):
            if fqn in extract_fqns(self._target_sources(path)):
                return path
        return None

    def write_manifest(self) -> None:
        lines = [MANIFEST_HEADER]
        for entry in self.entries:
            lines.append("\t".join([
                entry.kind,
                entry.key,
                entry.legacy_path,
                entry.base_main_path,
                entry.status,
                entry.target_path or "",
            ]) + "\n")
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text("".join(lines), encoding="utf-8")

    def legacy_entry_for_path(self, path: str) -> ManifestEntry | None:
        if path in self.by_main_path:
            return self.by_main_path[path]
        if path in self.by_legacy_path:
            return self.by_legacy_path[path]
        if path in self.by_target_path:
            return self.by_target_path[path]
        return None

    def legacy_entry_for_class_of(self, ref: str, path: str, cache: dict[tuple[str, str], list[str]]) -> ManifestEntry | None:
        if not path.endswith((".java", ".kt")):
            return None
        key = (ref, path)
        if key not in cache:
            try:
                source = read_blob(ref, path)
            except RuntimeError:
                source = ""
            cache[key] = extract_fqns(source)
        for fqn in cache[key]:
            if fqn in self.by_key and self.by_key[fqn].kind == "class":
                return self.by_key[fqn]
        return None


@dataclass
class FileDecision:
    status: str
    old_path: str
    new_path: str
    legacy: ManifestEntry | None = None
    bucket: str = REVIEW
    reason: str = ""
    requires_port: bool = False
    is_kmp: bool = False


@dataclass
class CommitTriage:
    commit: str
    subject: str
    files: list[FileDecision] = field(default_factory=list)
    verdict: str = SKIP
    actionable: int = 0

    @property
    def short(self) -> str:
        return self.commit[:9]


def parse_name_status(commit: str) -> list[tuple[str, str, str]]:
    out = run_git(
        "diff-tree", "--no-commit-id", "--name-status", "-r", "-M", commit
    )
    result: list[tuple[str, str, str]] = []
    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0]
        if status.startswith(("R", "C")) and len(parts) >= 3:
            result.append((status, parts[1], parts[2]))
        elif len(parts) >= 2:
            result.append((status, parts[1], parts[1]))
    return result


def added_lines(commit: str, *paths: str) -> list[str]:
    out = run_git(
        "diff-tree", "-p", "--no-commit-id", "--unified=0", "-M", commit, "--", *paths
    )
    lines: list[str] = []
    for line in out.splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            lines.append(line[1:])
    return lines


def is_unsafe_path(path: str) -> bool:
    lower = path.lower()
    if any(part in path for part in UNSAFE_PATH_PARTS):
        return True
    return any(token in lower for token in ("compose", "room3", "navigation3", "material3"))


def is_unsafe_diff(lines: list[str]) -> bool:
    text = "\n".join(lines)
    return any(pattern.search(text) for pattern in UNSAFE_CONTENT_PATTERNS)


def is_build_or_meta_path(path: str) -> bool:
    if path.startswith(BUILD_PATH_PREFIXES):
        return True
    name = os.path.basename(path)
    return name in BUILD_FILE_NAMES or name.endswith((".gradle", ".gradle.kts", ".toml"))


def is_resource_path(path: str) -> bool:
    return "/res/" in path or path.startswith(MAIN_RES_PREFIX) or path.startswith(LEGACY_RES_PREFIX)


def is_translation_strings_path(path: str) -> bool:
    return bool(TRANSLATION_STRINGS_PATH_RE.search(path))


def parse_translation_resource_blocks(text: str) -> dict[str, str]:
    blocks: dict[str, str] = {}
    for match in TRANSLATION_RESOURCE_BLOCK_RE.finditer(text):
        key = f"{match.group('tag')}/{match.group('name')}"
        blocks[key] = match.group(0).strip()
    return blocks


def changed_translation_keys(commit: str, old_path: str, new_path: str) -> set[str]:
    parent = run_git("rev-parse", f"{commit}^", check=False).strip()
    before_text = ""
    after_text = ""
    if parent:
        try:
            before_text = read_blob(parent, old_path)
        except RuntimeError:
            before_text = ""
    try:
        after_text = read_blob(commit, new_path)
    except RuntimeError:
        after_text = ""
    before = parse_translation_resource_blocks(before_text)
    after = parse_translation_resource_blocks(after_text)
    changed: set[str] = set()
    for key in set(before) | set(after):
        if before.get(key) != after.get(key):
            changed.add(key.split("/", 1)[1])
    return changed


def format_resource_keys(keys: set[str]) -> str:
    ordered = sorted(keys)
    shown = ordered[:MAX_KEYS_IN_REASON]
    suffix = f", ... (+{len(ordered) - len(shown)} more)" if len(ordered) > len(shown) else ""
    return ", ".join(shown) + suffix


def classify_translation_update(
    triage: Triage,
    commit: str,
    status: str,
    old_path: str,
    new_path: str,
) -> FileDecision | None:
    path = old_path if status.startswith("D") else new_path
    if not is_translation_strings_path(path):
        return None
    decision = FileDecision(status=status, old_path=old_path, new_path=new_path)
    changed = changed_translation_keys(commit, old_path, new_path)
    if not changed:
        return None
    referenced_in_legacy = triage.referenced_resource_keys()
    referenced = {key for key in changed if key in referenced_in_legacy}
    unreferenced = changed - referenced
    if not referenced:
        decision.bucket = SKIP
        decision.reason = (
            "translation update; changed keys not referenced in legacy code: "
            f"{format_resource_keys(unreferenced)}"
        )
        return decision
    if unreferenced:
        decision.bucket = REVIEW
        decision.reason = (
            "translation update; referenced keys in legacy code: "
            f"{format_resource_keys(referenced)}; unreferenced keys: "
            f"{format_resource_keys(unreferenced)}"
        )
        return decision
    return None


def is_app_main_code_path(path: str) -> bool:
    return is_app_code_path(path)


def is_app_code_path(path: str) -> bool:
    return path.startswith((MAIN_JAVA_PREFIX, "app/src/main/kotlin/")) and path.endswith(
        (".java", ".kt")
    )


def is_kmp_path(path: str) -> bool:
    return path.startswith((KMP_SHARED_PREFIX, KMP_DESKTOP_PREFIX, KMP_IOS_APP_PREFIX))


def is_shared_code_path(path: str) -> bool:
    return path.startswith(KMP_SHARED_PREFIX) and path.endswith((".java", ".kt"))


def normalize_source_for_similarity(source: str) -> str:
    """Strip package/import/comment noise before comparing moved source files."""
    lines: list[str] = []
    in_block_comment = False
    for raw_line in source.splitlines():
        line = raw_line.strip()
        if in_block_comment:
            if "*/" in line:
                in_block_comment = False
            continue
        if line.startswith("/*"):
            if "*/" not in line:
                in_block_comment = True
            continue
        if line.startswith("//") or line.startswith("*"):
            continue
        if not line or line.startswith(("package ", "import ")):
            continue
        lines.append(re.sub(r"\s+", " ", line))
    return "\n".join(lines)


def source_similarity(old_source: str, new_source: str) -> float:
    old_normalized = normalize_source_for_similarity(old_source)
    new_normalized = normalize_source_for_similarity(new_source)
    if not old_normalized and not new_normalized:
        return 1.0
    return difflib.SequenceMatcher(None, old_normalized, new_normalized).ratio()


def is_plain_kmp_code_move(
    old_path: str,
    new_path: str,
    old_source: str,
    new_source: str,
) -> tuple[bool, float]:
    if not (old_path.endswith((".java", ".kt")) and new_path.endswith((".java", ".kt"))):
        return False, 0.0
    old_shared = old_path.startswith(KMP_SHARED_PREFIX)
    new_shared = new_path.startswith(KMP_SHARED_PREFIX)
    old_app = is_app_code_path(old_path)
    new_app = is_app_code_path(new_path)
    if not ((old_app and new_shared) or (old_shared and new_app)):
        return False, 0.0

    similarity = source_similarity(old_source, new_source)
    if similarity < KMP_PLAIN_MOVE_MIN_SIMILARITY:
        return False, similarity
    new_source_lines = new_source.splitlines()
    if is_unsafe_diff(new_source_lines):
        return False, similarity
    if any(pattern.search(new_source) for pattern in KMP_SPECIFIC_PATTERNS):
        return False, similarity
    return True, similarity


def describe_plain_move(old_path: str, new_path: str, similarity: float) -> str:
    direction = "app -> shared" if old_path.startswith("app/") else "shared -> app"
    percent = int(round(similarity * 100))
    return (
        f"likely plain move {old_path} -> {new_path} ({direction}, similarity {percent}%, "
        "no KMP-specific additions); review for legacy compatibility"
    )


def kmp_area(path: str) -> str:
    if path.startswith(KMP_DESKTOP_PREFIX):
        return "desktop"
    if path.startswith(KMP_IOS_APP_PREFIX):
        return "other-platform/test"
    if "/composeResources/" in path or path.startswith("shared/src/commonMain/composeResources/"):
        return "compose-resources"
    if any(marker in path for marker in KMP_OTHER_SOURCE_SET_MARKERS):
        return "other-platform/test"
    if path.startswith(KMP_COMMON_CODE_PREFIXES):
        return "common"
    if path.startswith(KMP_ANDROID_CODE_PREFIXES):
        return "android"
    return "metadata/resources"


def contains_kmp_reference(lines: list[str]) -> bool:
    text = "\n".join(lines)
    return any(pattern.search(text) for pattern in KMP_REFERENCE_PATTERNS)


def classify_kmp_paths(
    decision: FileDecision,
    commit: str,
    old_path: str,
    new_path: str,
) -> FileDecision:
    decision.bucket = SKIP
    if is_kmp_path(old_path) != is_kmp_path(new_path):
        if old_path.endswith((".java", ".kt")) and new_path.endswith((".java", ".kt")):
            parent = run_git("rev-parse", f"{commit}^", check=False).strip()
            if parent:
                try:
                    old_source = read_blob(parent, old_path)
                    new_source = read_blob(commit, new_path)
                    plain_move, similarity = is_plain_kmp_code_move(
                        old_path, new_path, old_source, new_source
                    )
                except RuntimeError:
                    plain_move, similarity = False, 0.0
                if plain_move:
                    decision.bucket = REVIEW
                    decision.reason = describe_plain_move(old_path, new_path, similarity)
                    return decision
        decision.reason = (
            f"cross-module move between app and KMP module ({old_path} -> {new_path}); "
            "legacy has no shared KMP module (SDK 19)"
        )
        return decision

    target_path = new_path if not decision.status.startswith("D") else old_path
    area = kmp_area(target_path)
    decision.reason = (
        f"KMP {area} path; shared/KMP module is not available on the legacy SDK 19 branch"
    )
    return decision


def classify_file(
    triage: Triage,
    commit: str,
    status: str,
    old_path: str,
    new_path: str,
    fqn_cache: dict[tuple[str, str], list[str]],
) -> FileDecision:
    decision = FileDecision(status=status, old_path=old_path, new_path=new_path)
    decision.is_kmp = is_kmp_path(old_path) or is_kmp_path(new_path)
    is_rename = status.startswith("R") or old_path != new_path
    legacy = triage.legacy_entry_for_path(old_path) or triage.legacy_entry_for_path(new_path)
    if legacy is None and is_app_main_code_path(new_path):
        parent = run_git("rev-parse", f"{commit}^", check=False).strip()
        if parent:
            if status.startswith("D"):
                legacy = triage.legacy_entry_for_class_of(parent, old_path, fqn_cache)
            else:
                legacy = triage.legacy_entry_for_class_of(commit, new_path, fqn_cache)
    decision.legacy = legacy

    if is_unsafe_path(new_path) or is_unsafe_path(old_path):
        decision.bucket = SKIP
        decision.reason = "path matches Compose/Room3/Navigation3/legacy-excluded path"
        return decision

    translation_decision = classify_translation_update(
        triage, commit, status, old_path, new_path
    )
    if translation_decision is not None:
        translation_decision.legacy = legacy
        translation_decision.is_kmp = decision.is_kmp
        return translation_decision

    if legacy is not None:
        legacy_note = f"tracked legacy override: {legacy.legacy_path} ({legacy.status})"
        if status.startswith("D"):
            decision.bucket = ORPHAN
            decision.reason = f"{legacy_note}; upstream deleted the main counterpart"
            return decision
        if is_kmp_path(old_path) != is_kmp_path(new_path):
            decision.bucket = ORPHAN
            decision.reason = (
                f"{legacy_note}; upstream counterpart moved to KMP module ({new_path})"
            )
            return decision
        legacy_lines = added_lines(commit, old_path, new_path)
        if contains_kmp_reference(legacy_lines):
            decision.is_kmp = True
            decision.bucket = ORPHAN
            decision.reason = (
                f"{legacy_note}; upstream counterpart now depends on KMP shared module"
            )
            return decision
        unsafe = is_unsafe_diff(legacy_lines)
        if unsafe:
            decision.bucket = ORPHAN
            decision.reason = f"{legacy_note}; upstream counterpart rewritten using Compose/Room3/Navigation3"
            return decision
        if is_rename:
            decision.bucket = PORT
            decision.requires_port = True
            decision.reason = f"{legacy_note}; renamed/moved {old_path} -> {new_path}"
            return decision
        decision.bucket = APPLY
        decision.reason = f"{legacy_note}"
        return decision

    modified_lines = added_lines(
        commit, old_path, new_path) if old_path != new_path else added_lines(commit, new_path)
    if any(LEGACY_INCOMPATIBLE_DEPENDENCY_RE.search(line) for line in modified_lines):
        decision.bucket = SKIP
        decision.reason = (
            "adds OkHttp 5-only brotli/compression API; legacy pins "
            "OkHttp 3.12.13 for SDK 19"
        )
        return decision
    if contains_kmp_reference(modified_lines):
        decision.is_kmp = True
    if is_unsafe_diff(modified_lines):
        decision.bucket = SKIP
        decision.reason = "diff introduces Compose/Room3/Navigation3 or minSdk 23+ API"
        return decision

    if is_kmp_path(old_path) or is_kmp_path(new_path):
        return classify_kmp_paths(decision, commit, old_path, new_path)

    if decision.is_kmp:
        decision.bucket = SKIP
        decision.reason = (
            "app change depends on KMP shared module; legacy has no shared KMP module (SDK 19)"
        )
        return decision

    if status.startswith("D"):
        decision.bucket = REVIEW
        decision.reason = "deletion of an upstream file without a legacy override mapping"
        return decision

    if is_resource_path(new_path):
        if new_path.endswith((".xml", ".json", ".txt", ".csv")) or path_exists(
            triage.target_ref, new_path
        ):
            if new_path.endswith((".png", ".webp", ".jpg", ".jpeg", ".gif")):
                decision.bucket = APPLY
                decision.reason = "resource asset (image)"
            else:
                decision.bucket = APPLY
                decision.reason = "resource XML/data file"
            return decision

    if is_rename:
        decision.bucket = PORT
        decision.requires_port = True
        decision.reason = f"renamed/moved file {old_path} -> {new_path}"
        return decision

    if is_app_main_code_path(new_path) or is_app_main_code_path(old_path):
        lower = new_path.lower()
        if any(hint in lower for hint in SAFE_CODE_HINTS):
            decision.bucket = APPLY
            decision.reason = "non-Compose app code change"
        else:
            decision.bucket = REVIEW
            decision.reason = "app code change needs context review"
        return decision

    if is_build_or_meta_path(new_path):
        decision.bucket = REVIEW
        decision.reason = "build/config/meta file needs manual adaptation"
        return decision

    decision.bucket = REVIEW
    decision.reason = "no automatic safe/unsafe rule matched"
    return decision


def code_stem(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


def is_cross_module_code_pair(old_path: str, new_path: str) -> bool:
    old_shared = old_path.startswith(KMP_SHARED_PREFIX)
    new_shared = new_path.startswith(KMP_SHARED_PREFIX)
    old_app = is_app_code_path(old_path)
    new_app = is_app_code_path(new_path)
    if not (old_path.endswith((".java", ".kt")) and new_path.endswith((".java", ".kt"))):
        return False
    return (old_app and new_shared) or (old_shared and new_app)


def classify_commit_files(
    triage: Triage,
    commit: str,
    entries: list[tuple[str, str, str]],
    fqn_cache: dict[tuple[str, str], list[str]],
) -> list[FileDecision]:
    """Classify a commit's files, pairing split add/delete plain KMP code moves."""
    pair_decisions: dict[int, FileDecision] = {}
    paired_other: set[int] = set()
    parent = run_git("rev-parse", f"{commit}^", check=False).strip()
    if parent:
        candidates: list[tuple[float, int, int]] = []
        deleted = [
            (idx, old_path)
            for idx, (status, old_path, _) in enumerate(entries)
            if status.startswith("D")
        ]
        added = [
            (idx, new_path)
            for idx, (status, _, new_path) in enumerate(entries)
            if status.startswith("A")
        ]
        for del_idx, old_path in deleted:
            for add_idx, new_path in added:
                if not is_cross_module_code_pair(old_path, new_path):
                    continue
                if code_stem(old_path) != code_stem(new_path):
                    continue
                try:
                    old_source = read_blob(parent, old_path)
                    new_source = read_blob(commit, new_path)
                except RuntimeError:
                    continue
                plain_move, similarity = is_plain_kmp_code_move(
                    old_path, new_path, old_source, new_source
                )
                if plain_move:
                    candidates.append((similarity, del_idx, add_idx))

        for similarity, del_idx, add_idx in sorted(candidates, reverse=True):
            if del_idx in paired_other or add_idx in paired_other or del_idx in pair_decisions:
                continue
            old_path = entries[del_idx][1]
            new_path = entries[add_idx][2]
            legacy = triage.legacy_entry_for_path(old_path) or triage.legacy_entry_for_path(
                new_path
            )
            if legacy is not None:
                decision = FileDecision(
                    status="R",
                    old_path=old_path,
                    new_path=new_path,
                    legacy=legacy,
                    bucket=ORPHAN,
                    reason=(
                        f"tracked legacy override: {legacy.legacy_path} ({legacy.status}); "
                        f"upstream counterpart moved to KMP module ({new_path})"
                    ),
                    is_kmp=True,
                )
            else:
                decision = FileDecision(
                    status="R",
                    old_path=old_path,
                    new_path=new_path,
                    bucket=REVIEW,
                    reason=describe_plain_move(old_path, new_path, similarity),
                    is_kmp=True,
                )
            pair_decisions[del_idx] = decision
            paired_other.add(add_idx)

    decisions: list[FileDecision] = []
    for idx, (status, old_path, new_path) in enumerate(entries):
        if idx in paired_other:
            continue
        if idx in pair_decisions:
            decisions.append(pair_decisions[idx])
            continue
        decisions.append(
            classify_file(triage, commit, status, old_path, new_path, fqn_cache)
        )
    return decisions


def aggregate_verdict(files: list[FileDecision]) -> tuple[str, int]:
    buckets = {f.bucket for f in files}
    actionable = sum(1 for f in files if f.bucket in (APPLY, PORT))
    if not files:
        return SKIP, 0
    if buckets == {APPLY}:
        return APPLY, actionable
    if buckets == {SKIP}:
        return SKIP, 0
    if buckets == {ORPHAN}:
        return ORPHAN, 0
    if buckets == {REVIEW}:
        return REVIEW, 0
    if buckets == {PORT}:
        return PORT, actionable
    if APPLY in buckets and len(buckets) > 1:
        return MIXED, actionable
    if buckets == {SKIP, ORPHAN}:
        return ORPHAN, 0
    if PORT in buckets and buckets <= {PORT, REVIEW}:
        return PORT, actionable
    return REVIEW, actionable


def load_ledger(path: Path) -> dict[str, str]:
    decisions: dict[str, str] = {}
    if not path.exists():
        return decisions
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("commit\t"):
            continue
        parts = line.split("\t", 2)
        if parts:
            decisions[parts[0]] = parts[1] if len(parts) > 1 else ""
    return decisions


def record_decision(path: Path, commit: str, decision: str, reason: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(LEDGER_HEADER, encoding="utf-8")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{commit}\t{decision}\t{reason}\n")


def ledger_matches(ledger: dict[str, str], commit: str) -> bool:
    for recorded in ledger:
        if recorded == commit or commit.startswith(recorded) or recorded.startswith(commit):
            return True
    return False


def list_commits(base: str, target: str) -> list[str]:
    out = run_git("rev-list", "--reverse", "--no-merges", f"{base}..{target}")
    return [line.strip() for line in out.splitlines() if line.strip()]


def commit_subject(commit: str) -> str:
    return run_git("show", "-s", "--format=%s", commit).strip()


def format_diff(commit: str, path: str) -> str:
    out = run_git(
        "diff-tree", "-p", "--no-commit-id", "--unified=3", "-M", commit, "--", path,
        check=False,
    )
    return out.rstrip()


def write_report(
    triage: Triage,
    base_ref: str,
    target_ref: str,
    commits: list[CommitTriage],
    skipped_commits: int,
    report_path: Path,
    ledger_path: Path,
    ledger: dict[str, str],
    include_diffs: bool,
) -> None:
    commit_counts: dict[str, int] = {}
    file_counts: dict[str, int] = {}
    kmp_counts: dict[str, int] = {}
    for commit in commits:
        commit_counts[commit.verdict] = commit_counts.get(commit.verdict, 0) + 1
        for f in commit.files:
            file_counts[f.bucket] = file_counts.get(f.bucket, 0) + 1
            if f.is_kmp:
                kmp_counts[f.bucket] = kmp_counts.get(f.bucket, 0) + 1
    manifest_counts: dict[str, int] = {}
    for entry in triage.entries:
        manifest_counts[entry.status] = manifest_counts.get(entry.status, 0) + 1

    lines: list[str] = []
    lines.append("# BravePipe Legacy Triage Report\n\n")
    lines.append(f"Generated: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  \n")
    lines.append(f"Base: `{base_ref}`  \n")
    lines.append(f"Target: `{target_ref}`  \n")
    lines.append(f"Manifest: `{triage.manifest_path}`  \n")
    lines.append(f"Ledger: `{ledger_path}` ({len(ledger)} recorded decisions)  \n\n")

    lines.append("## Summary\n\n")
    lines.append("| Level | Bucket | Count |\n")
    lines.append("|-------|--------|-------|\n")
    for bucket in (APPLY, MIXED, PORT, REVIEW, ORPHAN, SKIP):
        lines.append(f"| Commit | {bucket} | {commit_counts.get(bucket, 0)} |\n")
    for bucket in (APPLY, PORT, REVIEW, ORPHAN, SKIP):
        lines.append(f"| File | {bucket} | {file_counts.get(bucket, 0)} |\n")
    for bucket in (APPLY, PORT, REVIEW, ORPHAN, SKIP):
        lines.append(f"| File (KMP) | {bucket} | {kmp_counts.get(bucket, 0)} |\n")
    lines.append(f"\nSkipped commits already in ledger: {skipped_commits}\n\n")

    lines.append("### Legacy manifest status\n\n")
    lines.append("| Status | Count |\n|--------|-------|\n")
    for status, count in sorted(manifest_counts.items()):
        lines.append(f"| {status} | {count} |\n")
    lines.append("\n")

    lines.append(
        "Buckets: `APPLY` safe to cherry-pick/checkout, `PORT` rename/move to port to the legacy "
        "override path, `REVIEW` needs human judgement, `ORPHAN` legacy override lost its "
        "upstream counterpart, `SKIP` introduces Compose/Room3/Navigation3/minSdk 23+ or is "
        "KMP-only (shared/iosApp/desktop/test/platform resources or KMP dependencies). "
        "All shared/KMP module changes are treated as unsafe for the SDK 19 legacy branch.\n\n"
    )
    lines.append(
        "Prefer `./scripts/brave-legacy-apply.py` to choose commits from this report and apply "
        "them with the shared triage rules. The commands below are manual fallback suggestions "
        "only. Legacy flavor resource overrides still present under `app/src/braveLegacy/res/` "
        "must be ported manually when needed.\n\n"
    )

    lines.append("## Commit digest\n\n")
    if not commits:
        lines.append("(no new commits)\n")
    for commit in commits:
        lines.append("<details>\n")
        summary = commit.subject.replace("\n", " ")
        lines.append(
            f"<summary><code>{commit.short}</code> <strong>{commit.verdict}</strong> — "
            f"{summary}</summary>\n\n"
        )
        for f in commit.files:
            path = f.new_path if f.status != "D" else f.old_path
            old_note = f" (`{f.old_path}` → `{f.new_path}`)" if f.old_path != f.new_path else ""
            lines.append(f"- **{f.bucket}** `{path}`{old_note} — {f.reason}\n")
        lines.append("\n")

        actionable = [f for f in commit.files if f.bucket in (APPLY, PORT, REVIEW)]
        if actionable and include_diffs:
            lines.append("```diff\n")
            for f in actionable:
                path = f.new_path if not f.status.startswith("D") else f.old_path
                if f.bucket == APPLY and f.legacy is not None:
                    lines.append(f"# {f.legacy.legacy_path}: port to legacy override\n")
                diff = format_diff(commit.commit, path)
                if diff:
                    lines.append(diff + "\n")
            lines.append("```\n\n")

        if any(f.bucket == APPLY for f in commit.files):
            lines.append("Suggested commands:\n\n```bash\n")
            non_apply = any(f.bucket in (SKIP, REVIEW, ORPHAN, PORT) for f in commit.files)
            if not non_apply and all(f.bucket == APPLY for f in commit.files):
                lines.append(f"git cherry-pick {commit.commit}\n")
            else:
                for f in commit.files:
                    if f.bucket != APPLY:
                        continue
                    if f.old_path != f.new_path:
                        paths = f"{f.old_path} {f.new_path}"
                    else:
                        paths = f.new_path
                    lines.append(
                        f"git diff {commit.commit}^ {commit.commit} -- {paths} | "
                        "git apply --3way\n"
                    )
                    if f.legacy is not None:
                        lines.append(
                            f"# resource override present at {f.legacy.legacy_path}; "
                            "port manually if needed\n"
                        )
            lines.append("```\n\n")
        lines.append("</details>\n\n")

    if triage.entries:
        lines.append("## Legacy class/resource manifest\n\n")
        lines.append("| Kind | Key | Legacy path | Status | Current target path |\n")
        lines.append("|------|-----|-------------|--------|---------------------|\n")
        for entry in triage.entries:
            lines.append(
                f"| {entry.kind} | `{entry.key}` | `{entry.legacy_path}` | {entry.status} | "
                f"`{entry.target_path or ''}` |\n"
            )

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=None, help="legacy baseline ref (default: legacy-vetted, legacy-fork-base)")
    parser.add_argument("--target", default="dev", help="modern target ref (default: dev)")
    parser.add_argument("--ledger", default="legacy-triage-ledger.tsv")
    parser.add_argument("--manifest", default="scripts/legacy-class-manifest.tsv")
    parser.add_argument("--report", default=None)
    parser.add_argument("--no-diffs", action="store_true", help="omit diff hunks from report")
    parser.add_argument("--update-manifest", action="store_true")
    parser.add_argument(
        "--record", nargs=3, metavar=("COMMIT", "DECISION", "REASON"),
        help="append a decision to the ledger and exit",
    )
    args = parser.parse_args()

    ledger_path = Path(args.ledger)
    if args.record:
        record_decision(ledger_path, *args.record)
        print(f"Recorded in {ledger_path}: {args.record[0]} -> {args.record[1]}")
        return 0

    if args.base:
        base_ref = args.base
    elif git_has_ref("legacy-vetted"):
        base_ref = "legacy-vetted"
    elif git_has_ref("legacy-fork-base"):
        base_ref = "legacy-fork-base"
    else:
        print("No base ref found (use --base)", file=sys.stderr)
        return 2

    triage = Triage(base_ref, args.target, Path(args.manifest))
    if args.update_manifest or not Path(args.manifest).exists():
        triage.write_manifest()

    ledger = load_ledger(ledger_path)
    commits: list[CommitTriage] = []
    skipped = 0
    fqn_cache: dict[tuple[str, str], list[str]] = {}
    for commit in list_commits(base_ref, args.target):
        if ledger_matches(ledger, commit):
            skipped += 1
            continue
        entries = parse_name_status(commit)
        files = classify_commit_files(triage, commit, entries, fqn_cache)
        verdict, actionable = aggregate_verdict(files)
        commits.append(
            CommitTriage(commit, commit_subject(commit), files, verdict, actionable)
        )

    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    report_path = (
        Path(args.report)
        if args.report
        else Path(DEFAULT_REPORT_DIR) / f"legacy-triage-report-{timestamp}.md"
    )
    write_report(
        triage,
        base_ref,
        args.target,
        commits,
        skipped,
        report_path,
        ledger_path,
        ledger,
        not args.no_diffs,
    )
    print(f"Report: {report_path}")
    print(f"Commits triaged: {len(commits)} (skipped ledger: {skipped})")
    counts: dict[str, int] = {}
    for commit in commits:
        counts[commit.verdict] = counts.get(commit.verdict, 0) + 1
    print("Commit verdicts: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    file_counts: dict[str, int] = {}
    kmp_counts: dict[str, int] = {}
    for commit in commits:
        for f in commit.files:
            file_counts[f.bucket] = file_counts.get(f.bucket, 0) + 1
            if f.is_kmp:
                kmp_counts[f.bucket] = kmp_counts.get(f.bucket, 0) + 1
    print("File buckets: " + ", ".join(f"{k}={v}" for k, v in sorted(file_counts.items())))
    print("KMP file buckets: " + ", ".join(f"{k}={v}" for k, v in sorted(kmp_counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
