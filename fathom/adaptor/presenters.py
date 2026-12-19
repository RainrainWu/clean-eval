"""The presenters: the SVG treemap and README block, the Markdown summary, and the atlas; rendering only."""

from collections.abc import Sequence
from typing import Optional
from xml.sax.saxutils import escape

from fathom.domain.atlas import (
    AgentsRow,
    AgentsSection,
    AtlasIndex,
    CardLink,
    IndexRow,
    ModuleCard,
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
from fathom.use_cases.interfaces import (
    AtlasPresenter,
    DiagramPresenter,
    ReportPresenter,
)
from fathom.use_cases.rules.agents import AGENTS_MARKERS
from fathom.use_cases.rules.atlas import (
    CARD_MARKER,
    INDEX,
    card_link,
)
from fathom.use_cases.rules.heatmap import (
    MARKERS,
    band,
)
from fathom.use_cases.rules.labels import (
    TOP_LABELS,
    driving_labels,
)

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
LINK_ESCAPES = (("%", "%25"), (" ", "%20"), ("(", "%28"), (")", "%29"), ("<", "%3C"), (">", "%3E"), ("|", "%7C"))

SVG = """\
<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="t d" font-family="system-ui, -apple-system, Segoe UI, sans-serif">
<title id="t">{repo} risk heat map</title><desc id="d">Tile area is lines of code; colour is the overall risk band at {sha}.</desc>
<style>.t{{fill:{text}}}</style>
<rect width="{width}" height="{height}" rx="6" fill="{backing}"/>
{tiles}</svg>
"""
TILE = """\
<g><title>{title}</title>
<rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" rx="4" fill="{colour}" fill-opacity="{opacity}" stroke="{colour}" stroke-width="2"/>
{caption}</g>
"""
TILE_CAPTION = """\
<text class="t" x="{x:.1f}" y="{name_y:.1f}" font-size="13" font-weight="600">{name}</text>
<text class="t" x="{x:.1f}" y="{score_y:.1f}" font-size="12">{glyph} {overall} · {loc}</text>
"""
TILE_TITLE = "{name}: overall {overall} ({band}), {loc} lines. {detail}{why}"

README_BLOCK = """\
{start}
<!-- fathom:fingerprint={fingerprint} -->

![Risk heat map of {repo} at {sha}]({image})

Tile area is module size (lines of code, tests excluded); colour is the overall risk of changing it. Heuristics from static analysis of `{ref}` at `{sha}` ({generated_at}), not a verdict. Regenerate with the `fathom` skill.
{riskiest}
{legend}
{end}
"""
RISKIEST = """
What drives the riskiest modules:

{lines}
"""

REPORT_HEAD = "**{repo}** risk heat map · `{ref}` @ `{sha}` · {generated_at} · {modules} modules · {loc} lines{judged}"
REPORT = """\
{head}

{table}{more}

{legend}{notes}
"""
EMPTY_REPORT = """\
{head}

_No Python source modules to rate._
"""
REPORT_COLUMNS = ("Module", "Overall", *(aspect.label for aspect in Aspect), "Lines", "Why")

CARD = """\
{marker}
# {name}

{scores}

[Atlas index]({index}) · generated by fathom: don't edit.

## Why

{why}

## Files

{files}

## Depends on

{depends_on}

## Depended on by

{dependents}

## Tests

{tests}

## Hot spots

{hot_spots}
"""
CARD_TESTS = """\
- {reached} of {functions} functions are reached by a test{coverage}.
- {files} linked test files, {loc} lines ({ratio:.2f} per source line).{scales}{untested}"""
UNTESTED_FUNCTIONS = """

Functions no test reaches, largest first:

{table}{more}"""

ATLAS_INDEX = """\
<!-- fathom:atlas fingerprint={fingerprint} -->
# Atlas of {repo}

Every module of `{ref}` at `{sha}` ({generated_at}), with its risk and what drives it; each links to its card. Generated by fathom: don't edit.

{table}

{legend}
"""
AGENTS_SECTION = """\
{start}
{summary}{table}
{end}
"""
RISK_TABLE_HEAD = ("Module", "Risk", "What drives it")
LABEL_TABLE_HEAD = ("Label", "Overall points", "Aspect points", "Count", "Evidence")
FILE_TABLE_HEAD = ("File", "Lines")
FUNCTION_TABLE_HEAD = ("Function", "Where", "Lines", "Complexity")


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
    heatmap: Heatmap,
) -> list[str]:
    """One Markdown line per module at High or above, riskiest first, with what most drives its risk."""
    risky = [module for module in heatmap.modules if band(module.scores.overall) in (Band.HIGH, Band.CRITICAL)]
    return [
        f"- {band_icon(band(module.scores.overall))} {markdown_name(module.name)} {module.scores.overall}: "
        f"{code_list(top_labels(module)) or 'no single driver'}"
        for module in sorted(risky, key=lambda module: (-module.scores.overall, module.name))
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
) -> str:
    """A tile of the treemap: its tooltip, its rectangle and, when it has room, its name and score."""
    name = band_label(module.scores.overall)
    colour, _, glyph = BAND_STYLE[name]
    why = ", ".join(top_labels(module))
    title = TILE_TITLE.format(
        name=escape(module.name),
        overall=module.scores.overall,
        band=name,
        loc=module.loc,
        detail=escape(aspect_scores(module.scores)),
        why=escape(f". Why: {why}") if why else "",
    )
    caption = ""
    if width >= TEXT_MIN_W and height >= TEXT_MIN_H:
        short = "/".join(module.name.split("/")[-2:])
        room = max(int((width - 16) / 7), 4)
        short = short if len(short) <= room else short[: room - 1] + "…"
        caption = TILE_CAPTION.format(
            x=left + 10,
            name_y=top + 22,
            score_y=top + 39,
            name=escape(short),
            glyph=glyph,
            overall=module.scores.overall,
            loc=format_loc(module.loc),
        )
    return TILE.format(
        title=title,
        x=left + 2,
        y=top + 2,
        width=max(width - 4, 1),
        height=max(height - 4, 1),
        colour=colour,
        opacity=TILE_OPACITY,
        caption=caption,
    )


