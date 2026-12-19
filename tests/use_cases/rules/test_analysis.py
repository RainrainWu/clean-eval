"""Reading code (use_cases/rules/analysis.py): paths, modules, graph queries, signals and the knowledge graph."""

import re

import pytest
from pytest_lazy_fixtures import lf

from fathom.domain.rating import (
    FileSyntax,
    SourceStats,
)
from fathom.use_cases.rules import analysis  # analysis.test_files_to_modules by its module, or pytest collects it
from fathom.use_cases.rules.analysis import (
    file_signals,
    knowledge_graph,
    split_modules,
    write_calls,
)
from tests.use_cases.fakes import MemoryLanguage


class TestClassifyPaths:
    """What a path is: a test and its scale, unrated code, a core-flow name, tooling, a migration."""

    @pytest.mark.parametrize(
        ("path", "expected"),
        [("tests/unit/test_x.py", True), ("src/conftest.py", True), ("src/testing_utils.py", False)],
    )
    def test_a_test_by_its_folder_or_its_name(
        self,
        policy,
        path,
        expected,
    ):
        assert analysis.is_test(path, policy) is expected

    @pytest.mark.parametrize("scale", ["e2e", "integration", "unit"])
    def test_a_tests_folder_names_its_scale(
        self,
        scale,
    ):
        assert analysis.classify_scale("tests/%s/test_a.py" % scale) == scale

    @pytest.mark.parametrize(
        ("path", "marks", "scale"),
        [
            ("tests/test_action.py", ("e2e",), "e2e"),
            ("tests/test_db.py", ("parametrize", "live_db"), "integration"),
            ("tests/integration/test_api.py", ("e2e",), "e2e"),
            ("tests/e2e/test_flow.py", ("integration",), "e2e"),
            ("tests/test_core.py", ("parametrize",), "unit"),
        ],
        ids=[
            "an e2e mark",
            "an integration mark",
            "a mark wider than the path",
            "a path wider than the mark",
            "no scale",
        ],
    )
    def test_a_mark_names_its_scale(
        self,
        path,
        marks,
        scale,
    ):
        assert analysis.classify_scale(path, marks) == scale

    @pytest.mark.parametrize("name", ["terraform/lambda_src", ".github/scripts", "k8s/overlays", "src/testing"])
    def test_manifests_and_test_code_are_not_applicable(
        self,
        policy,
        name,
    ):
        assert analysis.not_applicable(name, policy) is not None

    def test_source_code_is_applicable(
        self,
        policy,
    ):
        assert analysis.not_applicable("src/api", policy) is None

    @pytest.mark.parametrize(("name", "expected"), [("src/ingestion", True), ("src/helpers", False)])
    def test_a_core_flow_keyword_in_the_name(
        self,
        policy,
        name,
        expected,
    ):
        assert analysis.has_core_keyword(name, policy) is expected

    def test_a_scripts_folder_is_tooling(
        self,
        policy,
    ):
        assert analysis.looks_like_tooling("scripts/x", "scripts/x/a.py", policy)

    def test_an_alembic_version_is_a_migration(
        self,
        policy,
    ):
        assert analysis.is_migration("db/alembic/versions/001.py", policy)


class TestExcludedPaths:
    """The source the policy leaves out of the ratings."""

    @pytest.mark.parametrize("policy", [{"include": ["src/*"], "exclude": ["src/gen/*"]}], indirect=True)
    def test_the_policy_rates_only_what_it_includes_less_what_it_excludes(
        self,
        policy,
    ):
        assert not analysis.excluded("src/x.py", policy)
        assert analysis.excluded("lib/x.py", policy)
        assert analysis.excluded("src/gen/x.py", policy)

    @pytest.mark.parametrize("policy", [{"exclude": ["vendor/*"]}], indirect=True)
    def test_the_policy_excludes_paths_by_glob(
        self,
        policy,
    ):
        assert analysis.excluded("vendor/lib/x.py", policy)
        assert not analysis.excluded("src/x.py", policy)


