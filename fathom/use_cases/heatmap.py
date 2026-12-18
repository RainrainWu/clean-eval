"""Use cases of the risk heat map: rate a working tree (with its coverage report) or a revision, apply a reviewer's
levels, summarize the heat map, put it into the README, and run the atlas in CI."""

import json
from collections import (
    Counter,
    defaultdict,
)
from collections.abc import (
    Mapping,
    Sequence,
)
from typing import Optional

from fathom.domain.atlas import AtlasUpdate
from fathom.domain.errors import (
    HeatmapError,
    NoSourceFiles,
)
from fathom.domain.policy import Policy
from fathom.domain.rating import (
    Facts,
    FileSignals,
    FileSyntax,
    Graph,
    Heatmap,
    Judgement,
    Language,
    LineCoverage,
    ModuleFile,
    ModuleFunction,
    ModuleRating,
    RatingCache,
    ReadmeUpdate,
    Snapshot,
    SourceFile,
    Sources,
    SourceStats,
    TopFile,
)
from fathom.domain.run import (
    AgentTask,
    RunFolders,
    StepOutputs,
)
from fathom.settings import Settings
from fathom.use_cases.ci import (
    input_lines,
    report_run,
    run_agent,
)
from fathom.use_cases.interfaces import (
    Agent,
    AtlasPresenter,
    Clock,
    CoverageReport,
    DiagramPresenter,
    Environment,
    FileSystem,
    Git,
    ReportPresenter,
    RunLog,
    Runner,
    SourceLanguage,
)
from fathom.use_cases.rules import analysis
from fathom.use_cases.rules.agents import (
    agents_depth,
    agents_path,
    agents_section,
    ancestor_folders,
    folder_summary,
    merge_section,
    safe_path,
    section_folders,
    section_span,
    summary_key,
    without_section,
)
from fathom.use_cases.rules.analysis import (
    dependents,
    file_signals,
    functions_by_module,
    is_test,
    knowledge_graph,
    split_modules,
    test_files_to_modules,
)
from fathom.use_cases.rules.atlas import (
    INDEX,
    INDEX_FINGERPRINT,
    atlas_index,
    card_path,
    module_card,
    stale_cards,
)
from fathom.use_cases.rules.heatmap import (
    apply_levels,
    block_fingerprint,
    fingerprint,
    merge_readme,
    rate_module,
    refresh_overall,
)
from fathom.use_cases.rules.labels import with_labels
from fathom.use_cases.rules.run import redact
from fathom.use_cases.store import (
    load_policy,
    save_heatmap,
    write_run_output,
)

# The sources to rate, through the Git and FileSystem interfaces: the source files of a working tree, or of any revision
# read straight from git objects, in the languages the rating reads. Files are only read as text; nothing from the
# repository is imported or run.

MAX_FILE_BYTES = 1_500_000


def language_of(
    path: str,
    languages: Sequence[SourceLanguage],
) -> Optional[SourceLanguage]:
    """The language whose source the file at `path` is, None when it is none of `languages`'."""
    return next((language for language in languages if language.is_source(path)), None)


def source_file(
    path: str,
    text: str,
    blob: str,
    language: SourceLanguage,
    policy: Policy,
) -> SourceFile:
    test_loc = language.test_loc(text)
    return SourceFile(
        path=path,
        text=text,
        loc=language.loc(text) - test_loc,
        is_test=is_test(path, policy),
        language=language.language(),
        test_loc=test_loc,
        blob=blob,
    )


def read_tracked(
    fs: FileSystem,
    path: str,
) -> Optional[str]:
    """The text of a tracked file of the working tree; None for a symlink (it could point outside the repository), a
    file gone from the tree, one that is too large, or one that can't be read."""
    if fs.is_link(path) or not fs.is_file(path) or fs.size(path) > MAX_FILE_BYTES:
        return None
    try:
        return fs.read_text(path)
    except HeatmapError:
        return None


def working_tree_snapshot(
    git: Git,
) -> Snapshot:
    sha = git.rev_parse("HEAD", short=True)
    return Snapshot(
        repo=git.repo_name(),
        ref=git.branch() or sha,
        sha=sha,
        root=git.toplevel(),
    )


def revision_snapshot(
    git: Git,
    rev: str,
) -> Snapshot:
    return Snapshot(
        repo=git.repo_name(),
        ref=rev,
        sha=git.rev_parse(rev, short=True),
        root=git.toplevel(),
    )


