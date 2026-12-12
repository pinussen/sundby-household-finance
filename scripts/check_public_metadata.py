#!/usr/bin/env python3
"""Read-only Git email policy gate. Never print identities or commit messages.

This is NOT a secrets, person-name or financial-data scanner. --all covers only
locally available refs, not inaccessible/deleted remote objects or CI artifacts.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess

USER_NOREPLY = re.compile(r"(?:[0-9]+\+)?[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?@users\.noreply\.github\.com", re.ASCII)
IDENTITY = re.compile(rb".+ <([^<>\r\n]+)> [0-9]+ [+-][0-9]{4}")


def approved_email(value: str) -> bool:
    # GitHub's verified web-flow committer uses this service noreply address.
    return value == "noreply@github.com" or USER_NOREPLY.fullmatch(value) is not None


def identity_findings(raw: bytes) -> list[str]:
    headers = raw.split(b"\n\n", 1)[0].splitlines()
    findings = []
    for role in ("author", "committer"):
        prefix = role.encode() + b" "
        matches = [line[len(prefix):] for line in headers if line.startswith(prefix)]
        if len(matches) != 1:
            findings.append(role + "_identity_missing_or_ambiguous")
            continue
        match = IDENTITY.fullmatch(matches[0])
        if match is None:
            findings.append(role + "_identity_malformed")
            continue
        try:
            email = match[1].decode("ascii")
        except UnicodeDecodeError:
            email = ""
        if not approved_email(email):
            findings.append(role + "_email_not_github_noreply")
    return findings


def git(repo: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "--no-replace-objects", "-C", str(repo), *args],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0"),
    ).stdout


def inspect(repo: Path, revision: str | None) -> dict:
    if git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("shallow_repository_not_accepted")
    # Reject partial/promisor setups instead of letting an object read fetch/write.
    try:
        partial = git(repo, "config", "--get-regexp", r"^(extensions\.partialclone|remote\..*\.promisor)$")
    except subprocess.CalledProcessError as exc:
        if exc.returncode != 1:
            raise
        partial = b""
    if partial.strip():
        raise ValueError("partial_or_promisor_repository_not_accepted")
    args = ["rev-list", "--all"] if revision is None else ["rev-list", "--end-of-options", revision]
    commits = git(repo, *args).decode("ascii").splitlines()
    if not commits:
        raise ValueError("empty_commit_selection")
    findings = []
    for commit in commits:
        reasons = identity_findings(git(repo, "cat-file", "commit", commit))
        if reasons:
            findings.append({"commit": commit, "reasons": reasons})
    return {
        "scope": "local_refs" if revision is None else "explicit_revision_or_range",
        "checked_commits": len(commits),
        "noncompliant_commits": len(findings),
        "findings": findings,
        "limitations": ["email_policy_only", "names_and_contents_not_reviewed", "unavailable_remote_objects_not_covered"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="All locally available refs; fetch authorized remote refs first")
    group.add_argument("--range", dest="revision", help="Git revision/range, e.g. origin/main..HEAD")
    args = parser.parse_args(argv)
    try:
        report = inspect(args.repo, args.revision)
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        # Git stderr may contain a private path/ref; do not emit it to CI.
        print(json.dumps({"error": "metadata_check_incomplete", "hint": "Check Git access, full history and a nonempty selection privately"}))
        return 2
    print(json.dumps(report, indent=2))
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
