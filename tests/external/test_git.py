"""The git gateway (external/git.py) on real repositories, and its contract with MemoryGit."""

import subprocess

import pytest
from pytest_lazy_fixtures import lf

from fathom.domain.errors import HeatmapError
from fathom.external.git import (
    GitGateway,
    is_remote,
    public_url,
)
from tests.use_cases.fakes import MemoryGit


@pytest.mark.parametrize("history", [lf("odd_names_history")], indirect=True)
class TestNamesAndRevisions:
    """Paths are taken literally; a bad revision is an error; the repository is named by origin."""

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


class TestClone:
    """A clone holds the remote's files, its latest commit only unless asked for the history, and names its origin."""

    @pytest.mark.parametrize(("history_wanted", "shallow"), [(False, True), (True, False)], ids=["latest", "history"])
    @pytest.mark.parametrize("history", [lf("contract_history")], indirect=True)
    def test_a_clone_holds_the_remotes_files(
        self,
        repo,
        tmp_path,
        history_wanted,
        shallow,
    ):
        url = "file://" + repo.path
        clone = GitGateway(
            str(tmp_path / "checkout"),
        )
        clone.clone(url, history_wanted)
        source = GitGateway(
            repo.path,
        )
        assert clone.ls_files() == source.ls_files()
        assert (clone.is_shallow(), clone.origin()) == (shallow, url)

    @pytest.mark.parametrize("history", [lf("contract_history")], indirect=True)
    def test_a_folder_inside_a_repository_has_no_origin(
        self,
        repo,
    ):
        repo.git("remote", "add", "origin", "https://github.com/org/app")
        root = GitGateway(
            repo.path,
        )
        inner = GitGateway(
            repo.path + "/src",
        )
        assert (root.origin(), inner.origin()) == ("https://github.com/org/app", "")

    def test_a_missing_folder_has_no_origin(
        self,
        tmp_path,
    ):
        missing = GitGateway(
            str(tmp_path / "nothing"),
        )
        assert missing.origin() == ""


class TestRemoteUrls:
    """Which locations are git URLs, and the credentials a URL drops before it is shown."""

    @pytest.mark.parametrize(
        ("location", "remote"),
        [
            ("https://github.com/org/app", True),
            ("git@github.com:org/app.git", True),
            ("ssh://git@host/app", True),
            ("file:///srv/app", True),
            (".", False),
            ("org/app", False),
            ("/home/me/app", False),
        ],
        ids=["https", "scp-like", "ssh", "file", "this folder", "a relative folder", "an absolute folder"],
    )
    def test_a_git_url_is_remote(
        self,
        location,
        remote,
    ):
        assert is_remote(location) is remote

    def test_credentials_are_dropped(
        self,
    ):
        assert public_url("https://x-access-token:t0k@github.com/org/app") == "https://github.com/org/app"
        assert public_url("git@github.com:org/app.git") == "git@github.com:org/app.git"


@pytest.mark.parametrize("history", [lf("contract_history")], indirect=True)
@pytest.mark.parametrize("git", ["MemoryGit", "GitGateway"], indirect=True)
class TestMemoryGitAgreesWithTheGateway:
    """The contract: each check runs on MemoryGit and GitGateway over one history."""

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
