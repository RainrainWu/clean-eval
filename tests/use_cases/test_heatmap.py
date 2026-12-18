"""The heat map's use cases (use_cases/heatmap.py), with their dependencies mocked: the sources a rating reads, rating
a snapshot, a working tree (with its coverage) or a revision, the agent's levels, summarizing, and refreshing the
README."""

from unittest.mock import call

import pytest
from pytest_lazy_fixtures import (
    lf,
    lfc,
)

from fathom.domain.errors import NoSourceFiles
from fathom.domain.policy import Aspect
from fathom.domain.rating import (
    LineCoverage,
    Sources,
)
from fathom.use_cases.heatmap import (
    agent_judgement,
    build_graph,
    coverage_note,
    publish_agents_md,
    publish_atlas,
    rate,
    rate_revision,
    rate_working_tree,
    read_revision,
    read_working_tree,
    signals_of,
    summarize_heatmap,
    update_readme,
)
from fathom.use_cases.rules.agents import AGENTS_MARKERS
from fathom.use_cases.rules.atlas import CARD_MARKER
from tests.use_cases.fakes import MemoryGit


@pytest.mark.parametrize("history", [lf("sources_history")], indirect=True)
class TestSources:
    """A history and a working tree that differs from it: what a rating reads of each."""

    @pytest.mark.parametrize(
        ("git", "files", "links"),
        [({"ls_files.return_value": lf("tracked_paths")}, lf("working_tree_files"), lf("staged_symlink"))],
        indirect=True,
    )
    def test_a_working_tree_is_its_tracked_source_files_as_they_are_on_disk(
        self,
        git,
        fs,
        language,
        policy,
        shas,
        edited_source,
    ):
        sources = read_working_tree(git, fs, [language], policy)
        snapshot, by_path = sources.snapshot, {source.path: source for source in sources.files}
        assert sorted(by_path) == ["src/a.py", "tests/test_a.py"]  # not generated, linked, gone, huge or untracked
        assert by_path["src/a.py"].text == edited_source
        assert by_path["src/a.py"].blob == MemoryGit.blob_id(edited_source)  # git's id: caches are shared
        assert by_path["tests/test_a.py"].is_test
        assert {source.language for source in sources.files} == {"python"}
        assert (snapshot.repo, snapshot.ref, snapshot.sha, snapshot.root) == ("demo", "main", shas[-1][:7], "/repo")
        assert fs.read_text.call_args_list == [call("/repo/src/a.py"), call("/repo/tests/test_a.py")]  # nothing else

    def test_a_revision_is_read_from_git_objects_sharing_their_contents(
        self,
        git,
        language,
        policy,
        shas,
        first_commit_files,
        second_commit_files,
    ):
        blobs = {}
        old = read_revision(git, [language], shas[0], policy, blobs)
        assert {source.path: source.text for source in old.files} == first_commit_files
        assert (old.snapshot.ref, old.snapshot.sha, len(blobs)) == (shas[0], shas[0][:7], 2)
        head = read_revision(git, [language], "HEAD", policy, blobs).files
        # not generated or huge
        assert sorted(source.path for source in head) == ["src/a.py", "src/gone.py", "tests/test_a.py"]
        # the unchanged test file is read once
        assert len(blobs) == 4
        assert git.read_blobs.call_args_list == [
            call(
                [
                    MemoryGit.blob_id(first_commit_files["src/a.py"]),
                    MemoryGit.blob_id(first_commit_files["tests/test_a.py"]),
                ]
            ),
            call(
                [
                    MemoryGit.blob_id(second_commit_files["src/a.py"]),
                    MemoryGit.blob_id(second_commit_files["src/gone.py"]),
                ]
            ),
        ]


