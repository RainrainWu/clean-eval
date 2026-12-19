"""Each language the heat map reads, as a profile of regexes: approximate signals, nothing parsed."""

import re
import sys
from typing import (
    NamedTuple,
    Optional,
)

from fathom.domain.rating import Language
from fathom.use_cases.rules.analysis import WritePattern


class Profile(NamedTuple):
    language: Language
    extensions: tuple[str, ...]
    generated_path: re.Pattern[str]  # searched in "/" + the path
    generated_mark: Optional[re.Pattern[str]]  # searched in the text
    line_comment: str
    block_comment: Optional[tuple[str, str]]
    strings: re.Pattern[str]  # string literals, blanked before the code is read
    function: re.Pattern[str]  # a function's first line; its `name` group is the function's name
    branches: re.Pattern[str]  # what adds a path through a function
    typed: Optional[re.Pattern[str]]  # what a typed function's signature holds (None: every function is typed)
    loose: Optional[re.Pattern[str]]  # what a typed function's signature never holds
    broad: re.Pattern[str]  # error handling that stops or catches any error
    swallow: re.Pattern[str]  # error handling that drops the error
    imports: tuple[re.Pattern[str], ...]  # an import's `path` group, and the `names` it takes from it if any
    separator: str  # between an import path's segments
    relative: frozenset[str]  # leading segments that only say where to start: `crate`, `self`, `super`
    outside: Optional[re.Pattern[str]]  # imports that are never the repository's (a standard library)
    package_files: tuple[str, ...]  # file names that stand for their folder (`__init__`), without the extension
    folder_package: bool  # every file of a folder is one package (Go)
    same_package_tests: Optional[re.Pattern[str]]  # test files that reach their own folder's files
    inline_tests: Optional[re.Pattern[str]]  # where a source file's own test code starts; it runs to the end
    writes: tuple[WritePattern, ...]  # the calls that write outside the process, by kind
    constructor: Optional[str] = None  # the method that builds an instance, reached when another method is
    class_header: Optional[re.Pattern[str]] = None  # a class's first line: its `name`, and the `bases` it extends
    decorator: Optional[re.Pattern[str]] = None  # a line that starts a decorator of the function below it
    command: Optional[re.Pattern[str]] = None  # a decorator that makes its function a command, with its `name` if given
    test_mark: Optional[re.Pattern[str]] = None  # a mark on tests, its `mark` naming it (a scale among others)
    entry_file: Optional[str] = None  # the file that runs its folder as a program, without the extension


SQL_WRITES = re.compile(
    r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+(TABLE|COLUMN|INDEX)|ALTER\s+TABLE|TRUNCATE)\b",
    re.I,
)
CLOUD_JOBS_SNAKE = "start_execution|submit_job|run_task|start_job_run|start_build"
C_STRINGS = re.compile(r'"(?:\\.|[^"\\\n])*"')