class TestSplitModules:
    """A repository split into modules, level by level down to a depth, never past a cap."""

    @pytest.mark.parametrize("source_files", [lf("large_and_small_module_files")], indirect=True)
    @pytest.mark.parametrize("depth", [2])
    def test_a_large_module_is_split_into_its_children(
        self,
        source_files,
        policy,
        depth,
    ):
        modules, notes = split_modules(source_files, policy, depth)
        assert sorted(modules) == ["a/b", "a/c", "z"]
        assert any("split a" in note for note in notes)

    @pytest.mark.parametrize("source_files", [lf("src_layout_files")], indirect=True)
    @pytest.mark.parametrize("depth", [2])
    def test_a_single_child_chain_is_skipped(
        self,
        source_files,
        policy,
        depth,
    ):
        modules, _ = split_modules(source_files, policy, depth)
        assert "pkg/src/pkg/one" in modules
        assert "pkg/src/pkg/two" in modules

    @pytest.mark.parametrize("source_files", [lf("file_beside_its_folder_files")], indirect=True)
    @pytest.mark.parametrize("depth", [2])
    def test_a_file_beside_the_folder_of_its_name_is_one_module_with_it(
        self,
        source_files,
        policy,
        depth,
    ):
        modules, _ = split_modules(source_files, policy, depth)
        assert {name: [f.path for f in files] for name, files in modules.items()} == {
            "crate/orders": ["crate/orders.rs", "crate/orders/pricing.rs"],
            "crate/util": ["crate/util/round.rs"],
        }

    @pytest.mark.parametrize("source_files", [lf("ext_and_dom_files")], indirect=True)
    @pytest.mark.parametrize(
        ("depth", "max_modules", "expected"),
        [
            (1, None, ["src"]),
            (2, None, ["src/dom", "src/ext"]),
            (None, None, ["src/dom", "src/ext/a.py", "src/ext/b.py", "src/ext/c.py"]),
            (3, 2, ["src/dom", "src/ext"]),
        ],
        ids=["depth 1", "depth 2", "the policy's depth and cap", "capped at 2 modules"],
    )
    def test_the_depth_and_the_cap(
        self,
        source_files,
        policy,
        depth,
        max_modules,
        expected,
    ):
        assert sorted(split_modules(source_files, policy, depth, max_modules)[0]) == expected


@pytest.mark.parametrize("graph", [lf("three_files_graph")], indirect=True)
class TestGraphQueries:
    """What the knowledge graph says about modules: dependencies, functions and linked test files."""

    def test_dependents(
        self,
        graph,
        three_files_modules,
    ):
        fan_in, fan_out = analysis.dependents(graph, three_files_modules)
        assert (fan_in["B"], fan_out["A"]) == ({"A"}, {"B"})

    def test_files_outside_every_module_still_depend_on_the_modules_they_import(
        self,
        graph,
        three_files_modules,
    ):
        in_scope = {path: module for path, module in three_files_modules.items() if path != "a.py"}
        fan_in, fan_out = analysis.dependents(graph, in_scope, {"a.py": "outer"})
        assert fan_in["B"] == {"outer"}
        assert not fan_out

    def test_functions_by_module_leave_test_code_out(
        self,
        graph,
        three_files_modules,
    ):
        assert sorted(analysis.functions_by_module(graph, three_files_modules)) == ["A", "B"]

    def test_a_test_file_maps_to_the_modules_of_its_functions(
        self,
        graph,
        three_files_modules,
    ):
        assert analysis.test_files_to_modules(graph, three_files_modules) == {"tests/test_a.py": {"A"}}


class TestWriteCalls:
    """The write calls a language's patterns find in a file, by kind, counted only in their context."""

    def test_writes_are_counted_with_their_first_line(
        self,
        aws_writes,
    ):
        assert write_calls(aws_writes, MemoryLanguage.WRITES)["aws_write"] == (2, 3)

    def test_a_call_outside_its_context_is_not_a_write(
        self,
    ):
        assert "aws_write" not in write_calls("x.put_object(1)\n", MemoryLanguage.WRITES)

    def test_the_patterns_of_one_kind_add_up(
        self,
    ):
        patterns = [("db_write", re.compile(r"\.commit\(\)"), None), ("db_write", re.compile(r"INSERT"), None)]
        assert write_calls("x.commit()\nINSERT\nINSERT\n", patterns) == {"db_write": (3, 1)}