class TestRate:
    """The rating itself: a pure function of a snapshot's files and their knowledge graph."""

    @pytest.mark.parametrize(
        ("source_files", "graph"), [(lf("api_and_core_sources"), lf("api_and_core_graph"))], indirect=True
    )
    def test_rates_every_module(
        self,
        demo_sources,
        graph,
        language,
        policy,
        today,
    ):
        rated = rate(demo_sources, graph, [language], policy, today, None, None, 2)  # no coverage or cache; depth 2
        assert (rated.repo, rated.ref, rated.sha, rated.generated_at) == ("demo", "main", "abc1234", today)
        assert rated.policy_version == 2
        # largest first; tests are not modules
        assert [module.name for module in rated.modules] == ["src/api", "src/core"]
        api, core = rated.modules
        assert api.facts is not None
        assert core.facts is not None
        assert (api.loc, api.tests.functions, api.tests.tested, api.tests.scales) == (600, 1, 1, {"unit": 1})
        assert api.baseline.model_dump() == api.scores.model_dump(exclude={"overall"})
        assert (api.facts.funcs, api.facts.typed_share) == ([(2, 1)], 1.0)  # read from the source text
        assert core.facts.effect_counts == {"db_write": 2}
        assert core.facts.effect_examples == {"db_write": "src/core/c.py:2"}
        assert core.facts.fan_in == 1
        assert (api.depends_on, api.dependents, core.depends_on, core.dependents) == (["src/core"], [], [], ["src/api"])
        assert [(f.path, f.loc) for f in api.source_files] == [("src/api/a.py", 300), ("src/api/b.py", 300)]
        assert [(f.name, f.file, f.line, f.tested) for f in api.functions] == [("f", "src/api/a.py", 1, True)]
        assert rated.notes[0].startswith("Knowledge graph (fake): 2 nodes")
        assert rated.loc_total == 700

    @pytest.mark.parametrize(
        ("source_files", "graph", "policy"),
        [(lf("api_and_core_sources"), lf("api_and_core_graph"), {"exclude": ["src/core/*"]})],
        indirect=True,
    )
    def test_excluded_code_is_not_rated(
        self,
        demo_sources,
        graph,
        language,
        policy,
        today,
    ):
        names = [module.name for module in rate(demo_sources, graph, [language], policy, today, None, None, 2).modules]
        assert names
        assert not any("core" in name for name in names), names

    @pytest.mark.parametrize(
        ("source_files", "graph", "policy"),
        [(lf("api_and_core_sources"), lf("api_and_core_graph"), {"include": ["src/core/*"]})],
        indirect=True,
    )
    def test_only_included_code_is_rated_and_what_is_outside_still_depends_on_it(
        self,
        demo_sources,
        graph,
        language,
        policy,
        today,
    ):
        rated = rate(demo_sources, graph, [language], policy, today, None, None, 2)
        (core,) = rated.modules
        assert core.loc == 100
        assert core.facts is not None
        assert core.facts.fan_in == 1
        assert rated.loc_total == 100
        assert rated.notes[1].startswith("Scope: only src/core/* are rated")

    @pytest.mark.parametrize(
        ("source_files", "graph", "policy"),
        [(lf("api_and_core_sources"), lf("api_and_core_graph"), {"include": ["nowhere/*"]})],
        indirect=True,
    )
    def test_an_include_that_matches_nothing_is_named_in_the_error(
        self,
        demo_sources,
        graph,
        language,
        policy,
        today,
    ):
        with pytest.raises(NoSourceFiles, match=r"no source files \(python\) within include \(nowhere/\*\)"):
            rate(demo_sources, graph, [language], policy, today)

    @pytest.mark.parametrize(
        ("source_files", "graph"),
        [([], lf("api_and_core_graph")), ([lf("unit_test_file")], lf("api_and_core_graph"))],
        indirect=True,
        ids=["no files", "tests only"],
    )
    def test_no_source_to_rate(
        self,
        demo_sources,
        graph,
        language,
        policy,
        today,
    ):
        with pytest.raises(NoSourceFiles):
            rate(demo_sources, graph, [language], policy, today)