def read_working_tree(
    git: Git,
    fs: FileSystem,
    languages: Sequence[SourceLanguage],
    policy: Policy,
) -> Sources:
    """The Sources of the working tree: its tracked source files (none generated) as they are on disk now, each with
    the id git gives its content, so working-tree and revision reads share caches."""
    snapshot, files = working_tree_snapshot(git), []
    for rel in git.ls_files():
        language = language_of(rel, languages)
        text = read_tracked(fs, fs.join(snapshot.root, rel)) if language else None
        if language and text is not None and not language.generated(text):
            files.append(source_file(rel, text, git.blob_id(text), language, policy))
    return Sources(
        snapshot=snapshot,
        files=files,
    )


def read_revision(
    git: Git,
    languages: Sequence[SourceLanguage],
    rev: str,
    policy: Policy,
    blobs: Optional[dict[str, str]] = None,
) -> Sources:
    """The Sources of a revision, read from git objects (no checkout). `blobs` ({blob id: text}, e.g. a RatingCache's)
    is shared across revisions, so each file version is read once."""
    blobs = {} if blobs is None else blobs
    entries = [
        (path, blob, language_of(path, languages))
        for path, blob, size in git.ls_tree(rev)
        if size <= MAX_FILE_BYTES and language_of(path, languages)
    ]
    blobs.update(git.read_blobs([blob for _, blob, _ in entries if blob not in blobs]))
    files = [
        source_file(p, blobs[b], b, language, policy)
        for p, b, language in entries
        if language and b in blobs and not language.generated(blobs[b])
    ]
    return Sources(
        snapshot=revision_snapshot(git, rev),
        files=files,
    )


# What each file's language reads in it, cached by language and content, so rating many revisions of a repository
# analyses each version of a file once: its syntax, for the knowledge graph, and its signals.


def analysis_key(
    source: SourceFile,
) -> str:
    return "%s:%s" % (source.language, source.blob or source.text)


def readers(
    languages: Sequence[SourceLanguage],
) -> dict[Language, SourceLanguage]:
    return {language.language(): language for language in languages}


def build_graph(
    sources: Sources,
    languages: Sequence[SourceLanguage],
    cache: Optional[dict[str, FileSyntax]] = None,
) -> Graph:
    """The built-in knowledge graph of the `sources`, from what each one's language reads in it. `cache` ({analysis
    key: FileSyntax}, e.g. a RatingCache's) is shared across revisions."""
    cache = {} if cache is None else cache
    reader, syntax = readers(languages), {}
    for f in sources.files:
        key = analysis_key(f)
        if key not in cache:
            cache[key] = reader[f.language].syntax(f.text)
        syntax[f.path] = cache[key]
    links = {}
    for language in languages:
        own = {f.path: syntax[f.path] for f in sources.files if f.language == language.language()}
        links.update(language.links(own))
    reexports = {f.path for f in sources.files if reader[f.language].reexports(f.path)}
    return knowledge_graph(sources.files, syntax, links, reexports)


def signals_of(
    files: list[SourceFile],
    languages: Sequence[SourceLanguage],
    cache: Optional[dict[str, FileSignals]] = None,
) -> dict[str, FileSignals]:
    """{path: FileSignals} of the `files`, from what each one's language reads in it. `cache` ({analysis key:
    FileSignals}, e.g. a RatingCache's) is shared across revisions."""
    cache = {} if cache is None else cache
    reader, out = readers(languages), {}
    for f in files:
        key = analysis_key(f)
        if key not in cache:
            language = reader[f.language]
            cache[key] = file_signals(f.text, language.stats(f.text), language.effects(f.text))
        out[f.path] = cache[key]
    return out


# Use cases: rate every sub-module of a repository on the four aspects. The working tree is read through the Git and
# FileSystem interfaces, with the built-in graph and the line coverage of its CoverageReport; a revision (which has no
# coverage report) is read straight from git objects. The rating date comes from the Clock.


def rated_sources(
    files: list[SourceFile],
    policy: Policy,
) -> list[SourceFile]:
    """The files the ratings cover: source (not tests) that the policy includes and does not exclude."""
    return [f for f in files if not f.is_test and not analysis.excluded(f.path, policy)]


