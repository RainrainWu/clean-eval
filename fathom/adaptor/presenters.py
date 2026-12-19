"""The presenters: the views of the SVG treemap, the Markdown summary and the atlas's pages, rendered."""

from collections.abc import (
    Mapping,
    Sequence,
)
from typing import (
    Optional,
    Union,
)
from xml.sax.saxutils import escape

from fathom.domain.atlas import (
    AtlasIndex,
    CardLink,
    FolderPage,
    IndexRow,
    ModuleCard,
    PageRow,
)
from fathom.domain.policy import (
    BANDS,
    Aspect,
    Band,
)
from fathom.domain.rating import (
    Heatmap,
    Label,
    ModuleFunction,
    ModuleLabel,
    ModuleRating,
    Scores,
)
from fathom.domain.view import (
    Template,
    View,
)
from fathom.use_cases.interfaces import (
    AtlasPresenter,
    DiagramPresenter,
    Renderer,
    ReportPresenter,
)
from fathom.use_cases.rules.atlas import (
    CARD_MARKER,
    FOLDER_MARKER,
    INDEX,
    card_link,
)
from fathom.use_cases.rules.heatmap import (
    band,
)
from fathom.use_cases.rules.labels import (
    TOP_LABELS,
    driving_labels,
)
from fathom.use_cases.rules.wording import plural

# Tiles are translucent, a tint behind theme-coloured text, so they read in both themes.
BAND_STYLE = frozendict(
    {
        Band.LOW: ("#0ca30c", "🟢", "✓"),
        Band.MODERATE: ("#fab219", "🟡", "!"),
        Band.HIGH: ("#ec835a", "🟠", "▲"),
        Band.CRITICAL: ("#d03b3b", "🔴", "✕"),
        "N/A": ("#898781", "⚪", "–"),
    }
)
TILE_OPACITY = 0.35
DIAGRAM_BACKING, DIAGRAM_TEXT = (
    "#0d1117",
    "#e6edf3",
)  # the SVG brings its own dark backing: GitHub's page theme can differ from the OS theme
MIN_TILE_SHARE = 0.015  # tiles under this share of the code are drawn larger so they stay readable


def worst_aspect_ratio[T](
    row: list[tuple[T, float]],
    side: float,
) -> float:
    """The worst aspect ratio of `row`'s (payload, area) tiles along a side of length `side`."""
    s, mx, mn = sum(a for _, a in row), max(a for _, a in row), min(a for _, a in row)
    return max(side * side * mx / (s * s), s * s / (side * side * mn))


def squarify[T](
    items: Sequence[tuple[T, float]],
    left: float,
    top: float,
    width: float,
    height: float,
) -> list[tuple[T, float, float, float, float]]:
    """`items` is [(payload, area)] sorted by area descending; returns [(payload, x, y, w, h)] filling the rectangle."""
    out, rest = [], list(items)
    while rest:
        side, row, i = min(width, height), [rest[0]], 1
        while i < len(rest) and worst_aspect_ratio(row + [rest[i]], side) <= worst_aspect_ratio(row, side):
            row.append(rest[i])
            i += 1
        s = sum(a for _, a in row)
        if width >= height:
            cw, cy = s / height, top
            for p, a in row:
                out.append((p, left, cy, cw, a / cw))
                cy += a / cw
            left, width = left + cw, width - cw
        else:
            rh, cx = s / width, left
            for p, a in row:
                out.append((p, cx, top, a / rh, rh))
                cx += a / rh
            top, height = top + rh, height - rh
        rest = rest[len(row) :]
    return out


