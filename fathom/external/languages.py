"""Source code read as text through its language's profile: lines, functions, test code and imports."""

import posixpath
import re
from collections import (
    Counter,
    defaultdict,
)
from collections.abc import Iterable
from typing import Optional

from fathom.domain.rating import (
    FileSyntax,
    FunctionStat,
    Language,
    SourceStats,
)
from fathom.external.language_profiles import Profile
from fathom.use_cases.interfaces import SourceLanguage
from fathom.use_cases.rules.analysis import write_calls

IDENTIFIER = re.compile(r"\b[A-Za-z_]\w*\b")
FOLDER = re.compile(r"(?m)^[\"']{1,3}(\w[\w/-]*)[\"']{1,3}$")
WORD = re.compile(r"(?m)^[\"']{1,3}([\w-]+)[\"']{1,3}$")
SIGNATURE_LINES = 20  # how far a signature may run
type Index = dict[tuple[str, ...], list[str]]  # path segments' suffix -> the files it names


def blank(
    match: re.Match[str],
) -> str:
    return "\n" * match.group().count("\n")


def without_block_comments(
    text: str,
    profile: Profile,
) -> str:
    if not profile.block_comment:
        return text
    start, end = (re.escape(marker) for marker in profile.block_comment)
    return re.sub(r"%s[\s\S]*?%s" % (start, end), blank, text)


def code_of(
    text: str,
    profile: Profile,
) -> str:
    """`text` with its string literals and comments blanked, each line where it was."""
    code = without_block_comments(profile.strings.sub(blank, text), profile)
    return re.sub(r"%s.*" % re.escape(profile.line_comment), "", code)


def lines_of_code(
    text: str,
    profile: Profile,
) -> str:
    """`text` with the lines that are only a comment blanked, each line where it was."""
    code = without_block_comments(text, profile)
    return re.sub(r"^\s*%s.*$" % re.escape(profile.line_comment), "", code, flags=re.M)


def split_tests(
    code: str,
    profile: Profile,
) -> tuple[str, str]:
    """A file's code, and its own test code: from the profile's inline-test marker to the end."""
    found = profile.inline_tests.search(code) if profile.inline_tests else None
    return (code[: found.start()], code[found.start() :]) if found else (code, "")


def count_lines(
    code: str,
) -> int:
    return sum(1 for line in code.splitlines() if line.strip())


def indent(
    line: str,
) -> int:
    return len(line) - len(line.lstrip())


def function_end(
    lines: list[str],
    start: int,
) -> int:
    """The last line of the function that starts at `start`."""
    last, depth = start, indent(lines[start])
    for number in range(start + 1, len(lines)):
        line = lines[number]
        if not line.strip():
            continue
        if indent(line) > depth:
            last = number
            continue
        if line.strip()[0] in ")}]":
            last = number
            if line.rstrip().endswith(("{", ":")) and number - start < SIGNATURE_LINES:
                continue
        return last
    return last


def signature(
    lines: list[str],
    start: int,
) -> str:
    """A function's signature: its lines up to the one that opens its body."""
    for number in range(start, min(start + SIGNATURE_LINES, len(lines))):
        if lines[number].rstrip().endswith((":", "{")) or "{" in lines[number]:
            return "\n".join(lines[start : number + 1])
    return lines[start]


def is_typed(
    text: str,
    profile: Profile,
) -> bool:
    typed = profile.typed is None or bool(profile.typed.search(text))
    return typed and not (profile.loose is not None and profile.loose.search(text))


def functions(
    code: str,
    profile: Profile,
) -> list[tuple[str, int, int]]:
    """Each function of `code`: (its name, its first line, its last line), 0-based."""
    lines, found = code.splitlines(), []
    for number, line in enumerate(lines):
        match = profile.function.match(line)
        if match:
            found.append((match.group("name"), number, function_end(lines, number)))
    return found


def calls_within(
    code: str,
    found: list[tuple[str, int, int]],
    profile: Profile,
) -> dict[str, frozenset[str]]:
    """{each function's name: the other functions of `code` its body names, and its class's constructor}."""
    lines, names = code.splitlines(), {name for name, _, _ in found}
    calls = defaultdict(set)
    for name, first, last in found:
        body = "\n".join(lines[decorated_from(lines, first, profile) : first] + lines[first + 1 : last + 1])
        calls[name] |= (names & set(IDENTIFIER.findall(body))) - {name}
    for name, constructor in constructor_calls(code, found, profile).items():
        calls[name] |= constructor
    for name, methods in subclass_calls(code, found, profile).items():
        calls[name] |= methods - {name}
    return {name: frozenset(called) for name, called in calls.items() if called}