PYTHON = Profile(
    language=Language.PYTHON,
    extensions=(".py",),
    generated_path=re.compile(r"(_pb2(_grpc)?\.py$|/generated/|/vendor/|/site-packages/)"),
    generated_mark=None,
    line_comment="#",
    block_comment=None,
    strings=re.compile(r'"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\''),
    function=re.compile(r"^\s*(async\s+)?def\s+(?P<name>\w+)"),
    branches=re.compile(r"\b(if|elif|for|while|except|and|or)\b"),
    typed=re.compile(r"->"),
    loose=None,
    broad=re.compile(r"^\s*except\s*((Exception|BaseException)\s*(as\s+\w+)?)?\s*:", re.M),
    swallow=re.compile(r"^\s*except\b[^:\n]*:\s*\n\s*(pass|continue)\s*$", re.M),
    imports=(
        re.compile(r"^\s*import\s+(?P<path>[\w.]+)", re.M),
        re.compile(r"^\s*from\s+(?P<path>\.*[\w.]*)\s+import\s+(?P<names>\([^)]*\)|[^\n]+)", re.M),
    ),
    separator=".",
    relative=frozenset(),
    outside=re.compile(r"^(%s)(\.|$)" % "|".join(sorted(sys.stdlib_module_names))),
    package_files=("__init__",),
    folder_package=False,
    same_package_tests=None,
    inline_tests=None,
    writes=(
        ("db_write", SQL_WRITES, None),
        ("db_write", re.compile(r"\bsession\.(add|delete|merge)\(|\.commit\(\)|bulk_insert"), None),
        (
            "aws_data_write",
            re.compile(
                r"\.(put_object|delete_object|delete_objects|put_item|update_item|delete_item|batch_write_item"
                r"|put_record|put_records)\("
            ),
            re.compile(r"boto3|botocore"),
        ),
        (
            "aws_call",
            re.compile(r"\.(send_message|send_message_batch|publish|invoke)\("),
            re.compile(r"boto3|botocore"),
        ),
        (
            "aws_write",
            re.compile(
                r"\.(put_parameter|delete_parameter|terminate_\w+|create_\w+"
                r"|delete_(?!objects?\(|item\(|parameter\()\w+|update_(?!item\()\w+)\("
            ),
            re.compile(r"boto3|botocore"),
        ),
        (
            "es_write",
            re.compile(r"\.(bulk|index|delete_by_query|update_by_query|delete)\("),
            re.compile(r"elasticsearch|opensearch", re.I),
        ),
        (
            "http_write",
            re.compile(r"\b(requests|httpx|client|session)\.(post|put|patch|delete)\("),
            re.compile(r"requests|httpx|aiohttp"),
        ),
        ("fs_destructive", re.compile(r"\b(os\.remove|os\.unlink|shutil\.rmtree|rmtree)\(|\.unlink\("), None),
        ("fs_write", re.compile(r"open\([^)]*['\"][wa]b?['\"]|\.write_text\(|\.write_bytes\("), None),
        ("subprocess", re.compile(r"\b(subprocess\.(run|call|check_call|check_output)|os\.system)\("), None),
        ("job_launch", re.compile(r"\b(subprocess\.Popen|multiprocessing\.Process|os\.spawn\w*)\("), None),
        ("job_launch", re.compile(r"\.(delay|apply_async)\("), re.compile(r"\bcelery\b")),
        ("job_launch", re.compile(r"\.(%s)\(" % CLOUD_JOBS_SNAKE), re.compile(r"boto3|botocore")),
    ),
    constructor="__init__",
    class_header=re.compile(r"^class\s+(?P<name>\w+)\s*(?:\((?P<bases>[^)]*)\))?\s*:"),
    decorator=re.compile(r"^\s*@"),
    test_mark=re.compile(r"\bpytest\.mark\.(?P<mark>\w+)"),
    entry_file="__main__",
    command=re.compile(r"^\s*@(?:\w+\.)+command\b(?:\(\s*(?:name\s*=\s*)?[\"'](?P<name>[\w-]+)[\"'])?"),
)

GO = Profile(
    language=Language.GO,
    extensions=(".go",),
    generated_path=re.compile(r"(\.pb\.go$|/vendor/)"),
    generated_mark=re.compile(r"^// Code generated .* DO NOT EDIT\.$", re.M),
    line_comment="//",
    block_comment=("/*", "*/"),
    strings=re.compile(r'`[^`]*`|"(?:\\.|[^"\\\n])*"'),
    function=re.compile(r"^func\s+(\([^)]*\)\s*)?(?P<name>\w+)"),
    branches=re.compile(r"\b(if|for|case)\b|&&|\|\|"),
    typed=None,
    loose=re.compile(r"\bany\b|interface\{\s*\}"),
    broad=re.compile(r"\b(panic|recover)\("),
    swallow=re.compile(r"^\s*([\w.]+\s*,\s*)*_\s*:?=\s*[\w.]+\(|\bif\s+err\s*!=\s*nil\s*\{\s*\}", re.M),
    imports=(re.compile(r'^\s*(?:import\s+)?(?:[\w.]+\s+)?"(?P<path>[^"]+)"\s*$', re.M),),
    separator="/",
    relative=frozenset(),
    outside=re.compile(r"^[^./]+(/|$)"),  # the standard library: no domain in the first segment
    package_files=(),
    folder_package=True,
    same_package_tests=re.compile(r"_test\.go$"),
    inline_tests=None,
    writes=(
        ("db_write", SQL_WRITES, None),
        ("db_write", re.compile(r"\.(Exec|ExecContext)\("), re.compile(r'"database/sql"')),
        (
            "aws_data_write",
            re.compile(
                r"\.(PutObject|DeleteObject|DeleteObjects|PutItem|UpdateItem|DeleteItem|BatchWriteItem|PutRecords?)\("
            ),
            re.compile(r'"github\.com/aws/aws-sdk-go-v2/'),
        ),
        (
            "aws_call",
            re.compile(r"\.(SendMessage|SendMessageBatch|Publish|Invoke)\("),
            re.compile(r'"github\.com/aws/aws-sdk-go-v2/'),
        ),
        (
            "aws_write",
            re.compile(r"\.(PutParameter|DeleteParameter)\("),
            re.compile(r'"github\.com/aws/aws-sdk-go-v2/'),
        ),
        (
            "http_write",
            re.compile(
                r"\bhttp\.(Post|PostForm)\(|\bhttp\.NewRequest(WithContext)?\([^)]*?"
                r"(http\.Method(Post|Put|Patch|Delete)|\"(POST|PUT|PATCH|DELETE)\")"
            ),
            re.compile(r'"net/http"'),
        ),
        ("fs_destructive", re.compile(r"\bos\.(Remove|RemoveAll)\("), re.compile(r'"os"')),
        ("fs_write", re.compile(r"\bos\.(WriteFile|Create)\("), re.compile(r'"os"')),
        ("subprocess", re.compile(r"\bexec\.Command(Context)?\("), re.compile(r'"os/exec"')),
        ("job_launch", re.compile(r"\.Start\(\)"), re.compile(r'"os/exec"')),
        (
            "job_launch",
            re.compile(r"\.(StartExecution|SubmitJob|RunTask|StartJobRun|StartBuild)\("),
            re.compile(r'"github\.com/aws/aws-sdk-go-v2/'),
        ),
    ),
)

