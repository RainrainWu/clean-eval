# fathom/adaptor

This layer holds only the presenters, in `presenters.py`. They implement `DiagramPresenter`, `ReportPresenter` and `AtlasPresenter` from
`fathom/use_cases/interfaces.py`:
- `SvgDiagramPresenter` renders the README's SVG treemap and the block between the heat-map markers.
- `MarkdownReportPresenter` renders the heat map's Markdown summary, the run's report.
- `MarkdownAtlasPresenter` renders a module's card, the atlas index and a folder's AGENTS.md risk map (between
  the markers of `use_cases/rules/agents.py`; it renders only bands, numbers, labels and the names that rule let
  through, since agents read the file as instructions). A card starts with the card marker of
  `use_cases/rules/atlas.py`, the only files the atlas ever deletes, and the index with its fingerprint comment; a
  link's target is escaped, since module names can hold spaces, parentheses or `|`.
- The colors and bands they share, and the squarified treemap layout (`squarify`), sit beside them.

Rules:
- **Rendering only, no I/O.** A presenter returns text, and the use case writes it.
- **Escape every name you render.** Module names are repository paths and can contain `<`, `&` or `|`.
- **Keep the README block's markers.** It must keep the start and end markers and the fingerprint comment from
  `use_cases/rules/heatmap.py`. `update_readme` reads the fingerprint back to skip a rewrite when nothing changed.
- **Tests** go in `tests/adaptor/test_presenters.py`.

<!-- fathom:agents:start -->
The presenters, which render a rated heat map as the SVG treemap, the Markdown summary, the atlas cards and index, and each folder's AGENTS.md risk map.

| Module | Risk | What drives it |
|---|---|---|
| [`presenters.py`](../../docs/atlas/fathom/adaptor/presenters.py.md) | 🟠 High 51 | `untested`, `core-dependency`, `single-scale-tests` |
| [`__init__.py`](../../docs/atlas/fathom/adaptor/__init__.py.md) | 🟢 Low 10 |  |
<!-- fathom:agents:end -->
