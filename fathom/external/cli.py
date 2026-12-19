"""The click command line, every utility of fathom, and the composition root that wires gateways into use cases."""

import json
import shlex
import sys
from collections.abc import Callable
from typing import (
    IO,
    Any,
    Optional,
)

import click
from pydantic import ValidationError

from fathom.adaptor.presenters import (
    MarkdownAtlasPresenter,
    MarkdownReportPresenter,
    SvgDiagramPresenter,
)
from fathom.domain.errors import HeatmapError
from fathom.domain.rating import (
    Heatmap,
    Judgement,
    RatingCache,
)
from fathom.domain.run import RunFolders
from fathom.external import agent_guard
from fathom.external.claude_code import ClaudeCodeGateway
from fathom.external.cobertura import CoberturaGateway
from fathom.external.environment import (
    ClockGateway,
    EnvironmentGateway,
)
from fathom.external.filesystem import FileSystemGateway
from fathom.external.git import (
    GitGateway,
    is_remote,
    public_url,
)
from fathom.external.github_actions import GitHubActionsGateway
from fathom.external.language_profiles import PROFILES
from fathom.external.languages import LanguageGateway
from fathom.external.templates import TemplateGateway
from fathom.settings import (
    ATLAS_FOLDER,
    Settings,
)
from fathom.use_cases.ci import start_run
from fathom.use_cases.heatmap import (
    checkout_remote,
    finalize_heatmap,
    publish_atlas,
    rate_revision,
    rate_working_tree,
    run_heatmap_action,
    save_summary_folders,
    summarize_heatmap,
)
from fathom.use_cases.interfaces import (
    Agent,
    AtlasPresenter,
    CoverageReport,
    DiagramPresenter,
    Git,
    ReportPresenter,
    RunLog,
    Runner,
)
from fathom.use_cases.store import (
    load_heatmap,
    load_judgement,
    load_policy,
    save_heatmap,
)

FS, ENV, CLOCK = FileSystemGateway(), EnvironmentGateway(), ClockGateway()
RENDERER = TemplateGateway()
LANGUAGES = tuple(
    LanguageGateway(
        profile,
    )
    for profile in PROFILES
)
CHECKOUT = FS.parent(FS.parent(FS.parent(FS.real_path(__file__))))
SKILLS_DIR = FS.join(CHECKOUT, ".claude", "skills")
PACKAGE_DIR = FS.join(CHECKOUT, "fathom")
HELP = """Rate how risky each sub-module of a repository is to change, and put the heat map into its README: the
first layer of the repository's atlas.

The commands marked CI are the ones the GitHub Action runs."""
ACTION_HELP = """CI: run the atlas on a checkout, as the GitHub Action does. A run that fails reports an ::error:: and exits
with status 1.

Its inputs are environment variables, which the run reads once into its settings (fathom/settings.py): action.yml
sets the FATHOM_* ones from the action's inputs, and the runner sets the rest. An empty variable counts as unset."""


def git(
    repo: str,
) -> Git:
    return GitGateway(
        repo,
    )


def coverage_report() -> CoverageReport:
    return CoberturaGateway(
        FS,
    )


def diagram_presenter() -> DiagramPresenter:
    return SvgDiagramPresenter(
        RENDERER,
    )


def report_presenter() -> ReportPresenter:
    return MarkdownReportPresenter(
        RENDERER,
    )


def atlas_presenter() -> AtlasPresenter:
    return MarkdownAtlasPresenter(
        RENDERER,
    )


def runner_for(
    settings: Settings,
) -> Runner:
    """GitHub Actions, the runner of a CI run: its step outputs and job summary go to the files the settings name."""
    return GitHubActionsGateway(
        FS,
        settings.github.step_outputs,
        settings.github.step_summary,
    )


def agent_for(
    settings: Settings,
    folders: RunFolders,
) -> Agent:
    """Claude Code for a CI run, sandboxed behind this checkout's guard hook and following its skills."""
    # A crashing hook must deny the call, hence `|| exit 2`.
    guard = "%s -I %s guard || exit 2" % (shlex.quote(sys.executable), shlex.quote(PACKAGE_DIR))
    return ClaudeCodeGateway(
        FS,
        settings,
        ENV.variables(),
        guard,
        folders.out,
        SKILLS_DIR,
    )


def run_settings() -> Settings:
    """A CI run's settings, read from this process's environment; HeatmapError names each variable that doesn't fit."""
    try:
        return Settings()
    except ValidationError as error:
        raise HeatmapError.from_validation(error, "invalid settings")


def action_help() -> str:
    """The `action` command's help: ACTION_HELP, then every setting's variable, purpose and default, by group."""
    groups: dict[str, list[str]] = {}
    for setting, field in Settings.fields().items():
        description, default = field.description or "", field.get_default()
        if default not in (None, "") and "(default:" not in description:
            description += " (default: %s)" % (str(default).lower() if isinstance(default, bool) else default)
        line = "  %-31s %s" % (Settings.variables(setting)[0], description)
        groups.setdefault(setting.split(".")[0], []).append(line)
    paragraphs = ["\b\n%s:\n%s" % (group, "\n".join(lines)) for group, lines in groups.items()]
    return "\n\n".join([ACTION_HELP, *paragraphs])