@pytest.mark.parametrize("source_files", [lf("api_and_core_sources")], indirect=True)
class TestCoverageNote:
    """The note on what Unverified read: the report, if any, and how many rated files it covered."""

    @pytest.mark.parametrize(
        ("coverage", "note"),
        [
            (None, "no coverage report found"),
            ({}, "no coverage report found"),
            ({"report": "cov.xml", "line_rates": {"x.py": 1}}, "cov.xml covers none of the 3 rated files"),
            ({"report": "cov.xml", "line_rates": {"src/api/a.py": 1}}, "cov.xml, which covers 1 of the 3 rated files"),
        ],
        ids=["none", "not found", "matches none", "covers one"],
    )
    def test_the_note(
        self,
        source_files,
        coverage,
        note,
    ):
        found = None if coverage is None else LineCoverage.model_validate(coverage)
        src = [source for source in source_files if not source.is_test]
        assert note in coverage_note(found, src)


class TestRateWorkingTree:
    """A working tree is read through Git and the FileSystem, and rated with the built-in graph and the line coverage of
    its CoverageReport."""

    @pytest.mark.parametrize(
        ("history", "files", "coverage"),
        [(lf("core_history"), lf("core_checkout"), lf("core_line_rates"))],
        indirect=True,
    )
    def test_with_the_builtin_graph_and_coverage(
        self,
        git,
        fs,
        language,
        coverage,
        clock,
        policy,
        today,
    ):
        rated = rate_working_tree(git, fs, [language], coverage, clock, policy)
        coverage.line_rates.assert_called_once_with("/repo", None)
        assert (rated.generated_at, [module.name for module in rated.modules]) == (today, ["src"])
        module_facts = rated.modules[0].facts
        assert module_facts is not None
        assert (module_facts.line_rate, rated.modules[0].tests.tested) == (0.5, 1)
        assert rated.notes[0].startswith("Knowledge graph (built-in)")
        assert "coverage report coverage.xml, which covers 1 of the 1 rated files" in rated.notes[-1]

    @pytest.mark.parametrize(("history", "files"), [(lf("docs_only_history"), lf("docs_only_checkout"))], indirect=True)
    def test_without_source(
        self,
        git,
        fs,
        language,
        coverage,
        clock,
        policy,
    ):
        with pytest.raises(NoSourceFiles):
            rate_working_tree(git, fs, [language], coverage, clock, policy)


class TestRateRevision:
    """A revision is read from git objects alone; a RatingCache shares the work across revisions."""

    @pytest.mark.parametrize("history", [lf("two_commit_core_history")], indirect=True)
    def test_revisions_share_their_work_through_the_cache(
        self,
        git,
        language,
        clock,
        policy,
        rating_cache,
        shas,
        today,
        core_source,
        core_test_source,
        added_module_source,
    ):
        first, second = shas
        old = rate_revision(git, [language], clock, first, policy, rating_cache)
        assert (old.ref, old.sha, old.generated_at, old.modules[0].files) == (first, first[:7], today, 1)
        assert len(rating_cache.blobs) == 2
        rate_revision(git, [language], clock, second, policy, rating_cache)
        # the unchanged files are read and parsed once
        assert (len(rating_cache.blobs), len(rating_cache.syntax)) == (3, 3)
        assert language.syntax.call_count == 3
        assert git.read_blobs.call_args_list == [
            call([MemoryGit.blob_id(core_source), MemoryGit.blob_id(core_test_source)]),
            call([MemoryGit.blob_id(added_module_source)]),
        ]

    @pytest.mark.parametrize("history", [lf("docs_only_history")], indirect=True)
    def test_without_source(
        self,
        git,
        language,
        clock,
        policy,
        rating_cache,
    ):
        with pytest.raises(NoSourceFiles):
            rate_revision(git, [language], clock, "HEAD", policy, rating_cache)