def no_source_error(
    snapshot: Snapshot,
    languages: Sequence[SourceLanguage],
    policy: Policy,
) -> NoSourceFiles:
    scope = " within include (%s)" % ", ".join(policy.include) if policy.include else ""
    read = ", ".join(language.language() for language in languages)
    return NoSourceFiles(
        "no source files (%s)%s in %s at %s" % (read, scope, snapshot.repo, snapshot.ref),
    )


def coverage_note(
    coverage: Optional[LineCoverage],
    src: list[SourceFile],
) -> str:
    """What the Unverified aspect read: the test links of the graph, and the coverage report, if any, with how many of
    the rated files `src` it covered (none is almost always a path problem, so it is said)."""
    if coverage is None or coverage.report is None:
        return "Unverified uses test links from the graph; no coverage report found"
    covered = sum(1 for f in src if f.path in coverage.line_rates)
    if not covered:
        return (
            "Unverified uses test links from the graph; coverage report %s covers none of the %d rated files (do its "
            "paths match the repository's?)" % (coverage.report, len(src))
        )
    return "Unverified uses test links from the graph and coverage report %s, which covers %d of the %d rated files" % (
        coverage.report,
        covered,
        len(src),
    )


def outside_folders(
    files: list[SourceFile],
    file_mod: dict[str, str],
) -> dict[str, str]:
    """The source files no module holds, {path: "outside:" + its folder}: they are not rated, but what they import
    counts. The prefix keeps a folder from being taken for the module of the same name."""
    return {f.path: "outside:" + f.path.rpartition("/")[0] for f in files if not f.is_test and f.path not in file_mod}


def module_effects(
    mod_files: list[SourceFile],
    signals: dict[str, FileSignals],
) -> tuple[Counter[str], dict[str, str]]:
    """The module's side effects, from its files' `signals`: how many of each kind, and where each kind first appears
    (`path:line`, its files taken by path)."""
    counts, examples = Counter(), {}
    for f in sorted(mod_files, key=lambda source_file: source_file.path):
        for kind, (count, line) in signals[f.path].effects.items():
            counts[kind] += count
            examples.setdefault(kind, "%s:%d" % (f.path, line))
    return counts, examples


def linked_tests(
    functions: list[str],
    graph: Graph,
) -> tuple[list[str], set[str]]:
    """Which of a module's `functions` the knowledge `graph` links to tests, and the test files that link them."""
    linked = [q for q in functions if graph.tested.get(q)]
    return linked, set().union(*[graph.tested[q] for q in linked]) if linked else set()


def weighted_line_rate(
    mod_files: list[SourceFile],
    line_rates: dict[str, float],
) -> Optional[float]:
    """A module's line rate from the coverage report's `line_rates`, its files weighted by their size; None when the
    report covers none of them."""
    rates = [(line_rates[f.path], f.loc) for f in mod_files if f.path in line_rates]
    return sum(r * w for r, w in rates) / max(sum(w for _, w in rates), 1) if rates else None


def module_facts(
    name: str,
    mod_files: list[SourceFile],
    signals: dict[str, FileSignals],
    graph: Graph,
    funcs_of: defaultdict[str, list[str]],
    fan_in: defaultdict[str, set[str]],
    fan_out: defaultdict[str, set[str]],
    test_loc: dict[str, int],
    test_mods: defaultdict[str, set[str]],
    line_rates: dict[str, float],
    total_loc: int,
    policy: Policy,
) -> Facts:
    """The Facts of the module `name`, made of `mod_files`, from what rate_modules reads of the whole repository."""
    loc = sum(f.loc for f in mod_files)
    py = [s for s in (signals[f.path].stats for f in mod_files) if s is not None]
    n = sum(len(s.functions) for s in py)
    counts, examples = module_effects(mod_files, signals)
    functions = funcs_of.get(name, [])
    linked, test_files = linked_tests(functions, graph)
    return Facts(
        name=name,
        loc=loc,
        files=len(mod_files),
        share=loc / total_loc,
        funcs=[(function.lines, function.complexity) for s in py for function in s.functions],
        typed_share=sum(s.typed for s in py) / n if n else None,
        broad=sum(s.broad for s in py),
        swallow=sum(s.swallow for s in py),
        todo=sum(signals[f.path].todo for f in mod_files),
        big_files=sum(1 for f in mod_files if f.loc > policy.big_file_lines),
        fan_in=len(fan_in[name]),
        fan_out=len(fan_out[name]),
        effect_counts=counts,
        effect_examples=examples,
        migrations=sum(1 for f in mod_files if analysis.is_migration(f.path, policy)),
        keyword=analysis.has_core_keyword(name, policy),
        tooling=analysis.looks_like_tooling(name, mod_files[0].path, policy),
        graph_functions=len(functions),
        linked_functions=len(linked),
        linked_test_files=len(test_files),
        linked_test_loc=sum(test_loc.get(t, 0) / max(len(test_mods[t]), 1) for t in test_files),
        test_scales=Counter(
            (analysis.classify_scale(t) for t in sorted(test_files)),
        ),
        line_rate=weighted_line_rate(mod_files, line_rates),
        na_reason=analysis.not_applicable(name, policy),
    )


