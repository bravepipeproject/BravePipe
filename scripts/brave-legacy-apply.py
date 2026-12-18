#!/usr/bin/env python3
#
# SPDX-FileCopyrightText: 2026 BravePipe contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Interactive helper to apply commits listed in a legacy triage report.
#
# Usage:
#   ./scripts/brave-legacy-apply.py
#   ./scripts/brave-legacy-apply.py --report legacy-triage-report-YYYYMMDD-HHMMSS.md
#   ./scripts/brave-legacy-apply.py --allow-review
#   ./scripts/brave-legacy-apply.py --force
#
# The helper is intentionally conservative:
#   - must run on the `legacy` branch with a clean index
#   - allows only local changes to settings.gradle.kts and the triage ledger
#   - never touches settings.gradle.kts
#   - applies APPLY files only by default
#   - stops on the first conflict and records only successful commits
#
# Exit code is 0 on success.

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

sys.dont_write_bytecode = True

SCRIPT_NAME = "scripts/brave-legacy-apply.py"
REPORT_DIR = "doc/legacy/reports"
REPORT_GLOB = "legacy-triage-report-*.md"
TARGET_BRANCH = "legacy"
PROTECTED_PATHS = frozenset({"settings.gradle.kts"})
ALLOWED_UNSTAGED_PATHS = frozenset({"settings.gradle.kts"})
REPORT_SUMMARY_RE = re.compile(
    r"<summary><code>([0-9a-f]{7,40})</code> <strong>([A-Z]+)</strong> — ([^\n]*?)</summary>"
)
REPORT_META_RE = {
    key: re.compile(rf"^{key}: `([^`]+)`", re.M)
    for key in ("Base", "Target", "Manifest", "Ledger")
}
COMMIT_LIST_LINE_RE = re.compile(
    r"^\s*\d+\.\s+([0-9a-f]{7,40})\s+([A-Z]+)\s+(.*)$"
)
COMMIT_LIST_REPORT_RE = re.compile(r"^Report:\s*(\S+)", re.M)
INCOMPATIBLE_LEGACY_DEPENDENCY_RE = re.compile(
    r"\bokhttp[-.]brotli\b|\bokhttp3\.brotli\b|"
    r"\bCompressionInterceptor\b|\bokhttp3\.Gzip\b|"
    r"okhttp\.brotli",
    re.I,
)
BUILD_HINTS = (
    "./gradlew prepareLegacyFlavor",
    "./gradlew assembleBraveLegacyDebug",
    "./gradlew unPrepareLegacyFlavor",
)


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


def git_succeeds(*args: str) -> bool:
    return subprocess.run(
        ["git", *args], capture_output=True, check=False
    ).returncode == 0


def operation_in_progress() -> bool:
    for ref in ("CHERRY_PICK_HEAD", "REBASE_HEAD", "MERGE_HEAD"):
        if subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", ref],
            capture_output=True,
            check=False,
        ).returncode == 0:
            return True
    for name in ("rebase-apply", "rebase-merge"):
        path = Path(run_git("rev-parse", "--git-path", name).strip())
        if path.exists():
            return True
    return False


@dataclass
class BraveReportCommit:
    short: str
    verdict: str
    subject: str


@dataclass
class BraveReportMeta:
    base_ref: str
    target_ref: str
    manifest_path: str
    ledger_path: str


@dataclass
class BraveApplyPlan:
    report_commit: BraveReportCommit
    full_commit: str
    verdict: str
    method: str = "patches"
    files_to_apply: list = field(default_factory=list)
    omitted: list[tuple[object, str]] = field(default_factory=list)
    blocked: str | None = None


def parse_report(path: Path) -> tuple[BraveReportMeta, list[BraveReportCommit]]:
    text = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    for key, pattern in REPORT_META_RE.items():
        match = pattern.search(text)
        if match is None:
            raise RuntimeError(f"report {path} is missing metadata: {key}")
        meta[key] = match.group(1)
    commits = [
        BraveReportCommit(match.group(1), match.group(2), match.group(3).strip())
        for match in REPORT_SUMMARY_RE.finditer(text)
    ]
    return (
        BraveReportMeta(
            base_ref=meta["Base"],
            target_ref=meta["Target"],
            manifest_path=meta["Manifest"],
            ledger_path=meta["Ledger"],
        ),
        commits,
    )


def parse_commit_list(path: Path) -> tuple[str | None, list[BraveReportCommit]]:
    text = path.read_text(encoding="utf-8")
    report_match = COMMIT_LIST_REPORT_RE.search(text)
    commits: list[BraveReportCommit] = []
    for line in text.splitlines():
        match = COMMIT_LIST_LINE_RE.match(line)
        if match is None:
            continue
        commits.append(
            BraveReportCommit(
                match.group(1), match.group(2), match.group(3).strip()
            )
        )
    if not commits:
        raise RuntimeError(f"commit list {path} contains no commit entries")
    return (
        report_match.group(1) if report_match else None,
        commits,
    )


