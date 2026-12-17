"""The git gateway (external/git.py) on real throwaway repositories; and the contract it shares with the use cases'
MemoryGit (tests/use_cases/fakes.py): the contract checks run on both, over the same history. `git` holds the commits
of `history`, and `shas` are theirs."""

import subprocess

import pytest
from pytest_lazy_fixtures import lf

from fathom.domain.errors import HeatmapError
from fathom.external.git import (
    GitGateway,
)
from tests.use_cases.fakes import MemoryGit


@pytest.mark.parametrize("history", [lf("odd_names_history")], indirect=True)
class TestNamesAndRevisions:
    """Paths are taken literally, whatever their names; a bad revision is an error; and the repository is named after
    its origin."""

    def test_odd_names_are_taken_literally(
        self,
        git,
        shas,
    ):
        paths = [path for path, _, _ in git.ls_tree(shas[1])]
        assert paths == ["a.py", "src/résumé.py", 'src/we"ird.py']
        assert git.ls_files() == paths

    def test_a_bad_revision_is_an_error(
        self,
        git,
    ):
        with pytest.raises(HeatmapError):
            git.ls_tree("0" * 40)

    def test_the_repository_is_named_after_its_origin(
        self,
        git,
        repo,
    ):
        repo.git("remote", "add", "origin", "git@github.com:org/My-Repo.git")
        assert git.repo_name() == "My-Repo"


class TestGitGateway:
    """What only a real repository shows: a shallow clone says so."""

    @pytest.mark.parametrize("history", [lf("contract_history")], indirect=True)
    def test_a_shallow_clone_says_so(
        self,
        repo,
        tmp_path,
    ):
        clone = tmp_path / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + repo.path, str(clone)], check=True)
        assert GitGateway(
            str(clone),
        ).is_shallow()


@pytest.mark.parametrize("history", [lf("contract_history")], indirect=True)
@pytest.mark.parametrize("git", ["MemoryGit", "GitGateway"], indirect=True)
class TestMemoryGitAgreesWithTheGateway:
    """The contract: every check runs on the in-memory MemoryGit and on GitGateway over the same history, so the use
    cases' tests run on a fake that behaves like the real thing."""

    def test_revisions(
        self,
        git,
        shas,
    ):
        first, second = shas
        assert len(git.rev_parse("HEAD")) == 40
        assert git.rev_parse("HEAD", short=True) == second[:7]
        assert git.rev_parse(second[:10]) == second
        assert git.rev_parse(first, short=True) == first[:7]
        assert git.branch() == "main"
        with pytest.raises(HeatmapError):
            git.rev_parse("0" * 40)

    def test_files_and_contents(
        self,
        git,
        shas,
    ):
        first, second = shas
        assert git.ls_files() == ["src/a.py", "src/b.py"]
        assert git.ls_tree(first) == [
            ("docs/n.md", MemoryGit.blob_id("n\n"), 2),
            ("src/a.py", MemoryGit.blob_id("a\n"), 2),
        ]
        assert git.read_blobs([MemoryGit.blob_id("a\n"), MemoryGit.blob_id("a2\n"), "0" * 40]) == {
            MemoryGit.blob_id("a\n"): "a\n",
            MemoryGit.blob_id("a2\n"): "a2\n",
        }  # an unknown blob is left out
        assert [path for path, _, _ in git.ls_tree(second)] == ["src/a.py", "src/b.py"]

    def test_the_ids_of_contents_are_gits(
        self,
        git,
    ):
        assert git.blob_id("hi\n") == "45b983be36b73c0788dc9cbcb76cbb80fc7bb057"  # `git hash-object` of "hi\n"