class TestFileSignals:
    """What one file says about risk: the SourceStats its language read, its TODO markers and its write calls."""

    def test_the_stats_are_kept_and_the_text_is_read(
        self,
        aws_writes,
    ):
        stats = SourceStats(
            typed=1,
        )
        signals = file_signals(aws_writes + "# TODO\n", stats, {"aws_write": (2, 3)})
        assert (signals.stats, signals.todo, list(signals.effects)) == (stats, 1, ["aws_write"])


@pytest.mark.parametrize("source_files", [lf("package_repository_files")], indirect=True)
class TestKnowledgeGraph:
    """The built-in knowledge graph: functions as nodes, imports as links, tests linked to what they reach."""

    def test_functions_are_nodes_and_imports_are_links(
        self,
        source_files,
        language,
    ):
        syntax = {f.path: language.syntax(f.text) for f in source_files}
        links = {"src/pkg/core.py": {"src/pkg/util.py"}, "tools/json.py": set()}
        built = knowledge_graph(source_files, syntax, links, set())
        assert built.links == {"src/pkg/core.py": {"src/pkg/util.py"}}
        assert built.nodes["src/pkg/core.py::Svc.go"] == ("Function", "src/pkg/core.py", False)
        assert built.nodes["tests/test_core.py::test_run"] == ("Function", "tests/test_core.py", True)
        assert (built.stats["source"], built.stats["edges"]) == ("built-in", 1)

    @pytest.mark.parametrize(
        ("reexports", "tested"),
        [({"src/pkg/__init__.py"}, {"src/pkg/core.py::run", "src/pkg/core.py::Svc.go"}), (set(), set())],
        ids=["through a re-export", "without"],
    )
    def test_tests_link_to_the_functions_they_reach_and_name(
        self,
        source_files,
        language,
        reexports,
        tested,
    ):
        syntax = {f.path: language.syntax(f.text) for f in source_files}
        links = {"tests/test_core.py": {"src/pkg/__init__.py"}, "src/pkg/__init__.py": {"src/pkg/core.py"}}
        built = knowledge_graph(source_files, syntax, links, reexports)
        assert set(built.tested) == tested
        assert all(tests == {"tests/test_core.py"} for tests in built.tested.values())


@pytest.mark.parametrize("source_files", [[{"path": "src/util.rs", "loc": 10}]], indirect=True)
class TestInlineTests:
    """A file whose own test code names one of its functions is that function's test file."""

    def test_a_file_whose_test_code_names_its_function_tests_it(
        self,
        source_files,
    ):
        syntax = {
            "src/util.rs": FileSyntax(
                defs=("round", "Store.load"),
                refs=frozenset({"round", "load"}),
                test_refs=frozenset({"round"}),
            )
        }
        assert knowledge_graph(source_files, syntax, {}, set()).tested == {"src/util.rs::round": {"src/util.rs"}}


@pytest.mark.parametrize(
    "source_files",
    [[{"path": "src/core.py", "loc": 10}, {"path": "tests/test_core.py", "loc": 5, "is_test": True}]],
    indirect=True,
)
class TestReachThroughCalls:
    """A function a reached function of its own file names is reached by the same tests, however deep the chain."""

    def test_helpers_of_a_tested_function_are_reached(
        self,
        source_files,
    ):
        syntax = {
            "src/core.py": FileSyntax(
                defs=("run", "step", "detail", "orphan"),
                calls={"run": frozenset({"step"}), "step": frozenset({"detail"})},
            ),
            "tests/test_core.py": FileSyntax(
                defs=("test_run",),
                refs=frozenset({"run"}),
            ),
        }
        built = knowledge_graph(source_files, syntax, {"tests/test_core.py": {"src/core.py"}}, set())
        assert built.tested == {"src/core.py::%s" % name: {"tests/test_core.py"} for name in ("run", "step", "detail")}