def module_top_files(
    mod_files: list[SourceFile],
    signals: dict[str, FileSignals],
) -> list[TopFile]:
    """The module's five largest files, each with the length of its longest function (from its `signals`)."""
    out = []
    for f in sorted(mod_files, key=lambda source_file: -source_file.loc)[:5]:
        stats = signals[f.path].stats
        out.append(
            TopFile(
                path=f.path,
                loc=f.loc,
                max_fn=max((function.lines for function in stats.functions), default=0) if stats else None,
            )
        )
    return out


def module_functions(
    mod_files: list[SourceFile],
    signals: dict[str, FileSignals],
    graph: Graph,
) -> list[ModuleFunction]:
    """The functions of a module's files, by file in source order, each marked by whether the knowledge `graph` links a
    test to it."""
    return [
        ModuleFunction(
            **function.model_dump(),
            file=f.path,
            tested=bool(graph.tested.get("%s::%s" % (f.path, function.name))),
        )
        for f in sorted(mod_files, key=lambda source_file: source_file.path)
        for function in (signals[f.path].stats or SourceStats()).functions
    ]


def with_detail(
    rating: ModuleRating,
    mod_files: list[SourceFile],
    signals: dict[str, FileSignals],
    graph: Graph,
    fan_in: defaultdict[str, set[str]],
    fan_out: defaultdict[str, set[str]],
) -> ModuleRating:
    """`rating` with what a module card shows besides its scores: the modules it depends on and those that depend on
    it, its files and its functions."""
    return rating.model_copy(
        update={
            "depends_on": sorted(fan_out[rating.name]),
            "dependents": sorted(fan_in[rating.name]),
            "source_files": [
                ModuleFile(
                    path=f.path,
                    loc=f.loc,
                )
                for f in sorted(mod_files, key=lambda source_file: (-source_file.loc, source_file.path))
            ],
            "functions": module_functions(mod_files, signals, graph),
        },
    )


def rate_modules(
    mods: dict[str, list[SourceFile]],
    files: list[SourceFile],
    graph: Graph,
    policy: Policy,
    line_rates: dict[str, float],
    total_loc: int,
    signals: dict[str, FileSignals],
) -> list[ModuleRating]:
    """Each module's rating, largest first, from what the whole repository holds: each file's `signals`; the knowledge `graph`, with each module's functions and the modules each one is depended on by
    and depends on; each test file's size and modules; the coverage report's `line_rates`; and the lines of rated code
    (`total_loc`)."""
    file_mod = {f.path: m for m, fl in mods.items() for f in fl}
    fan_in, fan_out = dependents(graph, file_mod, outside_folders(files, file_mod))
    funcs_of, test_mods = functions_by_module(graph, file_mod), test_files_to_modules(graph, file_mod)
    test_loc = {f.path: f.loc + f.test_loc if f.is_test else f.test_loc for f in files if f.is_test or f.test_loc}
    ratings = [
        with_detail(
            with_labels(
                rate_module(
                    module_facts(
                        name,
                        fl,
                        signals,
                        graph,
                        funcs_of,
                        fan_in,
                        fan_out,
                        test_loc,
                        test_mods,
                        line_rates,
                        total_loc,
                        policy,
                    ),
                    module_top_files(fl, signals),
                    policy,
                ),
                policy,
            ),
            fl,
            signals,
            graph,
            fan_in,
            fan_out,
        )
        for name, fl in mods.items()
    ]
    return sorted(ratings, key=lambda rating: -rating.loc)


