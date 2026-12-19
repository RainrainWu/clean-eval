# Publish

The heat map has one output: the README's `## Risk Heat Map` section and the SVG it shows, plus the atlas, a Markdown
card per module and its index. It comes from
`<OUT>/data.json` (plus `judgement.json`; drop `--judgement` when there is none). Tile area is module lines, tests
excluded; tile colour is the band from [rate.md](rate.md), repeated as a glyph and number so colour is never the only
signal; N/A is grey. `FATHOM` is the command from SKILL.md.

## README section

`FATHOM readme <OUT>/data.json [--judgement <OUT>/judgement.json] [--readme README.md] [--svg docs/risk-heatmap.svg] [--atlas docs/atlas]`:

- writes the SVG treemap (dark backing, so it reads in GitHub's light and dark themes) and puts, between
  `<!-- fathom:start -->` and `<!-- fathom:end -->` under `## Risk Heat Map`, the image, a caption (ref,
  commit, date, "heuristics, not a verdict"), the modules at High or Critical with the three labels that most drive
  each (those worth at least one overall point) ([rate.md](rate.md#labels)), and the band legend. Each tile's tooltip names its top labels too;
- creates the section at the end of the README when it is missing, and replaces only what is between the markers;
- keeps a fingerprint of the ratings and labels inside the block: when a new run rates every module the same, nothing
  is written,
  so a scheduled refresh opens no pull request (the README then still shows the commit of the last real change).

`FATHOM report <OUT>/data.json [--judgement ...]` prints a Markdown summary of the riskiest modules for the chat, with
each module's top labels ("Why"); it does not publish anything.

## Atlas

`readme` also writes the atlas into `--atlas` (default `docs/atlas`; `--atlas ""` for none):

- a card per module, at the module's path with `.md` (`fathom/use_cases` is `docs/atlas/fathom/use_cases.md`,
  `fathom/domain/rating.py` is `docs/atlas/fathom/domain/rating.py.md`): its band and scores; every label with its
  points, count and evidence; its files, largest first (20 at most); the modules it depends on and those that depend on
  it, each linked to its card; its tests (linked test files, functions reached, coverage, scales) and the functions no
  test reaches, largest first; and its hot spots, its longest and most complex functions with `file:line`. Each
  list holds the policy's `card_functions` at most (default 5);
- the index, `README.md` in the folder: the modules as a folder tree, each folder with the worst band of its modules
  and how many of them each label drives, each module linked to its card, under the ref, commit and date it was rated
  at.

Cards hold no commit or date, so a refresh rewrites only the cards that changed, and the index only when what it shows
changed. A card whose module is gone is deleted; only a Markdown file that starts with `<!-- fathom:card -->` is ever
deleted, so the folder can hold pages of your own.

## AGENTS.md risk maps

`readme` also puts a risk map into the `AGENTS.md` of the root and of every folder that holds a module, down to
`--agents-md-depth` levels below the root (a whole number, `0` for the root only, or `off`; default: the risk model's
`agents_md_depth`, else 2). It is a section between `<!-- fathom:agents:start -->` and `<!-- fathom:agents:end -->`
that holds only two things: one sentence on what the folder does (the root: the repository), from the judgement's
`summaries` ([rate.md](rate.md#judgement)), then a blank line; and a table of each module and subfolder the folder
holds directly, riskiest first, with its band and score (a subfolder's
is its riskiest module's, with its module count) and the top 3 labels that drive it. A module links to its card, a
subfolder to its own `AGENTS.md`, or to the atlas index below the depth. It holds labels only, no evidence: ask for
that, or open the card.

- A run without a new summary for a folder (no judgement, or none for it) keeps the one its section holds, checked
  again; a section without one is just the table.
- The section replaces fathom's earlier one in place, or is appended to the file, or makes a new file; nothing outside
  the markers changes, and a file is written only when its text changed.
- A folder that no longer gets a map (beyond the depth, or `off`) loses its section, and a file left empty is
  deleted. Only folders that hold rated code are looked at, and a symlinked `AGENTS.md` is never touched.
- Agents read `AGENTS.md` as instructions, so a map holds only a summary of plain prose, bands, numbers, labels and
  module paths of plain
  characters (letters, digits, `.`, `_`, `-`, parentheses; no `..`, at most 200 characters). A module with any other
  path is left out, and `readme` names it.
- Claude Code reads `CLAUDE.md`, not `AGENTS.md`: a Claude Code repository imports it with a `CLAUDE.md` of `@AGENTS.md`
  in each folder.

## In CI

The GitHub Action (`fathom`) rates the checkout, refreshes README, SVG, atlas and the AGENTS.md risk maps in the workspace
(inputs `atlas` and `agents-md-depth`, output `changed`) and puts the summary in the job summary. It never commits: the example workflow opens a pull request
with `README.md`, `docs/risk-heatmap.svg`, `docs/atlas/` and `**/AGENTS.md` when they changed.