class SvgDiagramPresenter(DiagramPresenter):
    def svg(
        self,
        heatmap: Heatmap,
    ) -> str:
        modules = sorted(heatmap.modules, key=lambda module: -module.loc)
        total = sum(module.loc for module in modules) or 1
        weights = [max(module.loc, total * MIN_TILE_SHARE) for module in modules]
        scale = WIDTH * HEIGHT / (sum(weights) or 1)
        rects = squarify([(module, weight * scale) for module, weight in zip(modules, weights)], 0, 0, WIDTH, HEIGHT)
        return SVG.format(
            width=WIDTH,
            height=HEIGHT,
            repo=escape(heatmap.repo),
            sha=escape(heatmap.sha),
            text=DIAGRAM_TEXT,
            backing=DIAGRAM_BACKING,
            tiles="".join(tile(*rect) for rect in rects),
        )

    def readme_block(
        self,
        heatmap: Heatmap,
        image_link: str,
        fingerprint: str,
    ) -> str:
        riskiest = riskiest_lines(heatmap)
        return README_BLOCK.format(
            start=MARKERS[0],
            end=MARKERS[1],
            fingerprint=fingerprint,
            repo=heatmap.repo,
            sha=heatmap.sha,
            ref=heatmap.ref,
            generated_at=heatmap.generated_at,
            image=image_link,
            riskiest=RISKIEST.format(lines="\n".join(riskiest)) if riskiest else "",
            legend=legend(),
        )


def score_cell(
    score: Optional[int],
) -> str:
    return f"{band_icon('N/A')} N/A" if score is None else f"{band_icon(band(score))} {score}"


class MarkdownReportPresenter(ReportPresenter):
    def report(
        self,
        heatmap: Heatmap,
    ) -> str:
        modules = sorted(heatmap.modules, key=lambda module: (-module.scores.overall, module.name))
        head = REPORT_HEAD.format(
            repo=heatmap.repo,
            ref=heatmap.ref,
            sha=heatmap.sha,
            generated_at=heatmap.generated_at,
            modules=len(modules),
            loc=heatmap.loc_total,
            judged=f" · {heatmap.judged_modules} levelled by a read-through" if heatmap.judged_modules else "",
        )
        if not modules:
            return EMPTY_REPORT.format(head=head)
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
        return REPORT.format(
            head=head,
            table=table(REPORT_COLUMNS, rows),
            more=f"\n\n_{more} more modules in the full heat map._" if more > 0 else "",
            legend=legend(),
            notes=f"\n\nNotes: {'; '.join(heatmap.notes)}." if heatmap.notes else "",
        )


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
    scores: Scores,
) -> str:
    name = band(scores.overall)
    return f"{band_icon(name)} **{name} {scores.overall}** · {aspect_scores(scores)}"


