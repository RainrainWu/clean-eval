"""The template files (external/templates.py): the gateway, and the text the presenters' views render to."""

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
    label_name,
    view,
)
from fathom.domain.view import Template
from fathom.external.templates import (
    TEMPLATES,
    TemplateGateway,
)
from fathom.use_cases.rules.atlas import (
    CARD_MARKER,
    FOLDER_MARKER,
    INDEX,
    atlas_index,
    card_path,
    folder_page,
    module_card,
    page_folders,
    page_path,
    page_summary,
)


class TestTemplateGateway:
    """Filling a template file: its fields by name, nested views and lists of views first, every field required."""

    def test_it_fills_nested_views_and_lists(
        self,
        tmp_path,
    ):
        (tmp_path / "report.md").write_text("# $title\n$rows---\n")
        (tmp_path / "riskiest.md").write_text("- $name\n")
        rows = [view(Template.RISKIEST, {"name": name}) for name in ("a", "b$c")]
        report = view(Template.REPORT, {"title": "T", "rows": rows})
        assert (
            TemplateGateway(
                tmp_path,
            ).render(report)
            == "# T\n- a\n- b$c\n---\n"
        )

    @pytest.mark.parametrize("fields", [{}, {"title": "T", "extra": "x"}], ids=["missing", "extra"])
    def test_its_fields_must_match_the_template(
        self,
        tmp_path,
        fields,
    ):
        (tmp_path / "report.md").write_text("# $title\n")
        with pytest.raises(ValueError, match="report.md takes"):
            TemplateGateway(
                tmp_path,
            ).render(view(Template.REPORT, fields))

    @pytest.mark.parametrize("template", list(Template))
    def test_every_template_is_a_file_that_ends_a_line(
        self,
        template,
    ):
        assert (TEMPLATES / template).read_text(encoding="utf-8").endswith("\n")

    def test_there_are_no_other_template_files(
        self,
    ):
        assert {path.name for path in TEMPLATES.iterdir()} == {template.value for template in Template}


@pytest.mark.parametrize("ratings", [lf("mixed_ratings")], indirect=True, ids=["mixed"])
class TestSvgDiagramPresenter:
    """The heat map: the SVG treemap, a tile per module with its name escaped and what drives its risk."""

    def test_svg_has_one_tile_per_module_and_escapes_names(
        self,
        heatmap,
        renderer,
    ):
        svg = SvgDiagramPresenter(
            renderer,
        ).svg(heatmap)
        assert svg.count("<rect ") == 4  # three tiles and the backing
        assert "src/&lt;x&gt;&amp;y|z" in svg
        assert "<x>" not in svg
        assert svg.count('fill-opacity="0.35"') == 3
        assert 'fill="#0d1117"' in svg

    def test_a_tile_tooltip_says_what_drives_its_risk(
        self,
        heatmap,
        renderer,
    ):
        svg = SvgDiagramPresenter(
            renderer,
        ).svg(heatmap)
        assert "Why: writes-data, untested, core-dependency</title>" in svg


@pytest.mark.parametrize("ratings", [lf("mixed_ratings")], indirect=True, ids=["mixed"])
class TestAtlasRootPage:
    """The atlas's root page: the fingerprint, the summary quoted, the heat map, the riskiest modules and the legend."""

    def test_it_has_the_fingerprint_image_and_legend(
        self,
        heatmap,
        renderer,
    ):
        index = atlas_index(heatmap, {})
        text = MarkdownAtlasPresenter(
            renderer,
        ).index(index)
        assert text.startswith("<!-- fathom:atlas fingerprint=%s -->\n# Atlas of demo\n" % index.fingerprint)
        assert "\n![Risk heat map of demo at abc1234](risk-heatmap.svg)\n" in text
        assert "🟢 Low 0-24 · 🟡 Moderate 25-49 · 🟠 High 50-74 · 🔴 Critical 75-100" in text

    def test_the_summary_is_a_quote_before_the_heat_map(
        self,
        heatmap,
        renderer,
    ):
        text = MarkdownAtlasPresenter(
            renderer,
        ).index(atlas_index(heatmap, {}, "Serves the API."))
        assert "\n\n> Serves the API.\n\n![Risk heat map" in text
        assert page_summary(text) == "Serves the API."

    def test_it_lists_what_drives_the_riskiest_modules_linked_to_their_cards(
        self,
        heatmap,
        renderer,
    ):
        text = MarkdownAtlasPresenter(
            renderer,
        ).index(atlas_index(heatmap, {}))
        assert "- 🔴 [`src/api`](src/api.md) 90: `writes-data`, `untested`, `core-dependency`" in text
        assert "tech-debt" not in text  # three labels per module, each worth an overall point
        assert "src/<x>" not in text.split("What drives")[1].split("| Module")[0]  # Low modules are left out


