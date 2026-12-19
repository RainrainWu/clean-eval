# tests

pytest, laid out like the package and held to the same dependency rule. `tests/test_architecture.py` checks the
layout and imports (`TestsMirrorThePackage`), the shape below (`TestsFollowTheConventions`) and the code style of the
root `AGENTS.md` (`TestCodeStyle`).

```bash
uv run pytest                                   # everything, ~20 s, no network (a fake claude)
uv run pytest -m "not e2e"                      # without the subprocess end-to-end tests, ~5 s
uv run pytest tests/use_cases/test_heatmap.py   # one module; ::TestClass::test_x for one test, -k to filter
```

## Layout

- **`tests/<layer>/.../test_<module>.py`** tests `fathom/<layer>/.../<module>.py`, and imports only that layer and
  the inner ones, so use-case tests run on mocks, never real git or files.
- **Every test folder has an `__init__.py`:** test modules share names across layers, and tests import `tests.*`.
- **Top-level tests** span the layers: `test_architecture.py`, `test_action.py` (the action's command end to end,
  with a fake `claude`), `test_settings.py` (`Settings` and its match with `action.yml`), `test_release.py`.
- **Fakes and gateways agree:** the contract checks in `tests/external/test_git.py`, `test_filesystem.py` and
  `test_languages.py` run on both the in-memory fake and the gateway. Extend them when either changes.

| Support module | Holds (classes and constants only, no functions) |
|---|---|
| `tests/helpers.py` | `Repo`, `FakeBin`, `Dates`, `Contents`, `CommandLine` (no package imports) |
| `tests/external/fakes.py` | `ClaudeProcess`, `TokenEndpoint` |
| `tests/use_cases/fakes.py` | `MemoryFileSystem`, `MemoryGit`, `MemoryLanguage` |
| `tests/architecture.py` | `Codebase`, the code as `test_architecture.py` reads it |
| `tests/action.py` | `Action`, which runs the action's command |

## Fixtures

| conftest.py | Fixtures |
|---|---|
| `tests/` | The machine: `repo`, `fake_bin`, the autouse `hermetic_git`. A run's environment: `environ` (its variables), `settings_environment` (this process's environment made exactly that, for the test) and `settings` (the `Settings` read from it). Domain models: `today`, `policy`, `facts`, `source_files`, `ratings`, `rating`, `heatmap`, `judgement`, and the atlas's `atlas_ratings`; the presenters' `mixed_ratings`. A CI run's `agent_task`. The top-level tests: `codebase`; the action's `workspace`, `action`, `action_run` and the fake `claude`'s `claude_plan`; the release check's `released`, `release_check`. Static assets: the settings tests' runs (`anthropic_api_key`, `atlas_run`, `action_yml`); the fake `github_token`; the architecture's rule tables (`architecture`) and planted sources (`planted_*`); the action's workspaces (`*_workspace`) and the fake `claude`'s `levels_plan`; the release check's steps (`annotated_pre_release`, `forgotten_bump`, ...); the source files every layer reads (`typed_and_loose_functions`, `todo_file`, `package_repository`, `package_repository_files`). |
| `tests/domain/` | Raw field dicts of a valid example per model (`scores`), which a test validates itself, so a refused input fails inside `pytest.raises`. Static assets: `default_policy`, `untidy_judgement`, `hostile_summaries`. |
| `tests/adaptor/` | `renderer`, a Renderer mock that records the views it is handed. |
| `tests/use_cases/` | The interfaces as MagicMocks (`fs`, `git`, `language`, `clock`, `env`, `coverage`, `agent`, `runner`, `run_log`, `diagram_presenter`, `report_presenter`, `atlas_presenter`) and the data they answer from (`files`, `links`, `history`, `shas`; `env` answers from `environ`, every value a secret; `coverage` from its param); `graph`, `rating_cache`, `demo_sources`. Static assets: a CI run's `run_folders`, `files_before_a_run` and `run_environment`; the atlas's folder and the cards an earlier run left (`atlas_folder`, `stale_atlas_files`); the AGENTS.md files an earlier run touched (`agents_md_files`) and a judgement's folder summaries (`folder_summaries`); each module's sources, histories and stored files (`core_source`, `core_history`, `core_line_rates`, `policy_file`, ...). |
| `tests/use_cases/rules/` | The rules' inputs as models: `aspect_scores`. Static assets: modules' `facts` overrides (`every_label_facts`, `untested_facts`); the rules' inputs as text and models (`readme_block`, the `Secrets` a text is cleaned of (`nested_secrets`, `framed_secrets`), `three_files_graph`, a tree three folders deep (`deep_ratings`), fathom's AGENTS.md sections (`agents_sections`), ...). |
| `tests/external/` | The real gateways and repositories of the contract tests (`git`, `fs`, `python_language`, `repo`, `history`, `files`); the mocked CLIs of the Claude Code gateway (`claude_runs`, `npm_installs`) and `oidc_tokens`, GitHub's token endpoint; the guard's `sandbox`, `stdin`, `guard_env`; the command line's `run_cli` (a subprocess) and `cli_runner` (click, in-process); the template files' `renderer`. Static assets: the Claude Code gateway's environments (`agent_variables`, `federated_job`, ...) and `skills_folder`, a runner's tokens (`github_app_token`, `github_app_token_basic`), the git gateway's histories (`*_history`), coverage reports (`coverage_report`, ...), Python source to read (`flat_package`, `nested_definitions`, `aws_clients`, `background_jobs`), a function calling a helper in each language (`python_helper_calls`, `go_helper_calls`, `rust_helper_calls`), Go source, repositories and profiles (`go_signals`, `go_shop`, `go_workspace`, ...), Rust's (`rust_signals`, `rust_workspace`, `rust_nested_modules`, `llvm_cov_report`), a repository in all three (`polyglot_history`), and the ratings from before languages (`billing_ratings`, `billing_first_ratings`). |