def label_table(
    labels: list[ModuleLabel],
) -> str:
    if not labels:
        return "Nothing stands out."
    rows = [
        (
            f"`{module_label.label.value}`",
            f"{module_label.weight:.1f}",
            ", ".join(f"{aspect.label} {value:.1f}" for aspect, value in module_label.points.items()),
            "" if module_label.count is None else module_label.count,
            "; ".join(module_label.evidence).replace("|", "\\|"),
        )
        for module_label in labels
    ]
    return table(LABEL_TABLE_HEAD, rows)


def file_table(
    card: ModuleCard,
) -> str:
    rows = table(FILE_TABLE_HEAD, [(markdown_name(file.path), file.loc) for file in card.files])
    return rows + (f"\n\n_{card.more_files} more files._" if card.more_files else "")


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
) -> str:
    tests = card.tests
    scales = ", ".join(f"{scale} {count}" for scale, count in sorted(tests.scales.items()))
    untested = ""
    if card.untested:
        more = f"\n\n_{card.more_untested} more._" if card.more_untested else ""
        untested = UNTESTED_FUNCTIONS.format(table=function_table(card.untested), more=more)
    return CARD_TESTS.format(
        reached=tests.tested,
        functions=tests.functions,
        coverage=f" ({tests.coverage}%)" if tests.coverage is not None else "",
        files=tests.files,
        loc=tests.loc,
        ratio=tests.ratio,
        scales=f"\n- By scale: {scales}." if tests.scales else "",
        untested=untested,
    )


def index_cell(
    row: IndexRow,
) -> str:
    """The first cell of an index row: the folder or module, indented by its depth; a module links to its card."""
    name = markdown_name(row.path.rsplit("/", 1)[-1] + ("" if row.card else "/"))
    shown = f"[{name}]({link_target(row.card)})" if row.card else f"**{name}**"
    return "&nbsp;&nbsp;" * row.depth + shown


def index_row(
    row: IndexRow,
) -> tuple[str, str, str]:
    icon = band_icon(row.band)
    if row.card:
        return index_cell(row), f"{icon} {row.overall or 0}", code_list([label.value for label, _ in row.labels])
    return index_cell(row), f"{icon} {row.band} · {row.modules} modules", counted_list(row.labels)


def agents_row(
    row: AgentsRow,
) -> tuple[str, str, str]:
    """A row of a folder's risk map: only its name, band, score, module count and labels, all of them checked."""
    risk = f"{band_icon(row.band)} {row.band} {row.overall}"
    if row.name.endswith("/"):
        return linked_name(row.name, row.link), f"{risk} · {row.modules} modules", counted_list(row.labels)
    return linked_name(row.name, row.link), risk, code_list([label.value for label, _ in row.labels])


class MarkdownAtlasPresenter(AtlasPresenter):
    def card(
        self,
        card: ModuleCard,
    ) -> str:
        return CARD.format(
            marker=CARD_MARKER,
            name=markdown_name(card.module),
            scores=scores_line(card.scores),
            index=link_target(card_link(card.path, INDEX)),
            why=label_table(card.labels),
            files=file_table(card),
            depends_on=card_links(card.depends_on),
            dependents=card_links(card.dependents),
            tests=card_tests(card),
            hot_spots=function_table(card.hot_spots) if card.hot_spots else "No functions.",
        )

    def index(
        self,
        index: AtlasIndex,
    ) -> str:
        return ATLAS_INDEX.format(
            fingerprint=index.fingerprint,
            repo=index.repo,
            ref=index.ref,
            sha=index.sha,
            generated_at=index.generated_at,
            table=table(RISK_TABLE_HEAD, [index_row(row) for row in index.rows]),
            legend=legend(),
        )

    def agents_section(
        self,
        section: AgentsSection,
    ) -> str:
        return AGENTS_SECTION.format(
            start=AGENTS_MARKERS[0],
            end=AGENTS_MARKERS[1],
            summary=f"{section.summary}\n\n" if section.summary else "",
            table=table(RISK_TABLE_HEAD, [agents_row(row) for row in section.rows]),
        )