def heatmap_and_judgement(
    data: str,
    judgement_path: Optional[str],
) -> tuple[Heatmap, Optional[Judgement]]:
    """The rated heat map in `data` (data.json), and the levels in `judgement_path` when there is one."""
    judgement = load_judgement(FS, judgement_path) if judgement_path else None
    return load_heatmap(FS, data), judgement


def run_atlas(
    settings: Settings,
    folders: RunFolders,
    agent: Agent,
    runner: Runner,
    log: RunLog,
) -> None:
    """The atlas's CI run in `folders`, with the gateways and presenters it takes."""
    run_heatmap_action(
        git(folders.workspace),
        FS,
        LANGUAGES,
        coverage_report(),
        CLOCK,
        ENV,
        agent,
        diagram_presenter(),
        report_presenter(),
        atlas_presenter(),
        runner,
        log,
        folders,
        settings,
    )


class ConsoleRunLog(RunLog):
    """A CI run's log on stderr, in GitHub Actions' workflow commands: a collapsible group per step."""

    def __init__(
        self,
    ) -> None:
        self.in_group = False

    def step(
        self,
        title: str,
    ) -> None:
        if self.in_group:
            print("::endgroup::", file=sys.stderr)
        print("::group::%s" % title, file=sys.stderr)
        self.in_group = True

    def warning(
        self,
        message: str,
    ) -> None:
        print("::warning::%s" % message, file=sys.stderr)

    def show(
        self,
        text: str,
    ) -> None:
        print(text, file=sys.stderr)


class UserError(click.ClickException):
    """A failure the user can act on (a HeatmapError): it reads `fathom: <message>`, with exit status 1."""

    def show(
        self,
        file: Optional[IO[Any]] = None,
    ) -> None:
        click.echo("fathom: %s" % self.format_message(), file=file, err=True)


class CommandLine(click.Group):
    """fathom's commands. A HeatmapError one of them raises is reported as a UserError, never as a traceback."""

    def invoke(
        self,
        ctx: click.Context,
    ) -> object:
        try:
            return super().invoke(ctx)
        except HeatmapError as error:
            raise UserError(
                str(error),
            ) from error


@click.group(cls=CommandLine, help=HELP, context_settings={"help_option_names": ["-h", "--help"]})
def fathom() -> None:
    """The command group; its commands follow."""


def repository_options(
    command: Callable[..., None],
) -> Callable[..., None]:
    """The options of a command that reads a repository: --repo, and --model for its risk-model overrides."""
    command = click.option(
        "--model", help="risk-model overrides (default: <repo>/.fathom/risk-model.json when present)"
    )(command)
    return click.option(
        "--repo", default=".", help="repository root (default: current folder); rate also takes a git URL"
    )(command)


def heatmap_options(
    command: Callable[..., None],
) -> Callable[..., None]:
    """The arguments of a command that reads a rated heat map: DATA (data.json from rate), and --judgement."""
    command = click.option("--judgement", help="optional judgement.json with the aspect levels")(command)
    return click.argument("data")(command)


def local_repository(
    repo: str,
    out: str,
    history: bool,
) -> tuple[str, Optional[str]]:
    """(the folder to rate, the URL it was cloned from): `repo` itself, or a clone of it in <out>/checkout."""
    if not is_remote(repo):
        return repo, None
    checkout = FS.join(out, "checkout")
    checkout_remote(git(checkout), FS, repo, checkout, history)
    return checkout, repo


@fathom.command(
    short_help="Rate every module on the four aspects.",
    help="Rate every module on the four aspects, into <out>/data.json; <out>/folders.json lists the folders that get "
    "a page in the atlas. --repo may be a git URL (https://github.com/owner/repo): it is cloned into <out>/checkout, "
    "its latest commit only unless --rev is given.",
)
@repository_options
@click.option("--rev", help="rate this revision, read from git objects (default: the working tree)")
@click.option("--depth", type=int, help="levels of modules: 1 is the top-level folders (default from the policy: 3)")
@click.option("--max-modules", type=int, help="at most this many modules (default from the policy: 60)")
@click.option("--coverage", help="the coverage report (coverage.xml), relative to --repo (default: found)")
@click.option("--out", required=True, help="folder for data.json and folders.json")
def rate(
    repo: str,
    model: Optional[str],
    rev: Optional[str],
    depth: Optional[int],
    max_modules: Optional[int],
    coverage: Optional[str],
    out: str,
) -> None:
    repo, cloned = local_repository(repo, out, rev is not None)
    policy, source = load_policy(FS, repo, model)
    if rev:
        heatmap = rate_revision(git(repo), LANGUAGES, CLOCK, rev, policy, RatingCache(), depth, max_modules)
    else:
        heatmap = rate_working_tree(
            git(repo),
            FS,
            LANGUAGES,
            coverage_report(),
            CLOCK,
            policy,
            depth=depth,
            max_modules=max_modules,
            coverage_report=coverage,
        )
    heatmap.notes.append("Policy: %s" % source)
    if cloned:
        heatmap.notes.append("Cloned from %s into %s" % (public_url(cloned), repo))
    save_heatmap(FS, heatmap, FS.join(out, "data.json"))
    save_summary_folders(FS, FS.join(out, "folders.json"), heatmap)
    show_heatmap(heatmap, out)


