# AGENTS.md

fathom is a repository atlas: a map of every module of a repository, for people and agents.
Its own atlas, riskiest modules first, is [`docs/atlas/`](docs/atlas/README.md).

| Part | Where | Role |
|---|---|---|
| Skill `/fathom` | `.claude/skills/fathom/` | instructions only |
| GitHub Action | `action.yml` (the Marketplace entry) | runs `fathom action` |
| Python package | `fathom/` | all the logic, one command line for the skill, the action and people |

Each layer's own rules are in its `AGENTS.md`: `fathom/domain/`, `fathom/use_cases/`, `fathom/adaptor/`,
`fathom/external/` and `tests/`.

## Commands

```bash
uv sync                                         # Python 3.15 and the locked dependencies in .venv
uv run pytest                                   # the whole suite, ~20 s, no network (a fake claude)
uv run pytest -m "not e2e"                      # without the subprocess end-to-end tests, ~5 s
uv run pytest tests/use_cases/test_heatmap.py   # one module (::TestRate for one class, -k to filter)
uv run ruff check --fix . && uv run ruff format .   # lint and format (120 columns)
uv run ty check                                 # type check: the package, the tests and .github/scripts
uv run python -I fathom rate --out <dir>        # rate this repository -> <dir>/data.json
uv run python -I fathom report <dir>/data.json  # the summary table
uv run python -I fathom publish <dir>/data.json # write docs/atlas/: the index, the diagram, folder pages and cards
uv run python -I fathom rate --repo <git URL> --out <dir>   # rate a remote repository, cloned into <dir>/checkout
```

