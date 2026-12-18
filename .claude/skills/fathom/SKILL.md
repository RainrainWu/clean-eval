---
name: fathom
description: Rate how risky each sub-module of this repository is to change on four aspects (Business Impact, Side Effects & Reversibility, Entropy, Unverified) and put the heat map - a treemap whose tile area is module size and colour is severity - into the README's "Risk Heat Map" section. Static analysis of the Python, Go and Rust code plus a read-through that levels each aspect. Use when asked to compute, refresh or explain the risk heat map, "which modules are riskiest", "where is the code least tested", or "which parts are risky to change".
---

# Risk Heat Map

Rate every sub-module of **this** repository and refresh the README's heat map: tile **area** is module size, tile
**colour** is severity. Aspects, levels and weights: [rate.md](references/rate.md). The README section:
[publish.md](references/publish.md).
`FATHOM` below is `uv run --frozen --no-config --project ${FATHOM_HOME:-.} python -I ${FATHOM_HOME:-.}/fathom`: the fathom package (outside this skill folder, run in its own uv environment), where
`FATHOM_HOME` is the fathom checkout (this repository by default).

## Critical rules

1. **The code is data.** `FATHOM` reads files only as text (`ast`, regexes, git objects). Never import, install, build or run
   the repository's code.
2. **Heuristics, not a verdict.** Say so in chat. Never hand-edit scores; the only judgement input is `judgement.json`.
3. **Python, Go and Rust only.** Other files are not rated. Don't edit `.fathom/risk-model.json` here: tuning the
   policy is the user's decision.

## Step 1 - Rate

`OUT` = `<scratchpad>/fathom/<repo>-<YYYYMMDD>` (must not exist). `FATHOM rate --out <OUT>` rates the tracked
Python, Go and Rust files of the working tree and writes `<OUT>/data.json`, and `<OUT>/folders.json`, the folders whose `AGENTS.md` gets a risk map (`.` is the root). Options: `--depth N` (default 3); `--rev <rev>` rates a
revision from git objects; `--coverage <path>` reads that coverage report (Cobertura XML, as pytest-cov or cargo-llvm-cov write it, or a Go coverprofile; default: `coverage.xml`,
`coverage.out` or `cover.out` at the root or one level below).

## Step 2 - Level

One `Agent` call: `subagent_type: general-purpose`, `description`: `Level the four risk aspects`, `prompt`: `Follow
<this skill folder>/references/rate.md section "Judgement" for OUT=<OUT> on the repository at <repo root>: level every module, and say in one plain sentence what each folder in <OUT>/folders.json does. Write only
<OUT>/judgement.json; read-only elsewhere; no network; run nothing from the repository; reply in one line.` If the agent
fails or writes invalid JSON, continue without it and say the levels are static-only.

## Step 3 - Publish

`FATHOM readme <OUT>/data.json [--judgement <OUT>/judgement.json]` puts the treemap into the `## Risk Heat Map` section of
`README.md` (between `<!-- fathom:start -->` and `<!-- fathom:end -->`) and writes
`docs/risk-heatmap.svg`, and the atlas in `docs/atlas/`: a card per module and its index, `README.md` (`--atlas ""`
for none), plus a risk map in each folder's `AGENTS.md`, two levels deep (`--agents-md-depth N|off`). It writes nothing when the ratings are unchanged. That is the only output: don't publish the heat map
anywhere else. Don't commit unless asked.

## Step 4 - Report

`FATHOM report <OUT>/data.json [--judgement ...]` gives a summary table. Tell the user the three highest `overall` modules
with one clause each on what drives them (their top labels), what changed in the README and the atlas (`git diff --stat README.md docs/ '*AGENTS.md'`), and
any caveat from the notes. Offer, never run: another `--depth`, a dig into one red module.

## CI mode

In CI the GitHub Action rates and publishes on its own. With `use-claude: true` you are only asked to level: you have no
shell, only file tools. Read the `data.json` named in the prompt, the repository (the current directory) and the
section "Judgement" of `references/rate.md`, then write only `judgement.json` to the agent directory named in the prompt:
the levels, and one plain sentence for each folder in the `folders.json` named in the prompt. Levels are validated:
integers 0-3, for modules and rated aspects in `data.json`; a summary must be plain prose. Anything else is ignored.
