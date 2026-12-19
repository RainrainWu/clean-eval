# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

## Claude Code

The skill in `.claude/skills/fathom/` is both the product and usable on this repository itself. There is no `.fathom/`
here, so it uses the bundled defaults: `/fathom` rewrites `docs/atlas/`, the only folder it writes.

When editing `SKILL.md`, keep its commands' literal `FATHOM` prefix (`uv run --frozen --no-config --project ...`). The
skill tells the model to write commands with exactly that prefix.
