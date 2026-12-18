---
name: tpy-start
description: Start any unit of work -- a bug, a feature, an extension, a stdlib addition (a re-plan re-enters at /tpy-align, section "Re-plans"). Restates the ask, investigates with agents (reproducer, what master does and prints, the existing mechanism, siblings, related BUGS/TODO entries and other sessions' lines), sizes it localized or architectural, then opens /tpy-align with a half-page fact sheet and the agenda it discusses with the user point by point. After alignment it runs the design (one writer, or four designers at architectural scope), the critics and the cross-check, and ends with a short go message. Invoke at the start of every unit; nothing is coded before the user's go.
---

# /tpy-start

One entry for every unit of work. Bugs and features are not told apart
up front: a bug often turns out to be a missing feature, and both are
designed as the rule they restore or add. The user sets the direction in
`/tpy-align`; this skill prepares that discussion and runs everything
after it.

## Arguments

Free text: a `BUGS.md` slug or phrase, `BUGS.md:LINE`, a TODO.md
phrase, `upstream #N`, a `file:line`, a reproducer path, or a plain
description. A positional reference ("the first one") resolves only
against the list in the turn just before.

## 1. Restate

Quote the record (the BUGS.md / TODO.md entry's first line) or restate
the ask in one sentence, and go on. Ask first only when the ask is
ambiguous enough that investigating would be wasted.

Name the unit: a short kebab-case `<unit>`. Its directory is
`/tmp/agents/<unit>/` (probes, `facts.md`, `agreed.md`, the design), and
the `SESSION.md` item names that directory from the start.

## 2. Investigate

Agents, in parallel where independent (CLAUDE.md "Orchestration"); the
orchestrator keeps the conclusions, not the file dumps.

- **Reproduce** in `/tmp/agents/<unit>/`: for a defect, the failing
  case, its exact error or output and where it surfaces; for a feature,
  the minimal example (10 lines or fewer -- longer is a hint the scope
  should split) and the nearest code that works today. A defect that
  does not reproduce on master stops here: report it, with the probe,
  as possibly stale or already fixed.
- **What master does**: the behavior, CPython's result for the same
  source, and the generated C++ (`uv run tpy --dump-code`) for the shape
  and its nearest working sibling.
- **Root, for a defect**: trace how data reaches the symptom to the
  site that should have established the invariant
  (`docs/DESIGN_CHECKLIST.md` section 1). A root that reads "this was
  never designed" makes the unit a feature; say so in the fact sheet.
- **The existing mechanism** the work would reuse or extend, by name and
  `file:line`.
- **Siblings**: the positions, shapes and twins the same rule reaches
  (checklist section 4), probed where cheap.
- **Records and other lines**: related `BUGS.md` / `TODO.md` entries
  and design docs (agents); other sessions' lines on the same code (the
  orchestrator itself, from their `SESSION.md` and `ListAgents` --
  subagents never read a `SESSION.md`). A line already building the same
  fact is named, never duplicated.

## 3. Size

- **Localized** -- one rule, one existing mechanism, every touched site
  enumerable.
- **Architectural** -- a new fact, a new invariant other phases respect,
  a crossing of parse / sema / lowering, or a sibling interaction
  (Optional / union / Ptr; functions / methods / constructors;
  generators / async / context managers).

There is no "trivial": every unit gets the agenda and the go message.
The size sets the `/tpy-align` question budget and the design path
below. When unsure, architectural. A finding in the discussion can
resize the unit, and so can the localized writer finding that no
existing mechanism fits.

## 4. Fact sheet and agenda

Write `/tmp/agents/<unit>/facts.md` -- at most half a page, code first:

- the reproducer or minimal example and what it does on master (output,
  error, or the C++ that fails), and what CPython does;
- the root (defect) or the gap (feature), one sentence;
- the existing mechanism and the siblings found;
- related records and other sessions' lines;
- the size.

Then run `/tpy-align`: the goal restated, the fact sheet, then the agenda,
code first. The agenda holds the top-level points the user
owns -- the goal, the scope (in, out, separate units), the language
rules and diagnostics, the generated C++ for the key shapes, the
expected review rounds and the proposed branch -- each with a one-line recommendation and the fact
behind it. Compiler internals are not agenda points; they belong to the
design below. For a small fix the agenda may be one point (the shape,
what it does after the fix, the C++ line that changes, the test), plus
the scope and the expected review rounds, which every agenda carries.
Agreeing the agenda is not the go; the go comes on the go message
(section 7) -- except for a localized unit, see "One sign-off" there.
The agenda opens the discussion; `/tpy-align` then takes the points one
at a time unless the user accepts them.

Proposed branch, as an agenda point: on `master` or an unrelated
branch, a new branch off master with a short kebab-case name; on a
branch that is already the fitting home, staying put.

## 5. Design (after alignment)

The direction is settled; the design fills in the compiler side and
the details, following `docs/DESIGN_CHECKLIST.md`, inside `agreed.md`'s
scope. The writer also gives an estimate of the net lines of
non-test code (`tpyc/`, `lib/`, `runtime/`), for information only: it
goes into `/tmp/agents/<unit>/size.md` and the go message, never into
`agreed.md` or `design.md`, which reach the implementer.

**Widening only in the open.** A design may cover a shape outside "In
scope" only with a reason -- leaving it out would break the twin rule,
the same change covers it, or the agreed shape cannot be fixed without
it -- and lists each such addition with its reason and cost. The go
message carries the list; nothing is added without a line there.

**Localized** -- one writer (the orchestrator or an agent) writes
`/tmp/agents/<unit>/design.md`.

**Architectural** -- four designers, launched once, in ONE turn:
Codex and Gemini (`scripts/crosscheck_run.py <engine> start
/tmp/agents/<unit>/designers-<n>/<engine>
/tmp/agents/<unit>/designers-<n>/prompt.md`), the `fable-crosscheck`
agent, and one `general-purpose` agent on the Opus model, each with its
own work directory under `designers-<n>/` (`<n>` counts design passes).
One prompt file names the repo path, the base sha, `facts.md` and
`agreed.md`, and asks, in order:

1. **The agreed points, critically**: is each consistent with the rest
   of the language and `docs/PRINCIPLES.md`, does it generalize to the
   sibling shapes and positions, does any rest on an earlier point that
   is wrong? A problem is reported as a challenged point with its
   evidence, first; the designer still writes part 2 on the point as
   agreed and says what changes if the challenge holds.
2. **The compiler side**: the fact and its home, the data structures,
   the existing mechanisms reused, what is removed, following
   `docs/DESIGN_CHECKLIST.md`, with the C++ before/after for the key
   shapes probed on the base sha.

Every designer reads `docs/PRINCIPLES.md` first; the repo is read-only;
probes run from its own directory; no `pytest` or `update_snapshots.py`;
nobody sees another's design or this conversation. Each reply is saved
as `designers-<n>/<name>/design.md`. Codex and Gemini follow CLAUDE.md's
exit-code rules; a Fable or Opus agent that errors is rerun once. A
designer still missing is named, with its reason, in the merge.

**Merge** into `designers-<n>/merge.md` (one table: challenged points,
the fact's home, data structures, mechanism, C++, risks) and one
`design.md`, naming each part's source. A challenged agreed point, or a
real disagreement on architecture (another home, invariant or data
structure that a probe or the code does not settle), goes back to the
user as a short `/tpy-align` round on just those points; a direction
only one designer proposes goes too, unless a probe or the code refutes
it. After that round the merge is revised to what was agreed; the
designers run again (`designers-<n+1>`) only when it moves the fact's
home or the data structures. The orchestrator does not write a design
of its own.

## 6. Critics and the cross-check

Run on `design.md` in ONE turn: the critic agents the change calls for
(`cpython-parity` when behavior, acceptance or a diagnostic changes,
unless the surface is TPy-only -- `docs/DESIGN_CHECKLIST.md` section 5;
`codegen-correctness` when the render changes; `architecture-fit` when a
mechanism or fact is added -- all three at architectural scope, the
parity exception aside), the
`fable-crosscheck` agent, and Codex and Gemini in background shells.
Each critic's prompt starts with `DESIGN MODE` (its definition's "Design
mode" section) and carries the protocol: read `docs/PRINCIPLES.md`
first; nothing is implemented, so the toolchain-caught filter is off --
promised C++ that would not compile is a finding; read `design.md`,
`agreed.md`, `facts.md`, the probes and the base sha; probe the base sha
when a finding depends on today's behavior; never edit the repo, run
`pytest` or `update_snapshots.py`; no conversation or agent reports.
Codex and Gemini get the same in one prompt file, under
`/tmp/agents/<unit>/critics-<n>/`.

**Premise first.** Every critic and cross-check reviewer answers, before
anything else: is each design decision that leads to the one under
review still right given what you see -- and, at localized scope (no
designers ran) or for a point agreed after the designers, each agreed
point? Does any option or mechanism exist only because an earlier
decision was wrong? "Premise wrong" is reported above any choice
between options.

A shape the design covers beyond `agreed.md`'s In scope list without a
line in its additions list is a finding for every critic.

Merge the findings into `critics.md`, tagged `[both: ...]` (two model
families, or a cross-family reviewer and a critic), `[codex]`,
`[gemini]`, `[fable]`, `[critic]`; Fable with an Opus critic is not
`[both]`. Verify each against the code or a probe. Confirmed findings
that stay inside the agreed points fix `design.md` silently; one that
challenges an agreed point, or needs a new user-visible choice, goes to
the user as a `/tpy-align` point; `design.md` then takes the answer and
the critics that raised it check that change once. One critic round per
design; when the critics reject the approach itself, revise and run
them once more; a rejection after that goes to the user as a
`/tpy-align` point.

## 7. The go message

At most half a page:

- the agreed points, one line each (a link to `agreed.md`);
- the key Python shapes with their behavior and the C++ they get, before
  and after;
- the architecture in a few lines: the fact and its home, the data
  structures touched, generic path or special case (and why);
- the units in order, the tests, the existing snapshots that change
  (count, kind, one before/after line);
- only the findings (designers or critics) that challenged an agreed
  point or needed a new choice, and how they were settled;
- "Added beyond agreed scope: <shape>, because <reason>, cost <lines /
  tests>", one line per addition, for the user to approve or strike;
  approved ones go into `agreed.md`'s `## Scope`;
- the line estimate and the expected review rounds;
- confidence and what caps it; the branch.

**One sign-off for a localized unit.** When every agenda point was
agreed as recommended (accepted, or discussed and kept), the design
adds nothing beyond the agreed scope, and no critic or cross-check
finding challenged an agreed point or needed a new choice,
that agreement is the go: the go message is sent as a notice
("starting") and implementation begins. Anything else waits for the go.

The user's go starts implementation (CLAUDE.md "Orchestration"). First
the agreed branch: a new one is `git checkout -b <name> master` (never
propose deleting an old branch). The implementer's brief quotes
`agreed.md` verbatim with its dates and names `design.md`; it carries no
line estimate. The implementer stays inside `## Scope`: anything else it
notices is reported, not fixed (CLAUDE.md "A branch holds its goal"). Record the
unit as `designed` in `SESSION.md`, `decision pending` cleared.

## Re-plans

A `/tpy-review` convergence stop, a review fix that would replace a
mechanism, or a premise that proves false re-enters at `/tpy-align`
with what the rounds found and why the plan let it through -- not at
the investigation. The fault is often compiler-side, so the agenda
states it as a fact and the design must answer it: a re-plan always
gets a new design pass on what changed (the localized writer, or
`designers-<n+1>`), the critics, and a new go message. Until that go
the `SESSION.md` item carries `decision pending: re-plan`.

## Throughout

- Adjacent issues found are filed (`docs/DESIGN_CHECKLIST.md`
  "Adjacent issues").
- When the user says "just build it" under time pressure, push back once:
  one round trip costs less than a wrong design.
- Do not start coding before the go; do not push, force or `-D`.
