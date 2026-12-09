# AGENTS.md

clean-eval checks that agent-written code follows clean architecture. It has three parts:
- the Claude Code skills in `.claude/skills/` (`/risk-heat-map`, `/pr-review`, `/retro`);
- composite GitHub Actions that run those skills in CI: one per skill (`risk-heat-map/`, `pr-review/`, `retro/`), and
  the root `action.yml` (the Marketplace entry), which takes the skill as an input; each runs `clean_eval action`;
- the `clean_eval/` Python package, which holds all the logic.

The skills are instructions only. The skills, the action and people all run the package as one command line.

This file is the big picture. Each layer's own rules are in its `AGENTS.md`: `clean_eval/domain/`, `clean_eval/use_cases/`,
`clean_eval/adaptor/`, `clean_eval/external/` and `tests/`.

## Commands

```bash
uv sync                                                  # Python 3.15 and the locked dependencies (pydantic, click, tree-sitter and its grammars) in .venv
uv run pytest                                            # the whole suite, ~30 s; no network (fake gh and claude)
uv run pytest -m "not e2e"                               # without the subprocess end-to-end tests, ~5 s
uv run pytest tests/use_cases/test_heatmap.py            # one module (::TestRate for one class, -k to filter)
uv run ruff check --fix .                                # lint: pycodestyle, pyflakes, isort's import order
uv run ruff format .                                     # format: Black's style, 120 columns
uv run ty check                                          # type check: the package, the tests and .github/scripts
uv run python -I clean_eval rate --out <dir>             # rate this repository -> <dir>/data.json
uv run python -I clean_eval report <dir>/data.json       # the summary table
uv run python -I clean_eval assess --base main --head HEAD   # the risk a change carries
uv run python -I clean_eval rules --rev main             # the review rules a change based at main is held to
uv run python -I clean_eval history --since 2026-01-01 --until 2026-02-01   # merged PRs and their reviews (needs gh)
```

- **Other commands:** the action also runs `prepare`, `finalize`, `post`, `redact` and `guard`; see `clean_eval --help`.
- **From another repository:** `uv run --frozen --no-config --project <checkout> python -I <checkout>/clean_eval ...`.
- **Lint, format and type-check** before committing: ruff, then ty. CI fails on any of the three, and their settings
  are in `pyproject.toml`. `tests/test_architecture.py` enforces structure and imports.

## Architecture

The package is in four layers. Imports point inward only: domain ← use_cases ← adaptor ← external.

