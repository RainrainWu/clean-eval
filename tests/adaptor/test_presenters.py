"""The presenters (adaptor/presenters.py): the treemap layout, the README diagram and block, and the Markdown summary."""

import posixpath
import re
from urllib.parse import unquote

import pytest
from pytest_lazy_fixtures import (
    lf,
    lfc,
)

from fathom.adaptor.presenters import (
    MarkdownAtlasPresenter,
    MarkdownReportPresenter,
    SvgDiagramPresenter,
    squarify,
)
from fathom.use_cases.rules.agents import (
    AGENTS_MARKERS,
    agents_section,
    section_summary,
)
from fathom.use_cases.rules.atlas import (
    CARD_MARKER,
    INDEX,
    atlas_index,
    card_path,
    module_card,
)
from fathom.use_cases.rules.heatmap import MARKERS


class TestSquarify:
    """The squarified treemap layout: its tiles fill the canvas."""

    def test_squarify_fills_the_canvas_without_loss(
        self,
    ):
        rects = squarify([("a", 6000.0), ("b", 3000.0), ("c", 1000.0)], 0, 0, 100, 100)
        assert len(rects) == 3
        assert sum(width * height for payload, left, top, width, height in rects) == pytest.approx(10000.0)


@pytest.mark.parametrize("ratings", [lf("mixed_ratings")], indirect=True, ids=["mixed"])
class TestSvgDiagramPresenter:
    """The README diagram: the SVG treemap, one tile per module with its name escaped, and the README block around
    it."""

    def test_svg_has_one_tile_per_module_and_escapes_names(
        self,
        heatmap,
    ):
        svg = SvgDiagramPresenter().svg(heatmap)
        assert svg.count("<rect ") == 4  # three tiles and the backing
        assert "src/&lt;x&gt;&amp;y|z" in svg
        assert "<x>" not in svg
        assert svg.count('fill-opacity="0.35"') == 3
        assert 'fill="#0d1117"' in svg

    def test_readme_block_has_markers_fingerprint_image_and_legend(
        self,
        heatmap,
    ):
        block = SvgDiagramPresenter().readme_block(heatmap, "docs/risk-heatmap.svg", "0123456789ab")
        assert block.startswith(MARKERS[0])
        assert block.rstrip().endswith(MARKERS[1])
        assert "<!-- fathom:fingerprint=0123456789ab -->" in block
        assert "![Risk heat map of demo at abc1234](docs/risk-heatmap.svg)" in block
        assert "🟢 Low 0-24 · 🟡 Moderate 25-49 · 🟠 High 50-74 · 🔴 Critical 75-100" in block
        assert "## " not in block  # the section heading lives outside the markers

    def test_readme_block_lists_what_drives_the_riskiest_modules(
        self,
        heatmap,
    ):
        block = SvgDiagramPresenter().readme_block(heatmap, "docs/risk-heatmap.svg", "0123456789ab")
        assert "- 🔴 `src/api` 90: `writes-database`, `untested`, `core-dependency`" in block
        assert "todos" not in block  # three labels per module, each worth an overall point
        assert "src/<x>" not in block  # Low modules are left out

    def test_a_tile_tooltip_says_what_drives_its_risk(
        self,
        heatmap,
    ):
        svg = SvgDiagramPresenter().svg(heatmap)
        assert "Why: writes-database, untested, core-dependency</title>" in svg


class TestMarkdownReportPresenter:
    """The Markdown summary: the modules ranked by overall score with their names escaped, or a note that there are
    none."""

    @pytest.mark.parametrize("ratings", [lf("mixed_ratings")], indirect=True, ids=["mixed"])
    def test_modules_are_ranked_and_their_names_escaped(
        self,
        heatmap,
    ):
        text = MarkdownReportPresenter().report(heatmap)
        rows = [line for line in text.splitlines() if line.startswith("| `")]
        assert rows[0].startswith("| `src/api`")
        assert "`src/<x>&y\\|z`" in text
        assert "⚪ N/A" in text

    @pytest.mark.parametrize("ratings", [lf("mixed_ratings")], indirect=True, ids=["mixed"])
    def test_each_module_shows_its_top_labels(
        self,
        heatmap,
    ):
        text = MarkdownReportPresenter().report(heatmap)
        assert "| Lines | Why |" in text
        assert text.count("`writes-database`, `untested`, `core-dependency` |") == 1

    @pytest.mark.parametrize("ratings", [[]], indirect=True, ids=["no modules"])
    def test_a_heat_map_without_modules(
        self,
        heatmap,
    ):
        assert "No Python source" in MarkdownReportPresenter().report(heatmap)