## Writing tests

### A test module

- **Holds only** a docstring, imports, `Test*` classes, and `pytestmark` if needed: no module-level constant, helper,
  fixture or test.
- **One class per unit or behaviour** (`TestPolicyAt`), with a docstring. It holds only `test_*` methods.
- **Plain `assert` and `pytest.raises`.** From unittest, only `unittest.mock`.
- **A table of cases is `@pytest.mark.parametrize`,** with readable `ids`.
- **Subprocess end-to-end tests are marked `e2e`** (`pytestmark = pytest.mark.e2e`).
- **Files** are read and written with pathlib.

### Fixtures

- **Static assets are fixtures** in the `conftest.py` at the level of their tests, with a docstring: an environment,
  files, a history, a payload, a model, an expected structure. A case's own scalars, `ids` and small one-off literals
  stay inline.
- **Name them in a decorator** with pytest-lazy-fixtures: `lf("federated_job")`, or a variant with
  `lfc(lambda job: {**job, "ANTHROPIC_ORGANIZATION_ID": None}, lf("federated_job"))`.
- **Put a fixture as low as its users allow;** move it up when another folder needs it.
- **Customise through `request.param`:** the fixture reads `getattr(request, "param", <default>)`, and a test sets it
  with `@pytest.mark.parametrize("<fixture>", [<value>], indirect=True)` (`indirect=["history"]` mixes in plain params).
  pytest refuses a method that parametrizes a name its class already does: give that test its own class.
- **Data fixtures feed dependency fixtures:** `fs` from `files`, `git` and `shas` from `history`, `clock` from
  `today`, `heatmap` and `rating` from `ratings`.
- **Design for reuse:** a sensible default, one obvious param shape, a docstring that says both.
- **Variants in one test** come from the model's own API (`facts.model_copy(update={"tooling": True})`).
- **Expensive shared state** gets a wider `scope`, parametrized with `scope="class"` when its input varies by class.

### Mocks

- **Use cases get their dependencies injected** as the fixtures of `tests/use_cases/conftest.py`:
  - `fs` and `git` are `MagicMock(spec=<interface>, wraps=<in-memory fake>)`; `memory_fs` and `memory_git` are the
    fakes behind them, to check what was left behind.
  - `clock`, `env`, `agent`, `run_log` and the presenters are `create_autospec(<interface>, instance=True)`,
    configured through `request.param` as `configure_mock` keywords
    (`{"run.return_value": AgentRun(status=1, transcript="...")}`).
- **Assert on the calls** (`runner.add_summary.assert_called_once_with(...)`); make one fail with `side_effect`.
- **Gateways** mock what they call out to (`subprocess`, the environment) when the test is about their own logic.
  Git, the file system and the languages run on real repositories, folders and source text.
- **End to end** (`test_action.py`): the action's command runs in a subprocess with a fake `claude` (`fake_bin`), so
  the Claude Code gateway's sandbox is checked as a whole.

### Strictness and types

- **Warnings fail the suite;** markers must be registered in `pyproject.toml`.
- **ty checks the tests,** though their functions need no annotations. Narrow before use (`assert x is not None`,
  `isinstance`), and build a deliberately invalid model with `Model.model_validate({...})`.