WIDTH, HEIGHT = 960, 540
TEXT_MIN_W, TEXT_MIN_H = 96, 44
COLUMNS = tuple((aspect.score_key, aspect.label) for aspect in Aspect)
TOP = 10
REPORT_COLUMNS = ("Module", "Overall", *(aspect.label for aspect in Aspect), "Lines", "Why")
RISK_TABLE_HEAD = ("Module", "Risk", "What drives it")
LABEL_TABLE_HEAD = ("Label", "Points", "Aspect", "Evidence")
ASPECT_TABLE_HEAD = ("Aspect", "Score")
ASPECT_ICONS = frozendict(
    {
        Aspect.BUSINESS: "💼",
        Aspect.EFFECTS: "⚡",
        Aspect.ENTROPY: "🌀",
        Aspect.UNVERIFIED: "🧪",
    }
)  # what each aspect is, without colour: the coloured circles are the bands
BAR_BLOCK_POINTS = 5  # a bar draws one full block per this many points: 20 blocks for 100
BAR_EIGHTHS = ("", "▏", "▎", "▍", "▌", "▋", "▊", "▉")
FUNCTION_TABLE_HEAD = ("Function", "Where", "Lines", "Complexity")
LINK_ESCAPES = (("%", "%25"), (" ", "%20"), ("(", "%28"), (")", "%29"), ("<", "%3C"), (">", "%3E"), ("|", "%7C"))


def table(
    head: Sequence[str],
    rows: Sequence[Sequence[object]],
) -> str:
    """A Markdown table of `head` and `rows`, each cell already rendered."""
    lines = [table_row(head), "|" + "---|" * len(head), *(table_row(row) for row in rows)]
    return "\n".join(lines)


def table_row(
    cells: Sequence[object],
) -> str:
    return f"| {' | '.join(str(cell) for cell in cells)} |"


def band_label(
    score: Optional[int],
) -> str:
    return "N/A" if score is None else band(score)


def band_icon(
    name: str,
) -> str:
    return BAND_STYLE[name][1]


def format_loc(
    lines: int,
) -> str:
    if lines >= 10000:
        return f"{round(lines / 1000)}k"
    return f"{lines / 1000:.1f}k" if lines >= 1000 else str(lines)


def markdown_name(
    name: str,
) -> str:
    escaped = name.replace("`", "'").replace("|", "\\|")
    return f"`{escaped}`"


def code_list(
    names: Sequence[str],
) -> str:
    return ", ".join(f"`{name}`" for name in names)


def counted_list(
    labels: Sequence[tuple[Label, int]],
) -> str:
    return ", ".join(f"`{label.value}` ×{count}" for label, count in labels)


def top_labels(
    module: ModuleRating,
) -> list[str]:
    return [module_label.label.value for module_label in driving_labels(module)[:TOP_LABELS]]


def aspect_scores(
    scores: Scores,
) -> str:
    """Each aspect's label and score, N/A when it has none."""
    values = ((label, getattr(scores, key)) for key, label in COLUMNS)
    return " · ".join(f"{label} {'N/A' if value is None else value}" for label, value in values)


def riskiest_lines(
    rows: list[IndexRow],
) -> list[str]:
    """One Markdown line per riskiest module, linked to its card, with what most drives its risk."""
    return [
        f"- {band_icon(row.band)} {linked_name(row.path, row.card)} {row.overall}: "
        f"{code_list([label.value for label, _ in row.labels]) or 'no single driver'}"
        for row in rows
    ]


def legend() -> str:
    return " · ".join(
        f"{band_icon(name)} {name} {(BANDS[index - 1][0] + 1) if index else 0}-{high}"
        for index, (high, name) in enumerate(BANDS)
    )