@pytest.mark.parametrize(
    "ratings",
    [[{"name": "src/x", "biz": 10, "effects": 10, "entropy": 10, "unverified": 10}]],
    indirect=True,
    ids=["calm"],
)
class TestReadmeBlockWithoutRiskyModules:
    """The README block of a heat map whose modules are all below High: no list of what drives them."""

    def test_it_lists_nothing(
        self,
        heatmap,
    ):
        assert "What drives" not in SvgDiagramPresenter().readme_block(heatmap, "docs/risk-heatmap.svg", "0123456789ab")


@pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
class TestMarkdownAtlasPresenter:
    """The atlas as Markdown: a card per module with every section, and the index as a folder tree."""

    def test_a_card_shows_every_section(
        self,
        rating,
        policy,
    ):
        text = MarkdownAtlasPresenter().card(module_card(rating, {"src/api", "src/core"}, policy))
        assert text.startswith(CARD_MARKER + "\n# `src/api`\n")
        assert "[Atlas index](../README.md)" in text
        for heading in ("Why", "Files", "Depends on", "Depended on by", "Tests", "Hot spots"):
            assert "\n## %s\n" % heading in text
        assert "| `writes-database` | 30.0 | Side Effects & Reversibility 60.0 |" in text
        assert "- [`src/core`](core.md)" in text
        assert "- `scripts/run.py`\n" in text  # outside every module: no card
        assert "_2 more files._" in text
        assert "_4 more._" in text
        assert "| `f27` | `src/api/a.py:271` | 32 | 4 |" in text

    def test_the_index_rolls_up_each_folder(
        self,
        heatmap,
    ):
        text = MarkdownAtlasPresenter().index(atlas_index(heatmap, {}))
        assert text.startswith("<!-- fathom:atlas fingerprint=")
        assert "`main` at `abc1234`" in text
        assert "| **`src/`** | 🔴 Critical · 2 modules | `untested` ×2, `writes-database` ×1 |" in text
        assert "| &nbsp;&nbsp;[`api`](src/api.md) | 🔴 90 | `writes-database`, `untested` |" in text


@pytest.mark.parametrize(
    "ratings",
    [lfc(lambda specs: [*specs, {"name": "src/(files)"}], lf("atlas_ratings"))],
    indirect=True,
)
class TestAgentsSection:
    """A folder's risk map as Markdown, between fathom's markers: its summary when it has one, then only the table, a
    row per module or subfolder, riskiest first, with its band, score and labels."""

    def test_the_root_rolls_up_its_subfolders(
        self,
        heatmap,
    ):
        text = MarkdownAtlasPresenter().agents_section(agents_section("", heatmap.modules, 1, "docs/atlas"))
        assert text.startswith(AGENTS_MARKERS[0] + "\n| Module | Risk | What drives it |\n|---|---|---|\n")
        assert text.endswith("\n" + AGENTS_MARKERS[1] + "\n")
        rows = [line for line in text.splitlines() if line.startswith("| [")]
        assert rows == [
            "| [`src/`](src/AGENTS.md) | 🔴 Critical 90 · 3 modules | `untested` ×2, `writes-database` ×1 |",
            "| [`tools`](docs/atlas/tools.md) | 🟢 Low 5 |  |",
        ]

    def test_a_folder_lists_its_modules_with_their_labels(
        self,
        heatmap,
    ):
        text = MarkdownAtlasPresenter().agents_section(agents_section("src", heatmap.modules, 1, ""))
        assert "| `api` | 🔴 Critical 90 | `writes-database`, `untested` |" in text
        assert "| `(files)` | 🟡 Moderate 40 |  |" in text

    def test_the_summary_comes_first_then_the_table(
        self,
        heatmap,
    ):
        section = agents_section("src", heatmap.modules, 1, "", "Serves  the API.")
        text = MarkdownAtlasPresenter().agents_section(section)
        assert text.startswith(AGENTS_MARKERS[0] + "\nServes the API.\n\n| Module | Risk | What drives it |\n")
        assert section_summary(text) == "Serves the API."


@pytest.mark.parametrize(
    "ratings",
    [lfc(lambda specs: [*specs, {"name": "src/a (b)|<c>"}], lf("atlas_ratings"))],
    indirect=True,
)
class TestAtlasLinks:
    """Every link in the atlas, from the index or a card, names a page of the atlas, whatever the module's name."""

    def test_every_link_resolves(
        self,
        heatmap,
        policy,
    ):
        presenter = MarkdownAtlasPresenter()
        carded = {module.name for module in heatmap.modules}
        pages = {card_path(m.name): presenter.card(module_card(m, carded, policy)) for m in heatmap.modules}
        pages[INDEX] = presenter.index(atlas_index(heatmap, pages))
        links = [(path, target) for path, text in pages.items() for target in re.findall(r"\]\(([^)\s]+\.md)\)", text)]
        assert len(links) == 2 * len(carded) + 2  # each card and the index link each other; api and core too
        for path, target in links:
            assert posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(target))) in pages, target
