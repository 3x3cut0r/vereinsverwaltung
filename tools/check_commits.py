"""Shared Conventional Commits policy for commit-msg and GitHub Actions."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

HEADER = re.compile(
    r"(?:feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)"
    r"(?:\([a-z0-9]+(?:-[a-z0-9]+)*\))?!?: (?P<summary>\S(?:.*\S)?)"
)
# Support both SHA-1 (40 hex) and SHA-256 (64 hex) repository object formats.
SHA = re.compile(r"[a-f0-9]{40}|[a-f0-9]{64}")
ZERO_SHAS = frozenset({"0" * 40, "0" * 64})
WORKBOOK = "examples/blsv-export.xls"
WORKBOOK_SHA256 = "f9ab2565f4c8a179f01ad6405542e36bc17cda960a730e7dd386a9d444aba67a"
ALLOWED_EXAMPLES = frozenset(
    {"blsv-export.csv", "member-export-20261022-1042.csv", "youth-membership-application"}
)
PRIVATE_PATH = re.compile(
    r"(^|/)\.env($|\.(?!example$|sample$))"
    r"|(^|/)[^/]*\.(?:key|pem|p12|pfx|sqlite3|dump)$"
    r"|^(?:backups|imports|exports|media|pgdata)/",
    re.IGNORECASE,
)


def is_private_path(name: str) -> bool:
    """Mirror the staged-file policy of .pre-commit-config.yaml for history checks."""
    if PRIVATE_PATH.search(name):
        return True
    return name.startswith("examples/") and Path(name).name not in ALLOWED_EXAMPLES


def validate_private_path(name: str, revision: str = "") -> None:
    """Check the actual Git blob in the index or historical commit, not the working copy."""
    if name == WORKBOOK:
        blob = subprocess.check_output(["git", "cat-file", "blob", f"{revision}:{WORKBOOK}"])
        if hashlib.sha256(blob).hexdigest() == WORKBOOK_SHA256:
            return
    raise ValueError(f"Blocked private path or unreviewed example: {name!r}")


def validate_message(message: str) -> None:
    lines = message.splitlines()
    header = lines[0] if lines else ""
    match = HEADER.fullmatch(header)
    if not match or not header.isprintable() or len(header) > 100:
        raise ValueError("Expected type(scope): summary, max 100 characters. See .gitmessage.")
    summary = match["summary"].casefold().rstrip(".!")
    if not any(c.isalpha() for c in summary) or summary in {"wip", "fix", "update", "changes"}:
        raise ValueError("Describe the specific change, not a placeholder.")
    if len(lines) > 1 and lines[1]:
        raise ValueError("Separate the subject from the body with a blank line.")
    for line in lines[2:]:
        if line.startswith(("BREAKING CHANGE:", "BREAKING-CHANGE:")):
            if not re.fullmatch(r"BREAKING[ -]CHANGE: \S.*", line):
                raise ValueError("Explain the breaking change after the footer token.")


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], encoding="utf-8")


def is_ancestor(revision: str, reference: str) -> bool:
    try:
        git("merge-base", "--is-ancestor", revision, reference)
    except subprocess.CalledProcessError:
        return False
    return True


def validate_commit_message(sha: str) -> None:
    message = git("show", "-s", "--format=%B", sha, "--")
    # GitHub's default two-parent merge puts the PR title in the body.
    subject, _, body = message.partition("\n\n")
    if re.fullmatch(r"Merge pull request #[0-9]+ from \S+/\S+", subject):
        parents = git("show", "-s", "--format=%P", sha, "--").split()
        if len(parents) == 2:
            message = body
    validate_message(message)


def check_range(base: str, head: str) -> None:
    if not SHA.fullmatch(base) or not SHA.fullmatch(head) or base in ZERO_SHAS or head in ZERO_SHAS:
        raise ValueError("Expected two full commit IDs.")
    commits = git("rev-list", f"{base}..{head}", "--").splitlines()
    if not commits:
        raise ValueError("No commits to validate.")
    for sha in commits:
        check_commit(sha)


def check_checkout() -> None:
    """Validate the selected checkout, not a revision supplied by the event payload."""
    sha = git("rev-parse", "--verify", "HEAD^{commit}").strip()
    if not SHA.fullmatch(sha) or sha in ZERO_SHAS:
        raise ValueError("Expected a full checked-out commit ID.")
    check_commit(sha)


def check_commit(sha: str) -> None:
    names = git(
        "diff-tree",
        "--root",
        "-m",
        "--first-parent",
        "--no-commit-id",
        "--name-only",
        "-r",
        "-z",
        "--no-renames",
        "--diff-filter=ACMT",
        sha,
        "--",
    ).split("\0")
    try:
        for name in names:
            if is_private_path(name):
                validate_private_path(name, sha)
        validate_commit_message(sha)
    except ValueError as error:
        raise ValueError(f"Commit {sha[:12]}: {error}") from error


def validate_branch_creation(ref: str, after: str) -> None:
    """Bootstrap push creating a branch; no previous range exists."""
    if not SHA.fullmatch(after):
        raise ValueError("Expected a full commit ID.")
    if ref == "refs/heads/main":
        validate_message(git("show", "-s", "--format=%B", after, "--"))
        return
    try:
        base = git("rev-parse", "--verify", "refs/remotes/origin/main").strip()
    except subprocess.CalledProcessError:
        base = ""
    if not base:
        validate_message(git("show", "-s", "--format=%B", after, "--"))
        return
    if is_ancestor(after, base):
        return
    check_range(base, after)


def validate_event(event: dict[str, Any], *, event_name: str | None = None) -> None:
    if event_name == "workflow_dispatch":
        check_checkout()
    elif "pull_request" in event:
        pr = event["pull_request"]
        base, head = pr["base"], pr["head"]
        if base["ref"] == "main" and (
            head["ref"] != "develop" or head["repo"]["full_name"] != base["repo"]["full_name"]
        ):
            raise ValueError("Only develop from this repository may target main.")
        if len(pr["title"].splitlines()) != 1:
            raise ValueError("Use a single-line PR title.")
        validate_message(pr["title"])
        check_range(base["sha"], head["sha"])
    elif (
        not event_name
        and event.get("ref") in {"refs/heads/develop", "refs/heads/main"}
        and not event["deleted"]
    ):
        before, after = event["before"], event["after"]
        if before in ZERO_SHAS:
            validate_branch_creation(event["ref"], after)
        else:
            check_range(before, after)
    else:
        raise ValueError("Expected a pull request, workflow dispatch or local branch push payload.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--event", type=Path)
    source.add_argument("--private-paths", nargs="+")
    source.add_argument("message", nargs="?", type=Path)
    args = parser.parse_args()
    try:
        if args.private_paths:
            for name in args.private_paths:
                validate_private_path(name)
        elif args.event:
            validate_event(
                json.loads(args.event.read_text(encoding="utf-8")),
                event_name=os.environ.get("GITHUB_EVENT_NAME"),
            )
        else:
            lines = args.message.read_text(encoding="utf-8").splitlines()
            validate_message("\n".join(line for line in lines if not line.startswith("#")))
    except ValueError as error:
        print(f"Commit check failed: {error}", file=sys.stderr)
        return 1
    except OSError, KeyError, TypeError, subprocess.CalledProcessError:
        print("Cannot verify the message, event or Git history.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
