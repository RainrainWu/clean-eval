"""The Cobertura gateway (external/cobertura.py), over real files (`fs`, the file-system gateway): the line rates of
a working tree's coverage report, given or found (at its root or one level below), never through a symlink, with each
file mapped to its repository path through the report's sources."""

import pytest
from pytest_lazy_fixtures import lf

from clean_eval.domain.errors import MissingCoverageReport
from clean_eval.external.cobertura import CoberturaGateway


class TestFindingTheReport:
    """The report at the root, else one level below it, and never through a symlink."""

    @pytest.mark.parametrize(
        ("files", "report"),
        [
            (
                {
                    "coverage.xml": lf("coverage_report"),
                    "build/coverage.xml": lf("deeper_coverage_report"),
                    "src/a.py": "",
                },
                "coverage.xml",
            ),
            (
                {
                    "build/coverage.xml": lf("coverage_report"),
                    "deep/er/coverage.xml": lf("deeper_coverage_report"),
                    "src/a.py": "",
                },
                "build/coverage.xml",
            ),
        ],
        indirect=["files"],
        ids=["at the root", "one level below"],
    )
    def test_the_report_nearest_the_root_is_read(
        self,
        fs,
        root,
        report,
    ):
        coverage = CoberturaGateway(
            fs,
        ).line_rates(root)
        assert (coverage.report, coverage.line_rates) == (report, {"src/a.py": 0.75})

    @pytest.mark.parametrize(
        ("files", "links"),
        [({"elsewhere.xml": lf("coverage_report"), "src/a.py": ""}, {"coverage.xml": "elsewhere.xml"})],
        indirect=True,
    )
    def test_a_symlinked_report_is_not_read(
        self,
        fs,
        root,
    ):
        coverage = CoberturaGateway(
            fs,
        ).line_rates(root)
        assert (coverage.report, coverage.line_rates) == (None, {})


class TestAGivenReport:
    """A report the run names is read wherever it is in the working tree; one that isn't a file of it is refused."""

    @pytest.mark.parametrize("files", [{"reports/cov.xml": lf("coverage_report"), "src/a.py": ""}], indirect=True)
    def test_it_is_read(
        self,
        fs,
        root,
    ):
        coverage = CoberturaGateway(
            fs,
        ).line_rates(root, "reports/cov.xml")
        assert (coverage.report, coverage.line_rates) == ("reports/cov.xml", {"src/a.py": 0.75})

    @pytest.mark.parametrize(
        ("files", "links", "report"),
        [
            ({}, {}, "missing.xml"),
            ({"elsewhere.xml": lf("coverage_report")}, {"cov.xml": "elsewhere.xml"}, "cov.xml"),
            ({}, {}, "../outside.xml"),
        ],
        indirect=["files", "links"],
        ids=["missing", "a symlink", "outside the tree"],
    )
    def test_one_that_isnt_a_file_of_the_tree_is_refused(
        self,
        fs,
        root,
        report,
    ):
        with pytest.raises(MissingCoverageReport, match="coverage report %s: not a file of the working tree" % report):
            CoberturaGateway(
                fs,
            ).line_rates(root, report)


class TestRepositoryPaths:
    """Each file the report names is mapped to its repository path through the report's sources: the source's place
    in the tree, else its trailing folders (another machine's), else the name as it is; a file the tree doesn't hold
    is left out."""

    @pytest.mark.parametrize(
        ("files", "rates"),
        [
            ({"coverage.xml": lf("source_relative_report"), "src/pkg/x.py": ""}, {"src/pkg/x.py": 0.6}),
            ({"coverage.xml": lf("other_machine_report"), "src/pkg/x.py": ""}, {"src/pkg/x.py": 0.9}),
            ({"coverage.xml": lf("other_machine_report")}, {}),
        ],
        indirect=["files"],
        ids=["source in the tree", "source on another machine", "file not in the tree"],
    )
    def test_paths_are_mapped_through_the_sources(
        self,
        fs,
        root,
        rates,
    ):
        assert (
            CoberturaGateway(
                fs,
            )
            .line_rates(root)
            .line_rates
            == rates
        )
