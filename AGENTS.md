# AGENTS.md

fathom is a repository atlas: a map of every module of a repository, for people and agents.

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
uv run python -I fathom readme <dir>/data.json  # write the heat map, the diagram, docs/atlas/ and AGENTS.md risk maps
```

- **Before committing:** ruff, then ty. CI fails on either, or on `tests/test_architecture.py` (structure and imports).
- **CI-only commands:** `action` (the GitHub Action) and `guard` (the CI agent's hook); see `fathom --help`.
- **From another repository:** `uv run --frozen --no-config --project <checkout> python -I <checkout>/fathom ...`.

## Architecture

Four layers; imports point inward only: domain ← use_cases ← adaptor ← external.

| Layer | Holds |
|---|---|
| `domain/` | pydantic models and their `StrEnum`s; every invariant is a validator |
| `use_cases/` | `interfaces.py` (every external utility, abstract), the use-case functions, and `rules/`, the pure business rules |
| `adaptor/` | the presenters: SVG treemap, Markdown summary, Markdown atlas and risk maps |
| `external/` | one gateway per external dependency, the click command line `cli.py` (the composition root) and the agent's guard |

**`settings.py`,** beside the layers, holds `Settings` (pydantic-settings): everything a run reads from its
environment, in groups (`run`, `heatmap`, `agent`, `github`, `credentials`, `federation`). Each setting still has its
own variable (`settings.heatmap.use_claude` is `FATHOM_USE_CLAUDE`). It imports no layer, every layer but the domain
may import it, and only the command line builds it.

**A command:** `__main__.py` puts the checkout on `sys.path` → `cli.py` parses the arguments → it builds the gateways
and presenters and calls a use case with them → it prints the outcome.

**The skill** chains `rate` (→ `data.json`), an agent's levels (→ `judgement.json`), then `readme` and `report`.

**The action** runs `fathom action`, whose inputs are environment variables read once into `Settings`. The agent only
proposes; deterministic code decides:
1. Rate every module, with the risk model the checkout keeps.
2. With `use-claude`, a sandboxed `claude` levels the four aspects and writes each folder's summary.
3. Validate the agent's output entry by entry, and apply it.
4. Write the README's section, the diagram, the atlas and the AGENTS.md risk maps; report the heat map, redacted.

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

- **Don't hand-edit it.** `fathom readme` writes the README's `## Risk Heat Map` section, `docs/risk-heatmap.svg`,
  `docs/atlas/`, and each `AGENTS.md` between `<!-- fathom:agents:start -->` and `<!-- fathom:agents:end -->`.
- **An AGENTS.md risk map** is one sentence on what the folder does (from a judgement's `summaries`, kept by a run
  without one), then the table of its modules. Every byte outside the markers is yours.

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

## Releases

Semver tags on `main`; the version lives in `pyproject.toml`.
1. In a PR, bump with `uv version --bump minor` (or `major`, `patch`, or `uv version X.Y.Z-rc.N`). It updates `uv.lock`.
2. After it merges, tag the merge commit `vX.Y.Z` and push the tag.
3. `.github/workflows/release.yml` checks the tag (`.github/scripts/check_release.py`), runs the tests, publishes the
   GitHub Release and moves the major tag (`v3`).

<!-- fathom:agents:start -->` and `<!-- fathom:agents:end -->`): one sentence on what the folder does, from
  a judgement's `summaries` and kept by a run without one, then the table of its modules. Edit the rest of an
  `AGENTS.md` freely: a refresh keeps every byte outside the markers.
- **The action never commits.**
- **The CI agent takes no instructions from the checkout it rates.** `external/claude_code.py` keeps `--restricted`,
  sets
  `CLAUDE_CODE_DISABLE_CLAUDE_MDS`, and writes settings that exclude memory files, AGENTS.md, rules and skills.
  When you bump the action's `claude-code-version`, re-check with a canary checkout: plant tokens in each kind of file,
  log loads with an `InstructionsLoaded` hook, and confirm nothing loads.

## Releases

Releases are semver tags on `main`, and the version lives in `pyproject.toml`.
1. Bump the version in a PR with `uv version --bump minor` (or `major` / `patch`; `uv version X.Y.Z-rc.N` for a
   pre-release). It updates `uv.lock` too.
2. After it merges, tag the merge commit `vX.Y.Z` and push the tag.
3. `.github/workflows/release.yml` takes over:
   - checks the tag with `.github/scripts/check_release.py`;
   - runs the tests;
   - publishes the GitHub Release;
   - moves the major tag (`v3`) that action users pin.

<!-- fathom:agents:start -->
fathom maps every module of a repository and rates how risky it is to change, through a Claude Code skill, a GitHub Action and the Python package both run.

| Module | Risk | What drives it |
|---|---|---|
| [`fathom/`](fathom/AGENTS.md) | 🔴 Critical 80 · 22 modules | `core-dependency` ×19, `untested` ×17, `single-scale-tests` ×13 |
| [`.github`](docs/atlas/.github.md) | 🟢 Low 10 | `untyped`, `runs-commands` |
<!-- fathom:agents:end -->
