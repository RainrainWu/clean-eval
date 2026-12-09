"""The Python gateway (external/python_language.py): Python read with `ast`, and its imports resolved by path; and the
contract it shares with the use cases' MemoryLanguage (tests/use_cases/fakes.py): the contract checks run on both."""

import pytest
from pytest_lazy_fixtures import lf


@pytest.mark.parametrize("python_language", ["MemoryLanguage", "PythonGateway"], indirect=True)
class TestTheContract:
    """What the fake and the gateway both do: which files are Python source, their lines of code, the stats and syntax
    of a file, the imports that name a repository module exactly, and a package's re-exports."""

    @pytest.mark.parametrize(
        ("path", "source"),
        [("a/b.py", True), ("x_pb2.py", False), ("a/b.md", False)],
        ids=["source", "generated", "not Python"],
    )
    def test_which_files_are_source(
        self,
        python_language,
        path,
        source,
    ):
        assert python_language.language() == "python"
        assert python_language.is_source(path) is source
        assert not python_language.is_manifest(path)  # Python needs no manifest

    def test_lines_of_code_leave_out_blank_and_comment_lines(
        self,
        python_language,
    ):
        assert python_language.loc("a = 1\n\n# note\n  \nb = 2\n") == 2
        assert python_language.test_loc("def test_a():\n    pass\n") == 0  # tests live in files of their own

    def test_functions_typing_and_error_handlers_are_counted(
        self,
        python_language,
        typed_and_loose_functions,
    ):
        stats = python_language.stats(typed_and_loose_functions)
        assert stats is not None
        assert (len(stats.funcs), stats.typed, stats.broad, stats.swallow) == (2, 1, 1, 1)
        assert stats.funcs[0] == (4, 3)  # four lines; one if and one boolean operator on top of the base path

    def test_text_that_does_not_parse_has_no_stats_and_empty_syntax(
        self,
        python_language,
    ):
        assert python_language.stats("def broken(:") is None
        assert python_language.syntax("def broken(:").defs == ()

    def test_the_syntax_names_definitions_imports_and_names_used(
        self,
        python_language,
        nested_definitions,
    ):
        syntax = python_language.syntax("from .core import run as go\nimport os.path\n" + nested_definitions)
        assert syntax.defs == ("top", "top.inner", "Svc.go")
        assert syntax.imports == (("core", 1, ("run",)), ("os.path", 0, ()))
        assert {"go", "os", "len", "x"} <= syntax.refs

    def test_imports_reach_the_modules_they_name(
        self,
        python_language,
        flat_package,
    ):
        syntax = {path: python_language.syntax(text) for path, text in flat_package.items()}
        assert python_language.links(syntax, {}) == {
            "app/__init__.py": {"app/core.py"},  # relative
            "app/core.py": {"app/util.py"},  # a module named in a package; the standard library reaches nothing
            "tests/test_core.py": {"app/core.py"},
        }

    def test_a_package_entry_reexports_what_it_imports(
        self,
        python_language,
    ):
        assert python_language.reexports("app/__init__.py")
        assert not python_language.reexports("app/core.py")


class TestPythonGateway:
    """What the gateway adds: generated and vendored code, and imports resolved as an installed package's would be, by
    a dotted suffix rooted at the importer's folder, an ancestor of it, or a top-level source folder."""

    @pytest.mark.parametrize(
        "path",
        ["a/x_pb2_grpc.py", "a/generated/b.py", "vendor/x.py", "env/site-packages/y.py"],
        ids=["protobuf", "generated folder", "vendored", "installed"],
    )
    def test_generated_code_is_not_source(
        self,
        python_language,
        path,
    ):
        assert not python_language.is_source(path)

    @pytest.mark.parametrize("files", [lf("package_repository")])
    def test_imports_resolve_by_path(
        self,
        python_language,
        files,
    ):
        links = python_language.links({path: python_language.syntax(text) for path, text in files.items()}, {})
        assert links["src/pkg/core.py"] == {"src/pkg/util.py"}  # relative; json is the standard library's, not tools/
        assert links["src/pkg/__init__.py"] == {"src/pkg/core.py"}
        assert links["tests/test_core.py"] == {"src/pkg/__init__.py", "src/pkg/core.py"}  # src layout
        assert links["lambdas/x/handler.py"] == {"lambdas/x/utils.py"}  # sibling, not other/deep
        assert "tools/json.py" not in links
