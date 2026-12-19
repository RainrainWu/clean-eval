# fathom/domain

Data models only: pydantic models, and the enumerations, constants and errors they use.

| Module | Holds |
|---|---|
| `policy.py` | the risk model, and the value types and bands every model uses |
| `rating.py` | the code read, its knowledge graph, rated modules, the heat map and a judgement |
| `atlas.py` | the atlas: a card per module and the index |
| `run.py` | a CI run: step outputs, secrets, agent task and run, folders |
| `view.py` | a view: a template's name and its fields, which a presenter builds and a renderer fills |
| `errors.py` | the error types |

## Rules

`DomainHoldsDataModels` (`tests/test_architecture.py`) checks them.

- **Every invariant is a validator** (`field_validator`, `model_validator`, or a constrained type from `policy.py`).
  Methods are only validators, computed fields, properties or `classmethod` constructors.
- **No module-level functions.** Procedures belong in `fathom/use_cases/rules/`.
- **Imports:** the domain, the stdlib modules in `PURE_IMPORTS`, and pydantic.
- **No I/O, no clock reads.** Dates are passed in.
- **No tool's shapes.** A model describes the business; the gateway maps a tool's output onto it.
- **Closed value sets are `StrEnum`s** (`Band`, `Aspect`, `Language`), whose values are what stored data uses.
- **Errors** derive from `HeatmapError`; convert a pydantic `ValidationError` with `HeatmapError.from_validation`.

## Extending

- **A new risk-model knob:** a default in `policy.py`, validation of its override in `.fathom/risk-model.json`, and
  the contract in `.claude/skills/fathom/references/rate.md`.

## Tests

`tests/domain/test_<module>.py`, built from the fixtures of `tests/conftest.py` (`facts`, `ratings`, `heatmap`, ...).

<!-- fathom:agents:start -->
The pydantic data models and enumerations of the risk model, the code read, the ratings and heat map, a judgement, the atlas and a CI run; every invariant is a validator.

| Module | Risk | What drives it |
|---|---|---|
| [`rating.py`](../../docs/atlas/fathom/domain/rating.py.md) | 🔴 Critical 80 | `untested`, `core-dependency`, `silent-failures` |
| [`atlas.py`](../../docs/atlas/fathom/domain/atlas.py.md) | 🟠 High 69 | `untested`, `core-dependency` |
| [`errors.py`](../../docs/atlas/fathom/domain/errors.py.md) | 🟡 Moderate 42 | `core-dependency`, `untested`, `intricate-logic` |
| [`run.py`](../../docs/atlas/fathom/domain/run.py.md) | 🟡 Moderate 37 | `core-dependency` |
| [`policy.py`](../../docs/atlas/fathom/domain/policy.py.md) | 🟡 Moderate 35 | `core-dependency`, `untested`, `large-module` |
| [`view.py`](../../docs/atlas/fathom/domain/view.py.md) | 🟡 Moderate 25 | `core-dependency` |
| [`__init__.py`](../../docs/atlas/fathom/domain/__init__.py.md) | 🟢 Low 10 |  |
<!-- fathom:agents:end -->
