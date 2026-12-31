import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import check_commits

BASE_SHA = "a" * 40
HEAD_SHA = "b" * 40
SHA256_BASE = "a" * 64
SHA256_HEAD = "b" * 64
TITLE = "feat: add member search"
REPO = "example/club"


def pull_request(
    base: str, head: str, *, title: str = TITLE, repo: str = REPO
) -> dict[str, object]:
    return {
        "pull_request": {
            "title": title,
            "base": {"ref": base, "sha": BASE_SHA, "repo": {"full_name": REPO}},
            "head": {"ref": head, "sha": HEAD_SHA, "repo": {"full_name": repo}},
        }
    }


class MessageTests(unittest.TestCase):
    def test_accepts_all_lowercase_types(self) -> None:
        for kind in "feat fix docs style refactor perf test build ci chore revert".split():
            with self.subTest(kind=kind):
                check_commits.validate_message(f"{kind}: explain the change")

    def test_accepts_scope_breaking_marker_body_and_footer(self) -> None:
        message = (
            "feat(member-v2)!: rename export columns\n\n"
            "Use stable column names in exported files.\n\n"
            "BREAKING CHANGE: update existing import mappings\n"
        )
        check_commits.validate_message(message)
        check_commits.validate_message("feat!: rename export columns")

    def test_rejects_bad_headers(self) -> None:
        for message in (
            "",
            "Feat: add member search",
            "feature: add member search",
            "feat(Member): add search",
            "feat(member search): add filters",
            "feat(member_search): add filters",
            "feat(): add filters",
            "feat : add filters",
            "feat:add filters",
            "feat:  add filters",
            "feat:\tadd filters",
            "feat: ",
            "feat: wip",
            "feat: fix",
            "feat: update",
            "feat: ...",
        ):
            with self.subTest(message=message), self.assertRaises(ValueError):
                check_commits.validate_message(message)

    def test_header_length_limit_excludes_body(self) -> None:
        prefix = "docs: explain member exports "
        header = prefix + "x" * (100 - len(prefix))
        check_commits.validate_message(f"{header}\n\nSee the export guide.")
        with self.assertRaises(ValueError):
            check_commits.validate_message(f"{header}x")

    def test_rejects_body_without_blank_line_and_empty_breaking_footer(self) -> None:
        for suffix in ("\nExplain the change.", "\n\nBREAKING CHANGE:"):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                check_commits.validate_message(TITLE + suffix)