def tile(
    module: ModuleRating,
    left: float,
    top: float,
    width: float,
    height: float,
) -> View:
    """A tile of the treemap: its tooltip, its rectangle and, when it has room, its name and score."""
    name = band_label(module.scores.overall)
    colour, _, glyph = BAND_STYLE[name]
    why = ", ".join(top_labels(module))
    caption: list[View] = []
    if width >= TEXT_MIN_W and height >= TEXT_MIN_H:
        short = "/".join(module.name.split("/")[-2:])
        room = max(int((width - 16) / 7), 4)
        short = short if len(short) <= room else short[: room - 1] + "…"
        fields = {
            "x": f"{left + 10:.1f}",
            "name_y": f"{top + 22:.1f}",
            "score_y": f"{top + 39:.1f}",
            "name": escape(short),
            "glyph": glyph,
            "overall": str(module.scores.overall),
            "loc": format_loc(module.loc),
        }
        caption.append(view(Template.TILE_CAPTION, fields))
    fields = {
        "name": escape(module.name),
        "overall": str(module.scores.overall),
        "band": name,
        "loc": plural(module.loc, "line"),
        "detail": escape(aspect_scores(module.scores)),
        "why": escape(f". Why: {why}") if why else "",
        "x": f"{left + 2:.1f}",
        "y": f"{top + 2:.1f}",
        "width": f"{max(width - 4, 1):.1f}",
        "height": f"{max(height - 4, 1):.1f}",
        "colour": colour,
        "opacity": str(TILE_OPACITY),
        "caption": caption,
    }
    return view(Template.TILE, fields)


def view(
    template: Template,
    fields: Mapping[str, Union[str, View, list[View]]],
) -> View:
    """The view that fills `template` with `fields`."""
    return View(
        template=template,
        fields=dict(fields),
    )


class Rendered:
    """A presenter that hands the views it builds to a renderer."""

    def __init__(
        self,
        renderer: Renderer,
    ) -> None:
        self.renderer = renderer


class SvgDiagramPresenter(Rendered, DiagramPresenter):
    def svg(
        self,
        heatmap: Heatmap,
    ) -> str:
        modules = sorted(heatmap.modules, key=lambda module: -module.loc)
        total = sum(module.loc for module in modules) or 1
        weights = [max(module.loc, total * MIN_TILE_SHARE) for module in modules]
        scale = WIDTH * HEIGHT / (sum(weights) or 1)
        rects = squarify([(module, weight * scale) for module, weight in zip(modules, weights)], 0, 0, WIDTH, HEIGHT)
        fields = {
            "width": str(WIDTH),
            "height": str(HEIGHT),
            "repo": escape(heatmap.repo),
            "sha": escape(heatmap.sha),
            "text": DIAGRAM_TEXT,
            "backing": DIAGRAM_BACKING,
            "tiles": [tile(*rect) for rect in rects],
        }
        return self.renderer.render(view(Template.HEATMAP, fields))


def score_cell(
    score: Optional[int],
) -> str:
    return f"{band_icon('N/A')} N/A" if score is None else f"{band_icon(band(score))} {score}"


class MarkdownReportPresenter(Rendered, ReportPresenter):
    def report(
        self,
        heatmap: Heatmap,
    ) -> str:
        modules = sorted(heatmap.modules, key=lambda module: (-module.scores.overall, module.name))
        head = {
            "repo": heatmap.repo,
            "ref": heatmap.ref,
            "sha": heatmap.sha,
            "generated_at": heatmap.generated_at,
            "modules": plural(len(modules), "module"),
            "loc": plural(heatmap.loc_total, "line"),
            "judged": f" · {heatmap.judged_modules} levelled by a read-through" if heatmap.judged_modules else "",
        }
        if not modules:
            return self.renderer.render(view(Template.EMPTY_REPORT, head))
        rows = [
            (
                markdown_name(module.name),
                score_cell(module.scores.overall),
                *(score_cell(getattr(module.scores, aspect.score_key)) for aspect in Aspect),
                module.loc,
                code_list(top_labels(module)),
            )
            for module in modules[:TOP]
        ]
        more = len(modules) - TOP
        fields = head | {
            "table": table(REPORT_COLUMNS, rows),
            "more": f"\n\n_{plural(more, 'more module')} in the full heat map._" if more > 0 else "",
            "legend": legend(),
            "notes": f"\n\nNotes: {'; '.join(heatmap.notes)}." if heatmap.notes else "",
        }
        return self.renderer.render(view(Template.REPORT, fields))


