"""In-memory file system, git repository and source language, held to the gateways' contract tests."""

import ast
import datetime as dt
import fnmatch
import hashlib
import posixpath
import re

from fathom.domain.errors import HeatmapError
from fathom.domain.rating import (
    FileSyntax,
    FunctionStat,
    Language,
    SourceStats,
)
from fathom.use_cases.interfaces import (
    FileSystem,
    Git,
    SourceLanguage,
)
from fathom.use_cases.rules.analysis import write_calls


class MemoryFileSystem(FileSystem):
    """Files, folders and symlinks in memory, at POSIX paths (relative ones resolve against `cwd`)."""

    sep = "/"

    def __init__(
        self,
        files=None,
        cwd="/work",
    ):
        self.files, self.links, self.dirs, self._cwd = {}, {}, {"/"}, cwd
        for path, text in (files or {}).items():
            self.write_text(path, text)

    def link(
        self,
        path,
        target,
    ):
        """Make `path` a symlink to `target`."""
        self.make_dirs(posixpath.dirname(self.normalize(path)))
        self.links[self.normalize(path)] = self.normalize(target)

    def normalize(
        self,
        path,
    ):
        return posixpath.normpath(posixpath.join(self._cwd, path))

    def resolve(
        self,
        path,
    ):
        current = "/"
        for part in self.normalize(path).strip("/").split("/"):
            current, hops = posixpath.join(current, part), 0
            while current in self.links:
                current, hops = self.links[current], hops + 1
                if hops > 40:
                    raise HeatmapError(
                        "too many levels of symlinks in %s" % path,
                    )
        return current

    def paths_under(
        self,
        paths,
        top,
    ):
        return [p for p in paths if p.startswith(top.rstrip("/") + "/")]

    def join(
        self,
        *parts,
    ):
        return posixpath.join(*parts)

    def parent(
        self,
        path,
    ):
        return posixpath.dirname(path)

    def name(
        self,
        path,
    ):
        return posixpath.basename(path)

    def relative(
        self,
        path,
        start,
    ):
        return posixpath.relpath(self.normalize(path), self.normalize(start))

    def absolute(
        self,
        path,
    ):
        return self.normalize(path)

    def real_path(
        self,
        path,
    ):
        return self.resolve(path)

    def expand_user(
        self,
        path,
    ):
        return "/home/user" + path[1:] if path == "~" or path.startswith("~/") else path

    def cwd(
        self,
    ):
        return self._cwd

    def exists(
        self,
        path,
    ):
        resolved = self.resolve(path)
        return resolved in self.files or resolved in self.dirs

    def lexists(
        self,
        path,
    ):
        return self.normalize(path) in self.links or self.exists(path)

    def is_file(
        self,
        path,
    ):
        return self.resolve(path) in self.files

    def is_dir(
        self,
        path,
    ):
        return self.resolve(path) in self.dirs

    def is_link(
        self,
        path,
    ):
        return self.normalize(path) in self.links

    def size(
        self,
        path,
    ):
        return len(self.read_text(path).encode())

    def files_under(
        self,
        top,
    ):
        top = self.normalize(top)
        if top not in self.dirs:
            return []
        listed = self.paths_under(self.files, top) + [
            p for p in self.paths_under(self.links, top) if self.links[p] not in self.dirs
        ]
        return sorted(posixpath.relpath(p, top) for p in listed)

    def glob(
        self,
        folder,
        pattern,
    ):
        folder = self.normalize(folder)
        return sorted(
            p
            for p in self.paths_under(set(self.files) | set(self.links) | self.dirs, folder)
            if posixpath.relpath(p, folder).count("/") == pattern.count("/")
            and fnmatch.fnmatchcase(posixpath.relpath(p, folder), pattern)
        )

    def find_executable(
        self,
        name,
        search_path=None,
    ):
        return next(
            (
                posixpath.join(d, name)
                for d in (search_path or "").split(":")
                if d and posixpath.join(d, name) in self.files
            ),
            None,
        )

    def read_text(
        self,
        path,
    ):
        resolved = self.resolve(path)
        if resolved not in self.files:
            raise HeatmapError(
                "cannot read %s: no such file" % path,
            )
        return self.files[resolved]

    def write_text(
        self,
        path,
        text,
    ):
        resolved = self.resolve(path)
        self.make_dirs(posixpath.dirname(resolved))
        self.files[resolved] = text

    def append_text(
        self,
        path,
        text,
    ):
        resolved = self.resolve(path)
        if posixpath.dirname(resolved) not in self.dirs:
            raise FileNotFoundError(
                path,
            )
        self.files[resolved] = self.files.get(resolved, "") + text

    def same_content(
        self,
        first_path,
        second_path,
    ):
        return self.read_text(first_path) == self.read_text(second_path)

    def make_dirs(
        self,
        path,
    ):
        path = self.normalize(path)
        while path not in self.dirs:
            self.dirs.add(path)
            path = posixpath.dirname(path)

    def copy_file(
        self,
        src,
        dst,
    ):
        self.write_text(dst, self.read_text(src))

    def copy_tree(
        self,
        src,
        dst,
    ):
        src, dst = self.resolve(src), self.normalize(dst)
        if self.lexists(dst):
            raise FileExistsError(
                dst,
            )
        self.make_dirs(dst)
        for d in self.paths_under(self.dirs, src):
            self.make_dirs(dst + d[len(src) :])
        for store in (self.files, self.links):
            store.update({dst + p[len(src) :]: v for p, v in list(store.items()) if p.startswith(src + "/")})

    def remove(
        self,
        path,
    ):
        path = self.normalize(path)
        if path in self.links:
            del self.links[path]
        elif path in self.files:
            del self.files[path]
        else:
            raise FileNotFoundError(
                path,
            )

    def remove_tree(
        self,
        path,
    ):
        path = self.normalize(path)
        if path not in self.dirs:
            raise FileNotFoundError(
                path,
            )
        inside = (
            set(self.paths_under(self.files, path))
            | set(self.paths_under(self.links, path))
            | set(self.paths_under(self.dirs, path))
        )
        self.files = {p: t for p, t in self.files.items() if p not in inside}
        self.links = {p: t for p, t in self.links.items() if p not in inside}
        self.dirs -= inside | {path}