def decorated_from(
    lines: list[str],
    first: int,
    profile: Profile,
) -> int:
    """The first line of the decorators of the function that starts at `first` (`first` without any)."""
    start, depth = first, indent(lines[first])
    for number in range(first - 1, -1, -1):
        line = lines[number]
        if not line.strip():
            break
        if profile.decorator is not None and profile.decorator.match(line) and indent(line) == depth:
            start = number
        elif indent(line) <= depth and line.strip()[0] not in ")}]":
            break
    return start


def command_names(
    text: str,
    found: list[tuple[str, int, int]],
    profile: Profile,
) -> dict[str, str]:
    """{each command's name as typed: the function of `found` a decorator of `text` makes it}."""
    if profile.command is None:
        return {}
    lines, commands = text.splitlines(), {}
    for name, first, _ in found:
        for line in lines[decorated_from(lines, first, profile) : first]:
            match = profile.command.match(line)
            if match:
                commands[match.group("name") or name.replace("_", "-")] = name
    return commands


def constructor_calls(
    code: str,
    found: list[tuple[str, int, int]],
    profile: Profile,
) -> dict[str, frozenset[str]]:
    """{each method: the constructor of its class or of a base class in the file}, since it runs on an instance."""
    if profile.constructor is None:
        return {}
    classes = class_methods(code, found, profile)
    calls = {}
    for name, (names, _) in classes.items():
        if constructs(name, classes, profile.constructor):
            for method in names - {profile.constructor}:
                calls[method] = frozenset({profile.constructor})
    return calls


def class_methods(
    code: str,
    found: list[tuple[str, int, int]],
    profile: Profile,
) -> dict[str, tuple[set[str], list[str]]]:
    """{each class of `code`: (the methods of `found` it defines, the names of its base classes)}."""
    if profile.class_header is None:
        return {}
    lines, owners = code.splitlines(), defaultdict(set)
    for name, first, _ in found:
        if lines[first][:1].isspace():
            owner = max((number for number in range(first) if lines[number][:1].strip()), default=-1)
            owners[owner].add(name)
    classes = {}
    for owner, names in owners.items():
        header = profile.class_header.match(lines[owner]) if owner >= 0 else None
        if header:
            bases = [base.strip().rpartition(".")[2] for base in (header.group("bases") or "").split(",")]
            classes[header.group("name")] = (names, [base for base in bases if base])
    return classes


def subclass_calls(
    code: str,
    found: list[tuple[str, int, int]],
    profile: Profile,
) -> dict[str, set[str]]:
    """{each function: the methods of the subclasses it names}, which their base classes may call."""
    lines, calls = code.splitlines(), {}
    subclasses = {name: methods for name, (methods, bases) in class_methods(code, found, profile).items() if bases}
    for name, first, last in found:
        named = set(IDENTIFIER.findall("\n".join(lines[first + 1 : last + 1]))) & set(subclasses)
        if named:
            calls[name] = set().union(*(subclasses[subclass] for subclass in named))
    return calls


def constructs(
    name: str,
    classes: dict[str, tuple[set[str], list[str]]],
    constructor: str,
    seen: frozenset[str] = frozenset(),
) -> bool:
    """Whether the class `name` or one of its bases among `classes` defines `constructor`."""
    if name not in classes or name in seen:
        return False
    names, bases = classes[name]
    return constructor in names or any(constructs(base, classes, constructor, seen | {name}) for base in bases)


def explained(
    found: re.Match[str],
    text: str,
    profile: Profile,
) -> bool:
    """Whether a swallowed error's first line in `text` carries a comment, which says why it is dropped."""
    start = found.start() + len(found.group()) - len(found.group().lstrip())
    line = found.string.count("\n", 0, start)  # the code keeps every line where `text` has it
    commented = profile.strings.sub(blank, text).splitlines()
    return line < len(commented) and profile.line_comment in commented[line]


