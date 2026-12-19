# fathom/adaptor

The presenters, in `presenters.py`. They implement the presenter interfaces of `fathom/use_cases/interfaces.py`: each
turns domain models into a view (`domain/view.py`) and hands it to the `Renderer` it is built with.

| Presenter | Renders |
|---|---|
| `SvgDiagramPresenter` | the README's SVG treemap and its block between the heat-map markers |
| `MarkdownReportPresenter` | the heat map's Markdown summary, a run's report |
| `MarkdownAtlasPresenter` | the atlas: its index, a folder's page and a module's card |

The shared colours and bands, and the squarified treemap layout (`squarify`), sit beside them.

## Rules

- **Data conversion only, no I/O.** A presenter builds a view, the renderer fills it, and the use case writes the text.
- **An output's shape is a template file** in `fathom/external/templates/`, with `$name` fields. A view names the
  template and gives each field as text (numbers formatted, names escaped), a nested view or a list of views. Small
  fragments (a table cell, a list line) stay f-strings.
- **Escape every name.** Module names are repository paths and can hold `<`, `&`, `|`, spaces or parentheses, in
  text and in link targets.
- **Keep the markers.** The index starts with the fingerprint comment of `use_cases/rules/atlas.py` (a run skips the
  rewrite when it matches); a card and a folder page start with its card and folder markers: the only files the atlas
  rewrites or deletes.

## Tests

`tests/adaptor/test_presenters.py` checks the views against a recording renderer;
`tests/external/test_templates.py` checks the text they render to.
