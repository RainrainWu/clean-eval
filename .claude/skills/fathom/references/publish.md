# Publish

The heat map has one output: the README's `## Risk Heat Map` section and the SVG it shows. It comes from
`<OUT>/data.json` (plus `judgement.json`; drop `--judgement` when there is none). Tile area is module lines, tests
excluded; tile colour is the band from [rate.md](rate.md), repeated as a glyph and number so colour is never the only
signal; N/A is grey. `FATHOM` is the command from SKILL.md.

## README section

`FATHOM readme <OUT>/data.json [--judgement <OUT>/judgement.json] [--readme README.md] [--svg docs/risk-heatmap.svg]`:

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

## In CI

The GitHub Action (`fathom`) rates the checkout, refreshes README and SVG in the workspace (output
`readme-changed`) and puts the summary in the job summary. It never commits: the example workflow opens a pull request
with `README.md` and `docs/risk-heatmap.svg` when they changed.