def link_target(
    path: str,
) -> str:
    """A relative path as a Markdown link's target: the characters that would end or break it escaped."""
    for raw, escaped in LINK_ESCAPES:
        path = path.replace(raw, escaped)
    return path


def linked_name(
    name: str,
    link: Optional[str],
) -> str:
    shown = markdown_name(name)
    return f"[{shown}]({link_target(link)})" if link else shown


def card_links(
    links: list[CardLink],
) -> str:
    return "\n".join(f"- {linked_name(link.name, link.link)}" for link in links) or "None."


def scores_line(
    card: ModuleCard,
) -> str:
    """A card's headline: its band and overall score, then its size."""
    name = band(card.scores.overall)
    size = f"{plural(card.loc, 'line')} in {plural(card.file_count, 'file')}"
    return f"{band_icon(name)} **{name} {card.scores.overall}** · {size}"


def bar(
    points: float,
) -> str:
    """`points` (0-100) as a bar of Unicode blocks in a code span, then the number; just the number when it's 0."""
    eighths = round(max(points, 0) * len(BAR_EIGHTHS) / BAR_BLOCK_POINTS)
    full, part = divmod(eighths, len(BAR_EIGHTHS))
    blocks = "█" * full + BAR_EIGHTHS[part]
    number = f"{points:g}" if isinstance(points, int) else f"{points:.1f}"
    return f"`{blocks}` {number}" if blocks else number


def aspect_table(
    scores: Scores,
) -> str:
    """Each aspect, after its icon, and its score as a bar, N/A when it has none."""
    rows = []
    for aspect in Aspect:
        value = getattr(scores, aspect.score_key)
        rows.append((f"{ASPECT_ICONS[aspect]} {aspect.label}", "N/A" if value is None else bar(value)))
    return table(ASPECT_TABLE_HEAD, rows)


def label_name(
    module_label: ModuleLabel,
) -> str:
    """A label after the icon of the aspect it adds the most points to."""
    if not module_label.points:
        return f"`{module_label.label.value}`"
    aspect = max(module_label.points, key=lambda scored: module_label.points[scored])
    return f"{ASPECT_ICONS[aspect]} `{module_label.label.value}`"


def label_table(
    card: ModuleCard,
) -> str:
    """The labels that drive a card's module, each with a bar of its overall points; the minor ones on a line."""
    rows = [
        (
            label_name(module_label),
            bar(module_label.weight),
            ", ".join(aspect.label for aspect in module_label.points),
            "; ".join(module_label.evidence).replace("|", "\\|"),
        )
        for module_label in card.labels
    ]
    labels = table(LABEL_TABLE_HEAD, rows) if rows else "Nothing stands out."
    minor = ", ".join(f"{label_name(module_label)} {module_label.weight:.1f}" for module_label in card.minor)
    return labels + (f"\n\nMinor: {minor}." if minor else "")


def function_table(
    functions: list[ModuleFunction],
) -> str:
    rows = [
        (
            markdown_name(function.name),
            markdown_name(f"{function.file}:{function.line}"),
            function.lines,
            function.complexity,
        )
        for function in functions
    ]
    return table(FUNCTION_TABLE_HEAD, rows)


def card_tests(
    card: ModuleCard,
) -> dict[str, Union[str, list[View]]]:
    """The fields of a card's Tests section: what its tests reach, and the functions none reaches."""
    tests = card.tests
    scales = ", ".join(f"{scale} {count}" for scale, count in sorted(tests.scales.items()))
    untested: list[View] = []
    if card.untested:
        more = f"\n\n_{card.more_untested} more._" if card.more_untested else ""
        fields = {"table": function_table(card.untested), "more": more}
        untested.append(view(Template.UNTESTED_FUNCTIONS, fields))
    return {
        "reached": str(tests.tested),
        "functions": plural(tests.functions, "function is", "functions are"),
        "coverage": f" ({tests.coverage}%)" if tests.coverage is not None else "",
        "test_files": plural(tests.files, "linked test file"),
        "test_loc": plural(tests.loc, "line"),
        "ratio": f"{tests.ratio:.2f}",
        "scales": f"\n- By scale: {scales}." if tests.scales else "",
        "untested": untested,
    }