def rate(
    sources: Sources,
    graph: Graph,
    languages: Sequence[SourceLanguage],
    policy: Policy,
    today: str,
    coverage: Optional[LineCoverage] = None,
    signals_cache: Optional[dict[str, FileSignals]] = None,
    depth: Optional[int] = None,
    max_modules: Optional[int] = None,
) -> Heatmap:
    """The Heatmap of the `sources`, given their knowledge graph, the `languages` they are in and the line coverage of
    their report. `signals_cache` ({analysis key: FileSignals}, e.g. a RatingCache's) is shared across revisions."""
    snapshot = sources.snapshot
    src = rated_sources(sources.files, policy)
    mods, notes = split_modules(src, policy, depth, max_modules)
    if not mods:
        raise no_source_error(snapshot, languages, policy)
    notes.insert(
        0,
        "Knowledge graph (%s): %d nodes, %d edges"
        % (graph.stats.get("source", "graph"), graph.stats.get("nodes", 0), graph.stats.get("edges", 0)),
    )
    if policy.include:
        notes.insert(
            1, "Scope: only %s are rated; code outside it still counts as a dependent" % ", ".join(policy.include)
        )
    total_loc = sum(f.loc for f in src) or 1
    line_rates = coverage.line_rates if coverage else {}
    signals = signals_of([f for files in mods.values() for f in files], languages, signals_cache)
    ratings = rate_modules(mods, sources.files, graph, policy, line_rates, total_loc, signals)
    notes.append(coverage_note(coverage, src))
    return Heatmap(
        repo=snapshot.repo,
        ref=snapshot.ref,
        sha=snapshot.sha,
        generated_at=today,
        loc_total=total_loc,
        modules=ratings,
        notes=notes,
        policy_version=policy.version,
    )


def rate_working_tree(
    git: Git,
    fs: FileSystem,
    languages: Sequence[SourceLanguage],
    coverage: CoverageReport,
    clock: Clock,
    policy: Policy,
    depth: Optional[int] = None,
    max_modules: Optional[int] = None,
    coverage_report: Optional[str] = None,
) -> Heatmap:
    """The Heatmap of the working tree as it is on disk, in the `languages` it reads, with the line coverage its report
    holds: `coverage_report` (relative to the tree) when given, else the one the CoverageReport finds."""
    sources = read_working_tree(git, fs, languages, policy)
    if not rated_sources(sources.files, policy):
        raise no_source_error(sources.snapshot, languages, policy)
    return rate(
        sources,
        build_graph(sources, languages),
        languages,
        policy,
        clock.today(),
        coverage.line_rates(sources.snapshot.root, coverage_report),
        depth=depth,
        max_modules=max_modules,
    )


def rate_revision(
    git: Git,
    languages: Sequence[SourceLanguage],
    clock: Clock,
    rev: str,
    policy: Policy,
    cache: RatingCache,
    depth: Optional[int] = None,
    max_modules: Optional[int] = None,
) -> Heatmap:
    """The Heatmap of a revision, read from git objects, in the `languages` it reads. `cache` (a RatingCache) shares
    file contents and analysis across revisions, so rating many of them reads and analyses each file version once."""
    sources = read_revision(git, languages, rev, policy, cache.blobs)
    if not rated_sources(sources.files, policy):
        raise no_source_error(sources.snapshot, languages, policy)
    return rate(
        sources,
        build_graph(sources, languages, cache.syntax),
        languages,
        policy,
        clock.today(),
        signals_cache=cache.signals,
        depth=depth,
        max_modules=max_modules,
    )


# Use case: turn a rated heatmap into the one that is shown: apply the reviewer's levels (a Judgement, or None), then
# recompute the overall scores.


def finalize_heatmap(
    heatmap: Heatmap,
    judgement: Optional[Judgement],
    policy: Policy,
) -> Heatmap:
    if judgement is not None:
        apply_levels(heatmap, judgement)
    return refresh_overall(heatmap, policy.overall_peak_share)


# Use case: a short summary of a finalized heatmap (levels applied), for the chat and the CI job summary.


def summarize_heatmap(
    presenter: ReportPresenter,
    heatmap: Heatmap,
    judgement: Optional[Judgement],
    policy: Policy,
) -> tuple[Heatmap, str]:
    """(the finalized Heatmap, its report from the ReportPresenter)."""
    heatmap = finalize_heatmap(heatmap, judgement, policy)
    return heatmap, presenter.report(heatmap)


# Use case: put the heat map into the repository's README (the `## Risk Heat Map` section) and its diagram file,
# through the FileSystem interface and a DiagramPresenter.
#
# Nothing is written when the ratings are the same as in the README already (same fingerprint, diagram present): a
# scheduled refresh then has nothing to propose. The README keeps the commit and date of the last real change.