class MemoryGit(Git):
    """A repository in memory: a linear history of whole-tree commits on `branch`, plus any `stage`d path."""

    def __init__(
        self,
        root="/repo",
        name="demo",
        branch="main",
    ):
        self.root, self.name, self._branch, self.commits, self.staged = root, name, branch, [], set()
        self.url = ""

    @staticmethod
    def blob_id(
        text,
    ):
        """The id git gives a file's content (`git hash-object`)."""
        data = text.encode("utf-8", "surrogateescape")
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()

    def commit(
        self,
        subject,
        files=None,
        when=None,
        author="dev",
        remove=(),
    ):
        """Commit the last tree with `files` written and `remove` deleted, at `when` (default now); return the sha."""
        tree = dict(self.commits[-1]["tree"]) if self.commits else {}
        tree.update(files or {})
        for path in remove:
            tree.pop(path, None)
        if isinstance(when, str):
            when = dt.datetime.fromisoformat(when)
            when = when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)
        ts = int((when or dt.datetime.now(dt.timezone.utc)).timestamp())
        sha = hashlib.sha1(("%d\0%s\0%d" % (len(self.commits), subject, ts)).encode()).hexdigest()
        self.commits.append(
            {
                "sha": sha,
                "parent": self.commits[-1]["sha"] if self.commits else None,
                "author": author,
                "ts": ts,
                "subject": subject,
                "tree": tree,
            }
        )
        return sha

    def stage(
        self,
        path,
    ):
        """Track `path` without committing it (as `git add` does)."""
        self.staged.add(path)

    def find_commit(
        self,
        rev,
    ):
        if self.commits and rev in ("HEAD", self._branch):
            return self.commits[-1]
        found = [c for c in self.commits if len(rev) >= 4 and c["sha"].startswith(rev)]
        if len(found) != 1:
            raise HeatmapError(
                "git rev-parse failed: unknown revision %s" % rev,
            )
        return found[0]

    def toplevel(
        self,
    ):
        return self.root

    def is_shallow(
        self,
    ):
        return False  # a memory repository holds its whole history

    def rev_parse(
        self,
        rev,
        short=False,
    ):
        sha = self.find_commit(rev)["sha"]
        return sha[:7] if short else sha

    def branch(
        self,
    ):
        return self._branch

    def repo_name(
        self,
    ):
        return self.name

    def origin(
        self,
    ):
        return self.url

    def clone(
        self,
        url,
        history=False,
    ):
        """Take `url` as the origin; the commits already held stand for what the clone fetched."""
        self.url = url

    def ls_files(
        self,
    ):
        return sorted(set(self.commits[-1]["tree"] if self.commits else ()) | self.staged)

    def ls_tree(
        self,
        rev,
    ):
        return [
            (path, self.blob_id(text), len(text.encode()))
            for path, text in sorted(self.find_commit(rev)["tree"].items())
        ]

    def read_blobs(
        self,
        blob_ids,
    ):
        known = {self.blob_id(text): text for c in self.commits for text in c["tree"].values()}
        return {b: known[b] for b in blob_ids if b in known}


