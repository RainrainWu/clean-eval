"""The source languages' gateway (external/languages.py), and its contract with MemoryLanguage on Python."""

import pytest
from pytest_lazy_fixtures import lf

from fathom.external.language_profiles import (
    GO,
    PYTHON,
    RUST,
)
from fathom.external.languages import LanguageGateway


@pytest.mark.parametrize("python_language", ["MemoryLanguage", "LanguageGateway"], indirect=True)
class TestTheContract:
    """What MemoryLanguage and the gateway both do on Python: sources, lines, stats, imports, re-exports."""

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
        assert (len(stats.functions), stats.typed, stats.broad, stats.swallow) == (2, 1, 1, 1)
        assert (stats.functions[0].lines, stats.functions[0].complexity) == (
            4,
            3,
        )  # four lines; one if and one boolean operator on top of the base path

    def test_functions_are_named_with_the_line_they_start_on(
        self,
        python_language,
        typed_and_loose_functions,
    ):
        stats = python_language.stats(typed_and_loose_functions)
        assert stats is not None
        assert [(function.name, function.line) for function in stats.functions] == [("typed", 2), ("loose", 8)]

    def test_the_syntax_names_definitions_imports_and_names_used(
        self,
        python_language,
        nested_definitions,
    ):
        syntax = python_language.syntax("from .core import run as go\nimport os.path\n" + nested_definitions)
        assert [name.split(".")[-1] for name in syntax.defs] == ["top", "inner", "go"]
        assert syntax.imports == (("core", 1, ("run",)), ("os.path", 0, ()))
        assert {"go", "os", "len", "x"} <= syntax.refs

    def test_a_function_names_the_helpers_it_calls(
        self,
        python_language,
        python_helper_calls,
    ):
        syntax = python_language.syntax(python_helper_calls)
        assert syntax.defs == ("run", "step", "orphan")
        assert syntax.calls == {"run": frozenset({"step"})}

    def test_imports_reach_the_modules_they_name(
        self,
        python_language,
        flat_package,
    ):
        syntax = {path: python_language.syntax(text) for path, text in flat_package.items()}
        assert python_language.links(syntax) == {
            "app/__init__.py": {"app/core.py"},  # relative
            "app/core.py": {"app/util.py"},  # a module named in a package; the standard library reaches nothing
            "tests/test_core.py": {"app/core.py"},
        }

    def test_a_package_entry_reexports_what_it_imports(
        self,
        python_language,
    ):
        assert python_language.reexports("app/__init__.py")
        assert python_language.reexports("app/__main__.py")
        assert not python_language.reexports("app/core.py")


class TestPython:
    """Python's profile beyond the contract: generated and vendored code, and imports by path ending."""

    @pytest.mark.parametrize(
        "path",
        ["a/x_pb2_grpc.py", "a/generated/b.py", "vendor/x.py", "env/site-packages/y.py"],
        ids=["protobuf", "generated folder", "vendored", "installed"],
    )
    def test_generated_code_is_not_source(
        self,
        path,
    ):
        assert not LanguageGateway(
            PYTHON,
        ).is_source(path)

    @pytest.mark.parametrize("files", [lf("package_repository")])
    def test_imports_resolve_by_path(
        self,
        files,
    ):
        gateway = LanguageGateway(
            PYTHON,
        )
        links = gateway.links({path: gateway.syntax(text) for path, text in files.items()})
        assert links["src/pkg/core.py"] == {"src/pkg/util.py"}  # relative; json is the standard library's, not tools/
        assert links["src/pkg/__init__.py"] == {"src/pkg/core.py"}
        assert links["tests/test_core.py"] == {"src/pkg/__init__.py", "src/pkg/core.py"}  # src layout
        assert links["lambdas/x/handler.py"] == {"lambdas/x/utils.py"}  # sibling, not other/deep
        assert "tools/json.py" not in links

    def test_cloud_writes_split_into_data_calls_and_resources(
        self,
        aws_clients,
    ):
        assert LanguageGateway(
            PYTHON,
        ).effects(aws_clients) == {"aws_data_write": (2, 3), "aws_call": (1, 5), "aws_write": (2, 6)}

    def test_work_that_outlives_the_call_is_a_job_launch(
        self,
        background_jobs,
    ):
        assert LanguageGateway(
            PYTHON,
        ).effects(background_jobs) == {"subprocess": (1, 3), "job_launch": (3, 4)}

    def test_words_in_strings_and_comments_are_not_branches(
        self,
    ):
        stats = LanguageGateway(
            PYTHON,
        ).stats('def f() -> str:\n    """If this, or that, for all."""\n    return "and or"  # if\n')
        assert stats is not None
        assert [(function.lines, function.complexity) for function in stats.functions] == [(3, 1)]


