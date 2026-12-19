# fathom/external

The only code that touches anything outside the process.

## Gateways

One public `*Gateway` class per external dependency, holding all there is to know about it.

| Module | Gateway to |
|---|---|
| `git.py` | the git CLI, and the ids git gives contents |
| `github_actions.py` | the runner's step outputs and job summary |
| `claude_code.py` | the CI agent: the sandboxed claude CLI, its npm install, prompt and skills, and the OIDC token for keyless sign-in |
| `cobertura.py` | a coverage report: Cobertura XML, or a Go coverprofile through `coverprofile.py` |
| `languages.py` | source code as text, through its language's profile: lines, functions, test code, imports by path |
| `language_profiles.py` | (no gateway) each language's regexes; a new language is a new profile |
| `filesystem.py` | files |
| `templates.py` | the template files in `templates/`, filled with `string.Template` from a view |
| `environment.py` | environment variables, what a secret looks like, and the clock |

- **One interface each,** from `fathom/use_cases/interfaces.py`, and nothing public beyond it. `SourceLanguage`'s
  gateway is built once per language profile.
- **What a gateway reads** is validated into domain models; **failures** become a `HeatmapError`.

## Drivers

Only they use the console (`print`, `sys.stdin`/`stdout`/`exit`).

- **`cli.py`:** the click command line, the entry point of every utility and the composition root. It builds the
  gateways, presenters and, for `action`, the `Settings`. A CI run's `RunLog` is its console.
  - A new utility is a new command of the `fathom` group, with its options on it.
  - A failing command calls `context.exit(<status>)`; a `HeatmapError` prints `fathom: <message>` with status 1,
    never a traceback.
- **`agent_guard.py`:** the CI agent's PreToolUse hook, an allowlist that fails closed.

## Rules

`ExternalDependenciesStayInTheirGateways` (`tests/test_architecture.py`) checks them.

- **Only a gateway module imports** what reaches outside (`subprocess`, `os`, `shutil`, `pathlib`, ...), and only
  what its `GATEWAYS` entry allows; it holds exactly the gateway classes listed there.
- **`open()`** only in `filesystem.py`; **clock reads and `os.environ`** only in `environment.py`; **pydantic-settings**
  only in `fathom/settings.py`, built only by the drivers (`TestTheSettings`).
- **Git paths stay raw:** NUL-delimited output and `core.quotePath=false`; no call takes a path as a pathspec.
- **Pair any change to `agent_guard.py`** with a test in `tests/external/test_agent_guard.py`.

## Extending: a new external dependency

1. Define its interface in `use_cases/interfaces.py`.
2. Write `<dependency>.py` here with one `*Gateway(<Interface>)` class.
3. Register its imports and class in `GATEWAYS`, and the pair in `IMPLEMENTATIONS` (`tests/test_architecture.py`).
4. Build it in `cli.py`.

## Tests

`tests/external/test_<module>.py`, with fixtures in `tests/external/conftest.py`.
- Git and the file system: real throwaway repositories and folders, in contract tests the in-memory fakes pass too.
- Claude Code: MagicMocks of `subprocess.Popen`, `subprocess.run` and `urlopen` (`claude_runs`, `npm_installs`,
  `oidc_tokens`).
- The guard resolves real paths; the command line runs in a subprocess (`run_cli`) or in-process (`cli_runner`).
