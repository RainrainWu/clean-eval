"""Use cases of the risk heat map: rate, level, summarize and publish it to the atlas, and run it in CI."""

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
    DIAGRAM,
    INDEX,
    INDEX_FINGERPRINT,
    PAGE_MARKERS,
    atlas_index,
    card_path,
    folder_page,
    folder_summary,
    module_card,
    page_folders,
    page_path,
    stale_pages,
    summary_key,
)
from fathom.use_cases.rules.heatmap import (
    apply_levels,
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
        has_code=language.has_code(text),
    )


def read_tracked(
    fs: FileSystem,
    path: str,
) -> Optional[str]:
    """The text of a tracked file, or None for a symlink or a missing, too large or unreadable file."""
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
    """The Sources of the working tree on disk, each with its git content id, so revision reads share caches."""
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
    """The Sources of a revision, read from git objects, sharing `blobs` ({blob id: text}) across revisions."""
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
    """The built-in knowledge graph of the `sources`, sharing `cache` ({analysis key: FileSyntax})."""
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
    """{path: FileSignals} of the `files`, sharing `cache` ({analysis key: FileSignals})."""
    cache = {} if cache is None else cache
    reader, out = readers(languages), {}
    for f in files:
        key = analysis_key(f)
        if key not in cache:
            language = reader[f.language]
            cache[key] = file_signals(f.text, language.stats(f.text), language.effects(f.text))
        out[f.path] = cache[key]
    return out


def rated_sources(
    files: list[SourceFile],
    policy: Policy,
) -> list[SourceFile]:
    """The files the ratings cover: source (not tests) with code, that the policy includes and does not exclude."""
    return [f for f in files if not f.is_test and f.has_code and not analysis.excluded(f.path, policy)]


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
    """What the Unverified aspect read: the graph's test links, and how much of `src` the coverage report covered."""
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
    """{path: `outside:` + folder} of the source files no module holds: not rated, but their imports count."""
    return {f.path: "outside:" + f.path.rpartition("/")[0] for f in files if not f.is_test and f.path not in file_mod}


def module_effects(
    mod_files: list[SourceFile],
    signals: dict[str, FileSignals],
) -> tuple[Counter[str], dict[str, str]]:
    """The module's side effects from its files' `signals`: each kind's count and first `path:line`."""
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
    """A module's line rate from `line_rates`, weighted by file size; None when the report covers none of its files."""
    rates = [(line_rates[f.path], f.loc) for f in mod_files if f.path in line_rates]
    return sum(r * w for r, w in rates) / max(sum(w for _, w in rates), 1) if rates else None


def test_marks(
    signals: dict[str, FileSignals],
    path: str,
) -> frozenset[str]:
    """The marks the tests of the test file at `path` carry, if its signals were read."""
    found = signals.get(path)
    return found.stats.marks if found is not None and found.stats is not None else frozenset()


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
            (analysis.classify_scale(t, test_marks(signals, t)) for t in sorted(test_files)),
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
    """The functions of a module's files in source order, each marked by whether `graph` links a test to it."""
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
    """`rating` with what a module card shows: its dependencies, dependents, files and functions."""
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
    """Each module's rating, largest first, from the whole repository's signals, graph, tests and coverage."""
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
    """The Heatmap of the `sources` in their `languages`, sharing `signals_cache` across revisions."""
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
    tests = [f for f in sources.files if f.is_test]
    signals = signals_of([f for files in mods.values() for f in files] + tests, languages, signals_cache)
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


def checkout_remote(
    git: Git,
    fs: FileSystem,
    url: str,
    folder: str,
    history: bool = False,
) -> None:
    """Clone `url` into `folder` (`git`'s root), replacing a clone of the same URL; anything else there stops the run."""
    if fs.exists(folder):
        if git.origin() != url:
            raise HeatmapError(
                "%s holds something other than a clone of the repository: remove it or rate into another --out"
                % folder,
            )
        fs.remove_tree(folder)
    git.clone(url, history)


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
    """The Heatmap of the working tree on disk, with the line coverage of `coverage_report` or the one found."""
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
    """The Heatmap of a revision from git objects; `cache` (a RatingCache) reads each file version once."""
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


def finalize_heatmap(
    heatmap: Heatmap,
    judgement: Optional[Judgement],
    policy: Policy,
) -> Heatmap:
    if judgement is not None:
        apply_levels(heatmap, judgement)
    return refresh_overall(heatmap, policy.overall_peak_share, policy.aspect_weights)


def summarize_heatmap(
    presenter: ReportPresenter,
    heatmap: Heatmap,
    judgement: Optional[Judgement],
    policy: Policy,
) -> tuple[Heatmap, str]:
    """(the finalized Heatmap, its report from the ReportPresenter)."""
    heatmap = finalize_heatmap(heatmap, judgement, policy)
    return heatmap, presenter.report(heatmap)


def atlas_pages(
    presenter: AtlasPresenter,
    heatmap: Heatmap,
    policy: Policy,
    summaries: Mapping[str, str],
    texts: Mapping[str, str],
) -> dict[str, str]:
    """{path in the atlas: text} of every card and folder page; a folder keeps its summary when `summaries` has none."""
    carded = {module.name for module in heatmap.modules}
    pages = {card_path(module.name): presenter.card(module_card(module, carded, policy)) for module in heatmap.modules}
    for folder in page_folders(heatmap):
        summary = folder_summary(folder, summaries, texts.get(page_path(folder)))
        pages[page_path(folder)] = presenter.folder_page(folder_page(folder, heatmap.modules, summary))
    return pages


