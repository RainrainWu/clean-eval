---
name: retro
description: Look back on the PRs merged over a period (e.g. "last 90 days", "since 2026-08-01"), read what people said in their reviews, and propose which review rules to add or change, each backed by the review comments that call for it - a problem people raised that no rule covers, or a reviewer disputing how clean-eval read a rule. Use when asked for a retrospective of the reviews, or to find gaps or disagreements in the review rules.
---

# Retro — learn from the review conversations, refine the rules

Reads the review conversations of the PRs merged in a period and finds two kinds of case:
- **Gap:** a person raised a problem that no rule covers, or that a rule covers but clean-eval's review on that PR
  didn't flag.
- **Disagreement:** a person replied to a clean-eval finding to dispute it or read the rule differently, or reviewers
  disagreed with each other about what a rule asks.

It turns them into **proposals**: rules to add and rules to change, each listing the review comments behind it. Output
is advice with evidence; nothing changes without a person deciding. Later fixes and reverts are not evidence here: they
are as often a product decision or a clarification between colleagues as a missed problem. The risk model
(`.clean-eval/risk-model.json`) is tuned by hand, not by the retro.

**Paths.** `$SK` = `${CLEAN_EVAL_SKILLS:-.claude/skills}` (where the clean-eval skills live) and `CE` =
`uv run --frozen --no-config --project ${CLEAN_EVAL_HOME:-.} python -I ${CLEAN_EVAL_HOME:-.}/clean_eval` (the clean-eval package, in its own uv environment); write commands with those literal prefixes.

## Steps

1. **Period.** Turn the request into `--since`/`--until` dates (default end: today; default period: last 90 days).

2. **Collect** (needs an authenticated `gh`):
   ```bash
   uv run --frozen --no-config --project ${CLEAN_EVAL_HOME:-.} python -I ${CLEAN_EVAL_HOME:-.}/clean_eval history --since <YYYY-MM-DD> --until <YYYY-MM-DD> \
     --out <tmp or output dir>/retro-history.json
   ```
   Each PR has its `conversation`: the comments people made and clean-eval's own review, each with its `id`, `kind`
   (`review`, `inline`, `conversation`), `author`, `in_reply_to`, `path`, `line` and `url`. A comment marked
   `by_ai_reviewer: true` is another AI reviewer's (one the repository names with `--ai-reviewer <login>`, such as
   Claude Code Review); any other comment by an app is clean-eval's (`by_app: true`); every other comment is a
   person's. `notes` say what couldn't be read or was left out.

3. **Rules in force.** `uv run --frozen --no-config --project ${CLEAN_EVAL_HOME:-.} python -I ${CLEAN_EVAL_HOME:-.}/clean_eval rules --rev HEAD` prints them: clean-eval's rule files with the repository's
   own (`.clean-eval/rules/`) over them. Judge the comments against these, not against the rules a PR was reviewed
   with: the proposals are for the rules as they are now.

4. **Find the cases.** Read each conversation, following replies through `in_reply_to`. For an inline comment, read
   the diff it is on (`git show <sha> -- <path>`). For each person's comment that shows a gap or a disagreement, note
   its PR and `id`. Skip praise, questions answered in the thread, style preferences no rule should encode, and
   discussions of the product rather than the code. An AI reviewer's comment is context for what a person answered:
   a person disputing or correcting it is a disagreement, a person raising what it missed may be a gap, and it never
   backs a proposal on its own.

5. **Propose.** Group the cases by the rule change they call for:
   - **Add** a rule: the next free ID in its file (`CA-`, `D-`, `Q-`, `R-`, ... as the rule files number them), its
     severity (`blocker`, `major`, `minor`), its minimum tier (`Low`, `Moderate`, `High`, `Critical`) and its text,
     one sentence a reviewer can check.
   - **Change** a rule: its ID, and the text, severity or tier it should have.

   Every proposal cites at least one comment, and the rationale says what the comments have in common. A case that
   backs no proposal (a one-off, or outside what rules can express) is listed apart. Prefer one sharp proposal backed
   by several comments over several thin ones.

6. **Report** (interactive) in the layout of `$SK/retro/references/report.md`, the one the action renders in CI:
   the counts, the rules to add and to change with a table of the comments behind each, the cases no proposal takes,
   and the notes.
   Link each comment by its `url`. Ask which proposals to apply. When applying: edit `.clean-eval/rules/<name>.md`
   (to change a bundled rule, copy `$SK/pr-review/references/rules/<name>.md` there first: it then replaces the
   bundled file), keeping rule IDs unique across all files.

## CI mode

When the prompt says you're running in CI, you have **no shell, no network and no GitHub access** — only file
tools, and you may write only to the agent directory. The action has already done steps 1–3, read-only, in the
context directory named in the prompt:

| File | Contents |
|---|---|
| `context.json` | the period, how many PRs and how many with comments by people, the PRs whose reviews couldn't be read, the repository's own rule files, notes |
| `retro-history.json` | the step-2 output |
| `rules.md` | the rules in force, as one text |
| `patches/pr-<number>.patch` | for the PRs people commented on inline, the diff of the files they commented on |

Do steps 4 and 5, then write `result.json` to the agent directory, exactly:
```json
{
  "proposals": [
    {"action": "add", "rule": "Q-20", "severity": "minor", "min_tier": "Low", "text": "…", "rationale": "…",
     "cases": [{"pr": 12, "comment": "inline-345", "kind": "gap", "note": "…"}]},
    {"action": "change", "rule": "CA-03", "text": "…", "rationale": "…",
     "cases": [{"pr": 15, "comment": "inline-678", "kind": "disagreement", "note": "…"}]}
  ],
  "other_cases": [{"pr": 18, "comment": "conversation-90", "kind": "gap", "note": "…"}]
}
```
`comment` is the comment's `id` in `retro-history.json`; `kind` is `gap` or `disagreement`; `note` says in a sentence
what the comment shows. For a change, give only what changes (`severity`, `min_tier` and `text` are optional). Write no
report: the action renders it from your result. It keeps a proposal only if the rule to change exists, the rule to add
has a new ID with a severity, tier and text, and at least one comment it cites is in the history and isn't an AI
reviewer's (`by_ai_reviewer`); it quotes each comment from the history itself, and says what it dropped.
