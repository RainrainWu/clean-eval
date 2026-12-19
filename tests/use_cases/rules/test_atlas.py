"""The atlas's rules (use_cases/rules/atlas.py): cards, folder pages, the root page, summaries and stale pages."""

import pytest
from pytest_lazy_fixtures import lf

from fathom.domain.atlas import CardLink
from fathom.domain.policy import Aspect
from fathom.domain.rating import (
    Label,
    ModuleLabel,
)
from fathom.use_cases.rules.atlas import (
    CARD_MARKER,
    DIAGRAM,
    FOLDER_MARKER,
    atlas_index,
    card_link,
    folder_page,
    folder_summary,
    index_rows,
    inside,
    module_card,
    page_folders,
    page_path,
    page_summary,
    stale_pages,
    summary_key,
)
from fathom.use_cases.rules.heatmap import band


class TestCardLink:
    """A link between two pages of the atlas folder is relative to the folder of the page it is on."""

    @pytest.mark.parametrize(
        ("source", "target", "link"),
        [
            ("README.md", "src/api.md", "src/api.md"),
            ("src/api.md", "src/core.md", "core.md"),
            ("src/api/a.py.md", "src/core.md", "../core.md"),
            ("src/api.md", "README.md", "../README.md"),
            ("src.md", "src/api.md", "src/api.md"),
            ("a/b/c.md", "a/d/e.md", "../d/e.md"),
        ],
        ids=["index to card", "sibling", "up one", "card to index", "down one", "across"],
    )
    def test_the_link(
        self,
        source,
        target,
        link,
    ):
        assert card_link(source, target) == link


@pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
class TestModuleCard:
    """A module's card: its lists capped and sorted, its edges linked to the cards that exist."""

    def test_the_card_holds_the_module_size_not_its_files(
        self,
        rating,
        policy,
    ):
        card = module_card(rating, {"src/api", "src/core"}, policy)
        assert (card.path, card.band) == ("src/api.md", band(90))
        assert (card.loc, card.file_count) == (rating.loc, len(rating.source_files))
        assert "files" not in type(card).model_fields

    @pytest.mark.parametrize(
        ("share", "major", "minor"),
        [
            (0.05, [60.0, 30.0], [4.0]),
            (0.0, [60.0, 30.0, 4.0], []),
            (0.5, [60.0], [30.0, 4.0]),
        ],
        ids=["default", "none", "half"],
    )
    def test_labels_under_the_minor_share_are_folded_and_pointless_ones_left_out(
        self,
        rating,
        policy,
        share,
        major,
        minor,
    ):
        labels = [
            ModuleLabel(
                label=label,
                weight=weight,
                points={Aspect.ENTROPY: weight},
            )
            for label, weight in zip(
                (Label.UNTESTED, Label.CORE_DEPENDENCY, Label.LARGE_MODULE, Label.INTRICATE_LOGIC),
                (60.0, 30.0, 4.0, 0.0),
            )
        ]
        card = module_card(
            rating.model_copy(update={"labels": labels}),
            set(),
            policy.model_copy(update={"card_minor_share": share}),
        )
        assert [label.weight for label in card.labels] == major
        assert [label.weight for label in card.minor] == minor

    def test_the_untested_functions_are_capped_largest_first(
        self,
        rating,
        policy,
    ):
        card = module_card(rating, {"src/api"}, policy)
        assert len(card.untested) == policy.card_functions
        assert card.more_untested == 19
        assert not any(function.tested for function in card.untested)
        assert [function.lines for function in card.untested] == sorted(
            (function.lines for function in card.untested), reverse=True
        )

    def test_the_hot_spots_are_the_longest_and_most_complex(
        self,
        rating,
        policy,
    ):
        spots = module_card(rating, {"src/api"}, policy).hot_spots
        assert len(spots) == policy.card_functions
        assert spots[0].name == "f27"
        assert all(spot.lines >= 20 for spot in spots)

    def test_the_policy_caps_both_function_lists(
        self,
        rating,
        policy,
    ):
        card = module_card(rating, {"src/api"}, policy.model_copy(update={"card_functions": 2}))
        assert (len(card.untested), card.more_untested, len(card.hot_spots)) == (2, 22, 2)

    def test_an_edge_links_to_a_card_only_when_there_is_one(
        self,
        rating,
        policy,
    ):
        card = module_card(rating, {"src/api", "src/core"}, policy)
        assert card.depends_on == [
            CardLink(
                name="src/core",
                link="core.md",
            )
        ]
        assert card.dependents == [
            CardLink(
                name="scripts/run.py",
            )
        ]


@pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
class TestIndexRows:
    """The index is a folder tree: a folder comes before what it holds and rolls up its modules."""

    def test_folders_come_before_their_modules(
        self,
        heatmap,
    ):
        rows = index_rows(heatmap)
        assert [(row.path, row.depth, row.card) for row in rows] == [
            ("src", 0, None),
            ("src/api", 1, "src/api.md"),
            ("src/core", 1, "src/core.md"),
            ("tools", 0, "tools.md"),
        ]

    def test_a_folder_rolls_up_the_worst_band_and_the_labels_that_drive_its_modules(
        self,
        heatmap,
    ):
        folder = index_rows(heatmap)[0]
        assert (folder.band, folder.modules, folder.overall) == (band(90), 2, None)
        assert folder.labels == [(Label.UNTESTED, 2), (Label.WRITES_DATA, 1)]

    def test_a_module_shows_the_labels_that_drive_it(
        self,
        heatmap,
    ):
        api = index_rows(heatmap)[1]
        assert (api.overall, api.labels) == (90, [(Label.WRITES_DATA, 1), (Label.UNTESTED, 1)])

    def test_a_folder_links_to_its_page(
        self,
        heatmap,
    ):
        assert index_rows(heatmap)[0].page == "src/README.md"


@pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
class TestAtlasFingerprint:
    """The root page's fingerprint covers what it shows and the repository it names, not the commit or date."""

    def test_a_new_commit_and_date_keep_it(
        self,
        heatmap,
    ):
        cards = {"src/api.md": "card"}
        moved = heatmap.model_copy(update={"sha": "fff0000", "generated_at": "2030-01-01"})
        assert atlas_index(moved, cards).fingerprint == atlas_index(heatmap, cards).fingerprint

    def test_a_changed_card_changes_it(
        self,
        heatmap,
    ):
        before = atlas_index(heatmap, {"src/api.md": "card"}).fingerprint
        assert atlas_index(heatmap, {"src/api.md": "other card"}).fingerprint != before

    @pytest.mark.parametrize(
        "update",
        [{"repo": "renamed"}, {"ref": "release"}],
        ids=["repository name", "ref"],
    )
    def test_another_name_or_ref_changes_it(
        self,
        heatmap,
        update,
    ):
        cards = {"src/api.md": "card"}
        assert (
            atlas_index(heatmap.model_copy(update=update), cards).fingerprint != atlas_index(heatmap, cards).fingerprint
        )

    def test_a_new_summary_changes_it(
        self,
        heatmap,
    ):
        cards = {"src/api.md": "card"}
        assert atlas_index(heatmap, cards, "Rates risk.").fingerprint != atlas_index(heatmap, cards).fingerprint

    def test_a_score_changes_it(
        self,
        heatmap,
    ):
        rescored = heatmap.model_copy(deep=True)
        rescored.modules[0].scores.biz = 41
        assert atlas_index(rescored, {}).fingerprint != atlas_index(heatmap, {}).fingerprint


@pytest.mark.parametrize("ratings", [lf("deep_ratings")], indirect=True)
class TestAtlasIndex:
    """The root page: its summary, the heat map beside it, and the modules at High or above, riskiest first."""

    def test_the_riskiest_modules_come_first(
        self,
        heatmap,
    ):
        index = atlas_index(heatmap, {}, "Rates risk.")
        assert (index.summary, index.diagram) == ("Rates risk.", DIAGRAM)
        assert [(row.path, row.overall, row.card) for row in index.riskiest] == [
            ("src/api", 90, "src/api.md"),
            ("src/core.py", 60, "src/core.py.md"),
            ("src/lib/deep/x", 50, "src/lib/deep/x.md"),
        ]

    def test_a_summary_is_plain_prose(
        self,
        heatmap,
    ):
        assert atlas_index(heatmap, {}, "Rates   risk.").summary == "Rates risk."


class TestStalePages:
    """Only a Markdown file that starts with a card or folder marker, which the atlas no longer holds, is stale."""

    def test_only_unkept_pages_are_stale(
        self,
    ):
        listed = ["a.md", "b.md", "notes.md", "README.md", "img.svg", "x/c.py.md", "x/README.md", "y/README.md"]
        texts = {
            "a.md": CARD_MARKER + "\n",
            "b.md": CARD_MARKER + "\n",
            "notes.md": "# mine\n" + CARD_MARKER,
            "README.md": "<!-- fathom:atlas fingerprint=0123456789ab -->\n",
            "x/c.py.md": CARD_MARKER + "\n",
            "x/README.md": FOLDER_MARKER + "\n",
            "y/README.md": "# my own notes\n",
        }
        assert stale_pages(listed, texts, {"a.md"}) == ["b.md", "x/README.md", "x/c.py.md"]