| Layer | Holds |
|---|---|
| `domain/` | pydantic data models, and the enumerations (`StrEnum`) of their closed value sets; every invariant is a validator |
| `use_cases/` | `interfaces.py` (the abstract classes of every external utility), plus module-level functions that take implementations of them: `heatmap.py`, `review.py`, `retro.py` and the shared `store.py` and `ci.py`; `rules/` holds the pure business rules, by the same features plus `analysis.py`. Business logic only: no external tool's formats or conventions |
| `adaptor/` | the presenters (SVG treemap, Markdown summary, review comment) |
| `external/` | one gateway per external dependency (git, GitHub, GitHub Actions, Claude Code, the coverage report, a language's source, files, the environment and clock), holding all there is to know about it; the click command line `cli.py` (the entry point of every utility, and the composition root) and the CI agent's guard `agent_guard.py` |

Beside the layers, `settings.py` holds `Settings` (pydantic-settings): everything a run reads from its environment, in
groups of what belongs together (`run`, `review`, `evaluation`, `heatmap`, `agent`, `github`, `credentials`,
`federation`), each setting still read from its own variable (`settings.review.pr` is `CE_PR`). It imports no layer,
every layer but the domain may import it, and only the command line builds it. The use cases and the Claude Code gateway
take it as a parameter.

A command runs in this order:
1. `__main__.py` puts the checkout on `sys.path`.
2. The click command line (`cli.py`) parses the arguments and picks the command.
3. The driver builds the gateways and presenters (`cli.py` is the composition root) and calls a use-case function with them.
4. The driver prints the outcome.

The skills chain the commands:
- **Rating:** `rate` writes a `Heatmap` to `data.json`. An agent then levels the four aspects in `judgement.json`. Then
  `readme` and `report` render the result.
- **Change risk:** `assess` rates the PR's base commit and returns the risk band of each changed path. The PR review
  scales its depth by the worst band. It needs the heat map the README publishes at the base (`assess --readme`), and
  is blocked without one.
- **History:** `history` collects the PRs merged in a period with their review conversations (people's comments and
  clean-eval's own review). `/retro` reads them for problems no rule covers and disagreements with a rule, and proposes
  rules to add or change, each backed by the comments behind it. It changes no file: a person decides.

The action runs one command, `clean_eval action <skill>`, which runs four steps. The agent only proposes;
deterministic code decides:
Its inputs are environment variables, which the command reads once into `Settings` (`clean_eval action --help` lists
them).
1. `clean_eval prepare` precomputes the context: the diff, history, risk, and config read from the base commit.
   A review whose base README publishes no heat map is blocked here.
2. A sandboxed `claude` runs with no shell, no network and no token (the Claude Code gateway, behind the `Agent`
   interface). The `clean_eval guard` hook allows only listed paths and tools. It takes no instructions from the checkout: no CLAUDE.md, AGENTS.md, rules or skills.
3. `clean_eval finalize` validates the agent's output, derives the verdict itself, and renders the review's comment
   in its one layout (the pr-review skill's `references/comment.md`).
4. `clean_eval post` posts the review.

`clean_eval/external/AGENTS.md` has its safety rules.

## Rules that hold everywhere

- **Knowledge of an external tool lives in its gateway.** The domain and the use cases speak only in business terms:
  no command, field name, format, convention, limit or error code of git, GitHub, GitHub Actions, Claude Code or a
  coverage report. A gateway maps what its tool prints into domain models, and the domain's models onto what its tool
  takes (a `ReviewPost` becomes GitHub's review JSON, always a comment). The action's own contract (its inputs, its
  outputs, `claude.log`) is the product's, not a tool's.
- **The rated repository's code is data.** Read it only as text (`ast`, regexes, git objects); never import, install or
  run it.
- **Every Python call runs isolated, with `python -I`.** This applies in the actions (`action.yml`), the skills and the docs, so a module
  planted in a checkout (a `json.py`, a `pydantic.py`) can't shadow the standard library or a dependency.
- **Imports are absolute** (`from clean_eval.domain.policy import Policy`), never relative. An import of several
  names lists them in parentheses, one per line, with a trailing comma, which keeps ruff from joining them again.
- **One home per constant.** A name the package binds at the top of a module is bound in that one module, and the
  modules that need it import it (`TestEachConstantHasOneHome`): two copies drift apart.
- **Configuration from the environment is a field of `Settings`** (`clean_eval/settings.py`), never a variable read
  elsewhere by name. A new action input is a new field, in the group it belongs with, and `tests/test_settings.py`
  checks that every `action.yml` and `Settings` name the same variables. `Settings` reads only the environment, never a `.env` file: in CI the working
  directory is the checkout under review.
- **Every function in `clean_eval/` is annotated** (ruff's `ANN`), and ty checks each call against the annotations.
  - Write `Optional[...]` and `Union[...]` from `typing`, as the domain models do.
  - Input that is validated before use (parsed JSON, a `mode="before"` validator's value) is `object`, not `Any`.
- **Code style, everywhere (package, tests, scripts).** `TestCodeStyle` in `tests/test_architecture.py` enforces it.
  - **No protected-level functions or methods.** There is no `def _name`. Give a helper a descriptive public name.
    A gateway's helpers are module-level functions, since a gateway class exposes only its interface.
  - **Functions within 50 lines,** from the `def` to the last line, signature and docstring included. Split a longer
    one at its steps into module-level functions (in the tests, fixtures or a support class's methods).
  - **No nested functions.** A function never defines another. A helper is a module-level function, or a method of a
    class where classes belong (in the tests, a support class: a fixture that hands out a callable returns its method).
    Lambdas, which are expressions, are allowed.
  - **One parameter per line.** Every `def` with parameters ends its parameter list with a trailing comma, so ruff
    format puts each parameter on its own line, `self` included.
  - **One argument per line in a class constructor.** A call of a class (a CapWords name, as PEP 8 names classes:
    `RunFolders(...)`, `Path(...)`, `HeatmapError(...)`, pydantic's `Field(...)`) with arguments ends its argument
    list with a trailing comma too, so each argument gets its own line. Builtins' lowercase calls (`dict(...)`,
    `str(...)`) are left alone.
  - **Constants are immutable:** a module-level value is a tuple, a `frozenset` or a `frozendict` (a builtin since
    Python 3.15), never a list, set or dict, which any importer could change.
  - **A closed set of named values is a `StrEnum`,** never a `Literal` of strings or a tuple of them: its members keep
    the values stored data, variables and commands use (`Band.HIGH` is `"High"`). `TestCodeStyle` rejects a `Literal` of
    two or more strings.
  - **Descriptive parameter names.** No single-character parameter, lambdas included (`lambda module: -module.loc`).
- **Logic goes into `clean_eval`; the skills hold only instructions.** They invoke the package as
  `uv run --frozen --no-config --project ${CLEAN_EVAL_HOME:-.} python -I ${CLEAN_EVAL_HOME:-.}/clean_eval`.
- **A repository's own tuning in `.clean-eval/` overrides the bundled defaults.**
  - `risk-model.json` overrides `domain/policy.py`; its contract is in `.claude/skills/risk-heat-map/references/rate.md`.
  - A rule file `rules/<name>.md` replaces the bundled file of its name in
    `.claude/skills/pr-review/references/rules/` (`policy.md`, then `architecture.md`, `data.md`, `quality.md`,
    `risk.md`), or adds one; `review.json` selects which rules apply. Keep anything else (such as the skill's CI
    instructions, `references/ci.md`) out of those folders: every `.md` file in them is read as rules.
  - CI reads them from the PR's base commit, so a PR can't relax the rules it is judged by.
- **Don't hand-edit generated output.** `clean_eval readme` writes the README's `## Risk Heat Map` section (between its
  markers) and `docs/risk-heatmap.svg`, and the review guide when one is asked for.
- **The action never commits.**
- **The CI agent takes no instructions from the checkout it reviews.** `external/claude_code.py` keeps `--restricted`,
  sets
  `CLAUDE_CODE_DISABLE_CLAUDE_MDS`, and writes settings that exclude memory files, AGENTS.md, rules and skills.
  When you bump the action's `claude-code-version`, re-check with a canary checkout: plant tokens in each kind of file,
  log loads with an `InstructionsLoaded` hook, and confirm nothing loads.
- **Each `clean_eval` layer must stay in one rules layer.** The `## Layers` table in
  `.claude/skills/pr-review/references/rules/policy.md` maps them, and `ReviewRulesCoverThisPackage` checks it.

## Releases

Releases are semver tags on `main`, and the version lives in `pyproject.toml`.
1. Bump the version in a PR with `uv version --bump minor` (or `major` / `patch`; `uv version X.Y.Z-rc.N` for a
   pre-release). It updates `uv.lock` too.
2. After it merges, tag the merge commit `vX.Y.Z` and push the tag.
3. `.github/workflows/release.yml` takes over:
   - checks the tag with `.github/scripts/check_release.py`;
   - runs the tests;
   - publishes the GitHub Release;
   - moves the major tag (`v2`) that action users pin.
