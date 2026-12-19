# fathom

A repository atlas for people and agents: a map of every module, and what makes each one risky to change.

Rates **Python**, **Go** and **Rust** code; other files are not rated.

## What you get

| Output | Where | What it shows |
|---|---|---|
| Risk heat map | the README's `## Risk Heat Map`, `docs/risk-heatmap.svg` | a treemap: area is module size, colour is risk |
| Module cards | [`docs/atlas/`](docs/atlas/README.md) | per module: what drives its risk, files, dependencies, dependents, untested functions, hot spots |
| Risk maps | each folder's `AGENTS.md`, two levels deep | one sentence on what the folder does, then its modules, riskiest first, with their labels |

Every module is rated on four aspects (Business Impact, Side Effects & Reversibility, Entropy, Unverified) and labelled
with what drives its risk (`writes-data`, `untested`, `core-dependency`, ...).

## Quick start

**Claude Code skill:** run `/fathom` (`.claude/skills/fathom/`). Needs [uv](https://docs.astral.sh/uv/) and git.

**GitHub Action:** add [`examples/workflows/fathom.yml`](examples/workflows/fathom.yml) and run it once from the
Actions tab; it runs weekly after that and opens a PR with the changes. Enable **Settings → Actions → General → "Allow
GitHub Actions to create and approve pull requests"**.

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

The action never commits; its `changed` output tells the workflow whether to open a PR.

## Configuration

| To | Set |
|---|---|
| tune the risk model | `.fathom/risk-model.json` ([contract](.claude/skills/fathom/references/rate.md)) |
| rate only some paths | `include`: globs, one per line |
| change the AGENTS.md depth | `agents-md-depth`: a number, or `off` |
| move or skip the module cards | `atlas`: a folder (default `docs/atlas`), or empty for none |
| read test coverage | `coverage-report`, when the report is not `coverage.xml`, `coverage.out` or `cover.out` at the root or one level below |
| let Claude level the aspects | `use-claude: "true"`, with `anthropic-api-key`, `claude-code-oauth-token` or keyless credentials |

- [`action.yml`](action.yml) lists every input and output.
- **Coverage:** run the tests first, with pytest-cov (`--cov-report=xml`), `go test -coverprofile=coverage.out` or
  `cargo llvm-cov --cobertura --output-path coverage.xml`.
- **Claude** runs sandboxed: no shell, no network, no token. The static rating needs no credentials.
- **Runners:** `ubuntu-latest` has everything. A self-hosted runner needs git, plus Node.js and npm with `use-claude`.
- **Versions:** `@v3` follows the latest 3.x release; pin a release or a commit SHA to upgrade only on purpose.

### Keyless credentials

Trade the job's GitHub OIDC token for a short-lived credential of an Anthropic service account
([workload identity federation](https://platform.claude.com/docs/en/manage-claude/wif-providers/github-actions)).
In the Claude Console, register GitHub as an issuer and add a service account and a federation rule. Then:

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

The IDs aren't secret. Don't also set an API key or OAuth token: the action refuses the mix.

## Risk Heat Map

<!-- fathom:start -->
<!-- fathom:fingerprint=32969c2e3cf4 -->

![Risk heat map of clean-eval at 391ffba](docs/risk-heatmap.svg)

Tile area is module size (lines of code, tests excluded); colour is the overall risk of changing it. Heuristics from static analysis of `refactor/presenter-templates` at `391ffba` (2026-12-19), not a verdict. Regenerate with the `fathom` skill.

What drives the riskiest modules:

- 🔴 `fathom/domain/rating.py` 80: `untested`, `core-dependency`, `silent-failures`
- 🟠 `fathom/domain/atlas.py` 69: `untested`, `core-dependency`
- 🟠 `fathom/use_cases` 64: `core-dependency`, `large-module`, `untested`
- 🟠 `fathom/external/coverprofile.py` 61: `untested`, `core-dependency`
- 🟠 `fathom/adaptor/presenters.py` 54: `untested`, `core-dependency`, `large-module`
- 🟠 `fathom/external/cli.py` 53: `untested`, `core-dependency`, `large-module`

🟢 Low 0-24 · 🟡 Moderate 25-49 · 🟠 High 50-74 · 🔴 Critical 75-100
<!-- fathom:end -->

## Architecture

![Architecture of fathom](docs/architecture.svg)

- **The skill** holds only instructions; **the `fathom/` package** holds all the logic.
- **Four layers,** whose imports point inward: `domain` ← `use_cases` ← `adaptor` ← `external`.
- **In CI, the agent only proposes:** deterministic code prepares its context, validates its output and writes the
  results.

[`AGENTS.md`](AGENTS.md) has the rules of each layer. [Roadmap](https://github.com/RainrainWu/fathom/issues/63).
