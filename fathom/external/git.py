"""The git CLI: every git command fathom runs, as the use cases' Git interface: the sources of a working tree or of
any revision, and the ids git gives files' contents. Paths are passed raw (NUL-delimited output, literal pathspecs), so any
filename survives; nothing in the repository is executed."""

import hashlib
import re
import subprocess

from fathom.domain.errors import HeatmapError
from fathom.use_cases.interfaces import Git


def run_git(
    root: str,
    *args: str,
    check: bool = True,
) -> str:
    """The output of `git <args>` in the repository at `root`; HeatmapError when it fails and `check` is on."""
    completed = subprocess.run(
        ["git", "-c", "core.quotePath=false", "-C", root, *args],
        capture_output=True,
        text=True,
        errors="surrogateescape",
    )
    if check and completed.returncode != 0:
        raise HeatmapError(
            "git %s failed: %s" % (" ".join(args[:3]), completed.stderr.strip()[-300:]),
        )
    return completed.stdout


class GitGateway(Git):
    def __init__(
        self,
        root: str,
    ) -> None:
        self.root = root

    def toplevel(
        self,
    ) -> str:
        return run_git(self.root, "rev-parse", "--show-toplevel").strip()

    def is_shallow(
        self,
    ) -> bool:
        return run_git(self.root, "rev-parse", "--is-shallow-repository").strip() == "true"

    def rev_parse(
        self,
        rev: str,
        short: bool = False,
    ) -> str:
        return run_git(self.root, "rev-parse", *(["--short"] if short else []), "--verify", rev + "^{commit}").strip()

    def branch(
        self,
    ) -> str:
        name = run_git(self.root, "rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
        return name if name and name != "HEAD" else ""

    def repo_name(
        self,
    ) -> str:
        url = run_git(self.root, "config", "--get", "remote.origin.url", check=False).strip()
        name = re.sub(r"\.git$", "", url.rstrip("/")).split("/")[-1].split(":")[-1] if url else ""
        return name or self.toplevel().rstrip("/").rsplit("/", 1)[-1]

    def ls_files(
        self,
    ) -> list[str]:
        return [p for p in run_git(self.root, "ls-files", "-z").split("\0") if p]

    def ls_tree(
        self,
        rev: str,
    ) -> list[tuple[str, str, int]]:
        """[(path, blob id, size)] of the files at `rev`."""
        out = []
        for entry in run_git(self.root, "ls-tree", "-r", "-z", "--long", rev).split("\0"):
            if not entry:
                continue
            meta, _, path = entry.partition("\t")
            mode, kind, blob, size = meta.split()
            if kind == "blob" and size.isdigit():
                out.append((path, blob, int(size)))
        return out

    def read_blobs(
        self,
        blob_ids: list[str],
    ) -> dict[str, str]:
        """{blob id: text} for the given blobs, read through one `git cat-file --batch` process."""
        ids = list(dict.fromkeys(blob_ids))
        if not ids:
            return {}
        p = subprocess.run(
            ["git", "-C", self.root, "cat-file", "--batch"], input="\n".join(ids).encode() + b"\n", capture_output=True
        )
        if p.returncode != 0:
            raise HeatmapError(
                "git cat-file failed: %s" % p.stderr.decode(errors="replace")[-300:],
            )
        out, data, pos = {}, p.stdout, 0
        for _ in ids:
            nl = data.index(b"\n", pos)
            header = data[pos:nl].decode().split()
            pos = nl + 1
            if len(header) < 3 or header[1] == "missing":
                continue
            size = int(header[2])
            out[header[0]] = data[pos : pos + size].decode("utf-8", "ignore")
            pos += size + 1
        return out

    def blob_id(
        self,
        text: str,
    ) -> str:
        data = text.encode("utf-8", "surrogateescape")
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
