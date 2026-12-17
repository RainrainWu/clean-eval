# fathom
A repository atlas for people and agents: a map of every nested module, what it does that makes it risky to change, and how deep a change to it should be read.

A fathom is a unit of depth, and to fathom a code base is to understand it. fathom charts every module of a
repository, so that people and agents new to it can find their way, and a review of a change reads as deep as the
modules it touches call for. The risk heat map below is the atlas's first layer; module labels and module cards are
next ([roadmap](https://github.com/RainrainWu/fathom/issues/63)).

fathom rates and reviews **Python**, **Go** and **Rust** code bases: the risk heat map reads their source, and a PR
review needs the heat map, so a repository in none of them can't use it yet.

## Skills

Claude Code skills in `.claude/skills/` form a feedback loop, used in this order. Requires [uv](https://docs.astral.sh/uv/) and git, and an
authenticated `gh` for reviews by PR number.

![Skills in order of use](docs/skills-flow.svg)

| Skill | What it does |
|---|---|
| `/atlas` | Rates every module on four aspects (Business Impact, Side Effects & Reversibility, Entropy, Unverified) and draws the treemap below. |
| `/pr-review [PR#\|branch]` | Reviews a change against the rules in `pr-review/references/rules/`, with depth scaled by the riskiest module it touches, and comments the verdict on the PR. |
| `/retro [period]` | Reads what people said in the reviews of merged PRs, and proposes review rules to add or change, each backed by the comments that call for it. |

A repository can tune them in `.fathom/` (`risk-model.json`, `rules/<name>.md`, `review.json`). CI reads it from the
PR's base commit, so a PR can't relax the rules it is judged by.

## GitHub Actions

Each skill is an action of its own: `RainrainWu/fathom/atlas`, `RainrainWu/fathom/pr-review` and
`RainrainWu/fathom/retro`. Add one to any repository's workflow:

```yaml
on:
  pull_request:
permissions:
  contents: read
  pull-requests: write             # required to post the review; without it the run passes but posts nothing
jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0             # required: risk scoring reads git history
          persist-credentials: false # recommended: keep the token out of .git/config
      - uses: RainrainWu/fathom/pr-review@v3
        with:
          anthropic-api-key: ${{ secrets.ANTHROPIC_API_KEY }}
```

**Getting started**, in this order:
1. Add the heat-map workflow
   ([`examples/workflows/fathom-atlas.yml`](examples/workflows/fathom-atlas.yml)) and run it once by hand
   (Actions tab, "Run workflow"); it runs weekly after that. It opens a PR with the README's heat map, which needs
   **Settings → Actions → General → "Allow GitHub Actions to create and approve pull requests"**.
2. Merge that PR: a review needs the heat map published at the PR's base.
3. Add the review workflow
   ([`examples/workflows/fathom-pr-review.yml`](examples/workflows/fathom-pr-review.yml)), and the retro if
   you want it ([`examples/workflows/fathom-retro.yml`](examples/workflows/fathom-retro.yml)).

**Runners:** GitHub-hosted `ubuntu-latest` has everything the actions use. A self-hosted runner needs git, Node.js and
npm (the actions install Claude Code with npm) and the `gh` CLI (the review and the retro read and post through it);
the actions install uv and Python themselves.

### Keyless credentials

Instead of a stored key, trade the job's GitHub OIDC token for a short-lived credential of an Anthropic service
account ([workload identity federation](https://platform.claude.com/docs/en/manage-claude/wif-providers/github-actions)).
Register GitHub as an issuer and add a service account and a federation rule in the Claude Console, then:

```yaml
permissions:
  contents: read
  pull-requests: write
  id-token: write                  # lets the job request its OIDC token
steps:
  - uses: RainrainWu/fathom/pr-review@v3
    with:
      anthropic-federation-rule-id: ${{ vars.ANTHROPIC_PR_FEDERATION_RULE_ID }}
      anthropic-organization-id: ${{ vars.ANTHROPIC_ORGANIZATION_ID }}
      anthropic-service-account-id: ${{ vars.ANTHROPIC_SERVICE_ACCOUNT_ID }}
```

The IDs aren't secret. Don't set an API key or OAuth token as well: the action refuses the mix. Scope each rule to the
job it serves (for example `subject_prefix` `repo:OWNER/REPO:pull_request` for reviews).

Notes:
- `pr-review` needs a published heat map at the PR's base: run `atlas` on the default branch first (see
  "Getting started").
- The review is advice: it is always posted as a comment, so it never blocks a merge, and its step never fails on what
  it found. Gate merges on your own checks.
- Trigger reviews on `pull_request`, never `pull_request_target`, and skip fork PRs (they get no secrets or OIDC token).
- On a large code base, `include` (globs, one per line) makes `atlas` rate only those paths; put the same
  `include` in `.fathom/risk-model.json` so reviews rate the same scope.
- `atlas` reads `coverage.xml`, `coverage.out` or `cover.out` at the root or one level below for the
  Unverified aspect; run your tests first with pytest-cov (`--cov-report=xml`), `go test -coverprofile=coverage.out`
  or `cargo llvm-cov --cobertura --output-path coverage.xml`,
  and point `coverage-report` at the report when it is elsewhere.
- The retro reads people's comments and fathom's own review. If another AI reviewer comments on your PRs too
  (Claude Code Review, say), name its login in the retro's `ai-reviewers` (one per line): the retro then also reads
  where people disputed or corrected it. Its comments are context, never evidence on their own.
- `@v2` follows the latest 2.x release; pin a release or commit SHA to change versions only on purpose.
- The actions never commit. Ready-to-copy workflows: [`examples/workflows/`](examples/workflows). Each action lists
  its inputs and outputs in its `action.yml`: [`atlas`](atlas/action.yml),
  [`pr-review`](pr-review/action.yml), [`retro`](retro/action.yml).
- The root action, `RainrainWu/fathom@v3` with a `skill` input, runs any of the three; it is the Marketplace entry.

### With Claude Code Review

Claude Code Review reviews PRs by the instructions in your `REVIEW.md`, which can include other files. If you use it,
let it apply fathom's rules at the depth the heat map gives each module, instead of running two reviewers:
1. Set the heat map's `review-guide` input (e.g. `docs/fathom-review.md`). The heat map then also writes that file:
   how to review a change, every module's band, and the review rules in force
   ([layout](.claude/skills/atlas/references/review-guide.md)). In the heat-map workflow, open the PR when
   `readme-changed` or `review-guide-changed` is `true`, and add the file to `add-paths`.
2. Add a line `@docs/fathom-review.md` to the root `REVIEW.md`. Code Review reads it from the base branch, as
   fathom's own review reads its rules.
3. Leave out fathom's `pr-review`: one reviewer per PR. Keep the heat map, and the retro, with Code Review's login
   in its `ai-reviewers`, so that what people say about Code Review's findings tunes the same rules.

Without Code Review (it needs a Team or Enterprise plan, and isn't offered to every organization), `pr-review` reviews
PRs as before.

## Risk Heat Map

<!-- atlas:start -->
<!-- atlas:fingerprint=483b90dacd4f -->

![Risk heat map of fathom at a317b28](docs/risk-heatmap.svg)

Tile area is module size (lines of code, tests excluded); colour is the overall risk of changing it. Heuristics from static analysis of `refactor/rename-fathom` at `a317b28` (2026-12-17), not a verdict. Regenerate with the `atlas` skill.

🟢 Low 0-24 · 🟡 Moderate 25-49 · 🟠 High 50-74 · 🔴 Critical 75-100
<!-- atlas:end -->

## Architecture

![Architecture of fathom](docs/architecture.svg)

The skills hold only instructions; the logic is the `fathom/` package, in four layers whose dependencies point inward
(`domain` ← `use_cases` ← `adaptor` ← `external`). In CI the agent only proposes; deterministic code prepares its
context, validates its output and posts the review. See [`AGENTS.md`](AGENTS.md) for the rules of each layer.
