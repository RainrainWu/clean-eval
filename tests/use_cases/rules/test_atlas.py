"""The atlas's rules (use_cases/rules/atlas.py): cards, the index, its fingerprint and stale cards."""

import pytest
from pytest_lazy_fixtures import lf

from fathom.domain.atlas import CardLink
from fathom.domain.rating import Label
from fathom.use_cases.rules.atlas import (
    CARD_FILES,
    CARD_MARKER,
    atlas_index,
    card_link,
    index_rows,
    module_card,
    stale_cards,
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

    def test_the_files_are_capped_largest_first(
        self,
        rating,
        policy,
    ):
        card = module_card(rating, {"src/api", "src/core"}, policy)
        assert (card.path, card.band) == ("src/api.md", band(90))
        assert len(card.files) == CARD_FILES
        assert card.more_files == 2
        assert card.files[0].loc == max(f.loc for f in rating.source_files)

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


@pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
class TestAtlasFingerprint:
    """The index's fingerprint covers what the atlas shows, not the commit or date it was rated at."""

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


class TestStaleCards:
    """Only a Markdown file that starts with the card marker, of a module the atlas no longer holds, is stale."""

    def test_only_unkept_cards_are_stale(
        self,
    ):
        listed = ["a.md", "b.md", "notes.md", "README.md", "img.svg", "x/c.py.md"]
        texts = {
            "a.md": CARD_MARKER + "\n",
            "b.md": CARD_MARKER + "\n",
            "notes.md": "# mine\n" + CARD_MARKER,
            "README.md": "<!-- fathom:atlas fingerprint=0123456789ab -->\n",
            "x/c.py.md": CARD_MARKER + "\n",
        }
        assert stale_cards(listed, texts, {"a.md"}) == ["b.md", "x/c.py.md"]