@pytest.mark.parametrize(
    "source_files",
    [[{"path": "src/core.py", "loc": 10}, {"path": "tests/test_core.py", "loc": 5, "is_test": True}]],
    indirect=True,
)
class TestTestsThatNameAPath:
    """A test file that names a source file's path in a string links to it, as an import would."""

    @pytest.mark.parametrize(
        ("named", "linked"),
        [
            ("src/core.py", True),
            ("/home/runner/work/app/src/core.py", True),
            ("core.py", False),
            ("lib/core.py", False),
        ],
        ids=["the path", "an absolute path", "a bare file name", "another folder"],
    )
    def test_a_named_path_links_the_test(
        self,
        source_files,
        named,
        linked,
    ):
        syntax = {
            "src/core.py": FileSyntax(
                defs=("run",),
            ),
            "tests/test_core.py": FileSyntax(
                defs=("test_run",),
                refs=frozenset({"run"}),
                paths=frozenset({named}),
            ),
        }
        built = knowledge_graph(source_files, syntax, {}, set())
        assert ("src/core.py::run" in built.tested) is linked
        assert ("src/core.py" in built.links.get("tests/test_core.py", set())) is linked

    def test_a_source_file_naming_a_path_gets_no_link(
        self,
        source_files,
    ):
        syntax = {
            "src/core.py": FileSyntax(
                defs=("run",),
                paths=frozenset({"src/core.py"}),
            ),
            "tests/test_core.py": FileSyntax(),
        }
        assert knowledge_graph(source_files, syntax, {}, set()).links == {}


@pytest.mark.parametrize(
    "source_files",
    [[{"path": "src/cli.py", "loc": 10}, {"path": "tests/test_cli.py", "loc": 5, "is_test": True}]],
    indirect=True,
)
class TestCommandsCalledByName:
    """A linked test that names a command in a string reaches the function the command runs."""

    @pytest.mark.parametrize(
        ("words", "reached"),
        [
            (frozenset({"max-turns"}), True),
            (frozenset({"max_turns"}), False),
            (frozenset(), False),
        ],
        ids=["its name", "the function's name", "no name"],
    )
    def test_a_named_command_is_reached(
        self,
        source_files,
        words,
        reached,
    ):
        syntax = {
            "src/cli.py": FileSyntax(
                defs=("max_turns",),
                commands={"max-turns": "max_turns"},
            ),
            "tests/test_cli.py": FileSyntax(
                defs=("test_max_turns",),
                words=words,
            ),
        }
        built = knowledge_graph(source_files, syntax, {"tests/test_cli.py": {"src/cli.py"}}, set())
        assert ("src/cli.py::max_turns" in built.tested) is reached

    def test_an_unlinked_test_reaches_no_command(
        self,
        source_files,
    ):
        syntax = {
            "src/cli.py": FileSyntax(
                defs=("rate",),
                commands={"rate": "rate"},
            ),
            "tests/test_cli.py": FileSyntax(
                words=frozenset({"rate"}),
            ),
        }
        assert "src/cli.py::rate" not in knowledge_graph(source_files, syntax, {}, set()).tested


@pytest.mark.parametrize(
    "source_files",
    [
        [
            {"path": "app/__main__.py", "loc": 3},
            {"path": "app/cli.py", "loc": 10},
            {"path": "tests/program.py", "loc": 5, "is_test": True},
            {"path": "tests/test_program.py", "loc": 5, "is_test": True},
        ]
    ],
    indirect=True,
)
class TestTestsThatRunAProgram:
    """A test runs a program its helper names; the program's entry file passes it on to what it imports."""

    @pytest.mark.parametrize(
        ("helper_paths", "reached"),
        [
            (frozenset({"app/__main__.py"}), True),
            (frozenset(), False),
        ],
        ids=["the helper names the program", "it names nothing"],
    )
    def test_the_helpers_named_program_links_the_test(
        self,
        source_files,
        helper_paths,
        reached,
    ):
        syntax = {
            "app/__main__.py": FileSyntax(),
            "app/cli.py": FileSyntax(
                defs=("action",),
            ),
            "tests/program.py": FileSyntax(
                paths=helper_paths,
            ),
            "tests/test_program.py": FileSyntax(
                defs=("test_the_action",),
                refs=frozenset({"action"}),
            ),
        }
        links = {"app/__main__.py": {"app/cli.py"}, "tests/test_program.py": {"tests/program.py"}}
        built = knowledge_graph(source_files, syntax, links, {"app/__main__.py"})
        assert ("app/cli.py::action" in built.tested) is reached
