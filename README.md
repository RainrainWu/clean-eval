# fathom
A repository atlas for people and agents: a map of every nested module, and what it does that makes it risky to change.

A fathom is a unit of depth, and to fathom a code base is to understand it. fathom charts every module of a
repository, so that people and agents new to it can find their way. The risk heat map below is the atlas's overview,
and [`docs/atlas/`](docs/atlas/README.md) holds a card for every module: what drives its risk, its files, what it
depends on and what depends on it, its untested functions and its hot spots. Each folder's `AGENTS.md`, down to two
levels, gets a risk map too: a table of what the folder holds, riskiest first, and the labels that drive each risk, so
an agent working there sees it ([roadmap](https://github.com/RainrainWu/fathom/issues/63)).

fathom rates **Python**, **Go** and **Rust** code bases: the heat map reads their source, and other files are not
rated.

## The skill

`/fathom`, the Claude Code skill in `.claude/skills/fathom/`, rates every module on four aspects (Business Impact, Side
Effects & Reversibility, Entropy, Unverified), labels what drives each module's risk (`writes-database`, `untested`,
`core-dependency`, ...), draws the treemap below, writes a card per module into `docs/atlas/` and a risk map into each folder's `AGENTS.md`.
It needs [uv](https://docs.astral.sh/uv/)
and git. A repository tunes the rating in `.fathom/risk-model.json`
([contract](.claude/skills/fathom/references/rate.md)).

## GitHub Action

`RainrainWu/fathom` is one action: it rates the repository, writes the heat map into the README's `## Risk Heat Map`
section and the diagram, writes the module cards into `docs/atlas/` (input `atlas`) and each folder's risk map into its `AGENTS.md` (input
`agents-md-depth`; output `changed`), and reports. It never commits; the workflow opens a PR with the change.

**Getting started:** add [`examples/workflows/fathom.yml`](examples/workflows/fathom.yml) and run it
once by hand (Actions tab, "Run workflow"); it runs weekly after that. It opens a PR with the README's heat map, which
needs **Settings → Actions → General → "Allow GitHub Actions to create and approve pull requests"**.

```yaml
steps:
  - uses: actions/checkout@v4
    with:
      fetch-depth: 0             # required: the rating reads git history
      persist-credentials: false
  - id: heatmap
    name: fathom
    uses: RainrainWu/fathom@v3
```

The static rating needs no credentials. With `use-claude: "true"`, Claude levels the four aspects of every module from
a read-through, in a sandbox with no shell, no network and no token; pass `anthropic-api-key` or
`claude-code-oauth-token`.

**Runners:** GitHub-hosted `ubuntu-latest` has everything the action uses. A self-hosted runner needs git, and with
`use-claude` Node.js and npm (the action installs Claude Code with npm); the action installs uv and Python itself.

### Keyless credentials

Instead of a stored key, trade the job's GitHub OIDC token for a short-lived credential of an Anthropic service
account ([workload identity federation](https://platform.claude.com/docs/en/manage-claude/wif-providers/github-actions)).
Register GitHub as an issuer and add a service account and a federation rule in the Claude Console, then:

```yaml
permissions:
  contents: write
  pull-requests: write
  id-token: write                  # lets the job request its OIDC token
steps:
  - uses: RainrainWu/fathom@v3
    with:
      use-claude: "true"
      anthropic-federation-rule-id: ${{ vars.ANTHROPIC_FEDERATION_RULE_ID }}
      anthropic-organization-id: ${{ vars.ANTHROPIC_ORGANIZATION_ID }}
      anthropic-service-account-id: ${{ vars.ANTHROPIC_SERVICE_ACCOUNT_ID }}
```

The IDs aren't secret. Don't set an API key or OAuth token as well: the action refuses the mix.

Notes:
- On a large code base, `include` (globs, one per line) rates only those paths.
- The action reads `coverage.xml`, `coverage.out` or `cover.out` at the root or one level below for the Unverified
  aspect; run your tests first with pytest-cov (`--cov-report=xml`), `go test -coverprofile=coverage.out` or
  `cargo llvm-cov --cobertura --output-path coverage.xml`, and point `coverage-report` at the report when it is
  elsewhere.
- `@v3` follows the latest 3.x release; pin a release or commit SHA to change versions only on purpose.
- [`action.yml`](action.yml) lists the inputs and outputs.

## Risk Heat Map

<!-- fathom:start -->
<!-- fathom:fingerprint=578ad8f635b8 -->

![Risk heat map of fathom at 8f9360d](docs/risk-heatmap.svg)

Tile area is module size (lines of code, tests excluded); colour is the overall risk of changing it. Heuristics from static analysis of `feat/agents-md` at `8f9360d` (2026-12-17), not a verdict. Regenerate with the `fathom` skill.

What drives the riskiest modules:

- 🔴 `fathom/domain/rating.py` 80: `untested`, `core-dependency`, `swallowed-errors`
- 🟠 `fathom/domain/atlas.py` 69: `untested`, `core-dependency`
- 🟠 `fathom/use_cases` 64: `core-dependency`, `large-module`, `untested`
- 🟠 `fathom/external/coverprofile.py` 61: `untested`, `core-dependency`
- 🟠 `fathom/external/cli.py` 54: `untested`, `core-dependency`, `large-module`
- 🟠 `fathom/adaptor/presenters.py` 51: `untested`, `core-dependency`, `single-scale-tests`

🟢 Low 0-24 · 🟡 Moderate 25-49 · 🟠 High 50-74 · 🔴 Critical 75-100
<!-- fathom:end -->

## Architecture

![Architecture of fathom](docs/architecture.svg)

The skill holds only instructions; the logic is the `fathom/` package, in four layers whose dependencies point inward
(`domain` ← `use_cases` ← `adaptor` ← `external`). In CI the agent only proposes; deterministic code prepares its
context, validates its output and writes the heat map. See [`AGENTS.md`](AGENTS.md) for the rules of each layer.
