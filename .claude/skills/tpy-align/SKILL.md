---
name: tpy-align
description: A top-down discussion with the user until we agree on how something should work -- the goal, the scope, the language rules and diagnostics, the generated C++. Opens with an agenda of points, each with a recommendation, that the user signs off or rejects; then discusses the rejected points one at a time, going deeper only where it matters, checking each of the user's answers critically against the principles, earlier decisions and the existing system before recording it in agreed.md. Invoked by /tpy-start, at a re-plan, or whenever a direction needs settling (a process or tooling question too).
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

## 1. The agenda

One message, the top-level points in order, numbered, each:

- the point in one line, in user terms (a Python shape and what it
  does, a diagnostic, a C++ line, a scope boundary);
- the recommendation, and the fact behind it (a probe result,
  `file:line`, a principle, an earlier decision of the user quoted with
  its date).

Before sending, check the recommendations against each other and the
principles. The user signs off points ("1-4 fine") or rejects them ("no
to 5"). Signed-off points go to `agreed.md` at once; a sign-off with a
change ("3, but with X") is an answer and gets section 2's check.

Before writing a point that is a choice under an earlier decision (R1 or
R2 of R), check that R still holds. If it does not, the point is R, not
its options.

## 2. One point at a time

Each rejected or open point gets its own message:

- for a language or C++ point: the Python shape, what each option does
  with it, and the C++ each yields; for a process or tooling topic: the
  concrete case each option changes;
- labelled options with their consequences, the recommendation first;
- the evidence.

The R-before-R1/R2 check of section 1 applies to every point here too.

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

- the user disagrees or asks to go deeper;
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

`/tmp/agents/<unit>/agreed.md` (or the topic's directory). The agenda
is written there first, so a compaction loses nothing: `## Open` holds
each point not yet agreed (rejected or open, its options and the
recommendation); `## Agreed` holds one entry per settled point:

```
<n>. <the point, in user terms> -- <date>, user: "<their words>"
   <one line: the evidence, or the counter-check and how it was settled>
```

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