def latest_report() -> Path:
    reports: list[Path] = []
    for directory in (Path(REPORT_DIR), Path(".")):
        if directory.exists():
            reports.extend(directory.glob(REPORT_GLOB))
    reports = sorted(set(reports), key=lambda p: p.name)
    if not reports:
        raise RuntimeError(
            "no legacy-triage-report-*.md found; run ./scripts/legacy-triage.py first"
        )
    return reports[-1]


def resolve_ledger_path(meta: BraveReportMeta, override: str | None) -> Path:
    return Path(override) if override else Path(meta.ledger_path)


def check_repository_state(triage_mod: ModuleType, ledger_path: Path) -> str | None:
    branch = subprocess.run(
        ["git", "symbolic-ref", "--short", "--quiet", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if branch != TARGET_BRANCH:
        return f"must be on branch {TARGET_BRANCH!r} (current: {branch or 'detached HEAD'})"
    if operation_in_progress():
        return "a cherry-pick/merge/rebase is already in progress; finish or abort it first"
    if not git_succeeds("diff", "--cached", "--quiet"):
        return "the git index has staged changes; unstage them before applying"

    allowed = set(ALLOWED_UNSTAGED_PATHS)
    try:
        allowed.add(str(ledger_path.resolve().relative_to(Path.cwd().resolve())))
    except ValueError:
        pass
    status_out = run_git("status", "--porcelain=v1", "--untracked-files=no")
    for line in status_out.splitlines():
        if not line:
            continue
        code = line[:2]
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if code[0] != " ":
            return f"staged change blocks apply: {path}"
        if path not in allowed:
            return f"uncommitted tracked change blocks apply: {path}"
    return None


def prompt_selection(commits: list[BraveReportCommit]) -> list[int] | None:
    if not commits:
        print("No unrecorded commits in the triage report.")
        return None
    for index, commit in enumerate(commits, start=1):
        print(f"{index:3d}. {commit.short} {commit.verdict:<6} {commit.subject}")
    print()
    raw = input(
        "Select commit numbers (space/comma separated), or q to quit: "
    ).strip()
    if not raw or raw.lower() in ("q", "quit"):
        return None
    tokens = raw.replace(",", " ").split()
    selected: list[int] = []
    for token in tokens:
        try:
            number = int(token)
        except ValueError:
            print(f"Invalid commit number: {token}", file=sys.stderr)
            return None
        if number < 1 or number > len(commits):
            print(f"Commit number out of range: {number}", file=sys.stderr)
            return None
        if number not in selected:
            selected.append(number)
    return sorted(selected)


def decision_primary_path(decision: object) -> str:
    return decision.old_path if decision.status.startswith("D") else decision.new_path


def decision_paths(decision: object) -> list[str]:
    paths = [decision.old_path]
    if decision.new_path != decision.old_path:
        paths.append(decision.new_path)
    return paths


def classify_live(
    triage_mod: ModuleType,
    triage: object,
    full_commit: str,
) -> tuple[str, list]:
    entries = triage_mod.parse_name_status(full_commit)
    files = triage_mod.classify_commit_files(triage, full_commit, entries, {})
    verdict, _ = triage_mod.aggregate_verdict(files)
    return verdict, files


def build_plan(
    triage_mod: ModuleType,
    report_commit: BraveReportCommit,
    full_commit: str,
    verdict: str,
    files: list,
    allow_review: bool,
    force: bool,
) -> BraveApplyPlan:
    plan = BraveApplyPlan(report_commit, full_commit, verdict)
    if verdict == triage_mod.REVIEW and not (allow_review or force):
        plan.blocked = "REVIEW commit requires --allow-review"
    elif (
        verdict in (triage_mod.SKIP, triage_mod.ORPHAN, triage_mod.PORT)
        and not force
    ):
        plan.blocked = f"{verdict} commit requires --force"

    if force:
        allowed_buckets = {
            triage_mod.APPLY,
            triage_mod.REVIEW,
            triage_mod.PORT,
            triage_mod.ORPHAN,
            triage_mod.SKIP,
        }
    elif allow_review:
        allowed_buckets = {triage_mod.APPLY, triage_mod.REVIEW}
    else:
        allowed_buckets = {triage_mod.APPLY}

    for decision in files:
        paths = decision_paths(decision)
        if any(path in PROTECTED_PATHS for path in paths):
            plan.omitted.append((decision, "protected path (never touched)"))
        elif decision.is_kmp and not force:
            plan.omitted.append((decision, "KMP file requires --force"))
        elif decision.bucket not in allowed_buckets:
            plan.omitted.append(
                (decision, f"{decision.bucket} omitted by current selection mode")
            )
        else:
            plan.files_to_apply.append(decision)

    if plan.blocked:
        return plan
    if not plan.files_to_apply:
        plan.blocked = "no applicable files remain"
        return plan

    if not force:
        for decision in plan.files_to_apply:
            added = triage_mod.added_lines(
                full_commit, *decision_paths(decision)
            )
            if any(INCOMPATIBLE_LEGACY_DEPENDENCY_RE.search(line) for line in added):
                plan.blocked = (
                    "adds OkHttp 5-only brotli/compression API; legacy pins "
                    "OkHttp 3.12.13 for SDK 19 (use --force to override)"
                )
                return plan

    all_files_applied = len(plan.files_to_apply) == len(files)
    all_apply = all(d.bucket == triage_mod.APPLY for d in plan.files_to_apply)
    if verdict == triage_mod.APPLY and all_files_applied and all_apply:
        plan.method = "cherry-pick"
    return plan


def print_plan(plan: BraveApplyPlan) -> None:
    print(
        f"\n{plan.report_commit.short} {plan.verdict} — {plan.report_commit.subject}"
    )
    if plan.blocked:
        print(f"  BLOCKED: {plan.blocked}")
        return
    print(f"  method: {plan.method}")
    for decision in plan.files_to_apply:
        path = decision_primary_path(decision)
        print(f"  apply  {decision.bucket:<6} {path} — {decision.reason}")
    for decision, reason in plan.omitted:
        path = decision_primary_path(decision)
        print(f"  omit   {decision.bucket:<6} {path} — {reason}")


def apply_cherry_pick(plan: BraveApplyPlan) -> bool:
    result = subprocess.run(
        ["git", "cherry-pick", plan.full_commit],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        if result.stdout.strip():
            print(result.stdout.strip(), file=sys.stderr)
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr)
        print(
            f"Stopped on {plan.report_commit.short}. Resolve and commit manually "
            "(git cherry-pick --continue) or abort (git cherry-pick --abort); "
            "the ledger was not updated.",
            file=sys.stderr,
        )
        return False
    return True


def apply_patch_files(plan: BraveApplyPlan) -> bool:
    parent = run_git("rev-parse", f"{plan.full_commit}^").strip()
    touched_paths: list[str] = []
    for decision in plan.files_to_apply:
        paths = decision_paths(decision)
        diff_proc = subprocess.run(
            ["git", "diff", parent, plan.full_commit, "--", *paths],
            capture_output=True,
            check=False,
        )
        if diff_proc.returncode != 0:
            print(
                f"git diff failed for {decision_primary_path(decision)}: "
                f"{diff_proc.stderr.decode(errors='replace').strip()}",
                file=sys.stderr,
            )
            return False
        if not diff_proc.stdout.strip():
            print(
                f"No diff produced for {decision_primary_path(decision)}; stopping.",
                file=sys.stderr,
            )
            return False
        apply_proc = subprocess.run(
            ["git", "apply", "--3way"],
            input=diff_proc.stdout,
            capture_output=True,
            check=False,
        )
        if apply_proc.returncode != 0:
            if apply_proc.stdout.strip():
                print(
                    apply_proc.stdout.decode(errors="replace").strip(),
                    file=sys.stderr,
                )
            if apply_proc.stderr.strip():
                print(
                    apply_proc.stderr.decode(errors="replace").strip(),
                    file=sys.stderr,
                )
            print(
                f"Stopped on conflict applying {decision_primary_path(decision)} from "
                f"{plan.report_commit.short}. Resolve manually; the ledger was not "
                "updated for this commit.",
                file=sys.stderr,
            )
            return False
        for path in paths:
            if path not in touched_paths:
                touched_paths.append(path)
    add_result = subprocess.run(
        ["git", "add", "-A", "--", *touched_paths],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if add_result.returncode != 0:
        print(add_result.stderr.strip(), file=sys.stderr)
        return False
    commit_result = subprocess.run(
        ["git", "commit", "-C", plan.full_commit],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if commit_result.returncode != 0:
        if commit_result.stdout.strip():
            print(commit_result.stdout.strip(), file=sys.stderr)
        if commit_result.stderr.strip():
            print(commit_result.stderr.strip(), file=sys.stderr)
        print(
            f"Commit failed after applying {plan.report_commit.short}; "
            "the ledger was not updated.",
            file=sys.stderr,
        )
        return False
    return True


def record_applied(
    triage_mod: ModuleType,
    ledger_path: Path,
    plan: BraveApplyPlan,
) -> None:
    if plan.method == "cherry-pick":
        reason = f"applied via {SCRIPT_NAME} (cherry-pick)"
    else:
        reason = (
            f"applied via {SCRIPT_NAME} ({len(plan.files_to_apply)}/"
            f"{len(plan.files_to_apply) + len(plan.omitted)} file patches, "
            f"{len(plan.omitted)} omitted)"
        )
    triage_mod.record_decision(
        ledger_path, plan.report_commit.short, "applied", reason
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report",
        default=None,
        help="triage report (default: latest legacy-triage-report-*.md)",
    )
    parser.add_argument(
        "--list",
        default=None,
        help="commit list file (applies entries marked APPLY)",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="skip the final confirmation prompt",
    )
    parser.add_argument(
        "--ledger",
        default=None,
        help="ledger TSV (default: ledger path recorded in the report)",
    )
    parser.add_argument(
        "--allow-review",
        action="store_true",
        help="also apply REVIEW file patches (KMP files still need --force)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="allow SKIP/ORPHAN/PORT/KMP and REVIEW commits explicitly",
    )
    args = parser.parse_args()

    try:
        triage_mod = load_triage_module()
        root = Path(run_git("rev-parse", "--show-toplevel").strip())
        os.chdir(root)
        list_report: str | None = None
        list_commits: list[BraveReportCommit] = []
        if args.list:
            list_report, list_commits = parse_commit_list(Path(args.list))
        if args.report:
            report_path = Path(args.report)
        elif list_report:
            candidate = Path(list_report)
            if not candidate.exists():
                fallback = Path(REPORT_DIR) / candidate.name
                if fallback.exists():
                    candidate = fallback
            report_path = candidate if candidate.exists() else latest_report()
        else:
            report_path = latest_report()
        meta, report_commits = parse_report(report_path)
        ledger_path = resolve_ledger_path(meta, args.ledger)
        state_error = check_repository_state(triage_mod, ledger_path)
        if state_error:
            print(f"Cannot apply: {state_error}", file=sys.stderr)
            return 2

        ledger = triage_mod.load_ledger(ledger_path)
        source_commits = report_commits
        if args.list:
            source_commits = [
                commit for commit in list_commits if commit.verdict == "APPLY"
            ]
        available = [
            commit
            for commit in source_commits
            if not triage_mod.ledger_matches(ledger, commit.short)
        ]
        print(f"Report: {report_path}")
        print(
            f"Base: {meta.base_ref}  Target: {meta.target_ref}  "
            f"Ledger: {ledger_path}"
        )
        if args.list and args.yes:
            selected_indices = list(range(1, len(available) + 1))
        else:
            selected_indices = prompt_selection(available)
        if selected_indices is None:
            print("Cancelled.")
            return 0

        selected = [available[index - 1] for index in selected_indices]
        triage = triage_mod.Triage(
            meta.base_ref, meta.target_ref, Path(meta.manifest_path)
        )
        plans: list[BraveApplyPlan] = []
        for report_commit in selected:
            full_commit = run_git(
                "rev-parse", "--verify", f"{report_commit.short}^{{commit}}"
            ).strip()
            verdict, files = classify_live(triage_mod, triage, full_commit)
            plans.append(
                build_plan(
                    triage_mod,
                    report_commit,
                    full_commit,
                    verdict,
                    files,
                    args.allow_review,
                    args.force,
                )
            )

        for plan in plans:
            print_plan(plan)
        if args.list:
            blocked = [plan for plan in plans if plan.blocked]
            if blocked:
                print(
                    f"\nSkipping {len(blocked)} blocked commit(s) from the list.",
                    file=sys.stderr,
                )
            plans = [plan for plan in plans if not plan.blocked]
            if not plans:
                return 1
        elif any(plan.blocked for plan in plans):
            print(
                "\nSelection contains blocked commit(s); nothing was applied.",
                file=sys.stderr,
            )
            return 1
        if not args.yes:
            answer = input("\nApply these commits? [y/N] ").strip().lower()
            if answer not in ("y", "yes"):
                print("Cancelled.")
                return 0

        for plan in plans:
            print(f"\nApplying {plan.report_commit.short} ({plan.method})...")
            if plan.method == "cherry-pick":
                succeeded = apply_cherry_pick(plan)
            else:
                succeeded = apply_patch_files(plan)
            if not succeeded:
                return 1
            record_applied(triage_mod, ledger_path, plan)
            print(f"Applied {plan.report_commit.short} and recorded in {ledger_path}")
            print(run_git("log", "-1", "--format=%h %s").strip())

        print("\nDone. Run the legacy build in separate steps:")
        for command in BUILD_HINTS:
            print(f"  {command}")
        return 0
    except (RuntimeError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