def update_readme(
    fs: FileSystem,
    presenter: DiagramPresenter,
    readme_path: str,
    svg_path: str,
    heatmap: Heatmap,
    judgement: Optional[Judgement],
    policy: Policy,
) -> ReadmeUpdate:
    heatmap = finalize_heatmap(heatmap, judgement, policy)
    fp = fingerprint(heatmap)
    existing = fs.read_text(readme_path) if fs.is_file(readme_path) else None
    if block_fingerprint(existing) == fp and fs.is_file(svg_path):
        return ReadmeUpdate(
            heatmap=heatmap,
            changed=False,
            fingerprint=fp,
        )
    link = fs.relative(svg_path, fs.parent(fs.absolute(readme_path))).replace(fs.sep, "/")
    text, action = merge_readme(existing, presenter.readme_block(heatmap, link, fp))
    fs.write_text(svg_path, presenter.svg(heatmap))
    fs.write_text(readme_path, text if text.endswith("\n") else text + "\n")
    return ReadmeUpdate(
        heatmap=heatmap,
        changed=True,
        action=action,
        fingerprint=fp,
    )


# Use case: write the atlas, a card per module and the index, into its folder, through the FileSystem interface and an
# AtlasPresenter. Only a card whose text changed is written, the index only when what it shows changed (its
# fingerprint), and a card of a module that is gone is removed: a refresh with the same ratings writes nothing.


def publish_atlas(
    fs: FileSystem,
    presenter: AtlasPresenter,
    folder: str,
    heatmap: Heatmap,
    policy: Policy,
) -> AtlasUpdate:
    """Refresh the atlas of the finalized `heatmap` in `folder`."""
    carded = {module.name for module in heatmap.modules}
    cards = {card_path(module.name): presenter.card(module_card(module, carded, policy)) for module in heatmap.modules}
    index = atlas_index(heatmap, cards)
    listed = [path.replace(fs.sep, "/") for path in fs.files_under(folder)]
    texts = {path: fs.read_text(atlas_file(fs, folder, path)) for path in listed if path.endswith(".md")}
    written = [path for path, text in sorted(cards.items()) if texts.get(path) != text]
    previous = INDEX_FINGERPRINT.search(texts.get(INDEX, ""))
    if previous is None or previous.group(1) != index.fingerprint:
        written.append(INDEX)
    removed = stale_cards(listed, texts, set(cards))
    for path in written:
        fs.write_text(atlas_file(fs, folder, path), presenter.index(index) if path == INDEX else cards[path])
    for path in removed:
        fs.remove(atlas_file(fs, folder, path))
    return AtlasUpdate(
        written=written,
        removed=removed,
    )


def atlas_file(
    fs: FileSystem,
    folder: str,
    path: str,
) -> str:
    """The file at `path` ("/"-separated) in the atlas `folder`."""
    return fs.join(folder, *path.split("/"))


# Use case: each folder's risk map in its AGENTS.md, between fathom's markers, through the FileSystem interface and an
# AtlasPresenter. A folder's file is written only when its text changed; a section a folder no longer gets is taken out,
# and a file left empty by that is removed. A module whose path could carry instructions is left out, and named.


def publish_agents_md(
    fs: FileSystem,
    presenter: AtlasPresenter,
    root: str,
    heatmap: Heatmap,
    depth: Optional[int],
    atlas: str,
    summaries: Mapping[str, str],
) -> tuple[AtlasUpdate, list[str]]:
    """Refresh the risk maps of the finalized `heatmap` in the AGENTS.md files under `root`, `depth` folder levels deep
    (none when None), linking to the cards in the `atlas` folder (relative to `root`; no links when empty). Each
    folder's summary is its sentence in `summaries` (a judgement's), else the one its section already holds. Returns
    what it did, relative to `root`, and the module names it left out."""
    skipped = sorted(module.name for module in heatmap.modules if not safe_path(module.name))
    modules = [module for module in heatmap.modules if safe_path(module.name)]
    sectioned = set(section_folders(modules, depth))
    written: list[str] = []
    removed: list[str] = []
    for folder in agents_candidates(heatmap):
        path = agents_path(folder)
        file = atlas_file(fs, root, path)
        if fs.is_link(file):
            continue
        existing = fs.read_text(file) if fs.is_file(file) else None
        section = None
        if folder in sectioned:
            summary = folder_summary(folder, summaries, existing)
            section = presenter.agents_section(agents_section(folder, modules, depth or 0, atlas, summary))
        text = agents_text(existing, section)
        if text is None or text == existing:
            continue
        if text:
            fs.write_text(file, text)
            written.append(path)
        else:
            fs.remove(file)
            removed.append(path)
    update = AtlasUpdate(
        written=written,
        removed=removed,
    )
    return update, skipped


