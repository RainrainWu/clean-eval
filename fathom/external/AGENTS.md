# fathom/external

The only code that touches anything outside the process.

**Gateways:** one public `*Gateway` class per external dependency, which holds everything about it, so the use cases
know none of it.
- **Modules:**
  - `git.py`: the git CLI, and the ids git gives contents;
  - `github_actions.py`: the runner's step outputs and job summary;
  - `claude_code.py`: the CI agent: the claude CLI, run sandboxed, its npm install, its prompt and the skills it
    follows, and the job's OIDC token for keyless sign-in;
  - `cobertura.py`: the coverage report, Cobertura XML or, through `coverprofile.py`, a Go coverprofile;
  - `languages.py`: source code, read as text through its language's profile: lines, functions, test code, and how
    imports resolve by path;
  - `language_profiles.py` (no gateway): each language's profile, the regexes `languages.py` reads it with; a new
    language is a new profile;
  - `filesystem.py`;
  - `environment.py`: environment variables, what a secret looks like in them and in text (secret-looking names,
    well-known credential formats), and the clock.
- **One interface each.** A gateway implements exactly one interface from `fathom/use_cases/interfaces.py` and
  exposes nothing beyond it. `SourceLanguage`'s gateway is built once per language profile.
- **Failures** map to the domain's errors, a `HeatmapError`.
- **What a gateway reads** is validated into domain models.

**Drivers:** only they use the console (`print`, `sys.stdin`/`stdout`/`exit`).
- `cli.py` is the command line, built on click, and the entry point of every utility: the user commands, and the
  CI commands (`action`, which action.yml runs, and `guard`, the agent's hook). It is also the
  composition root: it builds the gateways and presenters it hands to the use cases, and `action` builds the run's
  `Settings` (`fathom/settings.py`) from the environment. A CI run's log (`RunLog`) is its console.
  - A new utility is a new click command of the `fathom` group, with its options declared on it.
  - A command that fails with a status calls `context.exit(<status>)`. A `HeatmapError` it raises reads
    `fathom: <message>` with status 1, never a traceback.
- `agent_guard.py` is the CI agent's PreToolUse hook: an allowlist that fails closed.

**What `ExternalDependenciesStayInTheirGateways` enforces** (in `tests/test_architecture.py`)
- Only a gateway module imports modules that reach outside (`subprocess`, `os`, `shutil`, `pathlib`, ...),
  and only those its entry in `GATEWAYS` allows.
- A gateway module holds exactly the gateway classes its `GATEWAYS` entry lists.
- `open()` appears only in `filesystem.py`, and clock reads and `os.environ` only in `environment.py`.
- `Settings` reads the environment too, through pydantic-settings, which only `fathom/settings.py` imports; only
  the drivers build a `Settings` (`TestTheSettings`).

**To add an external dependency**
1. Define its interface in `use_cases/interfaces.py`.
2. Write `<dependency>.py` here, with one `*Gateway(<Interface>)` class.
3. Register the module's imports and gateway classes in `GATEWAYS`, and the pair in `IMPLEMENTATIONS`
   (`tests/test_architecture.py`).
4. Build it in `cli.py`, the composition root.

**Safety rules** (the CI agent's trust model, `AGENTS.md`)
- Git takes paths literally (`--literal-pathspecs`, NUL-delimited output).
- Pair any change to `agent_guard.py` with a test in `tests/external/test_agent_guard.py`.

**Tests** go in `tests/external/test_<module>.py`; their fixtures are in `tests/external/conftest.py`.
- The git and file-system gateways run against real throwaway repositories and folders, in contract tests that the
  in-memory fakes pass too.
- The Claude Code gateway gets MagicMocks of `subprocess.Popen`, `subprocess.run` and `urlopen` (`claude_runs`,
  `npm_installs`, `oidc_tokens`).
- The guard resolves real paths; the command line runs in a subprocess (`run_cli`).

<!-- fathom:agents:start -->
The gateways to git, GitHub Actions, Claude Code, coverage reports, source languages, files, the environment and the clock, plus the click command line that wires them and the CI agent's guard hook.

| Module | Risk | What drives it |
|---|---|---|
| [`coverprofile.py`](../../docs/atlas/fathom/external/coverprofile.py.md) | 🟠 High 61 | `untested`, `core-dependency` |
| [`cli.py`](../../docs/atlas/fathom/external/cli.py.md) | 🟠 High 53 | `untested`, `core-dependency`, `large-module` |
| [`agent_guard.py`](../../docs/atlas/fathom/external/agent_guard.py.md) | 🟡 Moderate 36 | `business-keyword`, `core-dependency`, `untested` |
| [`filesystem.py`](../../docs/atlas/fathom/external/filesystem.py.md) | 🟡 Moderate 35 | `untested`, `single-scale-tests`, `core-dependency` |
| [`cobertura.py`](../../docs/atlas/fathom/external/cobertura.py.md) | 🟡 Moderate 33 | `untested`, `core-dependency`, `single-scale-tests` |
| [`claude_code.py`](../../docs/atlas/fathom/external/claude_code.py.md) | 🟡 Moderate 31 | `untested`, `core-dependency`, `single-scale-tests` |
| [`languages.py`](../../docs/atlas/fathom/external/languages.py.md) | 🟡 Moderate 27 | `untested`, `single-scale-tests`, `core-dependency` |
| [`environment.py`](../../docs/atlas/fathom/external/environment.py.md) | 🟢 Low 24 | `untested`, `core-dependency`, `single-scale-tests` |
| [`language_profiles.py`](../../docs/atlas/fathom/external/language_profiles.py.md) | 🟢 Low 20 | `core-dependency`, `large-module` |
| [`github_actions.py`](../../docs/atlas/fathom/external/github_actions.py.md) | 🟢 Low 16 | `untested`, `single-scale-tests`, `core-dependency` |
| [`git.py`](../../docs/atlas/fathom/external/git.py.md) | 🟢 Low 15 | `untested`, `single-scale-tests`, `core-dependency` |
| [`__init__.py`](../../docs/atlas/fathom/external/__init__.py.md) | 🟢 Low 10 |  |
<!-- fathom:agents:end -->
