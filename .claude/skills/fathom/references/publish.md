# Publish

The heat map has one output: the atlas folder (`docs/atlas/` by default). fathom writes nothing outside it: not the
README, not any `AGENTS.md`. It comes from `<OUT>/data.json` (plus `judgement.json`; drop `--judgement` when there is
none). Tile area is module lines, tests excluded; tile colour is the band from [rate.md](rate.md), repeated as a glyph
and number so colour is never the only signal; N/A is grey. `FATHOM` is the command from SKILL.md.

`FATHOM publish <OUT>/data.json [--judgement <OUT>/judgement.json] [--atlas docs/atlas]` writes:

- **`README.md`, the root page:** the repository's one-sentence summary as a quote, the heat map image, a caption
  (ref, commit, date, "heuristics, not a verdict"), the modules at High or Critical with the three labels that most
  drive each ([rate.md](rate.md#labels)), each linked to its card, then every module as a folder tree (each folder with
  the worst band of its modules and how many of them each label drives, linked to its page; each module linked to its
  card), and the band legend.
- **`risk-heatmap.svg`:** the treemap, with a dark backing so it reads in GitHub's light and dark themes. Each tile's
  tooltip names its top labels.
- **`<folder>/README.md`, a page per folder that holds modules:** its one-sentence summary as a quote, then each module
  and subfolder it holds directly, riskiest first, with its band and score (a subfolder's is its riskiest module's,
  with its module count) and the top 3 labels that drive it. A module links to its card, a subfolder to its page.
  GitHub shows the page when someone browses the folder.
- **`<module>.md`, a card per module** (`fathom/use_cases` is `docs/atlas/fathom/use_cases.md`,
  `fathom/domain/rating.py` is `docs/atlas/fathom/domain/rating.py.md`): its band, overall score and size (lines and
  files); each aspect's score as a bar, after its icon (💼 Business Impact, ⚡ Side Effects & Reversibility, 🌀 Entropy,
  🧪 Unverified); the labels that drive it, each after the icon of the aspect it adds most to, with a bar of its points, its aspects and its
  evidence, and those under the policy's `card_minor_share` of the label points (default 0.05) on one "Minor" line;
  the modules it depends on and those that depend on it, each linked to its card; its tests (linked test files, functions reached, coverage, scales), the functions no
  test reaches, largest first, and its hot spots, its longest and most complex functions with `file:line`. Each of
  those two lists holds the policy's `card_functions` at most (default 5).

**Summaries** come from the judgement's `summaries` ([rate.md](rate.md#judgement)). A run without a new one for a
folder (no judgement, or none for it) keeps the one its page shows, checked again; a page without one starts with the
table.

**Refreshing.** Cards and folder pages hold no commit or date, so a refresh rewrites only the pages that changed. The
root page keeps a fingerprint of the repository's name, ref, ratings, labels, summary and cards, and is rewritten,
with the SVG, only when it changes, so a scheduled refresh opens no pull request.

**What it never touches.** A card or folder page whose module or folder is gone is deleted, but only a Markdown file
that starts with `<!-- fathom:card -->` or `<!-- fathom:folder -->` is ever rewritten or deleted, so the folder can
hold pages of your own. A `README.md` in the atlas folder that fathom didn't write stops the run.

**Pointing people and agents to it.** fathom never edits your README or `AGENTS.md`. Add a line of your own, for
example in `AGENTS.md`: "Before changing a module, read its card in `docs/atlas/` (start at `docs/atlas/README.md`)."

`FATHOM report <OUT>/data.json [--judgement ...]` prints a Markdown summary of the riskiest modules for the chat, with
each module's top labels ("Why"); it does not publish anything.

## In CI

The GitHub Action (`fathom`) rates the checkout, refreshes the atlas folder in the workspace (input `atlas`, output
`changed`) and puts the summary in the job summary. It never commits: the example workflow opens a pull request with
the atlas folder when it changed.