def index_cell(
    row: IndexRow,
) -> str:
    """The first cell of an index row: the folder or module, indented by its depth; a module links to its card."""
    name = markdown_name(row.path.rsplit("/", 1)[-1] + ("" if row.card else "/"))
    shown = f"[{name}]({link_target(row.card)})" if row.card else f"**[{name}]({link_target(row.page or INDEX)})**"
    return "&nbsp;&nbsp;" * row.depth + shown


def index_row(
    row: IndexRow,
) -> tuple[str, str, str]:
    icon = band_icon(row.band)
    if row.card:
        return index_cell(row), f"{icon} {row.overall or 0}", code_list([label.value for label, _ in row.labels])
    return index_cell(row), f"{icon} {row.band} · {plural(row.modules, 'module')}", counted_list(row.labels)


def quoted(
    summary: Optional[str],
) -> str:
    """A page's summary as a quoted paragraph, or nothing."""
    return f"> {summary}\n\n" if summary else ""


def riskiest_view(
    rows: list[IndexRow],
) -> list[View]:
    """The root page's list of what drives the riskiest modules, or nothing when none is at High or above."""
    if not rows:
        return []
    return [view(Template.RISKIEST, {"lines": "\n".join(riskiest_lines(rows))})]


def page_row(
    row: PageRow,
) -> tuple[str, str, str]:
    """A row of a folder's page: a subfolder with its module count and label counts, or a module with its labels."""
    risk = f"{band_icon(row.band)} {row.band} {row.overall}"
    if row.name.endswith("/"):
        return linked_name(row.name, row.link), f"{risk} · {plural(row.modules, 'module')}", counted_list(row.labels)
    return linked_name(row.name, row.link), risk, code_list([label.value for label, _ in row.labels])


class MarkdownAtlasPresenter(Rendered, AtlasPresenter):
    def card(
        self,
        card: ModuleCard,
    ) -> str:
        fields = {
            "marker": CARD_MARKER,
            "name": markdown_name(card.module),
            "scores": scores_line(card),
            "aspects": aspect_table(card.scores),
            "index": link_target(card_link(card.path, INDEX)),
            "why": label_table(card),
            "depends_on": card_links(card.depends_on),
            "dependents": card_links(card.dependents),
            **card_tests(card),
            "hot_spots": function_table(card.hot_spots) if card.hot_spots else "No functions.",
        }
        return self.renderer.render(view(Template.CARD, fields))

    def index(
        self,
        index: AtlasIndex,
    ) -> str:
        fields = {
            "fingerprint": index.fingerprint,
            "repo": index.repo,
            "ref": index.ref,
            "sha": index.sha,
            "generated_at": index.generated_at,
            "summary": quoted(index.summary),
            "diagram": link_target(index.diagram),
            "riskiest": riskiest_view(index.riskiest),
            "table": table(RISK_TABLE_HEAD, [index_row(row) for row in index.rows]),
            "legend": legend(),
        }
        return self.renderer.render(view(Template.ATLAS_INDEX, fields))

    def folder_page(
        self,
        page: FolderPage,
    ) -> str:
        fields = {
            "marker": FOLDER_MARKER,
            "name": markdown_name(page.folder + "/"),
            "summary": quoted(page.summary),
            "table": table(RISK_TABLE_HEAD, [page_row(row) for row in page.rows]),
            "index": link_target(page.index),
        }
        return self.renderer.render(view(Template.FOLDER_PAGE, fields))