class TestMarkdownReportPresenter:
    """The Markdown summary: modules ranked by overall score, names escaped, or a note that there are none."""

    @pytest.mark.parametrize("ratings", [lf("mixed_ratings")], indirect=True, ids=["mixed"])
    def test_modules_are_ranked_and_their_names_escaped(
        self,
        heatmap,
        renderer,
    ):
        text = MarkdownReportPresenter(
            renderer,
        ).report(heatmap)
        rows = [line for line in text.splitlines() if line.startswith("| `")]
        assert rows[0].startswith("| `src/api`")
        assert "`src/<x>&y\\|z`" in text
        assert "⚪ N/A" in text

    @pytest.mark.parametrize("ratings", [lf("mixed_ratings")], indirect=True, ids=["mixed"])
    def test_each_module_shows_its_top_labels(
        self,
        heatmap,
        renderer,
    ):
        text = MarkdownReportPresenter(
            renderer,
        ).report(heatmap)
        assert "| Lines | Why |" in text
        assert text.count("`writes-data`, `untested`, `core-dependency` |") == 1

    @pytest.mark.parametrize("ratings", [[]], indirect=True, ids=["no modules"])
    def test_a_heat_map_without_modules(
        self,
        heatmap,
        renderer,
    ):
        assert "No Python source" in MarkdownReportPresenter(
            renderer,
        ).report(heatmap)


@pytest.mark.parametrize(
    "ratings",
    [[{"name": "src/x", "biz": 10, "effects": 10, "entropy": 10, "unverified": 10}]],
    indirect=True,
    ids=["calm"],
)
class TestRootPageWithoutRiskyModules:
    """The root page of a heat map whose modules are all below High: no list of what drives them."""

    def test_it_lists_nothing(
        self,
        heatmap,
        renderer,
    ):
        assert "What drives the riskiest" not in MarkdownAtlasPresenter(
            renderer,
        ).index(atlas_index(heatmap, {}))


@pytest.mark.parametrize(
    "ratings",
    [[{"name": "src/x", "loc": 1, "biz": 10, "effects": 10, "entropy": 10, "unverified": 10}]],
    indirect=True,
    ids=["one module"],
)
class TestSingularCounts:
    """A count of one reads in the singular, in the report's head."""

    def test_one_module_of_one_line(
        self,
        heatmap,
        renderer,
    ):
        text = MarkdownReportPresenter(
            renderer,
        ).report(heatmap)
        assert "· 1 module · 1 line\n" in text


@pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
class TestMarkdownAtlasPresenter:
    """The atlas as Markdown: a card per module with every section, and the index as a folder tree."""

    def test_a_card_shows_every_section(
        self,
        rating,
        policy,
        renderer,
    ):
        text = MarkdownAtlasPresenter(
            renderer,
        ).card(module_card(rating, {"src/api", "src/core"}, policy))
        assert text.startswith(CARD_MARKER + "\n# `src/api`\n")
        assert "[Atlas index](../README.md)" in text
        for heading in ("Why", "Depends on", "Depended on by", "Tests", "Hot spots"):
            assert "\n## %s\n" % heading in text
        assert "\n## Files\n" not in text
        assert f"** · {rating.loc} lines in {len(rating.source_files)} files\n" in text
        assert "| Aspect | Score |" in text
        assert "| ⚡ `writes-data` | `██████` 30.0 | Side Effects & Reversibility |" in text
        assert "- [`src/core`](core.md)" in text
        assert "- `scripts/run.py`\n" in text  # outside every module: no card
        assert "_19 more._" in text
        assert "| `f27` | `src/api/a.py:271` | 32 | 4 |" in text

    def test_minor_labels_go_on_one_line(
        self,
        rating,
        policy,
        renderer,
    ):
        card = module_card(rating, set(), policy.model_copy(update={"card_minor_share": 0.5}))
        text = MarkdownAtlasPresenter(
            renderer,
        ).card(card)
        assert card.minor
        assert "\n\nMinor: " + ", ".join(f"{label_name(label)} {label.weight:.1f}" for label in card.minor) in text
        assert "\n\nMinor: 🧪 `untested` 20.0" in text

    def test_the_index_rolls_up_each_folder(
        self,
        heatmap,
        renderer,
    ):
        text = MarkdownAtlasPresenter(
            renderer,
        ).index(atlas_index(heatmap, {}))
        assert text.startswith("<!-- fathom:atlas fingerprint=")
        assert "`main` at `abc1234`" in text
        assert "| **[`src/`](src/README.md)** | 🔴 Critical · 2 modules | `untested` ×2, `writes-data` ×1 |" in text
        assert "| &nbsp;&nbsp;[`api`](src/api.md) | 🔴 90 | `writes-data`, `untested` |" in text