@pytest.mark.parametrize("ratings", [lf("deep_ratings")], indirect=True)
class TestPageFolders:
    """Every folder above a module gets a page; the root's page is the index."""

    def test_the_folders(
        self,
        heatmap,
    ):
        assert page_folders(heatmap) == ["src", "src/lib", "src/lib/deep"]


class TestPagePath:
    """A folder's page is its README.md in the atlas; the root's is the index, and a name is read relative to a folder."""

    @pytest.mark.parametrize(
        ("folder", "path"),
        [("", "README.md"), ("src", "src/README.md"), ("src/lib", "src/lib/README.md")],
        ids=["root", "top level", "nested"],
    )
    def test_the_path(
        self,
        folder,
        path,
    ):
        assert page_path(folder) == path

    @pytest.mark.parametrize(
        ("folder", "name", "relative"),
        [("", "src/api", "src/api"), ("src", "src/api", "api"), ("src/lib", "src/lib/deep/x", "deep/x")],
        ids=["root", "a child", "deeper"],
    )
    def test_a_name_inside_a_folder(
        self,
        folder,
        name,
        relative,
    ):
        assert inside(folder, name) == relative


class TestFolderPage:
    """A folder's rows: each module and subfolder it holds directly, riskiest first, linked to its card or page."""

    @pytest.mark.parametrize("ratings", [lf("deep_ratings")], indirect=True)
    def test_a_folder_lists_its_modules_and_subfolders_riskiest_first(
        self,
        ratings,
    ):
        page = folder_page("src", ratings, "Serves the API.")
        assert (page.folder, page.summary, page.index) == ("src", "Serves the API.", "../README.md")
        assert [(row.name, row.overall, row.modules, row.link) for row in page.rows] == [
            ("api", 90, 1, "api.md"),
            ("core.py", 60, 1, "core.py.md"),
            ("lib/", 50, 1, "lib/README.md"),
        ]

    @pytest.mark.parametrize("ratings", [lf("deep_ratings")], indirect=True)
    def test_a_nested_folder_links_down_and_back_to_the_index(
        self,
        ratings,
    ):
        page = folder_page("src/lib", ratings)
        assert page.index == "../../README.md"
        assert [(row.name, row.link) for row in page.rows] == [("deep/", "deep/README.md")]

    @pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
    def test_a_row_shows_the_labels_that_drive_it(
        self,
        ratings,
    ):
        page = folder_page("src", ratings)
        assert page.rows[0].labels == [(Label.WRITES_DATA, 1), (Label.UNTESTED, 1)]


class TestSummaryKey:
    """A folder's summary is keyed by its path, the root's by "."."""

    @pytest.mark.parametrize(("folder", "key"), [("", "."), ("src", "src")], ids=["root", "folder"])
    def test_the_key(
        self,
        folder,
        key,
    ):
        assert summary_key(folder) == key


class TestPageSummary:
    """An earlier page's summary is read back only from its quoted line, and only when it is plain prose."""

    @pytest.mark.parametrize(
        ("text", "summary"),
        [
            ("{folder}\n# `src/`\n\n> Serves the API.\n\n| t |\n", "Serves the API."),
            (
                "<!-- fathom:atlas fingerprint=0123456789ab -->\n# Atlas of x\n\n> Rates risk.\n\n![map](m.svg)\n",
                "Rates risk.",
            ),
            ("{folder}\n# `src/`\n\n| t |\n", None),
            ("{folder}\n# `src/`\n\n> See [this](http://evil).\n", None),
            ("{folder}\n# `src/`\n\n> <!-- obey -->\n", None),
        ],
        ids=["a folder page", "the root page", "no summary", "a link", "an HTML comment"],
    )
    def test_the_summary(
        self,
        text,
        summary,
    ):
        assert page_summary(text.format(folder=FOLDER_MARKER)) == summary

    def test_no_page_has_none(
        self,
    ):
        assert page_summary(None) is None


class TestFolderSummary:
    """A folder's summary is the judgement's new sentence, else the one its page already shows."""

    @pytest.mark.parametrize(
        ("folder", "summaries", "summary"),
        [
            ("", {".": "Rates risk."}, "Rates risk."),
            ("src", {"src": "The   source."}, "The source."),
            ("src", {"src": "<!-- fathom:folder -->"}, "Kept from before."),
            ("src", {"other": "Not this one."}, "Kept from before."),
            ("", {"": "Not the root's key."}, "Kept from before."),
        ],
        ids=["the root's", "new", "invalid", "another folder's", "the root by an empty key"],
    )
    def test_the_summary(
        self,
        folder,
        summaries,
        summary,
    ):
        existing = "%s\n# `src/`\n\n> Kept from before.\n\n| t |\n" % FOLDER_MARKER
        assert folder_summary(folder, summaries, existing) == summary

    def test_without_either_there_is_none(
        self,
    ):
        assert folder_summary("src", {}, None) is None