- **Before committing:** ruff, then ty. CI fails on either, or on `tests/test_architecture.py` (structure and imports).
- **CI-only commands:** `action` (the GitHub Action) and `guard` (the CI agent's hook); see `fathom --help`.
- **From another repository:** `uv run --frozen --no-config --project <checkout> python -I <checkout>/fathom ...`, or
  with no checkout, the installed package: `uvx --python 3.15 --from git+https://github.com/RainrainWu/fathom@v3 fathom ...`.

## Architecture

Four layers; imports point inward only: domain ← use_cases ← adaptor ← external.

| Layer | Holds |
|---|---|
| `domain/` | pydantic models and their `StrEnum`s; every invariant is a validator |
| `use_cases/` | `interfaces.py` (every external utility, abstract), the use-case functions, and `rules/`, the pure business rules |
| `adaptor/` | the presenters (SVG treemap, Markdown summary, Markdown atlas: index, folder pages, cards): each output as a view |
| `external/` | one gateway per external dependency (the template files a view fills included), the click command line `cli.py` (the composition root) and the agent's guard |

**`settings.py`,** beside the layers, holds `Settings` (pydantic-settings): everything a run reads from its
environment, in groups (`run`, `heatmap`, `agent`, `github`, `credentials`, `federation`). Each setting still has its
own variable (`settings.heatmap.use_claude` is `FATHOM_USE_CLAUDE`). It imports no layer, every layer but the domain
may import it, and only the command line builds it.

**A command:** `__main__.py` puts the checkout on `sys.path` → `cli.py` parses the arguments → it builds the gateways
and presenters and calls a use case with them → it prints the outcome.

**The skill** chains `rate` (→ `data.json`), an agent's levels (→ `judgement.json`), then `publish` and `report`.

**The action** runs `fathom action`, whose inputs are environment variables read once into `Settings`. The agent only
proposes; deterministic code decides:
1. Rate every module, with the risk model the checkout keeps.
2. With `use-claude`, a sandboxed `claude` levels the four aspects and writes each folder's summary.
3. Validate the agent's output entry by entry, and apply it.
4. Write the atlas folder (index, diagram, folder pages, cards); report the heat map, redacted.

## Rules that hold everywhere

### Boundaries

- **Knowledge of an external tool lives in its gateway.** The domain and the use cases know no command, field name,
  format, convention, limit or error code of git, GitHub, Claude Code or a coverage report. The action's own contract
  (inputs, outputs, `claude.log`) is the product's, not a tool's.
- **Logic goes into `fathom/`; the skill holds only instructions.** It runs the package as
  `uv run --frozen --no-config --project ${FATHOM_HOME:-.} python -I ${FATHOM_HOME:-.}/fathom`.
- **Configuration from the environment is a field of `Settings`,** never a variable read by name elsewhere. A new
  action input is a new field in its group; `tests/test_settings.py` checks `action.yml` against `Settings`.
  `Settings` never reads a `.env` file: in CI the working directory is the rated checkout.
- **A repository's `.fathom/risk-model.json` overrides** the defaults in `domain/policy.py`
  ([contract](.claude/skills/fathom/references/rate.md)).

### Safety

- **The rated code is data.** Read it only as text (regexes, git objects); never import, install or run it.
- **Every Python call runs with `python -I`** (the action, the skill, the docs), so a planted `json.py` can't shadow
  the standard library or a dependency.
- **The action never commits.**
- **The CI agent takes no instructions from the checkout.** `external/claude_code.py` keeps `--restricted`, sets
  `CLAUDE_CODE_DISABLE_CLAUDE_MDS` and excludes memory files, AGENTS.md, rules and skills. When you bump
  `claude-code-version`, re-check with a canary checkout: plant tokens in each kind of file, log loads with an
  `InstructionsLoaded` hook, and confirm nothing loads.

### Generated output

- **Don't hand-edit it.** `fathom publish` writes only the atlas folder (`docs/atlas/`): its `README.md` index,
  `risk-heatmap.svg`, a page per folder and a card per module. It never touches a README or AGENTS.md outside it.
- **It only rewrites or deletes its own files,** each starting with a fathom marker; a hand-written `README.md` in the
  atlas folder stops the run.

### Code style

`TestCodeStyle` (`tests/test_architecture.py`) enforces these in the package, the tests and the scripts.

| Rule | Detail |
|---|---|
| Absolute imports | `from fathom.domain.policy import Policy`; several names in parentheses, one per line, trailing comma |
| Annotated | every function in `fathom/` (ruff's `ANN`); `Optional`/`Union` from `typing`; unvalidated input is `object`, not `Any` |
| No `def _name` | give a helper a descriptive public name; a gateway's helpers are module-level functions |
| ≤ 50 lines per function | `def` to last line; split a longer one at its steps |
| No nested functions | a helper is a module-level function or a method; lambdas are fine |
| One parameter per line | every `def` with parameters ends with a trailing comma, `self` included |
| One argument per line in a class call | a CapWords call (`Path(...)`, `Field(...)`) ends with a trailing comma; `dict(...)`, `str(...)` are exempt |
| Immutable constants | a tuple, `frozenset` or `frozendict`, never a list, set or dict |
| One home per constant | bound in one module, imported elsewhere (`TestEachConstantHasOneHome`) |
| `StrEnum` for named values | never a `Literal` of two or more strings, or a tuple of them (`Band.HIGH` is `"High"`) |
| Descriptive parameter names | no single-character names, lambdas included (`lambda module: -module.loc`) |
| One-line docstrings | a docstring says what the thing is or does in one line, at most 120 columns |
| No comments by default | write one only for what the code can't say: a reason, a constraint, a tool's quirk |

## Releases

Semver tags on `main`; the version lives in `pyproject.toml`.
1. In a PR, bump with `uv version --bump minor` (or `major`, `patch`, or `uv version X.Y.Z-rc.N`). It updates `uv.lock`.
2. After it merges, tag the merge commit `vX.Y.Z` and push the tag.
3. `.github/workflows/release.yml` checks the tag (`.github/scripts/check_release.py`), runs the tests, publishes the
   GitHub Release and moves the major tag (`v3`).