class MemoryLanguage(SourceLanguage):
    """Python read with `ast`: a `_pb2.py` file is its only generated code, imports resolve by exact dotted name."""

    BRANCHES = (ast.If, ast.For, ast.While, ast.AsyncFor, ast.ExceptHandler, ast.IfExp)
    # Two kinds of write call: SQL that writes and a commit, and an AWS client's object writes where boto3 is used.
    WRITES = (
        ("db_write", re.compile(r"\bINSERT\s+INTO\b|\.commit\(\)", re.I), None),
        ("aws_write", re.compile(r"\.(put_object|delete_object)\("), re.compile(r"boto3")),
    )
    FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)

    def language(
        self,
    ):
        return Language.PYTHON

    def is_source(
        self,
        path,
    ):
        return path.endswith(".py") and not path.endswith("_pb2.py")

    def generated(
        self,
        text,
    ):
        return False

    def effects(
        self,
        text,
    ):
        return write_calls(text, self.WRITES)

    def loc(
        self,
        text,
    ):
        return sum(1 for line in text.splitlines() if line.strip() and not line.strip().startswith("#"))

    def test_loc(
        self,
        text,
    ):
        return 0

    def has_code(
        self,
        text,
    ):
        try:
            body = ast.parse(text).body
        except SyntaxError:
            return True
        return any(not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)) for node in body)

    def stats(
        self,
        text,
    ):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return None
        stats = SourceStats()
        for node in ast.walk(tree):
            if isinstance(node, self.FUNCTIONS):
                branches = [sub for sub in ast.walk(node) if isinstance(sub, self.BRANCHES)]
                operands = sum(len(sub.values) - 1 for sub in ast.walk(node) if isinstance(sub, ast.BoolOp))
                stats.functions.append(
                    FunctionStat(
                        name=node.name,
                        line=node.lineno,
                        lines=(node.end_lineno or node.lineno) - node.lineno + 1,
                        complexity=1 + len(branches) + operands,
                    ),
                )
                arguments = [a for a in node.args.args + node.args.kwonlyargs if a.arg not in ("self", "cls")]
                stats.typed += int(node.returns is not None and all(a.annotation for a in arguments))
            elif (
                isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute) and node.value.attr == "mark"
            ):
                stats.marks |= {node.attr}
            elif isinstance(node, ast.ExceptHandler):
                stats.broad += int(node.type is None or getattr(node.type, "id", "") in ("Exception", "BaseException"))
                stats.swallow += int(all(isinstance(body, (ast.Pass, ast.Continue)) for body in node.body))
        stats.functions.sort(key=lambda function: function.line)
        return stats

    def definitions(
        self,
        node,
        prefix,
    ):
        found = []
        for child in ast.iter_child_nodes(node):
            if isinstance(child, self.FUNCTIONS):
                found.append(prefix + child.name)
            if isinstance(child, (*self.FUNCTIONS, ast.ClassDef)):
                found += self.definitions(child, prefix + child.name + ".")
            else:
                found += self.definitions(child, prefix)
        return found

    def syntax(
        self,
        text,
    ):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return FileSyntax()
        imports, refs = [], set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports += [(alias.name, 0, ()) for alias in node.names]
                refs.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                names = tuple(alias.name for alias in node.names)
                imports.append((node.module or "", node.level, names))
                refs.update(alias.asname or alias.name for alias in node.names)
            elif isinstance(node, ast.Name):
                refs.add(node.id)
            elif isinstance(node, ast.Attribute):
                refs.add(node.attr)
        defs = tuple(self.definitions(tree, ""))
        return FileSyntax(
            defs=defs,
            imports=tuple(imports),
            refs=frozenset(refs),
            calls=self.calls(tree, defs),
        )

    def bodies(
        self,
        node,
        prefix,
    ):
        """[(qualified name, node)] of each function under `node`, named as `definitions` names it."""
        found = []
        for child in ast.iter_child_nodes(node):
            if isinstance(child, self.FUNCTIONS):
                found.append((prefix + child.name, child))
            nested = prefix + child.name + "." if isinstance(child, (*self.FUNCTIONS, ast.ClassDef)) else prefix
            found += self.bodies(child, nested)
        return found

    def calls(
        self,
        tree,
        defs,
    ):
        """{each function's qualified name: the file's other functions its body names}."""
        found = {}
        for qual, body in self.bodies(tree, ""):
            used = {node.id for node in ast.walk(body) if isinstance(node, ast.Name)}
            used |= {node.attr for node in ast.walk(body) if isinstance(node, ast.Attribute)}
            called = frozenset(other for other in defs if other != qual and other.split(".")[-1] in used)
            if called:
                found[qual] = found.get(qual, frozenset()) | called
        return found

    def reached(
        self,
        importer,
        imported,
        dotted,
    ):
        """The files of `dotted` that importing `imported` from `importer` reaches."""
        module, level, names = imported
        package = importer.split("/")[:-1]
        base = ".".join([*package[: len(package) - level + 1], module] if level else [module]).strip(".")
        hits = {dotted.get(base + "." + name if base else name) for name in names} - {None}
        return hits if hits else {dotted[base]} if base in dotted else set()

    def links(
        self,
        syntax,
    ):
        dotted = {path[:-3].removesuffix("/__init__").replace("/", "."): path for path in syntax}
        out = {}
        for path, file_syntax in syntax.items():
            reached = set().union(*(self.reached(path, imported, dotted) for imported in file_syntax.imports))
            if reached - {path}:
                out[path] = reached - {path}
        return out

    def reexports(
        self,
        path,
    ):
        return path.endswith(("__init__.py", "__main__.py"))