def named_paths(
    text: str,
    profile: Profile,
) -> frozenset[str]:
    """The source files in this language that `text`'s string literals name, a folder naming its entry file."""
    pattern = re.compile(r"[\w./-]+(?:%s)\b" % "|".join(re.escape(extension) for extension in profile.extensions))
    literals = profile.strings.findall(text)
    paths = {path for literal in literals for path in pattern.findall(literal)}
    if profile.entry_file is not None:
        entry = profile.entry_file + profile.extensions[0]
        paths |= {folder.rstrip("/") + "/" + entry for folder in FOLDER.findall("\n".join(literals))}
    return frozenset(paths)


def named_words(
    text: str,
    profile: Profile,
) -> frozenset[str]:
    """The string literals of `text` that hold a single word, quotes left out."""
    return frozenset(WORD.findall("\n".join(profile.strings.findall(text))))


def used_names(
    code: str,
    profile: Profile,
) -> frozenset[str]:
    """The names `code` uses: its identifiers, each function's own name in its definition left out."""
    counts = Counter(
        IDENTIFIER.findall(code),
    )
    counts.subtract(name for name, _, _ in functions(code, profile))
    return frozenset(name for name, count in counts.items() if count > 0)


def expand(
    path: str,
) -> list[str]:
    """The paths a path with `{a, b}` lists names: `a::{b, c::d}` is `a::b` and `a::c::d`."""
    opening = path.find("{")
    if opening < 0:
        return [path.strip()]
    depth, items, start = 0, [], opening + 1
    for position in range(opening, len(path)):
        depth += {"{": 1, "}": -1}.get(path[position], 0)
        if (path[position] == "," and depth == 1) or depth == 0:
            items.append(path[start:position])
            start = position + 1
        if depth == 0:
            break
    head = path[:opening]
    return [expanded for item in items if item.strip() for expanded in expand(head + item.strip())]


def import_list(
    text: str,
    profile: Profile,
) -> tuple[tuple[str, int, tuple[str, ...]], ...]:
    """What a file imports: (path, how many folders up a relative import starts, the names it takes)."""
    found = []
    for pattern in profile.imports:
        for match in pattern.finditer(text):
            names = match.groupdict().get("names") or ""
            taken = tuple(name.split()[0] for name in names.strip("()").replace("\n", " ").split(",") if name.split())
            for path in (expanded.split(" as ")[0].strip() for expanded in expand(match.group("path"))):
                dots = len(path) - len(path.lstrip("."))
                found.append(
                    (match.start(), (path.lstrip(".").removesuffix("::*").removesuffix("::self"), dots, taken))
                )
    return tuple(imported for _, imported in sorted(found, key=lambda item: item[0]))


def module_key(
    path: str,
    profile: Profile,
) -> tuple[str, ...]:
    """The segments a file is imported by: its path less the extension, a package file standing for its folder."""
    folder, name = posixpath.split(path)
    stem = posixpath.splitext(name)[0]
    if profile.folder_package or stem in profile.package_files:
        return tuple(folder.split("/")) if folder else ()
    return (*(folder.split("/") if folder else ()), stem)


def module_index(
    paths: Iterable[str],
    profile: Profile,
) -> Index:
    index = defaultdict(list)
    for path in paths:
        if profile.same_package_tests and profile.same_package_tests.search(path):
            continue
        key = module_key(path, profile)
        for start in range(len(key)):
            index[key[start:]].append(path)
    return index


def shared_folders(
    path: str,
    importer: str,
) -> int:
    count = 0
    for mine, theirs in zip(path.split("/"), importer.split("/")):
        if mine != theirs:
            break
        count += 1
    return count


def closest(
    candidates: list[str],
    importer: str,
) -> list[str]:
    """Of the files of several modules, those of the module nearest the importer (most leading folders shared)."""
    best = max(shared_folders(path, importer) for path in candidates)
    nearest = [path for path in candidates if shared_folders(path, importer) == best]
    folders = {posixpath.dirname(path) for path in nearest}
    return nearest if len(folders) == 1 else [min(nearest, key=len)]


def named(
    key: tuple[str, ...],
    importer: str,
    index: Index,
    profile: Profile,
    anchored: bool,
) -> list[str]:
    """The files `key` names: whose module ends with it, or, `anchored`, whose module it is from the root."""
    hits = [
        path for path in index.get(key, ()) if path != importer and (not anchored or module_key(path, profile) == key)
    ]
    return closest(hits, importer) if hits else []


