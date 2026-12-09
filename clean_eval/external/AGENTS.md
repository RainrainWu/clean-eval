# clean_eval/external

The only code that touches anything outside the process.

**Gateways:** one public `*Gateway` class per external dependency, which holds everything about it, so the use cases
know none of it.
- **Modules:**
  - `git.py`: the git CLI, unified diffs read into `FileDiff`s, and the ids git gives contents;
  - `github.py`: the gh CLI and GitHub's ways: its JSON's field names, review events and states, the side of the diff
    comments go on, what to retry with when it refuses a review, a PR's head ref, the subjects of its merge and squash
    commits, and its app logins;
  - `github_actions.py`: the runner's step outputs and job summary;
  - `claude_code.py`: the CI agent: the claude CLI, run sandboxed, its npm install, its prompt and the skills it
    follows, and the job's OIDC token for keyless sign-in;
  - `cobertura.py`: the coverage report, Cobertura XML or, through `coverprofile.py`, a Go coverprofile;
  - `python_language.py`: Python source, read with `ast`, and how its imports resolve;
  - `go_language.py`: Go source, read with tree-sitter, how its imports resolve through go.mod, and generated files;
  - `rust_language.py`: Rust source, read with tree-sitter, its test code, and how its `use` paths resolve through
    Cargo.toml and the `mod` tree;
  - `syntax_tree.py` (no gateway): what the tree-sitter languages share;
  - `filesystem.py`;
  - `environment.py`: environment variables, what a secret looks like in them and in text (secret-looking names,
    well-known credential formats), and the clock.
- **One interface each.** A gateway implements exactly one interface from `clean_eval/use_cases/interfaces.py` and
  exposes nothing beyond it. An interface can have several gateways: `SourceLanguage` has one per language.
- **Failures** map to the domain's errors: `HeatmapError`, or `RemoteError` with `kind` `not_found` or `error`.
- **What a gateway reads** is validated into domain models.

**Drivers:** only they use the console (`print`, `sys.stdin`/`stdout`/`exit`).
- `cli.py` is the command line, built on click, and the entry point of every utility: the user commands, and the
  CI commands (`action`, which action.yml runs, and `prepare`, `finalize`, `post`, `redact`, `guard`). It is also the
  composition root: it builds the gateways and presenters it hands to the use cases, and `action` builds the run's
  `Settings` (`clean_eval/settings.py`) from the environment. A CI run's log (`RunLog`) is its console.
  - A new utility is a new click command of the `clean_eval` group, with its options declared on it.
  - A command that fails with a status calls `context.exit(<status>)`. A `HeatmapError` it raises reads
    `clean_eval: <message>` with status 1, never a traceback.
- `agent_guard.py` is the CI agent's PreToolUse hook: an allowlist that fails closed.

**What `ExternalDependenciesStayInTheirGateways` enforces** (in `tests/test_architecture.py`)
- Only a gateway module imports modules that reach outside (`subprocess`, `os`, `shutil`, `pathlib`, ...),
  and only those its entry in `GATEWAYS` allows.
- A gateway module holds exactly the gateway classes its `GATEWAYS` entry lists.
- `open()` appears only in `filesystem.py`, and clock reads and `os.environ` only in `environment.py`.
- `Settings` reads the environment too, through pydantic-settings, which only `clean_eval/settings.py` imports; only
  the drivers build a `Settings` (`TestTheSettings`).

**To add an external dependency**
1. Define its interface in `use_cases/interfaces.py`.
2. Write `<dependency>.py` here, with one `*Gateway(<Interface>)` class.
3. Register the module's imports and gateway classes in `GATEWAYS`, and the pair in `IMPLEMENTATIONS`
   (`tests/test_architecture.py`).
4. Build it in `cli.py`, the composition root.

**Safety rules** (the CI agent's trust model, `AGENTS.md`)
- Git takes paths literally (`--literal-pathspecs`, NUL-delimited output).
- Code-host values are validated before use; a head commit must be an object id before it reaches git.
- Pair any change to `agent_guard.py` with a test in `tests/external/test_agent_guard.py`.

**Tests** go in `tests/external/test_<module>.py`; their fixtures are in `tests/external/conftest.py`.
- The git and file-system gateways run against real throwaway repositories and folders, in contract tests that the
  in-memory fakes pass too.
- The `gh` gateway gets a MagicMock of `subprocess.run` (the `gh` fixture). The Claude Code gateway gets them of
  `subprocess.Popen`, `subprocess.run` and `urlopen` (`claude_runs`, `npm_installs`, `oidc_tokens`).
- The guard resolves real paths; the command line gets its code host as a mock (the `host` fixture).