class TestAnalysis:
    """What each file's language reads in it, cached by language and content: its syntax, for the knowledge graph, and
    its signals."""

    @pytest.mark.parametrize("source_files", [lf("package_repository_files")], indirect=True)
    def test_the_graph_is_built_from_what_the_language_reads(
        self,
        source_files,
        demo_snapshot,
        language,
        rating_cache,
    ):
        sources = Sources(
            snapshot=demo_snapshot,
            files=source_files,
        )
        built = build_graph(sources, [language], rating_cache.syntax)
        language.links.assert_called_once()
        assert built.links["src/pkg/core.py"] == {"src/pkg/util.py"}
        assert built.nodes["src/pkg/core.py::Svc.go"] == ("Function", "src/pkg/core.py", False)
        assert language.reexports.call_count == len(source_files)
        assert all(key.startswith("python:") for key in rating_cache.syntax)
        build_graph(sources, [language], rating_cache.syntax)
        assert language.syntax.call_count == len(source_files)  # each content read once

    @pytest.mark.parametrize("source_files", [[lf("todo_file")]], indirect=True)
    def test_signals_are_cached_per_language_and_content(
        self,
        source_files,
        language,
        rating_cache,
    ):
        (source_file,) = source_files
        signals = signals_of(source_files, [language], rating_cache.signals)[source_file.path]
        assert signals.todo == 2
        renamed = source_file.model_copy(update={"path": "renamed.py", "text": "ignored"})  # the same content id
        assert signals_of([renamed], [language], rating_cache.signals)["renamed.py"] is signals
        language.stats.assert_called_once_with(source_file.text)


class TestSummarizeHeatmap:
    """Summarizing a heat map: the reviewer's levels are applied first, then the ReportPresenter reports on it."""

    @pytest.mark.parametrize(
        ("report_presenter", "judgement"),
        # a report that says how many modules were judged when it was asked (str.format reads them off the heat map)
        [({"report.side_effect": "{0.judged_modules} judged".format}, lf("critical_business_levels"))],
        indirect=True,
    )
    def test_levels_are_applied_before_summarizing(
        self,
        report_presenter,
        heatmap,
        judgement,
        policy,
    ):
        final, text = summarize_heatmap(report_presenter, heatmap, judgement, policy)
        assert (text, final.judged_modules) == ("1 judged", 1)
        assert final.modules[0].scores.biz >= 75
        report_presenter.report.assert_called_once_with(final)


@pytest.mark.parametrize(
    ("files", "diagram_presenter"), [({lf("readme_path"): "# Demo\n"}, lf("diagram_replies"))], indirect=True
)
class TestUpdateReadme:
    """Refreshing the README's heat-map section and its diagram: written when the ratings change, and not otherwise."""

    def test_the_first_heat_map_is_added(
        self,
        fs,
        memory_fs,
        diagram_presenter,
        heatmap,
        policy,
        readme_path,
        svg_path,
    ):
        first = update_readme(fs, diagram_presenter, readme_path, svg_path, heatmap, None, policy)
        assert (first.changed, first.action) == (True, "ADD")
        assert (
            "![map](docs/risk-heatmap.svg)\n<!-- fathom:fingerprint=%s -->" % first.fingerprint
            in memory_fs.read_text(readme_path)
        )
        assert memory_fs.read_text(svg_path) == "<svg/>"

    def test_the_same_ratings_write_nothing(
        self,
        fs,
        diagram_presenter,
        heatmap,
        policy,
        readme_path,
        svg_path,
    ):
        first = update_readme(fs, diagram_presenter, readme_path, svg_path, heatmap, None, policy)
        again = update_readme(fs, diagram_presenter, readme_path, svg_path, heatmap, None, policy)
        assert not again.changed
        assert again.fingerprint == first.fingerprint
        assert fs.write_text.call_count == 2  # the diagram and the README, by the first update only

    def test_a_deleted_diagram_is_rewritten_though_the_ratings_match(
        self,
        fs,
        memory_fs,
        diagram_presenter,
        heatmap,
        policy,
        readme_path,
        svg_path,
    ):
        update_readme(fs, diagram_presenter, readme_path, svg_path, heatmap, None, policy)
        memory_fs.remove(svg_path)
        assert update_readme(fs, diagram_presenter, readme_path, svg_path, heatmap, None, policy).changed
        assert memory_fs.read_text(svg_path) == "<svg/>"

    def test_moved_ratings_update_the_section(
        self,
        fs,
        diagram_presenter,
        heatmap,
        policy,
        readme_path,
        svg_path,
    ):
        update_readme(fs, diagram_presenter, readme_path, svg_path, heatmap, None, policy)
        moved = heatmap.model_copy(deep=True)
        moved.modules[0].scores.biz = 90
        update = update_readme(fs, diagram_presenter, readme_path, svg_path, moved, None, policy)
        assert (update.changed, update.action) == (True, "UPDATE")

    def test_the_image_is_linked_relative_to_the_readme(
        self,
        fs,
        memory_fs,
        diagram_presenter,
        heatmap,
        policy,
        svg_path,
    ):
        update_readme(fs, diagram_presenter, "/repo/docs/README.md", svg_path, heatmap, None, policy)
        text = memory_fs.read_text("/repo/docs/README.md")
        assert "![map](risk-heatmap.svg)" in text
        assert text.endswith("\n")


@pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
class TestPublishAtlas:
    """Refreshing the atlas folder: a card per module and the index, written when they change and not otherwise."""

    def test_the_first_atlas_writes_every_card_and_the_index(
        self,
        fs,
        memory_fs,
        atlas_presenter,
        heatmap,
        policy,
        atlas_folder,
    ):
        update = publish_atlas(fs, atlas_presenter, atlas_folder, heatmap, policy)
        assert update.written == ["src/api.md", "src/core.md", "tools.md", "README.md"]
        assert (update.removed, update.changed) == ([], True)
        assert memory_fs.read_text(atlas_folder + "/src/api.md").endswith("# src/api\n")
        assert memory_fs.read_text(atlas_folder + "/README.md").startswith("<!-- fathom:atlas fingerprint=")

    def test_the_same_ratings_write_nothing(
        self,
        fs,
        atlas_presenter,
        heatmap,
        policy,
        atlas_folder,
    ):
        publish_atlas(fs, atlas_presenter, atlas_folder, heatmap, policy)
        again = publish_atlas(fs, atlas_presenter, atlas_folder, heatmap, policy)
        assert not again.changed
        assert fs.write_text.call_count == 4  # by the first refresh only
        fs.remove.assert_not_called()

    def test_a_new_commit_rewrites_nothing(
        self,
        fs,
        atlas_presenter,
        heatmap,
        policy,
        atlas_folder,
    ):
        publish_atlas(fs, atlas_presenter, atlas_folder, heatmap, policy)
        moved = heatmap.model_copy(update={"sha": "fff0000", "generated_at": "2030-01-01"})
        assert not publish_atlas(fs, atlas_presenter, atlas_folder, moved, policy).changed

    def test_a_changed_module_rewrites_its_card_and_the_index(
        self,
        fs,
        atlas_presenter,
        heatmap,
        policy,
        atlas_folder,
    ):
        publish_atlas(fs, atlas_presenter, atlas_folder, heatmap, policy)
        atlas_presenter.card.side_effect = lambda card: "%s\n# %s, changed\n" % (CARD_MARKER, card.module)
        heatmap.modules = heatmap.modules[2:]
        assert publish_atlas(fs, atlas_presenter, atlas_folder, heatmap, policy).written == ["tools.md", "README.md"]

    @pytest.mark.parametrize("files", [lf("stale_atlas_files")], indirect=True)
    def test_a_removed_module_loses_its_card_and_other_files_stay(
        self,
        fs,
        memory_fs,
        atlas_presenter,
        heatmap,
        policy,
        atlas_folder,
    ):
        update = publish_atlas(fs, atlas_presenter, atlas_folder, heatmap, policy)
        assert update.removed == ["src/gone.md"]
        assert not memory_fs.is_file(atlas_folder + "/src/gone.md")
        assert memory_fs.is_file(atlas_folder + "/notes.md")
        assert memory_fs.is_file(atlas_folder + "/src/old.txt")