class EventTests(unittest.TestCase):
    def test_accepts_main_promotion_and_feature_pr_to_develop(self) -> None:
        for base, head in (("main", "develop"), ("develop", "feature/member-search")):
            with (
                self.subTest(base=base, head=head),
                patch.object(check_commits, "check_range") as run,
            ):
                check_commits.validate_event(pull_request(base, head))
                run.assert_called_once_with(BASE_SHA, HEAD_SHA)

    def test_rejects_other_sources_for_main(self) -> None:
        for event in (
            pull_request("main", "feature/member-search"),
            pull_request("main", "develop", repo="fork/club"),
        ):
            with self.subTest(event=event), patch.object(check_commits, "check_range"):
                with self.assertRaises(ValueError):
                    check_commits.validate_event(event)

    def test_rechecks_exact_edited_pr_title_even_with_valid_range(self) -> None:
        for title in ("feat: wip", f" {TITLE}"):
            event = pull_request("main", "develop", title=title)
            event.update(action="edited", changes={"title": {"from": TITLE}})
            with self.subTest(title=title), patch.object(check_commits, "check_range") as run:
                with self.assertRaises(ValueError):
                    check_commits.validate_event(event, event_name="pull_request")
                run.assert_not_called()

    def test_retarget_to_main_requires_exact_develop_branch(self) -> None:
        for head in ("Develop", "feature/develop", "develop-preview"):
            with self.subTest(head=head), patch.object(check_commits, "check_range") as run:
                check_commits.validate_event(
                    pull_request("develop", head), event_name="pull_request"
                )
                run.assert_called_once_with(BASE_SHA, HEAD_SHA)
                run.reset_mock()

                event = pull_request("main", head)
                event.update(action="edited", changes={"base": {"ref": {"from": "develop"}}})
                with self.assertRaisesRegex(ValueError, "Only develop from this repository"):
                    check_commits.validate_event(event, event_name="pull_request")
                run.assert_not_called()

    def test_checks_regular_develop_push_range(self) -> None:
        event = {
            "ref": "refs/heads/develop",
            "before": BASE_SHA,
            "after": HEAD_SHA,
            "deleted": False,
        }
        with patch.object(check_commits, "check_range") as run:
            check_commits.validate_event(event)
            run.assert_called_once_with(BASE_SHA, HEAD_SHA)

    def test_push_payload_is_only_supported_locally(self) -> None:
        event = {
            "ref": "refs/heads/develop",
            "before": BASE_SHA,
            "after": HEAD_SHA,
            "deleted": False,
        }
        with patch.object(check_commits, "check_range") as run, self.assertRaises(ValueError):
            check_commits.validate_event(event, event_name="push")
        run.assert_not_called()

    def test_sha256_repository_ids_and_zero_before(self) -> None:
        event = {
            "ref": "refs/heads/develop",
            "before": "0" * 64,
            "after": SHA256_HEAD,
            "deleted": False,
        }

        def beyond_main(*args: str) -> str:
            if args[0] == "rev-parse":
                return SHA256_BASE
            if args[0] == "merge-base":
                raise subprocess.CalledProcessError(1, "git")
            raise AssertionError(args)

        with (
            patch.object(check_commits, "git", side_effect=beyond_main),
            patch.object(check_commits, "check_range") as run,
        ):
            check_commits.validate_event(event)
            run.assert_called_once_with(SHA256_BASE, SHA256_HEAD)

    def test_rejects_missing_event_data(self) -> None:
        with patch.object(check_commits, "check_range"), self.assertRaises(ValueError):
            check_commits.validate_event({})

    def test_new_develop_branch_checks_only_commits_beyond_main(self) -> None:
        event = {
            "ref": "refs/heads/develop",
            "before": "0" * 40,
            "after": HEAD_SHA,
            "deleted": False,
        }

        def beyond_main(*args: str) -> str:
            if args[0] == "rev-parse":
                return BASE_SHA
            if args[0] == "merge-base":
                raise subprocess.CalledProcessError(1, "git")
            raise AssertionError(args)

        with (
            patch.object(check_commits, "git", side_effect=beyond_main),
            patch.object(check_commits, "check_range") as run,
        ):
            check_commits.validate_event(event)
            run.assert_called_once_with(BASE_SHA, HEAD_SHA)

    def test_new_develop_branch_at_main_tip_needs_no_range(self) -> None:
        event = {
            "ref": "refs/heads/develop",
            "before": "0" * 40,
            "after": HEAD_SHA,
            "deleted": False,
        }

        def at_main_tip(*args: str) -> str:
            assert args[0] in {"rev-parse", "merge-base"}, args
            return BASE_SHA

        with (
            patch.object(check_commits, "git", side_effect=at_main_tip),
            patch.object(check_commits, "check_range") as run,
        ):
            check_commits.validate_event(event)
            run.assert_not_called()

    def test_bootstrap_push_creating_main_validates_only_the_tip(self) -> None:
        event = {
            "ref": "refs/heads/main",
            "before": "0" * 40,
            "after": HEAD_SHA,
            "deleted": False,
        }
        with (
            patch.object(check_commits, "git", return_value=TITLE) as git,
            patch.object(check_commits, "check_range") as run,
        ):
            check_commits.validate_event(event)
            run.assert_not_called()
        git.assert_called_once_with("show", "-s", "--format=%B", HEAD_SHA, "--")


class DispatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "--quiet", "--template=", "--initial-branch=main")

    def git(self, *args: str) -> None:
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=self.repo,
            env=self.env,
            check=True,
        )

    def dispatch(self, event_name: str = "workflow_dispatch") -> subprocess.CompletedProcess[str]:
        event = self.repo / "event data.json"
        event.write_text(
            json.dumps({"ref": "refs/heads/main", "inputs": {"revision": "--all"}}),
            encoding="utf-8",
        )
        return subprocess.run(
            [sys.executable, str(Path(check_commits.__file__).resolve()), "--event", str(event)],
            cwd=self.repo,
            env={**self.env, "GITHUB_EVENT_NAME": event_name},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_checks_only_detached_checkout_not_event_ref_or_history(self) -> None:
        self.git("commit", "--quiet", "--allow-empty", "-m", "invalid parent")
        self.git("commit", "--quiet", "--allow-empty", "-m", TITLE)
        self.git("commit", "--quiet", "--allow-empty", "-m", "invalid branch tip")
        self.git("checkout", "--quiet", "--detach", "HEAD^")
        result = self.dispatch()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_bad_checked_out_subject(self) -> None:
        self.git("commit", "--quiet", "--allow-empty", "-m", "invalid subject")
        result = self.dispatch()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Expected type(scope): summary", result.stderr)

    def test_rejects_private_path_added_by_root_commit(self) -> None:
        (self.repo / "backups").mkdir()
        (self.repo / "backups" / "synthetic\tarchive.txt").touch()
        self.git("add", "--", "backups")
        self.git("commit", "--quiet", "-m", TITLE)
        result = self.dispatch()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("adds a private path", result.stderr)

    def test_rejects_dispatch_payload_without_dispatch_event_name(self) -> None:
        self.git("commit", "--quiet", "--allow-empty", "-m", TITLE)
        result = self.dispatch("")
        self.assertEqual(result.returncode, 1, result.stderr)


class RangeTests(unittest.TestCase):
    def test_github_merge_validates_the_original_pr_title(self) -> None:
        message = f"Merge pull request #7 from example/dependabot/uv/develop/ruff\n\n{TITLE}"
        responses = [HEAD_SHA, "", message, f"{BASE_SHA} {'c' * 40}"]
        with patch.object(check_commits, "git", side_effect=responses):
            check_commits.check_range(BASE_SHA, HEAD_SHA)

    def test_merge_wrapper_does_not_exempt_normal_commits_or_invalid_titles(self) -> None:
        wrapper = "Merge pull request #7 from example/dependabot/uv/develop/ruff"
        for parents, title in ((BASE_SHA, TITLE), (f"{BASE_SHA} {'c' * 40}", "wip")):
            responses = [HEAD_SHA, "", f"{wrapper}\n\n{title}", parents]
            with (
                self.subTest(parents=parents, title=title),
                patch.object(check_commits, "git", side_effect=responses),
                self.assertRaises(ValueError),
            ):
                check_commits.check_range(BASE_SHA, HEAD_SHA)

    def test_checks_older_commits_not_just_the_tip(self) -> None:
        responses = [f"{HEAD_SHA}\n{'c' * 40}\n", "", TITLE, "", "wip"]
        with (
            patch.object(check_commits, "git", side_effect=responses) as git,
            self.assertRaisesRegex(ValueError, "Commit cccccccccccc"),
        ):
            check_commits.check_range(BASE_SHA, HEAD_SHA)
        git.assert_any_call("rev-list", f"{BASE_SHA}..{HEAD_SHA}", "--")

    def test_rejects_invalid_revisions_and_empty_history(self) -> None:
        with patch.object(check_commits, "git", return_value="") as git:
            for ref in ("", "HEAD", "--all", "0" * 40, "0" * 64):
                with self.subTest(ref=ref), self.assertRaises(ValueError):
                    check_commits.check_range(BASE_SHA, ref)
            git.assert_not_called()
            with self.assertRaises(ValueError):
                check_commits.check_range(BASE_SHA, HEAD_SHA)
        git.assert_called_once_with("rev-list", f"{BASE_SHA}..{HEAD_SHA}", "--")

    def test_accepts_sha256_commit_ids(self) -> None:
        responses = [f"{SHA256_HEAD}\n", "", TITLE]
        with patch.object(check_commits, "git", side_effect=responses):
            check_commits.check_range(SHA256_BASE, SHA256_HEAD)

    def test_rejects_private_paths_added_in_history(self) -> None:
        responses = [f"{HEAD_SHA}\n", "backups/club-dump.sqlite3\n"]
        with (
            patch.object(check_commits, "git", side_effect=responses) as git,
            self.assertRaisesRegex(ValueError, "private path"),
        ):
            check_commits.check_range(BASE_SHA, HEAD_SHA)
        git.assert_called_with(
            "diff-tree", "--no-commit-id", "--name-only", "-r", "--diff-filter=AC", HEAD_SHA, "--"
        )

    def test_known_example_references_are_allowed(self) -> None:
        for name in (
            "examples/blsv-export.csv",
            "examples/member-export-20261022-1042.csv",
            "examples/youth-membership-application",
        ):
            with self.subTest(name=name):
                self.assertFalse(check_commits.is_private_path(name))
        for name in ("examples/unreviewed.txt", "backups/dump.sqlite3", "club.pem"):
            with self.subTest(name=name):
                self.assertTrue(check_commits.is_private_path(name))