def show_heatmap(
    heatmap: Heatmap,
    out: str,
) -> None:
    """Print where the heat map went, its ten riskiest modules and its notes."""
    print(
        "%s @ %s (%s): %d modules, %d source lines -> %s"
        % (heatmap.repo, heatmap.ref, heatmap.sha, len(heatmap.modules), heatmap.loc_total, FS.join(out, "data.json"))
    )
    for module in sorted(heatmap.modules, key=lambda rated: -rated.scores.overall)[:10]:
        scores = module.scores
        print(
            "%-45s loc %-7d overall %-3d biz %-3d effects %-3d entropy %-3d unverified %-3s"
            % (
                module.name,
                module.loc,
                scores.overall,
                scores.biz,
                scores.effects,
                scores.entropy,
                "N/A" if scores.unverified is None else scores.unverified,
            )
        )
    for note in heatmap.notes:
        print("note:", note)


@fathom.command(
    short_help="Write the atlas: the heat map, a page per folder, a card per module.",
    help="Write the atlas folder: the root page with the heat map, a page per folder and a card per module; nothing "
    "outside it changes, and a page whose content is the same is left alone. DATA is the data.json from rate.",
)
@repository_options
@heatmap_options
@click.option(
    "--atlas",
    "atlas_folder",
    default=ATLAS_FOLDER,
    help="atlas folder: an absolute path, or relative to --repo (default %s)" % ATLAS_FOLDER,
)
@click.option("--status-json", help="write {changed, written, removed, modules} here")
def publish(
    repo: str,
    model: Optional[str],
    data: str,
    judgement: Optional[str],
    atlas_folder: str,
    status_json: Optional[str],
) -> None:
    if not atlas_folder.strip("/"):
        raise HeatmapError(
            "--atlas takes a folder",
        )
    heatmap, levels = heatmap_and_judgement(data, judgement)
    policy = load_policy(FS, repo, model)[0]
    final = finalize_heatmap(heatmap, levels, policy)
    summaries = levels.summaries if levels is not None else {}
    folder = FS.join(FS.absolute(repo), FS.expand_user(atlas_folder).rstrip("/"))
    atlas = publish_atlas(FS, diagram_presenter(), atlas_presenter(), folder, final, policy, summaries)
    if status_json:
        status = {
            "changed": atlas.changed,
            "written": atlas.written,
            "removed": atlas.removed,
            "modules": len(final.modules),
        }
        FS.write_text(status_json, json.dumps(status))
    if atlas.changed:
        print("atlas %s: %d written, %d removed" % (atlas_folder, len(atlas.written), len(atlas.removed)))
    else:
        print("unchanged: %s already shows these ratings" % atlas_folder)


@fathom.command(
    short_help="Summarize a heat map in Markdown.",
    help="A short Markdown summary: the top modules and what drives them. DATA is the data.json from rate.",
)
@repository_options
@heatmap_options
@click.option("--out", help="write here instead of stdout")
@click.option("--json-out", help="also write the finalized heatmap (levels applied) as JSON")
def report(
    repo: str,
    model: Optional[str],
    data: str,
    judgement: Optional[str],
    out: Optional[str],
    json_out: Optional[str],
) -> None:
    heatmap, levels = heatmap_and_judgement(data, judgement)
    final, text = summarize_heatmap(report_presenter(), heatmap, levels, load_policy(FS, repo, model)[0])
    if json_out:
        save_heatmap(FS, final, json_out)
    if out:
        FS.write_text(out, text)
    else:
        sys.stdout.write(text)


@fathom.command(
    short_help="CI: the agent's PreToolUse hook.",
    help="CI: the agent's PreToolUse hook: the tool call on stdin; exit status 0 allows it, 2 denies it.",
)
@click.pass_context
def guard(
    context: click.Context,
) -> None:
    context.exit(agent_guard.hook())


@fathom.command(short_help="CI: run the atlas as the GitHub Action does.", help=action_help())
@click.pass_context
def action(
    context: click.Context,
) -> None:
    log = ConsoleRunLog()
    failure = None
    try:
        settings = run_settings()
        runner = runner_for(settings)
        folders = start_run(git(settings.run.workspace), FS, runner, settings)
        run_atlas(
            settings,
            folders,
            agent_for(settings, folders),
            runner,
            log,
        )
    except HeatmapError as error:
        failure = error
    if log.in_group:
        print("::endgroup::", file=sys.stderr)
    if failure is not None:
        print("::error::fathom: %s" % failure, file=sys.stderr)
        context.exit(1)


def main(
    argv: Optional[list[str]] = None,
) -> None:
    """Run the command line on `argv` (default: this process's arguments), and exit with the command's status."""
    fathom.main(args=argv, prog_name="fathom")
