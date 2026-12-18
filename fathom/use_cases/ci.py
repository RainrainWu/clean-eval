"""The steps every CI run shares: its folders, the agent's run with a redacted transcript, and its report."""

from collections.abc import Sequence

from fathom.domain.errors import (
    HeatmapError,
    RunFailed,
)
from fathom.domain.run import (
    AgentTask,
    RunFolders,
    StepOutputs,
)
from fathom.settings import Settings
from fathom.use_cases.interfaces import (
    Agent,
    Environment,
    FileSystem,
    Git,
    RunLog,
    Runner,
)
from fathom.use_cases.rules.run import redact
from fathom.use_cases.store import clear_path

TRANSCRIPT = "claude.log"  # the name the action documents
LEFT_BEHIND = ("result.json", "report.md", TRANSCRIPT, "heatmap.md")


def start_run(
    git: Git,
    fs: FileSystem,
    runner: Runner,
    settings: Settings,
) -> RunFolders:
    """The run's folders on the workspace, made afresh; RunFailed unless it is a full git checkout."""
    try:
        git.toplevel()
    except HeatmapError:
        raise RunFailed(
            "%s is not a git repository" % settings.run.workspace,
        )
    if git.is_shallow():
        raise RunFailed(
            "shallow clone — risk scoring needs the full history: fetch every commit",
        )
    fs.make_dirs(settings.run.out)
    root = fs.real_path(settings.run.out)
    folders = RunFolders(
        workspace=fs.real_path(settings.run.workspace),
        out=root,
        context=fs.join(root, "context"),
        agent=fs.join(root, "agent"),
    )
    for path in [folders.context, folders.agent, *(fs.join(root, name) for name in LEFT_BEHIND)]:
        clear_path(fs, path)
    fs.make_dirs(folders.context)
    fs.make_dirs(folders.agent)
    runner.set_outputs(
        StepOutputs(
            {"output-dir": root, "result": fs.join(root, "result.json")},
        ),
    )
    return folders


def run_agent(
    agent: Agent,
    fs: FileSystem,
    env: Environment,
    log: RunLog,
    folders: RunFolders,
    task: AgentTask,
    writable: Sequence[str] = (),
) -> None:
    """Run the agent on `task` and keep its transcript, redacted, in the output folder."""
    log.step("Run the agent: %s" % task.goal)
    run = agent.run(task, folders, list(writable))
    transcript, _ = redact(run.transcript, env.secrets())
    fs.write_text(fs.join(folders.out, TRANSCRIPT), transcript)
    log.show(transcript)
    if run.status:
        log.warning("the agent exited with status %d (see %s)" % (run.status, TRANSCRIPT))


def report_run(
    fs: FileSystem,
    runner: Runner,
    folders: RunFolders,
    title: str,
    outputs: StepOutputs,
) -> None:
    """Report the run's step `outputs`, and its report under `title` in the job summary."""
    runner.set_outputs(outputs)
    runner.add_summary(title, fs.read_text(fs.join(folders.out, "report.md")))


def input_lines(
    text: str,
) -> tuple[str, ...]:
    """The values of an input that lists one per line (globs, logins), blank lines left out."""
    return tuple(line.strip() for line in text.splitlines() if line.strip())