@pytest.mark.parametrize(
    "ratings",
    [lfc(lambda specs: [*specs, {"name": "src/(files)"}], lf("atlas_ratings"))],
    indirect=True,
)
class TestFolderPage:
    """A folder's page: its summary quoted, a row per module or subfolder, riskiest first, and the way back."""

    def test_a_folder_lists_its_modules_linked_to_their_cards(
        self,
        heatmap,
        renderer,
    ):
        text = MarkdownAtlasPresenter(
            renderer,
        ).folder_page(folder_page("src", heatmap.modules))
        assert text.startswith(FOLDER_MARKER + "\n# `src/`\n\n| Module | Risk | What drives it |\n|---|---|---|\n")
        assert "| [`api`](api.md) | 🔴 Critical 90 | `writes-data`, `untested` |" in text
        assert "| [`(files)`](%28files%29.md) | 🟡 Moderate 40 |  |" in text
        assert text.endswith("\n[Atlas index](../README.md) · generated by fathom: don't edit.\n")

    def test_a_subfolder_links_to_its_page(
        self,
        heatmap,
        renderer,
    ):
        modules = [module.model_copy(update={"name": "app/" + module.name}) for module in heatmap.modules]
        text = MarkdownAtlasPresenter(
            renderer,
        ).folder_page(folder_page("app", modules))
        rows = [line for line in text.splitlines() if line.startswith("| [")]
        assert rows == [
            "| [`src/`](src/README.md) | 🔴 Critical 90 · 3 modules | `untested` ×2, `writes-data` ×1 |",
            "| [`tools`](tools.md) | 🟢 Low 5 |  |",
        ]

    def test_the_summary_comes_first_then_the_table(
        self,
        heatmap,
        renderer,
    ):
        text = MarkdownAtlasPresenter(
            renderer,
        ).folder_page(folder_page("src", heatmap.modules, "Serves  the API."))
        assert text.startswith(
            FOLDER_MARKER + "\n# `src/`\n\n> Serves the API.\n\n| Module | Risk | What drives it |\n"
        )
        assert page_summary(text) == "Serves the API."


@pytest.mark.parametrize(
    "ratings",
    [lfc(lambda specs: [*specs, {"name": "src/a (b)|<c>"}], lf("atlas_ratings"))],
    indirect=True,
)
class TestAtlasLinks:
    """Every link in the atlas, from the root page, a folder page or a card, names a page of the atlas."""

    def test_every_link_resolves(
        self,
        heatmap,
        policy,
        renderer,
    ):
        presenter = MarkdownAtlasPresenter(
            renderer,
        )
        carded = {module.name for module in heatmap.modules}
        pages = {card_path(m.name): presenter.card(module_card(m, carded, policy)) for m in heatmap.modules}
        for folder in page_folders(heatmap):
            pages[page_path(folder)] = presenter.folder_page(folder_page(folder, heatmap.modules))
        pages[INDEX] = presenter.index(atlas_index(heatmap, pages))
        links = [(path, target) for path, text in pages.items() for target in re.findall(r"\]\(([^)\s]+\.md)\)", text)]
        assert len(links) > 3 * len(carded)  # each card to the index and back, its folder page to it, and more
        for path, target in links:
            assert posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(target))) in pages, target