@pytest.mark.parametrize("ratings", [lf("atlas_ratings")], indirect=True)
class TestPublishAgentsMd:
    """Each folder's risk map in its AGENTS.md, down to the depth: written when it changes, taken out when a folder no
    longer gets one, and nothing else of the file touched."""

    @pytest.mark.parametrize(
        ("depth", "written"),
        [
            (None, []),
            (0, ["AGENTS.md"]),
            (1, ["AGENTS.md", "src/AGENTS.md"]),
            (2, ["AGENTS.md", "src/AGENTS.md"]),
        ],
        ids=["off", "0", "1", "2"],
    )
    def test_the_folders_within_the_depth_get_a_map(
        self,
        fs,
        atlas_presenter,
        heatmap,
        depth,
        written,
    ):
        update, skipped = publish_agents_md(fs, atlas_presenter, "/repo", heatmap, depth, "docs/atlas", {})
        assert (update.written, update.removed, skipped) == (written, [], [])

    def test_a_map_links_to_the_cards_and_the_maps_below(
        self,
        fs,
        memory_fs,
        atlas_presenter,
        heatmap,
    ):
        publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 1, "docs/atlas", {})
        root = memory_fs.read_text("/repo/AGENTS.md")
        assert root == "%s\nsrc/=src/AGENTS.md tools=docs/atlas/tools.md\n%s\n" % AGENTS_MARKERS
        src = memory_fs.read_text("/repo/src/AGENTS.md")
        assert "api=../docs/atlas/src/api.md core=../docs/atlas/src/core.md" in src

    def test_the_same_ratings_write_nothing(
        self,
        fs,
        atlas_presenter,
        heatmap,
    ):
        publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 2, "docs/atlas", {})
        again, _ = publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 2, "docs/atlas", {})
        assert not again.changed
        assert fs.write_text.call_count == 2  # by the first refresh only

    @pytest.mark.parametrize("files", [lf("agents_md_files")], indirect=True)
    def test_a_section_is_replaced_in_place(
        self,
        fs,
        memory_fs,
        atlas_presenter,
        heatmap,
    ):
        publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 0, "docs/atlas", {})
        text = memory_fs.read_text("/repo/AGENTS.md")
        assert text.startswith("# Rules\n\nKeep it  tidy.\n\n%s\nsrc/=" % AGENTS_MARKERS[0])
        assert text.endswith("%s\n\n## After\n" % AGENTS_MARKERS[1])

    @pytest.mark.parametrize("files", [lf("agents_md_files")], indirect=True)
    def test_a_summary_goes_first_and_bytes_outside_the_markers_stay(
        self,
        fs,
        memory_fs,
        atlas_presenter,
        heatmap,
        folder_summaries,
    ):
        update, _ = publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 1, "docs/atlas", folder_summaries)
        assert update.written == ["AGENTS.md", "src/AGENTS.md"]
        text = memory_fs.read_text("/repo/AGENTS.md")
        assert (
            text
            == "# Rules\n\nKeep it  tidy.\n\n%s\nRates the shop.\n\nsrc/=src/AGENTS.md tools=docs/atlas/tools.md\n%s\n\n## After\n"
            % AGENTS_MARKERS
        )
        assert memory_fs.read_text("/repo/src/AGENTS.md").startswith(AGENTS_MARKERS[0] + "\nServes the shop.\n\n")
        assert not memory_fs.exists("/repo/src/core/AGENTS.md")
        assert memory_fs.read_text("/repo/src/api/AGENTS.md") == "# The API\n"

    def test_a_static_run_keeps_the_summaries_and_writes_nothing(
        self,
        fs,
        memory_fs,
        atlas_presenter,
        heatmap,
        folder_summaries,
    ):
        publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 1, "docs/atlas", folder_summaries)
        before = memory_fs.read_text("/repo/AGENTS.md")
        again, _ = publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 1, "docs/atlas", {})
        assert not again.changed
        assert memory_fs.read_text("/repo/AGENTS.md") == before

    def test_a_new_summary_replaces_the_one_kept(
        self,
        fs,
        memory_fs,
        atlas_presenter,
        heatmap,
        folder_summaries,
    ):
        publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 1, "docs/atlas", folder_summaries)
        again, _ = publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 1, "docs/atlas", {".": "Sells things."})
        assert again.written == ["AGENTS.md"]
        assert "\nSells things.\n\n" in memory_fs.read_text("/repo/AGENTS.md")
        assert "\nServes the shop.\n\n" in memory_fs.read_text("/repo/src/AGENTS.md")

    @pytest.mark.parametrize("files", [lf("agents_md_files")], indirect=True)
    def test_a_folder_beyond_the_depth_loses_its_section_and_only_fathom_files_go(
        self,
        fs,
        memory_fs,
        atlas_presenter,
        heatmap,
    ):
        update, _ = publish_agents_md(fs, atlas_presenter, "/repo", heatmap, None, "docs/atlas", {})
        assert (update.written, update.removed) == (["AGENTS.md"], ["src/core/AGENTS.md"])
        assert memory_fs.read_text("/repo/AGENTS.md") == "# Rules\n\nKeep it  tidy.\n\n\n## After\n"
        assert memory_fs.read_text("/repo/src/api/AGENTS.md") == "# The API\n"

    @pytest.mark.parametrize("links", [{"/repo/src/AGENTS.md": "/elsewhere/AGENTS.md"}], indirect=True)
    def test_a_symlinked_agents_md_is_left_alone(
        self,
        fs,
        memory_fs,
        atlas_presenter,
        heatmap,
    ):
        update, _ = publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 1, "docs/atlas", {})
        assert update.written == ["AGENTS.md"]
        assert not memory_fs.exists("/elsewhere/AGENTS.md")


