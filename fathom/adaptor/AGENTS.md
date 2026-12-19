# fathom/adaptor

The presenters, in `presenters.py`. They implement the presenter interfaces of `fathom/use_cases/interfaces.py`: each
turns domain models into a view (`domain/view.py`) and hands it to the `Renderer` it is built with.

| Presenter | Renders |
|---|---|
| `SvgDiagramPresenter` | the README's SVG treemap and its block between the heat-map markers |
| `MarkdownReportPresenter` | the heat map's Markdown summary, a run's report |
| `MarkdownAtlasPresenter` | a module's card, the atlas index, and a folder's AGENTS.md risk map |

The shared colours and bands, and the squarified treemap layout (`squarify`), sit beside them.

## Rules

- **Data conversion only, no I/O.** A presenter builds a view, the renderer fills it, and the use case writes the text.
- **An output's shape is a template file** in `fathom/external/templates/`, with `$name` fields. A view names the
  template and gives each field as text (numbers formatted, names escaped), a nested view or a list of views. Small
  fragments (a table cell, a list line) stay f-strings.
- **Escape every name.** Module names are repository paths and can hold `<`, `&`, `|`, spaces or parentheses, in
  text and in link targets.
- **Keep the markers.** The README block keeps the start and end markers and the fingerprint comment of
  `use_cases/rules/heatmap.py` (`update_readme` skips a rewrite when it matches). A card starts with the card marker of
  `use_cases/rules/atlas.py`: the only files the atlas deletes. A risk map sits between the markers of
  `use_cases/rules/agents.py`.
- **A risk map renders only** bands, numbers, labels, the summary and the names `rules/agents.py` lets through:
  agents read it as instructions.

## Tests

`tests/adaptor/test_presenters.py` checks the views against a recording renderer;
`tests/external/test_templates.py` checks the text they render to.

<!-- fathom:agents:start -->
The presenters, which render a rated heat map as the SVG treemap, the Markdown summary, the atlas cards and index, and each folder's AGENTS.md risk map.

| Module | Risk | What drives it |
|---|---|---|
| [`presenters.py`](../../docs/atlas/fathom/adaptor/presenters.py.md) | 🟡 Moderate 28 | `untested`, `narrow-tests`, `core-dependency` |
| [`__init__.py`](../../docs/atlas/fathom/adaptor/__init__.py.md) | 🟢 Low 10 |  |
<!-- fathom:agents:end -->
