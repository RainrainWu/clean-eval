"""Entry point: `uv run python -I <checkout>/fathom <command>`, with only the checkout on sys.path."""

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
    if sys.argv[1:] == ["guard"]:
        from fathom.external.agent_guard import hook

        sys.exit(hook())
    from fathom.external.cli import main

    main()
