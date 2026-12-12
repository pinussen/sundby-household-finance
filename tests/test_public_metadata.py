"""Email policy checks use invented identities and isolated Git repositories."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess

import pytest

spec = importlib.util.spec_from_file_location("check_public_metadata", Path(__file__).parents[1] / "scripts/check_public_metadata.py")
metadata = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metadata)


@pytest.mark.parametrize("address", ["demo@users.noreply.github.com", "123+demo-user@users.noreply.github.com", "noreply@github.com"])
def test_approved(address):
    assert metadata.approved_email(address)


@pytest.mark.parametrize("address", ["demo@example.test", "noreply@example.test", "x@users.noreply.github.com.invalid", "x@users.noreply.github.com\n", "@users.noreply.github.com", "x\u0430@users.noreply.github.com"])
def test_rejected(address):
    assert not metadata.approved_email(address)


def raw(author="demo@users.noreply.github.com", committer="noreply@github.com"):
    return (f"tree {'a' * 40}\nauthor Synthetic Demo <{author}> 1 +0000\ncommitter Synthetic Demo <{committer}> 1 +0000\n\nprivate message must not be output\n").encode()


def test_checks_both_roles_without_values():
    report = metadata.identity_findings(raw("invented@example.test", "other@example.test"))
    assert report == ["author_email_not_github_noreply", "committer_email_not_github_noreply"]
    assert "example.test" not in json.dumps(report)


def test_commit_message_not_treated_as_header():
    assert metadata.identity_findings(raw() + b"author Forged <secret@example.test> 1 +0000\n") == []


def test_missing_or_duplicate_identity():
    assert metadata.identity_findings(b"tree abc\n\nmessage") == ["author_identity_missing_or_ambiguous", "committer_identity_missing_or_ambiguous"]
    assert "author_identity_missing_or_ambiguous" in metadata.identity_findings(b"author Duplicate <demo@users.noreply.github.com> 1 +0000\n" + raw())


def test_malformed_identity():
    assert "author_identity_malformed" in metadata.identity_findings(raw().replace(b"> 1 +0000", b"> invalid", 1))


def test_cli_safe_output_and_read_only(tmp_path, capsys):
    env = dict(os.environ, GIT_AUTHOR_NAME="Synthetic Demo", GIT_AUTHOR_EMAIL="invented@example.test", GIT_COMMITTER_NAME="Synthetic Demo", GIT_COMMITTER_EMAIL="noreply@github.com", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], env=env, stderr=subprocess.DEVNULL)
    git("init"); git("-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", "invented private message")
    before = git("rev-parse", "HEAD")
    assert metadata.main(["--repo", str(tmp_path), "--all"]) == 1
    output = capsys.readouterr().out
    assert json.loads(output)["checked_commits"] == 1
    assert "invented@example.test" not in output and "invented private message" not in output
    assert before == git("rev-parse", "HEAD")
    assert metadata.main(["--repo", str(tmp_path), "--range", "HEAD..HEAD"]) == 2
    assert metadata.main(["--repo", str(tmp_path), "--range=--help"]) != 0


def test_partial_repository_is_rejected_without_fetch(tmp_path):
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "remote.origin.promisor", "true"], check=True)
    with pytest.raises(ValueError, match="partial_or_promisor_repository_not_accepted"):
        metadata.inspect(tmp_path, None)