def publish_atlas(
    fs: FileSystem,
    diagram: DiagramPresenter,
    presenter: AtlasPresenter,
    folder: str,
    heatmap: Heatmap,
    policy: Policy,
    summaries: Mapping[str, str],
) -> AtlasUpdate:
    """Refresh the atlas of the finalized `heatmap` in `folder`: its cards, folder pages, root page and heat map."""
    listed = [path.replace(fs.sep, "/") for path in fs.files_under(folder)]
    texts = {path: fs.read_text(atlas_file(fs, folder, path)) for path in listed if path.endswith(".md")}
    pages = atlas_pages(presenter, heatmap, policy, summaries, texts)
    written = [
        path
        for path, text in sorted(pages.items())
        if texts.get(path) != text and texts.get(path, PAGE_MARKERS[0]).startswith(PAGE_MARKERS)
    ]
    index = atlas_index(heatmap, pages, folder_summary("", summaries, texts.get(INDEX)))
    previous = INDEX_FINGERPRINT.search(texts.get(INDEX, ""))
    if INDEX in listed and previous is None:
        raise HeatmapError(
            "%s holds a %s fathom didn't write; give the atlas a folder of its own" % (folder, INDEX),
        )
    if previous is None or previous.group(1) != index.fingerprint or DIAGRAM not in listed:
        pages[INDEX], pages[DIAGRAM] = presenter.index(index), diagram.svg(heatmap)
        written += [INDEX, DIAGRAM]
    removed = stale_pages(listed, texts, set(pages))
    for path in written:
        fs.write_text(atlas_file(fs, folder, path), pages[path])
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


def finalize_heatmap_report(
    fs: FileSystem,
    env: Environment,
    out: str,
) -> None:
    """Write the heat map's deterministic, redacted summary to `out`/report.md."""
    write_run_output(fs, out, fs.join(out, "heatmap.md"), env.secrets())


LEVEL_TASK = AgentTask(
    goal="Level the four risk aspects of every module in the heat map, and say what each folder in folders.json does.",
    inputs=("heatmap/data.json", "heatmap/folders.json (the folders that get a page in the atlas, '.' the root)"),
    outputs=("judgement.json",),
)


def save_summary_folders(
    fs: FileSystem,
    path: str,
    heatmap: Heatmap,
) -> None:
    """Write the folders that get a page in the atlas, by summary key, as a JSON list at `path`."""
    keys = [summary_key("")] + page_folders(heatmap)
    fs.write_text(path, json.dumps(keys, indent=1) + "\n")


def agent_judgement(
    fs: FileSystem,
    env: Environment,
    log: RunLog,
    folders: RunFolders,
) -> Optional[Judgement]:
    """The agent's judgement.json, redacted, or None with a warning when it isn't a JSON object."""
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
    """The agent's levels for every module's four aspects when the settings say `use_claude`, else None."""
    if not settings.heatmap.use_claude:
        return None
    agent.require()
    run_agent(agent, fs, env, log, folders, LEVEL_TASK)
    return agent_judgement(fs, env, log, folders)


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
    """Publish the heat map to the atlas folder with the `judgement`'s summaries, and write its report and result."""
    final, text = summarize_heatmap(report, heatmap, judgement, policy)
    changed = False
    folder = settings.heatmap.atlas.strip("/")
    if folder:
        summaries = judgement.summaries if judgement is not None else {}
        update = publish_atlas(fs, diagram, atlas, fs.join(folders.workspace, folder), final, policy, summaries)
        log.show("%s: %d written, %d removed" % (folder, len(update.written), len(update.removed)))
        changed = update.changed
    fs.write_text(fs.join(folders.out, "heatmap.md"), text)
    save_heatmap(fs, final, fs.join(folders.out, "result.json"))
    finalize_heatmap_report(fs, env, folders.out)
    return StepOutputs(
        {"changed": "true" if changed else "false"},
    )


def action_policy(
    fs: FileSystem,
    folders: RunFolders,
    settings: Settings,
) -> tuple[Policy, str]:
    """(Policy, source) of the action's run: the risk model it names or the checkout's, with its include and exclude."""
    risk_model = settings.heatmap.risk_model
    policy, source = load_policy(fs, folders.workspace, fs.join(folders.workspace, risk_model) if risk_model else None)
    included = input_lines(settings.heatmap.include)
    if included:
        policy = policy.model_copy(update={"include": included})
        source += "; include from the action's input"
    excluded = input_lines(settings.heatmap.exclude)
    if excluded:
        policy = policy.model_copy(update={"exclude": policy.exclude + excluded})
        source += "; exclude from the action's input"
    return policy, source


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
    """The heat map's CI run on `folders.workspace`: rate, let the agent level when asked, publish and report."""
    log.step("Rate every module")
    policy, source = action_policy(fs, folders, settings)
    heatmap = rate_working_tree(
        git,
        fs,
        languages,
        coverage,
        clock,
        policy,
        depth=settings.heatmap.depth,
        max_modules=settings.heatmap.max_modules,
        coverage_report=settings.heatmap.coverage_report,
    )
    heatmap.notes.append("Policy: %s" % source)
    save_heatmap(fs, heatmap, fs.join(folders.context, "heatmap", "data.json"))
    save_summary_folders(fs, fs.join(folders.context, "heatmap", "folders.json"), heatmap)
    judgement = level_with_the_agent(agent, fs, env, log, folders, settings)
    log.step("Publish the heat map")
    outputs = publish_heatmap(fs, env, diagram, report, atlas, log, folders, settings, heatmap, judgement, policy)
    report_run(fs, runner, folders, "Risk Heat Map", outputs)