class TestGo:
    """Go's profile: generated code, typing, panics and dropped errors, and packages as folders."""

    @pytest.mark.parametrize(
        ("path", "source"),
        [("a/b.go", True), ("a/b_test.go", True), ("a/b.pb.go", False), ("vendor/x/y.go", False), ("a/b.py", False)],
        ids=["source", "a test", "protobuf", "vendored", "not Go"],
    )
    def test_which_paths_are_source(
        self,
        path,
        source,
    ):
        assert (
            LanguageGateway(
                GO,
            ).is_source(path)
            is source
        )

    def test_a_generated_header_marks_generated_code(
        self,
        go_shop,
    ):
        gateway = LanguageGateway(
            GO,
        )
        assert gateway.generated(go_shop["api/kind_string.go"])
        assert not gateway.generated(go_shop["api/api.go"])

    def test_the_signals(
        self,
        go_signals,
    ):
        stats = LanguageGateway(
            GO,
        ).stats(go_signals)
        assert stats is not None
        assert [(function.lines, function.complexity) for function in stats.functions] == [(11, 6), (4, 1), (9, 2)]
        assert (stats.typed, stats.broad, stats.swallow) == (1, 2, 3)

    def test_a_package_is_its_folder(
        self,
        go_shop,
    ):
        gateway = LanguageGateway(
            GO,
        )
        sources = {
            path: gateway.syntax(text)
            for path, text in go_shop.items()
            if gateway.is_source(path) and not gateway.generated(text)
        }
        assert gateway.links(sources) == {
            "api/api.go": {"store/store.go"},
            "api/api_test.go": {"api/api.go"},
            "store/store_test.go": {"store/store.go"},
        }

    def test_a_module_is_found_by_the_end_of_its_path(
        self,
        go_workspace,
    ):
        gateway = LanguageGateway(
            GO,
        )
        sources = {path: gateway.syntax(text) for path, text in go_workspace.items() if gateway.is_source(path)}
        assert gateway.links(sources) == {"services/billing/charge.go": {"libs/money/money.go"}}

    def test_writes_count_where_their_package_is_imported(
        self,
        go_shop,
    ):
        assert LanguageGateway(
            GO,
        ).effects(go_shop["store/store.go"]) == {"db_write": (2, 10), "fs_destructive": (1, 18)}


@pytest.mark.parametrize(
    ("profile", "source"),
    [(GO, lf("go_helper_calls")), (RUST, lf("rust_helper_calls"))],
    ids=["go", "rust"],
)
class TestCallsWithinAFile:
    """Go's and Rust's functions: the other functions of their file each body names."""

    def test_a_function_names_the_helper_it_calls(
        self,
        profile,
        source,
    ):
        syntax = LanguageGateway(
            profile,
        ).syntax(source)
        assert syntax.defs == ("run", "step", "orphan")
        assert syntax.calls == {"run": frozenset({"step"})}


class TestPythonConstructors:
    """A Python method reaches its own class's constructor, since it runs on an instance; a function doesn't."""

    def test_a_method_calls_its_constructor(
        self,
        python_classes,
    ):
        syntax = LanguageGateway(
            PYTHON,
        ).syntax(python_classes)
        assert syntax.calls == {"add": frozenset({"__init__"})}

    def test_a_subclass_method_calls_its_base_constructor_in_the_file(
        self,
        python_subclasses,
    ):
        syntax = LanguageGateway(
            PYTHON,
        ).syntax(python_subclasses)
        assert syntax.calls == {"run": frozenset({"__init__"})}

    @pytest.mark.parametrize("profile", [GO, RUST], ids=["go", "rust"])
    def test_go_and_rust_have_no_constructor(
        self,
        profile,
    ):
        assert profile.constructor is None


@pytest.mark.parametrize("python_language", ["LanguageGateway", "MemoryLanguage"], indirect=True)
class TestTestMarks:
    """The pytest marks a test file's tests carry, for the module or a test; a mark in a string doesn't count."""

    def test_the_marks_of_its_tests(
        self,
        python_language,
        marked_tests,
    ):
        stats = python_language.stats(marked_tests)
        assert stats is not None
        assert stats.marks == frozenset({"e2e", "parametrize"})


@pytest.mark.parametrize("python_language", ["LanguageGateway", "MemoryLanguage"], indirect=True)
class TestHasCode:
    """A file of only blank lines, comments and string literals holds no code."""

    @pytest.mark.parametrize(
        ("text", "code"),
        [
            ("", False),
            ('"""The package."""\n', False),
            ("# a note\n\n", False),
            ('"""The package."""\n\nVERSION = 1\n', True),
            ("def run():\n    pass\n", True),
        ],
        ids=["empty", "a docstring", "a comment", "a constant", "a function"],
    )
    def test_has_code(
        self,
        python_language,
        text,
        code,
    ):
        assert python_language.has_code(text) is code


class TestNamedPaths:
    """The source paths a file's string literals name, in its own language."""

    def test_the_python_paths_its_strings_name(
        self,
        python_path_strings,
    ):
        syntax = LanguageGateway(
            PYTHON,
        ).syntax(python_path_strings)
        assert syntax.paths == frozenset({"fathom/external/git.py", "scripts/check.py"})

    def test_a_named_folder_names_its_entry_file(
        self,
        python_program_strings,
    ):
        syntax = LanguageGateway(
            PYTHON,
        ).syntax(python_program_strings)
        assert syntax.paths == frozenset({"fathom/__main__.py", "tools/cli/__main__.py"})


