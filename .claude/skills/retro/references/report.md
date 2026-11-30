# The retro report

Every retro reports in this layout. In CI the action renders it from the proposals it keeps, quoting each comment from
the collected history; interactively, write it the same way.

## Layout

- **Heading:** `## clean-eval retro: <since> → <until>`.
- **Counts**, one line: `PRs merged: <n> · with comments by people: <n> · rules to add: <n> · rules to change: <n>`.
- **Rules to add**, then **Rules to change**: a `####` section per proposal, in the order proposed, or "None.".
  - **Heading:** the rule's ID, then its severity and minimum tier in parentheses when the proposal sets them
    (always for a rule to add; for a change, only what changes).
  - **Proposed rule:** (to add) or **Proposed change:** (to change), the rule's text or what changes in it, one line.
  - **_Why:_** what the comments behind it have in common, one line, when there is a rationale.
  - **Cases:** a table of the comments that call for it, a row each: the PR (`#<n>`); **By**, the comment's author,
    linked to the comment; **Kind**, `gap` or `disagreement`; **Where**, `` `<file>:<line>` `` for an inline comment,
    else `—`; **Quote**, the start of the comment as the history holds it; **Why**, what it shows, or `—`.
- **Cases no proposal takes:** the same table, or "None.".
- **Dropped:** a list of what the action dropped from the agent's result and why (a comment the history doesn't hold,
  a rule to change that doesn't exist, a rule to add that does), or "Nothing.".
- **Notes:** a list of what the history couldn't read or left out, or "_No notes._".
- **Table cells** are one line each, with any `|` escaped as `\|`; an empty cell is `—`.

## Example

```markdown
## clean-eval retro: 2026-09-01 → 2026-11-30

PRs merged: 42 · with comments by people: 17 · rules to add: 1 · rules to change: 1

### Rules to add

#### Q-13 (major, Moderate)

**Proposed rule:** A retry loop is bounded and logs each retry with its cause.

_Why:_ Two reviewers asked for the same thing on different PRs, and no rule covers it.

| PR | By | Kind | Where | Quote | Why |
|---|---|---|---|---|---|
| #512 | [alice](https://github.com/acme/shop/pull/512#discussion_r9001) | gap | `src/payments/client.py:88` | This retries forever and silently. Can we cap it and log why? | asks to bound and log the retries |
| #530 | [bob](https://github.com/acme/shop/pull/530#issuecomment-7002) | gap | — | Same as #512: unbounded retries again. | the same ask on another client |

### Rules to change

#### CA-03

**Proposed change:** Exempt test doubles under tests/ from the gateway rule.

_Why:_ clean-eval flagged fakes as gateways; the reviewer disputed it.

| PR | By | Kind | Where | Quote | Why |
|---|---|---|---|---|---|
| #521 | [carol](https://github.com/acme/shop/pull/521#discussion_r9050) | disagreement | `tests/fakes.py:12` | This is a fake for the tests, not a gateway: CA-03 shouldn't apply. | a test double, not a gateway |

### Cases no proposal takes

| PR | By | Kind | Where | Quote | Why |
|---|---|---|---|---|---|
| #498 | [dave](https://github.com/acme/shop/pull/498#issuecomment-6900) | gap | — | I'd call it InvoiceRepo, but up to you. | a naming preference no rule should encode |

### Dropped

- change ZZ-01: no rule ZZ-01 to change

### Notes

- the reviews of PRs #470 couldn't be read
```
