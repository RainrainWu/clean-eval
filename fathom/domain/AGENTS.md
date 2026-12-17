# fathom/domain

Data models only: pydantic models of the policy, the code read, the ratings and heat map, and a CI run, plus the
enumerations, constants and error types they use. A closed set of named values is a `StrEnum` (`Band`, `Aspect`,
`Language`, ...), whose members keep the values the stored data uses, so JSON and `.fathom/` files read as before:
- `policy.py`: the risk model and the value types and bands every model uses;
- `rating.py`: the code read, its knowledge graph, rated modules and the heat map, and a judgement;
- `atlas.py`: the atlas, a card per module and the index;
- `run.py`: a CI run's step outputs, secrets, agent task and run, and folders;
- `errors.py`: the error types.

`DomainHoldsDataModels` in `tests/test_architecture.py` checks the following.

- **Validators only.** Every invariant is a validator (`field_validator`, `model_validator`, or a constrained type from
  `policy.py`). A model's methods are only validators, computed fields, properties or `classmethod` constructors.
- **No module-level functions.** Procedures are business rules and belong in `fathom/use_cases/rules/`.
- **Imports:** only the domain, the computation-only stdlib modules in `PURE_IMPORTS`, and pydantic.
- **No I/O and no clock reads.** Dates are passed in.
- **No external tool's shapes.** A model describes the business, never a tool's JSON: the gateway maps git's
  `ls-tree` lines onto (path, blob id, size), and a model needs no validator to unwrap a tool's nesting.
- **Errors** derive from `HeatmapError` (`errors.py`). Convert a pydantic `ValidationError` with
  `HeatmapError.from_validation` (or the subclass's).
- **Policy changes:** `policy.py` holds the risk model's defaults. A repository overrides them in
  `.fathom/risk-model.json`, so a new knob needs a default here and validation of its override. The contract is in
  `.claude/skills/fathom/references/rate.md`.
- **Tests** go in `tests/domain/test_<module>.py`. They build the models they need with the fixtures of
  `tests/conftest.py` (`facts`, `ratings`, `heatmap`, ...), customised through `request.param`.
