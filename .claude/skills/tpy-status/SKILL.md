---
name: tpy-status
description: Show this session's state in half a page -- branch, worktree and sha, the unit being built and what it changes, whether it waits on the user (and for what), whether it is progressing or stuck, an ETA to READY, the next queue items and what it waits on from other sessions. Read-only. Invoke when the user asks "status", "where are we", "what is this session doing", or returns to a session after a while.
---

# /tpy-status

For a user who runs many sessions in parallel and comes back to this one
after a while. Short -- half a page at most; the user asks for more.
Read-only: it never starts, pauses or changes work, and never runs
tests.

## Gather

- **git**: `git branch --show-current`, the worktree path
  (`git rev-parse --show-toplevel`), `HEAD` sha, ahead/behind master
  (`git rev-list --left-right --count master...HEAD`), uncommitted
  changes, the last commit's time.
- **`SESSION.md`** (`SESSION_RULES.md`): the current unit, its state and
  annotations (`blocked on`, `decision pending`), the Next queue,
  "Waiting on other sessions".
- **The conversation**: an unanswered question to the user; background
  work still running (agents, review rounds, the cross-check, a test
  run) and since when; the last result.
- **The unit's `agreed.md` / `design.md`** under `/tmp/agents/<unit>/`
  when the conversation no longer holds them.

When `SESSION.md` is missing or does not match the branch (its current
unit names another branch), say so in the status; never guess.

## Output

```
# tpy-status: <WAITING ON YOU | WORKING | STUCK | IDLE>
<branch> @ <sha> in <worktree> | master: +N/-M | clean / dirty
Building: <unit, one line> -- <what changes for a user, one line>
State: <state> -- <step now, e.g. "review round 2: 3 agents running">
Asks you: <the open question, one line> | nothing
Progress: <last commit or result, with its time> -- on track | stuck: <why>
ETA: <to READY, e.g. "~2 h: 1 review round + full suite"> | unknown: <why>
Size: review round <n> of <m> | <+N> lines (estimate <+E>, <k>x)
Outside scope: <branch work not in agreed.md ## Scope> | none
Next: 1. <item>  2. <item>  3. <item>
Waiting on: <session: what>          (only when there is something)
```

- **The verdict comes first.** WAITING ON YOU wins over everything else
  -- it is why the user switched here.
- **STUCK needs a cited fact**: two review rounds finding the same
  defect class, a blocker on another session, a failure that keeps
  returning, an ETA overrun by far. Slowness alone is not stuck.
- **ETA** counts the steps left (alignment points, the design, critics,
  review rounds, full suites), each with a rough length from this
  unit's own record; it names out-of-scope work that lengthens it.
  "unknown" with its reason beats a guess.
- **Size**: rounds from the review record against `agreed.md`'s
  expected rounds; lines are net non-test code of this unit, working tree
  included: `git diff --shortstat <base> -- tpyc lib runtime
  ':!tpyc/**/test_*.py'` plus the lines of untracked new files there,
  `<base>` = `git merge-base master HEAD`, or the later base sha in
  `size.md` when the unit is stacked on an earlier one; against the
  estimate in `size.md`, omitted
  before the design. For a positive estimate show the ratio; for zero or
  negative show the difference. The overrun mark: over 2x a positive
  estimate, or net positive / 100+ lines above a zero or negative one.
  Information, not a verdict; past the mark, the session's next message
  to the user carries one line: what used the lines, scope or a bad
  estimate.
- **Outside scope**: each changed test section and changed function
  since `<base>` mapped to an In scope entry, an approved addition, or a
  fix to a defect the branch introduced; list what maps to
  none, "unclear: <what>" when it cannot tell, "none" when all map.
- One line per field; no history, no mechanism.
