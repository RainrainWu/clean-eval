"""The files of a run (use_cases/store.py), through a mock of the FileSystem interface: JSON, the heat map, a reviewer's
judgement and the policy a checkout keeps."""

import json

import pytest
from pytest_lazy_fixtures import lf

from fathom.domain.errors import (
    HeatmapError,
    InvalidPolicy,
)
from fathom.domain.policy import Policy
from fathom.domain.rating import Judgement
from fathom.use_cases.store import (
    load_heatmap,
    load_judgement,
    load_policy,
    read_json,
    save_heatmap,
)


class TestJson:
    """JSON files: reading one gives its data, and reading what isn't JSON is an error."""

    @pytest.mark.parametrize("files", [{"/out/x.json": '{"repo": "demo"}'}], indirect=True)
    def test_a_json_file_reads_as_its_data(
        self,
        fs,
    ):
        assert read_json(fs, "/out/x.json") == {"repo": "demo"}

    @pytest.mark.parametrize("files", [{"/out/bad.json": lf("not_json")}], indirect=True)
    def test_a_file_that_is_not_json_is_an_error(
        self,
        fs,
    ):
        with pytest.raises(HeatmapError):
            read_json(fs, "/out/bad.json")


class TestHeatmapFile:
    """The rated heat map's file: saved and loaded back whole, and refused when it is missing or isn't a heat map."""

    @pytest.mark.parametrize("ratings", [lf("two_rated_modules")], indirect=True)
    def test_the_heatmap_round_trips_with_its_facts(
        self,
        fs,
        heatmap,
    ):
        save_heatmap(fs, heatmap, "/out/data.json")
        assert load_heatmap(fs, "/out/data.json") == heatmap

    def test_a_missing_file_is_an_error(
        self,
        fs,
    ):
        with pytest.raises(HeatmapError):
            load_heatmap(fs, "/out/missing.json")

    @pytest.mark.parametrize("files", [{"/out/data.json": lf("not_a_heatmap")}], indirect=True)
    def test_a_file_that_is_not_a_heat_map_is_an_error(
        self,
        fs,
    ):
        with pytest.raises(HeatmapError, match="is not a heat map"):
            load_heatmap(fs, "/out/data.json")


class TestLoadJudgement:
    """A reviewer's judgement file."""

    @pytest.mark.parametrize("files", [{"/j.json": lf("partly_valid_judgement")}], indirect=True)
    def test_judgements_keep_only_valid_levels(
        self,
        fs,
    ):
        loaded = load_judgement(fs, "/j.json")
        assert isinstance(loaded, Judgement)
        assert list(loaded.modules["m"]) == ["business"]


class TestLoadPolicy:
    """The policy of a run: a file given, else the repository's .fathom/risk-model.json unless it is a symlink, else
    the defaults."""

    def test_without_a_policy_file_the_defaults(
        self,
        fs,
    ):
        assert load_policy(fs, "/repo") == (Policy(), "fathom default")

    @pytest.mark.parametrize("files", [{lf("checkout_policy_file"): lf("deeper_policy")}], indirect=True)
    def test_the_repositorys_policy_file_overrides_the_defaults(
        self,
        fs,
    ):
        loaded, source = load_policy(fs, "/repo")
        assert (loaded.depth, source) == (4, ".fathom/risk-model.json")

    @pytest.mark.parametrize(
        "files",
        [{lf("checkout_policy_file"): lf("deeper_policy"), "/bad.json": lf("not_json")}],
        indirect=True,
    )
    def test_a_policy_file_given_is_read_and_must_be_valid(
        self,
        fs,
    ):
        with pytest.raises(InvalidPolicy):
            load_policy(fs, "/repo", "/bad.json")

    @pytest.mark.parametrize(
        ("files", "links"),
        [({"/elsewhere.json": json.dumps({"depth": 4})}, {lf("checkout_policy_file"): "/elsewhere.json"})],
        indirect=True,
    )
    def test_a_symlinked_policy_is_not_read(
        self,
        fs,
    ):
        assert load_policy(fs, "/repo") == (Policy(), "fathom default")
        fs.read_text.assert_not_called()
