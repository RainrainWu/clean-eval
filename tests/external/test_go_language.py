"""The Go gateway (external/go_language.py): Go read with tree-sitter, and its imports resolved through go.mod. Each
check reads a small Go source, so a grammar upgrade that renames a node fails here, not in a rating."""

import pytest
from pytest_lazy_fixtures import lf

from clean_eval.external.go_language import GoGateway


class TestWhatIsSource:
    """Go source is a `.go` file that no tool generated: not `.pb.go`, not under vendor/, and without Go's generated
    header. A go.mod is the manifest imports resolve with."""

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
        assert GoGateway().is_source(path) is source

    def test_a_generated_header_marks_generated_code(
        self,
        go_shop,
    ):
        gateway = GoGateway()
        assert gateway.generated(go_shop["api/kind_string.go"])
        assert not gateway.generated(go_shop["api/api.go"])
        assert not gateway.generated("package a\n\n// Code generated elsewhere, edited here.\n")

    @pytest.mark.parametrize(("path", "manifest"), [("go.mod", True), ("a/go.mod", True), ("go.sum", False)])
    def test_a_go_mod_is_a_manifest(
        self,
        path,
        manifest,
    ):
        assert GoGateway().is_manifest(path) is manifest

    def test_lines_of_code_leave_out_blank_and_comment_lines(
        self,
    ):
        text = "package a\n\n// note\n/* a\n   block */\nvar x = 1 // trailing\n/* one line */\nvar y = 2\n"
        assert (GoGateway().loc(text), GoGateway().test_loc(text)) == (3, 0)


class TestStats:
    """What the aspects read in a Go file: each function's lines and complexity, the typed ones, and broad and
    swallowed error handling."""

    def test_functions_and_their_complexity(
        self,
        go_signals,
    ):
        stats = GoGateway().stats(go_signals)
        assert stats is not None
        # an if, an && and a for, and two cases of a select; a method with no branch; an if
        assert stats.funcs == [(11, 6), (4, 1), (9, 2)]

    def test_any_or_the_empty_interface_leaves_a_function_untyped(
        self,
        go_signals,
    ):
        stats = GoGateway().stats(go_signals)
        assert stats is not None
        assert stats.typed == 1

    def test_panic_and_recover_are_broad_error_handling(
        self,
        go_signals,
    ):
        stats = GoGateway().stats(go_signals)
        assert stats is not None
        assert stats.broad == 2

    def test_a_dropped_result_or_an_empty_error_check_swallows_an_error(
        self,
        go_signals,
    ):
        stats = GoGateway().stats(go_signals)
        assert stats is not None
        assert stats.swallow == 3

    def test_a_dropped_first_result_swallows_no_error(
        self,
    ):
        stats = GoGateway().stats("package a\n\nfunc F() {\n\t_, err := f()\n\tuse(err)\n}\n")
        assert stats is not None
        assert stats.swallow == 0

    def test_text_that_does_not_parse_has_no_stats_and_empty_syntax(
        self,
    ):
        assert GoGateway().stats("package a\nfunc (") is None
        assert GoGateway().syntax("package a\nfunc (").defs == ()


class TestSyntax:
    """What a Go file says about its links: functions, and methods by their receiver's type; the import paths; and the
    names it uses."""

    def test_definitions_imports_and_names(
        self,
        go_shop,
        go_signals,
    ):
        assert GoGateway().syntax(go_signals).defs == ("Typed", "Svc.Loose", "Empty")
        syntax = GoGateway().syntax(go_shop["api/api.go"])
        assert syntax.imports == (("fmt", 0, ()), ("example.com/shop/store", 0, ()))
        assert {"store", "Save", "Handler", "Sprint"} <= syntax.refs

    def test_a_generic_receiver_names_its_type(
        self,
    ):
        assert GoGateway().syntax("package a\n\nfunc (b Box[T]) Get() T { return b.v }\n").defs == ("Box.Get",)


class TestLinks:
    """Imports resolve through go.mod to a package's folder, and reach its non-test files; a test reaches its own
    package; the standard library and other modules reach nothing."""

    @pytest.mark.parametrize(
        ("files", "links"),
        [
            (
                lf("go_shop"),
                {
                    "api/api.go": {"store/store.go"},  # fmt is the standard library's
                    "api/api_test.go": {"api/api.go"},  # an external test package imports its package
                    "store/store_test.go": {"store/store.go"},  # a test in the package
                },
            ),
            (lf("go_workspace"), {"services/billing/charge.go": {"libs/money/money.go"}}),
        ],
        ids=["one module", "a workspace of two"],
    )
    def test_imports_reach_the_packages_they_name(
        self,
        files,
        links,
    ):
        gateway = GoGateway()
        sources = {
            path: text for path, text in files.items() if gateway.is_source(path) and not gateway.generated(text)
        }
        manifests = {path: text for path, text in files.items() if gateway.is_manifest(path)}
        assert gateway.links({path: gateway.syntax(text) for path, text in sources.items()}, manifests) == links

    def test_nothing_reexports(
        self,
    ):
        assert not GoGateway().reexports("a/doc.go")


class TestEffects:
    """The write calls of Go's libraries, each counted only where the file imports its package."""

    def test_a_database_write_and_a_removed_file(
        self,
        go_shop,
    ):
        assert GoGateway().effects(go_shop["store/store.go"]) == {"db_write": (2, 10), "fs_destructive": (1, 18)}

    @pytest.mark.parametrize(
        ("text", "kind"),
        [
            ('import "net/http"\nhttp.Post(u, "", nil)\n', "http_write"),
            ('import "net/http"\nhttp.NewRequest(http.MethodDelete, u, nil)\n', "http_write"),
            ('import "net/http"\nhttp.NewRequestWithContext(ctx, "PUT", u, nil)\n', "http_write"),
            ('import "os"\nos.WriteFile(p, b, 0o600)\n', "fs_write"),
            ('import "os/exec"\nexec.Command("ls")\n', "subprocess"),
            ('import "github.com/aws/aws-sdk-go-v2/service/s3"\nc.PutObject(ctx, in)\n', "aws_write"),
        ],
        ids=["http.Post", "a DELETE request", "a PUT request", "os.WriteFile", "exec.Command", "an S3 write"],
    )
    def test_each_kind_of_write(
        self,
        text,
        kind,
    ):
        assert list(GoGateway().effects(text)) == [kind]

    @pytest.mark.parametrize(
        "text",
        [
            'import "net/http"\nhttp.NewRequest(http.MethodGet, u, nil)\n',
            "c.PutObject(ctx, in)\n",
            "db.Exec(q)\n",
        ],
        ids=["a GET request", "PutObject without the AWS SDK", "Exec without database/sql"],
    )
    def test_a_call_outside_its_context_is_not_a_write(
        self,
        text,
    ):
        assert GoGateway().effects(text) == {}