RUST = Profile(
    language=Language.RUST,
    extensions=(".rs",),
    generated_path=re.compile(r"/target/"),
    generated_mark=re.compile(r"^//\s*@generated\b", re.M),
    line_comment="//",
    block_comment=("/*", "*/"),
    strings=C_STRINGS,
    function=re.compile(r"^\s*(pub(\([^)]*\))?\s+)?((const|async|unsafe|extern\s+\"\w+\")\s+)*fn\s+(?P<name>\w+)"),
    branches=re.compile(r"\b(if|while|for|loop)\b|=>|&&|\|\|"),
    typed=None,
    loose=None,
    broad=re.compile(r"\.unwrap\(\)|\.expect\(|\bpanic!\("),
    swallow=re.compile(r"\blet\s+_\s*=[^;]*\(|\bErr\(\s*_\s*\)\s*=>\s*\{\s*\}"),
    imports=(re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?use\s+(?P<path>[^;]+);", re.M),),
    separator="::",
    relative=frozenset({"crate", "self", "super"}),
    outside=re.compile(r"^(std|core|alloc)(::|$)"),
    package_files=("mod", "lib"),
    folder_package=False,
    same_package_tests=None,
    inline_tests=re.compile(r"^\s*#\[cfg\(test\)\]", re.M),
    writes=(
        ("db_write", SQL_WRITES, None),
        ("db_write", re.compile(r"\.execute\("), re.compile(r"\b(sqlx|diesel)::")),
        (
            "aws_data_write",
            re.compile(
                r"\.(put_object|delete_object|delete_objects|put_item|update_item|delete_item|batch_write_item"
                r"|put_record|put_records)\(\)"
            ),
            re.compile(r"\baws_sdk_\w+"),
        ),
        (
            "aws_call",
            re.compile(r"\.(send_message|send_message_batch|publish|invoke)\(\)"),
            re.compile(r"\baws_sdk_\w+"),
        ),
        (
            "aws_write",
            re.compile(r"\.(put_parameter|delete_parameter)\(\)"),
            re.compile(r"\baws_sdk_\w+"),
        ),
        ("http_write", re.compile(r"\.(post|put|patch|delete)\("), re.compile(r"\breqwest\b")),
        ("fs_destructive", re.compile(r"\bfs::(remove_file|remove_dir|remove_dir_all)\("), None),
        ("fs_write", re.compile(r"\bfs::(write|create_dir|create_dir_all|rename|copy)\(|\bFile::create\("), None),
        ("subprocess", re.compile(r"\bCommand::new\("), re.compile(r"\b(std|tokio)::process\b")),
        ("job_launch", re.compile(r"\.spawn\(\)"), re.compile(r"\b(std|tokio)::process\b")),
        ("job_launch", re.compile(r"\.(%s)\(\)" % CLOUD_JOBS_SNAKE), re.compile(r"\baws_sdk_\w+")),
        ("unsafe", re.compile(r"\bunsafe\s*\{"), None),
    ),
)

PROFILES = (PYTHON, GO, RUST)