class TestPythonCommands:
    """A decorator that registers a command names it, and what a function's decorators call counts as its calls."""

    def test_the_commands_and_their_functions(
        self,
        python_commands,
    ):
        syntax = LanguageGateway(
            PYTHON,
        ).syntax(python_commands)
        assert syntax.commands == {"max-turns": "max_turns", "publish": "write"}

    def test_a_function_calls_what_its_decorators_name(
        self,
        python_commands,
    ):
        syntax = LanguageGateway(
            PYTHON,
        ).syntax(python_commands)
        assert syntax.calls == {"max_turns": frozenset({"cli", "usage", "options"}), "write": frozenset({"cli"})}

    def test_the_single_words_its_strings_hold(
        self,
        python_word_strings,
    ):
        syntax = LanguageGateway(
            PYTHON,
        ).syntax(python_word_strings)
        assert syntax.words == frozenset({"rate", "--depth", "2"})

    @pytest.mark.parametrize("profile", [GO, RUST], ids=["go", "rust"])
    def test_go_and_rust_have_no_commands(
        self,
        profile,
    ):
        assert profile.command is None


class TestPythonSubclassMethods:
    """A function that names a subclass reaches its methods, which its base class may call; a plain class's don't."""

    def test_naming_a_subclass_reaches_its_methods(
        self,
        python_hooks,
    ):
        syntax = LanguageGateway(
            PYTHON,
        ).syntax(python_hooks)
        assert syntax.calls == {"fail": frozenset({"show"}), "warning": frozenset({"__init__"})}


@pytest.mark.parametrize("explained_swallows", ["python", "go", "rust"], indirect=True)
class TestExplainedSwallows:
    """A swallowed error whose line carries a comment is explained, so it doesn't count as silent."""

    def test_only_the_unexplained_one_counts(
        self,
        explained_swallows,
    ):
        profile, source = explained_swallows
        stats = LanguageGateway(
            profile,
        ).stats(source)
        assert stats is not None
        assert stats.swallow == 1


class TestRust:
    """Rust's profile: build output, inline tests, unwraps, panics, dropped errors and `use` paths."""

    @pytest.mark.parametrize(
        ("path", "source"),
        [("src/a.rs", True), ("tests/a.rs", True), ("target/debug/build/x/out.rs", False), ("src/a.go", False)],
        ids=["source", "a test", "build output", "not Rust"],
    )
    def test_which_paths_are_source(
        self,
        path,
        source,
    ):
        assert (
            LanguageGateway(
                RUST,
            ).is_source(path)
            is source
        )

    def test_inline_test_code_is_counted_apart(
        self,
        rust_signals,
    ):
        gateway = LanguageGateway(
            RUST,
        )
        assert (gateway.loc(rust_signals), gateway.test_loc(rust_signals)) == (41, 10)
        syntax = gateway.syntax(rust_signals)
        assert syntax.defs == ("typed", "load", "careless")
        assert {"typed", "careless"} <= syntax.test_refs

    def test_the_signals_leave_test_code_out(
        self,
        rust_signals,
    ):
        stats = LanguageGateway(
            RUST,
        ).stats(rust_signals)
        assert stats is not None
        # each match arm adds a path
        assert [(function.lines, function.complexity) for function in stats.functions] == [(10, 7), (11, 3), (8, 4)]
        assert (stats.typed, stats.broad, stats.swallow) == (3, 3, 2)

    def test_use_lists_are_expanded(
        self,
    ):
        imports = (
            LanguageGateway(
                RUST,
            )
            .syntax("use crate::a::{self, b::{c, d as e}};\nuse super::x;\n")
            .imports
        )
        assert [path for path, _, _ in imports] == ["crate::a", "crate::a::b::c", "crate::a::b::d", "super::x"]

    @pytest.mark.parametrize(
        ("files", "links"),
        [
            (
                lf("rust_workspace"),
                {
                    "crates/core/src/orders.rs": {"crates/core/src/util.rs", "crates/core/src/orders/pricing.rs"},
                    "crates/core/tests/orders.rs": {"crates/core/src/orders.rs"},
                    "crates/api/src/main.rs": {"crates/core/src/orders.rs"},
                },
            ),
            (
                lf("rust_nested_modules"),
                {"src/a.rs": {"src/a/inner.rs"}, "src/a/inner.rs": {"src/b/mod.rs"}},
            ),
        ],
        ids=["a workspace", "nested modules"],
    )
    def test_use_paths_reach_the_modules_they_name(
        self,
        files,
        links,
    ):
        gateway = LanguageGateway(
            RUST,
        )
        assert gateway.links(
            {path: gateway.syntax(text) for path, text in files.items() if gateway.is_source(path)}
        ) == (links)

    def test_writes_and_unsafe_blocks(
        self,
        rust_workspace,
    ):
        gateway = LanguageGateway(
            RUST,
        )
        assert gateway.effects(rust_workspace["crates/core/src/util.rs"]) == {"fs_destructive": (1, 4)}
        assert gateway.effects("unsafe { ptr.read() }") == {"unsafe": (1, 1)}
