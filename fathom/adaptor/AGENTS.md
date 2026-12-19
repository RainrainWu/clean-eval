# fathom/adaptor

The presenters, in `presenters.py`. They implement the presenter interfaces of `fathom/use_cases/interfaces.py`, filling
the templates of `templates.py`.

| Presenter | Renders |
|---|---|
| `SvgDiagramPresenter` | the README's SVG treemap and its block between the heat-map markers |
| `MarkdownReportPresenter` | the heat map's Markdown summary, a run's report |
| `MarkdownAtlasPresenter` | a module's card, the atlas index, and a folder's AGENTS.md risk map |

The shared colours and bands, and the squarified treemap layout (`squarify`), sit beside them.

## Rules

- **Rendering only, no I/O.** A presenter returns text; the use case writes it.
- **An output's shape is a template** in `templates.py`: a string with named fields, read top to bottom as the text it
  produces. A presenter fills it with values; small fragments are f-strings, and `join` only puts rendered items together.
- **Escape every name.** Module names are repository paths and can hold `<`, `&`, `|`, spaces or parentheses, in
  text and in link targets.
- **Keep the markers.** The README block keeps the start and end markers and the fingerprint comment of
  `use_cases/rules/heatmap.py` (`update_readme` skips a rewrite when it matches). A card starts with the card marker of
  `use_cases/rules/atlas.py`: the only files the atlas deletes. A risk map sits between the markers of
  `use_cases/rules/agents.py`.
- **A risk map renders only** bands, numbers, labels, the summary and the names `rules/agents.py` lets through:
  agents read it as instructions.

## Tests

`tests/adaptor/test_presenters.py`.

<!-- fathom:agents:start -->
The presenters, which render a rated heat map as the SVG treemap, the Markdown summary, the atlas cards and index, and each folder's AGENTS.md risk map.

| Module | Risk | What drives it |
|---|---|---|
| [`presenters.py`](../../docs/atlas/fathom/adaptor/presenters.py.md) | 🟠 High 54 | `untested`, `core-dependency`, `large-module` |
| [`templates.py`](../../docs/atlas/fathom/adaptor/templates.py.md) | 🟢 Low 17 | `core-dependency` |
| [`__init__.py`](../../docs/atlas/fathom/adaptor/__init__.py.md) | 🟢 Low 10 |  |
<!-- fathom:agents:end -->