def lookup(
    segments: list[str],
    importer: str,
    index: Index,
    profile: Profile,
    anchored: bool,
) -> list[str]:
    """The files the longest run of `segments` names, dropping as few leading ones as needed (none when `anchored`)."""
    for drop in range(1 if anchored else max(len(segments), 1)):
        for end in range(len(segments), drop, -1):
            hits = named(tuple(segments[drop:end]), importer, index, profile, anchored)
            if hits:
                return hits
    return []


def resolve(
    imported: tuple[str, int, tuple[str, ...]],
    importer: str,
    index: Index,
    profile: Profile,
) -> set[str]:
    """The repository files an import reaches: the modules it names in its path, else the path's own."""
    path, level, names = imported
    segments = [segment for segment in path.split(profile.separator) if segment]
    while segments and segments[0] in profile.relative:
        segments = segments[1:]
    anchored = bool(level) or bool(profile.outside and profile.outside.search(path))
    if level:
        folder = posixpath.dirname(importer).split("/")
        segments = [*folder[: max(len(folder) - level + 1, 0)], *segments]
    found = set()
    for name in names:
        found |= set(named((*segments, name), importer, index, profile, anchored))
    return found or set(lookup(segments, importer, index, profile, anchored))


class LanguageGateway(SourceLanguage):
    def __init__(
        self,
        profile: Profile,
    ) -> None:
        self.profile = profile

    def language(
        self,
    ) -> Language:
        return self.profile.language

    def is_source(
        self,
        path: str,
    ) -> bool:
        return path.endswith(self.profile.extensions) and not self.profile.generated_path.search("/" + path)

    def generated(
        self,
        text: str,
    ) -> bool:
        return bool(self.profile.generated_mark and self.profile.generated_mark.search(text))

    def loc(
        self,
        text: str,
    ) -> int:
        return count_lines(lines_of_code(text, self.profile))

    def has_code(
        self,
        text: str,
    ) -> bool:
        return count_lines(code_of(text, self.profile)) > 0

    def test_loc(
        self,
        text: str,
    ) -> int:
        return count_lines(split_tests(lines_of_code(text, self.profile), self.profile)[1])

    def stats(
        self,
        text: str,
    ) -> Optional[SourceStats]:
        code = split_tests(code_of(text, self.profile), self.profile)[0]
        lines, stats = code.splitlines(), SourceStats()
        for name, first, last in functions(code, self.profile):
            body = "\n".join(lines[first : last + 1])
            stats.functions.append(
                FunctionStat(
                    name=name,
                    line=first + 1,
                    lines=last - first + 1,
                    complexity=1 + len(self.profile.branches.findall(body)),
                ),
            )
            stats.typed += 1 if is_typed(signature(lines, first), self.profile) else 0
        stats.broad = len(self.profile.broad.findall(code))
        stats.swallow = sum(
            1 for found in self.profile.swallow.finditer(code) if not explained(found, text, self.profile)
        )
        if self.profile.test_mark is not None:
            stats.marks = frozenset(found.group("mark") for found in self.profile.test_mark.finditer(code))
        return stats

    def effects(
        self,
        text: str,
    ) -> dict[str, tuple[int, int]]:
        return write_calls(text, self.profile.writes)

    def syntax(
        self,
        text: str,
    ) -> FileSyntax:
        code, tests = split_tests(code_of(text, self.profile), self.profile)
        found = functions(code, self.profile)
        defs = tuple(name for name, _, _ in found)
        return FileSyntax(
            defs=defs,
            calls=calls_within(code, found, self.profile),
            paths=named_paths(text, self.profile),
            words=named_words(text, self.profile),
            commands=command_names(text, found, self.profile),
            imports=import_list(text, self.profile),
            refs=used_names(code + tests, self.profile),
            test_refs=used_names(tests, self.profile),
        )

    def links(
        self,
        syntax: dict[str, FileSyntax],
    ) -> dict[str, set[str]]:
        index, out = module_index(syntax, self.profile), {}
        for path, file_syntax in syntax.items():
            reached = set().union(*(resolve(imported, path, index, self.profile) for imported in file_syntax.imports))
            if self.profile.same_package_tests and self.profile.same_package_tests.search(path):
                reached |= set(index.get(module_key(path, self.profile), ()))
            reached.discard(path)
            if reached:
                out[path] = reached
        return out

    def reexports(
        self,
        path: str,
    ) -> bool:
        name = posixpath.splitext(posixpath.basename(path))[0]
        return name in self.profile.package_files or name == self.profile.entry_file
