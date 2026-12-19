# fathom/use_cases

Business logic only: it knows no external tool, and receives what git, GitHub Actions, Claude Code or a coverage
report say as domain models. `UseCasesHoldInterfacesAndFunctions` (`tests/test_architecture.py`) checks its shape.

| Module | Holds |
|---|---|
| `interfaces.py` | the abstract classes of every external utility; each method's docstring is its contract |
| `heatmap.py` | the feature: rate, level, summarize and publish the heat map, the atlas and the AGENTS.md risk maps; the CI run (`run_heatmap_action`) |
| `store.py` | the files of a run |
| `ci.py` | what every CI run shares: its folders, the agent's run and redacted transcript, the report to its `Runner` |
| `rules/` | pure functions over domain models, no interfaces: `heatmap.py`, `labels.py`, `atlas.py`, `agents.py`, `run.py`, `analysis.py` |

**Interfaces and who implements them:**
- `fathom/external/` gateways: `Git`, `FileSystem`, `CoverageReport`, `SourceLanguage`, `Agent`, `Environment`,
  `Clock`, `Runner`, `Renderer`.
- `fathom/adaptor/` presenters: `DiagramPresenter`, `ReportPresenter`, `AtlasPresenter`.
- `fathom/external/cli.py`: `RunLog`, a CI run's log.

## Rules

- **Module-level functions, no classes** (outside `interfaces.py`).
- **A use case takes implementations of the interfaces** as parameters (`rate_working_tree(git, fs, languages,
  coverage, clock, policy)`), calls only their abstract methods, and never builds a gateway or names a language.
- **Imports:** the domain, this layer, the stdlib modules in `PURE_IMPORTS`, pydantic and `fathom.settings`. A use
  case takes `Settings` as a parameter and never builds one.
- **No I/O, no clock reads;** today comes from a `Clock`. From `sys`, only `sys.stdlib_module_names`.
- **`rules/agents.py`** decides the only module paths a risk map may render, since agents read AGENTS.md as
  instructions.

## Extending: something new from the outside world

1. Declare an abstract method in `interfaces.py`, in domain terms: a neutral model in and out (`StepOutputs`, never
   the runner's file format).
2. Implement it in the gateway or presenter, which exposes nothing beyond its interface.
3. Give it a stand-in: a mock fixture in `tests/use_cases/conftest.py`, and for `Git`, `FileSystem` or
   `SourceLanguage` the same behaviour in `MemoryGit`, `MemoryFileSystem` or `MemoryLanguage`.
4. For those three, add a contract check in `tests/external/test_git.py`, `test_filesystem.py` or `test_languages.py`.

## Tests

`tests/use_cases/test_<module>.py` and `tests/use_cases/rules/test_<module>.py`, with the MagicMock fixtures of
`tests/use_cases/conftest.py`, never real git or files.
