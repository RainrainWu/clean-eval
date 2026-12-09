"""Entry point: `uv run python -I <clean-eval checkout>/clean_eval <command> ...` (any interpreter with the locked
dependencies will do).

`-I` keeps the current folder (the repository being rated) and PYTHONPATH off sys.path; only the checkout that holds
this package is added back, so nothing from the rated repository can be imported. `guard`, the CI agent's hook, which
runs on every tool call, goes straight to the guard: the command line's imports would cost it most of its time."""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(
    0,
    str(
        Path(
            __file__,
        )
        .resolve()
        .parents[1]
    ),
)

if __name__ == "__main__":
    if sys.argv[1:] == ["guard"]:  # the agent's hook, on every tool call: straight to it, without the command line
        from clean_eval.external.agent_guard import hook

        sys.exit(hook())
    from clean_eval.external.cli import main

    main()
