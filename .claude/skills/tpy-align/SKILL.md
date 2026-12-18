---
name: tpy-align
description: A top-down discussion with the user until we agree on how something should work -- the goal, the scope, the language rules and diagnostics, the generated C++. Opens by restating the unit's goal and listing the points to discuss; then discusses each point with the user, one at a time and top-down, going deeper only where it matters -- the user may accept any point or all of them without discussion; checking each of the user's answers critically against the principles, earlier decisions and the existing system before recording it in agreed.md. Invoked by /tpy-start, at a re-plan, or whenever a direction needs settling (a process or tooling question too).
---

# /tpy-align

The user sets the direction; this skill gets us on the same page fast.
It discusses what users of the compiler see -- the goal, the scope, the
language rules, the diagnostics, the generated C++ -- and leaves the
compiler internals to the design, except where the designers disagree
or the user asks.

## Arguments

The topic: a unit (`/tmp/agents/<unit>/`, with `facts.md` from
`/tpy-start`), a re-plan (the review rounds' findings), or a plain
question. Without `facts.md`, gather the facts the points need first --
anything the code, a probe or an existing rule answers is looked up,
never asked.

## 1. The opening: goal and agenda

One message, in plain words -- Python shapes, diagnostics, C++ lines;
never internal names (compiler functions, `BUGS.md` slugs, design
labels; those go in `agreed.md`):

- **The goal**, restated in two or three sentences: what the unit is
  for and what changes for a user, with one short example.
- **The agenda**: the points to discuss, numbered, top-down -- the
  direction first, then the scope, the language rules and diagnostics,
  the generated C++, then the review rounds and the branch. Each point
  is one line with its recommendation.

Two points are always on the agenda of a unit:

- **Scope.** "In scope" lists what the unit delivers, in a form a
  reviewer can check: Python shapes and their positions when programs
  change; the functions and types delivered for a library surface; the
  mechanisms replaced or removed for internal work, with "no program
  compiles differently, no C++ changes". "Out of scope" names what is
  nearby and left out, each filed in `BUGS.md` / `TODO.md`. A unit that
  fits none of these forms gets a form proposed for it on the agenda.
  `BUGS.md` / `TODO.md` references go under the list, for bookkeeping.
- **Review rounds.** The expected number (usually 2 localized, 3
  architectural). One round more stops the unit (`/tpy-review`
  "Convergence").

The agenda starts the discussion; it is not a form to sign. End the
message by taking up point 1 (section 2). The user may opt out at any
time: "accept 3-5" or "accept the rest" records those points as
recommended without discussion -- the shortcut for simple points.

Before sending, check the recommendations against each other and the
principles. Before writing a point that is a choice under an earlier
decision (R1 or R2 of R), check that R still holds. If it does not, the
point is R, not its options.

## 2. One point at a time

Every point is discussed, in agenda order, unless the user accepted it.
One point per message:

- what the point decides and why it matters, in a sentence or two;
- for a language or C++ point: the Python shape, what each option does
  with it, and the C++ each yields; for a process or tooling topic: the
  concrete case each option changes;
- labelled options with their consequences, the recommendation first;
- the evidence.

Start each point at its top level (what, and why); go into its detail
only per section 3. The R-before-R1/R2 check of section 1 applies here
too. When the user answers without settling the point (a question, a
remark), answer it and stay on the point. `/tpy-align` invoked again
with nothing answered resumes the first open point; it never re-sends
the agenda.

**The user's answer is checked, not taken.** Before recording it, check
it against `docs/PRINCIPLES.md`, the user's earlier decisions, the
existing mechanisms, and the sibling shapes and positions (probe where
cheap). When it conflicts, does not generalize, or costs more than it
seems (a special case, a copy, a second code path), the next message
says so with the evidence and a counter-proposal, and asks again. The
user decides -- after seeing the problem. Nothing goes to `agreed.md`
until that is settled.

## 3. How deep

A point goes a level deeper only when:

- the user disagrees, questions it, or asks to go deeper;
- the answer changes which programs compile, what they do, or the C++
  they get, and the facts do not settle it;
- a premise check fails.

Implementation detail that changes none of these is left to the design.
"Good enough" from the user closes a branch; it is not reopened unless a
later fact contradicts it.

**Budget**: about 3 questions for a localized unit, 10-15 for an
architectural one. Going past it means the goal is drifting or the unit
should split: stop, say so, and ask whether to split.

## 4. agreed.md

`/tmp/agents/<unit>/agreed.md` (or the topic's directory). The goal
and the agenda are written there first, so a compaction loses nothing: `## Open` holds
each point not yet agreed (its options and the recommendation); `## Agreed` holds one entry per settled point:

```
<n>. <the point, in user terms> -- <date>, user: "<their words>"
   <one line: the evidence, or the counter-check and how it was settled>
```

`## Scope` holds what the scope point agreed, kept current with dates:

```
In scope:      <entry>; <entry>; ...
Out of scope:  <entry> -- to file; ...
Additions:     <entry>, because <reason> -- <date>, approved
Review rounds: <m> expected, <n> used
```

An addition the user approves (in the go message, or a later "also fix
X?") is added; one the user strikes is removed from `design.md` too;
after a stop at the round limit, the total the user sets replaces `<m>`;
`/tpy-review` updates `<n>` after each round. It is the one list the
design, the implementation and the review check scope against. The
out-of-scope entries are filed on the branch after the go.

The line estimate is not in `agreed.md` (implementer briefs quote it):
it goes in `/tmp/agents/<unit>/size.md` with the unit's base sha.

It is the contract for everything after: the designers and critics
check against it, the go message lists it, implementer briefs quote it
verbatim. While the session waits on the user, its `SESSION.md` item
(when the topic has one) carries `decision pending: <the point>`, set
when the point is asked and cleared when it is answered.

**Reopening.** A later fact that contradicts an agreed point (a
designer's or critic's challenge, a probe, a review round) goes back to
the user as a point of its own: what was agreed, what is true, the
counter-proposal. It is never revised quietly.

## 5. Close

When every point is agreed, one message: the agreed points, one line
each. Then return to the caller (`/tpy-start` continues with the
design), or, for a standalone topic, say what happens next.

## Not here

- No cross-check per question before the go: architectural units get it
  from the designers reviewing `agreed.md`, localized units from the
  critics and the cross-check on the written design. After the go, a
  single decision (a set-aside item, a review finding) passes the
  cross-check before it reaches the user (CLAUDE.md "Decisions stand
  alone"); a re-plan's points are checked by the critics of its new
  design (`/tpy-start` "Re-plans").
- No compiler internals as agenda points, unless the designers disagree
  on the architecture or the user asks.
- Points come one per message after the agenda; never a batch of
  questions.
