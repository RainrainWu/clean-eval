"""The presenters (adaptor/presenters.py): the treemap layout, and the views they hand the renderer."""

import pytest
from pytest_lazy_fixtures import lf

from fathom.adaptor.presenters import (
    MarkdownAtlasPresenter,
    MarkdownReportPresenter,
    SvgDiagramPresenter,
    squarify,
)
from fathom.domain.view import Template
from fathom.use_cases.rules.atlas import (
    atlas_index,
    module_card,
)


class TestSquarify:
    """The squarified treemap layout: its tiles fill the canvas."""

    def test_squarify_fills_the_canvas_without_loss(
        self,
    ):
        rects = squarify([("a", 6000.0), ("b", 3000.0), ("c", 1000.0)], 0, 0, 100, 100)
        assert len(rects) == 3
        assert sum(width * height for payload, left, top, width, height in rects) == pytest.approx(10000.0)


@pytest.mark.parametrize("ratings", [lf("mixed_ratings")], indirect=True, ids=["mixed"])
class TestDiagramViews:
    """The treemap's view: a tile per module with its name escaped, and the text the renderer makes of it."""

    def test_a_tile_per_module_with_its_name_escaped(
        self,
        heatmap,
        renderer,
    ):
        assert (
            SvgDiagramPresenter(
                renderer,
            ).svg(heatmap)
            == "rendered"
        )
        view = renderer.render.call_args.args[0]
        assert view.template is Template.HEATMAP
        tiles = view.fields["tiles"]
        assert [tile.template for tile in tiles] == [Template.TILE] * 3
        assert "src/&lt;x&gt;&amp;y|z" in {tile.fields["name"] for tile in tiles}


@pytest.mark.parametrize("ratings", [lf("mixed_ratings")], indirect=True, ids=["mixed"])
class TestAtlasIndexViews:
    """The root page's view: the riskiest modules are a nested view, each linked to its card."""

    def test_the_riskiest_modules_link_to_their_cards(
        self,
        heatmap,
        renderer,
    ):
        MarkdownAtlasPresenter(
            renderer,
        ).index(atlas_index(heatmap, {}))
        view = renderer.render.call_args.args[0]
        assert (view.template, view.fields["diagram"]) == (Template.ATLAS_INDEX, "risk-heatmap.svg")
        (riskiest,) = view.fields["riskiest"]
        assert (
            riskiest.fields["lines"] == "- 🔴 [`src/api`](src/api.md) 90: `writes-data`, `untested`, `core-dependency`"
        )


@pytest.mark.parametrize("ratings", [[]], indirect=True, ids=["no modules"])
class TestReportViews:
    """The summary's view: a heat map without modules is the empty report."""

    def test_no_modules_is_the_empty_report(
        self,
        heatmap,
        renderer,
    ):
        MarkdownReportPresenter(
            renderer,
        ).report(heatmap)
        view = renderer.render.call_args.args[0]
        assert view.template is Template.EMPTY_REPORT
        assert view.fields["modules"] == "0 modules"


@pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
class TestCardViews:
    """A card's view: the functions no test reaches are a nested view."""

    def test_untested_functions_are_a_nested_view(
        self,
        rating,
        policy,
        renderer,
    ):
        MarkdownAtlasPresenter(
            renderer,
        ).card(module_card(rating, {"src/api", "src/core"}, policy))
        view = renderer.render.call_args.args[0]
        (untested,) = view.fields["untested"]
        assert untested.template is Template.UNTESTED_FUNCTIONS
        assert untested.fields["more"] == "\n\n_19 more._"