def agents_candidates(
    heatmap: Heatmap,
) -> list[str]:
    """The folders whose AGENTS.md may hold fathom's section: every safe folder that holds a module or a source file."""
    paths = [module.name for module in heatmap.modules]
    paths += [source.path for module in heatmap.modules for source in module.source_files]
    return sorted(folder for folder in ancestor_folders(paths) if not folder or safe_path(folder))


def agents_text(
    existing: Optional[str],
    section: Optional[str],
) -> Optional[str]:
    """A folder's AGENTS.md with its new `section`, or without fathom's when it gets none ("" when nothing is left);
    None when there is nothing of fathom's to take out."""
    if section is not None:
        return merge_section(existing, section)
    if existing is None or section_span(existing) is None:
        return None
    return without_section(existing)


def finalize_heatmap_report(
    fs: FileSystem,
    env: Environment,
    out: str,
) -> None:
    """The heat map's report in CI: the deterministic summary (`out`/heatmap.md, redacted: the agent only levels),
    written to `out`/report.md."""
    write_run_output(fs, out, fs.join(out, "heatmap.md"), env.secrets())


# Use case: the atlas's CI run (the action): rate every module, let the agent level the
# four aspects when asked to, publish the heat map into the README and its diagram, and report. Through the Git,
# FileSystem, CoverageReport, Clock, Environment, Agent, Runner and RunLog interfaces and the two presenters.

LEVEL_TASK = AgentTask(
    goal="Level the four risk aspects of every module in the heat map, and say what each folder in folders.json does.",
    inputs=("heatmap/data.json", "heatmap/folders.json (the folders whose AGENTS.md gets a risk map, '.' the root)"),
    outputs=("judgement.json",),
)


def save_summary_folders(
    fs: FileSystem,
    path: str,
    heatmap: Heatmap,
    depth: Optional[int],
) -> None:
    """The folders whose AGENTS.md gets a risk map at `depth`, by their key in a judgement's summaries, as a JSON list
    at `path`: the ones the agent says what they do."""
    modules = [module for module in heatmap.modules if safe_path(module.name)]
    keys = [summary_key(folder) for folder in section_folders(modules, depth)]
    fs.write_text(path, json.dumps(keys, indent=1) + "\n")


def agent_judgement(
    fs: FileSystem,
    env: Environment,
    log: RunLog,
    folders: RunFolders,
) -> Optional[Judgement]:
    """The levels the agent wrote (judgement.json in its folder), redacted of the environment's secrets first. None,
    with a warning, when it wrote none or wrote something other than a JSON object: the heat map then keeps its static
    levels. The Judgement drops any entry that doesn't validate."""
    path = fs.join(folders.agent, "judgement.json")
    if not fs.is_file(path):
        log.warning("the agent wrote no judgement.json; publishing the static levels")
        return None
    text, _ = redact(fs.read_text(path), env.secrets())
    fs.write_text(path, text)
    try:
        levels = json.loads(text)
    except ValueError:
        levels = None
    if not isinstance(levels, dict):
        log.warning("the agent's judgement.json is not a JSON object; publishing the static levels")
        return None
    return Judgement.model_validate(levels)


def level_with_the_agent(
    agent: Agent,
    fs: FileSystem,
    env: Environment,
    log: RunLog,
    folders: RunFolders,
    settings: Settings,
) -> Optional[Judgement]:
    """The levels the agent gives the four aspects of every module (LEVEL_TASK), when the settings say `use_claude`;
    else None."""
    if not settings.heatmap.use_claude:
        return None
    agent.require()
    run_agent(agent, fs, env, log, folders, LEVEL_TASK)
    return agent_judgement(fs, env, log, folders)