@pytest.mark.parametrize(
    "ratings",
    [lfc(lambda specs: [*specs, {"name": "src/[x](http://evil)"}, {"name": "../up"}], lf("atlas_ratings"))],
    indirect=True,
)
class TestAgentsMdLeavesOutUnsafePaths:
    """A module whose path could carry instructions to an agent never reaches an AGENTS.md."""

    def test_a_path_that_could_carry_instructions_is_left_out_and_named(
        self,
        fs,
        memory_fs,
        atlas_presenter,
        heatmap,
    ):
        _, skipped = publish_agents_md(fs, atlas_presenter, "/repo", heatmap, 1, "docs/atlas", {})
        assert skipped == ["../up", "src/[x](http://evil)"]
        written = memory_fs.read_text("/repo/AGENTS.md") + memory_fs.read_text("/repo/src/AGENTS.md")
        assert "evil" not in written
        assert "../up" not in written
        assert not memory_fs.exists("/AGENTS.md")


class TestAgentJudgement:
    """The levels the agent wrote are read redacted, entry by entry; without a JSON object, the static levels stay."""

    @pytest.mark.parametrize("files", [{"/out/agent/judgement.json": lf("agent_levels")}], indirect=True)
    @pytest.mark.parametrize("environ", [{"GH_TOKEN": lf("gh_token")}], indirect=True)
    def test_the_levels_are_read_redacted(
        self,
        fs,
        memory_fs,
        env,
        run_log,
        run_folders,
        gh_token,
    ):
        judgement = agent_judgement(fs, env, run_log, run_folders)
        assert judgement is not None
        assert list(judgement.modules["m"]) == [Aspect.BUSINESS]  # the invalid entry is dropped
        assert judgement.modules["m"][Aspect.BUSINESS].reason == "read [REDACTED]"
        assert gh_token not in memory_fs.read_text("/out/agent/judgement.json")
        run_log.warning.assert_not_called()

    @pytest.mark.parametrize(
        ("files", "warning"),
        [
            (lf("empty_agent_folder"), "the agent wrote no judgement.json"),
            ({"/out/agent/judgement.json": "[1, 2]"}, "not a JSON object"),
            ({"/out/agent/judgement.json": "{not json"}, "not a JSON object"),
        ],
        indirect=["files"],
        ids=["none", "not an object", "not JSON"],
    )
    def test_without_a_judgement_the_static_levels_stay(
        self,
        fs,
        env,
        run_log,
        run_folders,
        warning,
    ):
        assert agent_judgement(fs, env, run_log, run_folders) is None
        assert warning in run_log.warning.call_args.args[0]