def publish_maps(
    fs: FileSystem,
    presenter: AtlasPresenter,
    log: RunLog,
    folders: RunFolders,
    settings: Settings,
    heatmap: Heatmap,
    judgement: Optional[Judgement],
    policy: Policy,
) -> bool:
    """Refresh the atlas (unless its setting is empty) and the AGENTS.md risk maps of the finalized `heatmap` in the
    workspace, with the summaries of the `judgement` (None: the ones the maps hold); whether either changed a file."""
    changed = False
    atlas = settings.heatmap.atlas.strip("/")
    if atlas:
        refreshed = publish_atlas(fs, presenter, fs.join(folders.workspace, atlas), heatmap, policy)
        log.show("%s: %d written, %d removed" % (atlas, len(refreshed.written), len(refreshed.removed)))
        changed = refreshed.changed
    depth = agents_depth(settings.heatmap.agents_md_depth, policy)
    summaries = judgement.summaries if judgement is not None else {}
    agents, skipped = publish_agents_md(fs, presenter, folders.workspace, heatmap, depth, atlas, summaries)
    for name in skipped:
        log.warning("left out of the AGENTS.md risk maps, its path could carry instructions: %r" % name)
    log.show("AGENTS.md: %d written, %d removed" % (len(agents.written), len(agents.removed)))
    return changed or agents.changed


def publish_heatmap(
    fs: FileSystem,
    env: Environment,
    diagram: DiagramPresenter,
    report: ReportPresenter,
    atlas: AtlasPresenter,
    log: RunLog,
    folders: RunFolders,
    settings: Settings,
    heatmap: Heatmap,
    judgement: Optional[Judgement],
    policy: Policy,
) -> StepOutputs:
    """Put the heat map into the settings' README, diagram and atlas folder (relative to the workspace; no atlas when
    the setting is empty) and write its report: the summary as the run's report, the finalized heat map as its result;
    its step output `changed`, whether any of them changed, the AGENTS.md risk maps included. Each gets its own copy of the heat map, since
    finalizing one applies the levels in place."""
    readme = settings.heatmap.readme
    update = update_readme(
        fs,
        diagram,
        fs.join(folders.workspace, readme),
        fs.join(folders.workspace, settings.heatmap.diagram),
        heatmap.model_copy(deep=True),
        judgement,
        policy,
    )
    final, text = summarize_heatmap(report, heatmap.model_copy(deep=True), judgement, policy)
    log.show("%s: %s (fingerprint %s)" % (readme, "updated" if update.changed else "unchanged", update.fingerprint))
    changed = publish_maps(fs, atlas, log, folders, settings, update.heatmap, judgement, policy) or update.changed
    fs.write_text(fs.join(folders.out, "heatmap.md"), text)
    save_heatmap(fs, final, fs.join(folders.out, "result.json"))
    finalize_heatmap_report(fs, env, folders.out)
    return StepOutputs(
        {"changed": "true" if changed else "false"},
    )


def run_heatmap_action(
    git: Git,
    fs: FileSystem,
    languages: Sequence[SourceLanguage],
    coverage: CoverageReport,
    clock: Clock,
    env: Environment,
    agent: Agent,
    diagram: DiagramPresenter,
    report: ReportPresenter,
    atlas: AtlasPresenter,
    runner: Runner,
    log: RunLog,
    folders: RunFolders,
    settings: Settings,
) -> None:
    """The risk heat map's CI run on `folders.workspace`: rate every module in the `languages`; when the settings say `use_claude`, let
    the agent level the four aspects (level_with_the_agent); then publish and report the heat map (publish_heatmap)."""
    log.step("Rate every module")
    policy, source = load_policy(fs, folders.workspace)
    included = input_lines(settings.heatmap.include)
    if included:
        policy = policy.model_copy(update={"include": included})
        source += "; include from the action's input"
    heatmap = rate_working_tree(
        git, fs, languages, coverage, clock, policy, coverage_report=settings.heatmap.coverage_report
    )
    heatmap.notes.append("Policy: %s" % source)
    save_heatmap(fs, heatmap, fs.join(folders.context, "heatmap", "data.json"))
    depth = agents_depth(settings.heatmap.agents_md_depth, policy)
    save_summary_folders(fs, fs.join(folders.context, "heatmap", "folders.json"), heatmap, depth)
    judgement = level_with_the_agent(agent, fs, env, log, folders, settings)
    log.step("Publish the heat map")
    outputs = publish_heatmap(fs, env, diagram, report, atlas, log, folders, settings, heatmap, judgement, policy)
    report_run(fs, runner, folders, "Risk Heat Map", outputs)
