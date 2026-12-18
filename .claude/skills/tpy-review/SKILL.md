---
name: tpy-review
description: Run a parallel multi-agent review of TurboPython compiler changes. Dispatches specialist reviewers (codegen, architecture, tests, safety, runtime, docs, conventions) and the Codex cross-check (plus Gemini in parallel on round 1 and the closing round, and after its findings on a round that triggers the convergence stop) and aggregates findings into a unified report.
---

# /tpy-review

Run a parallel multi-agent review of changes on the current branch.

## Arguments

Optional base ref. Defaults to `master`.

- `/tpy-review` -- review current branch vs `master` (including uncommitted changes)
- `/tpy-review HEAD~3` -- review last 3 commits
- `/tpy-review origin/master` -- review against the remote master

## Context

Current branch: !`git branch --show-current`
Argument: $ARGUMENTS
Status: !`git status --short`

## Steps

### 1. Resolve base ref

If `$ARGUMENTS` is non-empty, use it; otherwise use `master`. Resolve to a stable SHA via `git rev-parse <ref>` and use the SHA for all downstream commands so the review stays consistent even if branches move.

If there are uncommitted changes, the review covers both committed and uncommitted state (`git diff <BASE>` without a second ref).

**Two ranges.** `<BASE>` (step 1) stays the branch base for the whole review; each round also has its own range -- round 1 and the closing round review `git diff <BASE>` (working-tree edits included), a tail round reviews its tail (below). Classification (step 2), specialist dispatch and the cross-check prompt use the current round's range.

**The closing round reviews the whole branch.** When a tail round has no "Handle now" items, the review ends with one closing round over `git diff <BASE>`, with every specialist the diff selects plus Codex and Gemini. A round 1 with no "Handle now" items is already the closing round. There is one closing round per review: its own fixes are judged by `/tpy-ready`'s unreviewed-tail rule, and a tail round that rule orders is dispatched as an ordinary tail round (convergence-stop rule included) but does not start another closing round.

**Follow-up rounds review only the tail** since the HEAD the previous round reviewed (its report names it; if unknown, use the branch point) -- never since the previous round's fix commit, which a diff would exclude. The tail is the branch's own work: `git log --first-parent --no-merges <sha>..HEAD` plus each master merge's conflict resolution (`git show --remerge-diff <merge>`); master's commits brought in by a merge are not tail.

**Convergence and the round limit.** Rounds should converge: each finds fewer and smaller defects, and a tail round with no "Handle now" items ends the tail rounds (the closing round above follows). The expected number of rounds is in `agreed.md`'s `## Scope` (usually 2 localized, 3 architectural); a round past it is not dispatched -- stop and ask the user to continue, re-plan or split, with the analysis below. Every round counts, the closing round included; after each, update `Review rounds: <m> expected, <n> used` in `## Scope`. A limit stop runs no extra reviewer. When follow-up rounds keep finding NEW real defects instead of converging, stop before the next round: that points at the initial plan or analysis, not at the fixes. Re-examine the plan before doing anything else, and show the user that reasoning:

- **What the rounds found** -- the defects of each round, grouped into the recurring class(es).
- **Why the plan produced them** -- which assumption, missed sibling, wrong invariant or wrong layer of the original analysis lets that class keep appearing.
- **Was the plan right?** -- a verdict: the approach holds and only its coverage was incomplete, or the approach itself is wrong.
- **What now** -- recommended next step (continue with a new round total the user sets, split the unit, re-plan via `/tpy-align` (`/tpy-start` "Re-plans"), or back out), with the Python shapes and generated C++ that the corrected plan would change.

Then wait for the user's decision.

### 2. Classify changed files

Run `--name-only` over the current round's range (round 1 and closing: `git diff <BASE>`; a tail round: its tail) and bucket each path:

- **codegen-output**: `tests/cases/*/expected/{src,include}/main.{cpp,hpp}`
- **codegen-logic**: `tpyc/thir/**/*.py` (lowering and `emit.py`, the body
  renderer), `tpyc/codegen_cpp/**/*.py` (skeleton/printer layer)
- **compiler-py**: any `tpyc/**/*.py`
- **tests**: `tests/cases/**`
- **runtime-cpp**: `runtime/cpp/**`
- **docs**: `docs/**`, `BUGS.md`, `TODO.md`, `README.md`, `CLAUDE.md`
- **other**: anything else

A file can fall into multiple buckets (e.g. a generated `.cpp` is both `codegen-output` and `tests`).

### 3. Decide which specialists to dispatch

Skip a specialist when its scope is empty:

| Specialist | Dispatch when |
|---|---|
| `codegen-correctness` | `codegen-output` OR `codegen-logic` non-empty |
| `architecture-fit` | `compiler-py` non-empty |
| `test-coverage` | always (cheap; catches missing tests for compiler changes) |
| `safety-model` | any of `tpyc/sema/`, `tpyc/typesys.py`, `tpyc/coercions.py`, `tpyc/thir/`, `tpyc/codegen_cpp/`, or `runtime/cpp/` touched |
| `cpython-parity` | any of `codegen-output`, `codegen-logic`, `tpyc/sema/`, `tpyc/typesys.py`, `runtime/cpp/`, or `tests/cases/` touched (effectively always for compiler work) -- catches TPy-vs-CPython behavioral divergence the cpy test phase can't (mutation-dependent or `no_cpython`-masked) |
| `runtime-cpp-correctness` | `runtime-cpp` non-empty |
| `convention-compliance` | always (cheap; checks the diff against CLAUDE.md's written rules across all changed files) |
| `docs-sync` | always (cheap) |
| cross-check: Codex (CLAUDE.md "Orchestration") | always |
| cross-check: Gemini | round 1 and the closing round, dispatched with the specialists; not the tail rounds between them. When a tail round's verified findings trigger the convergence stop, Gemini is run on that round's range with the same prompt before the stop is presented |

**Re-derive the buckets from the CURRENT diff on every round.** A review's fix commit routinely moves code into a bucket that was empty at the previous classification (a runtime helper added to `runtime/cpp/`, a harness change to `tests/conftest.py`); the specialist for that bucket must run. Never drop a specialist because it came back clean last round.

### 4. Fan out specialists IN PARALLEL

Send **one message with multiple Agent tool calls** -- one per dispatched specialist -- and, in the same message, Codex -- and Gemini on round 1 and the closing round -- each in its own background shell (Gemini on a convergence-stop round runs later, per the table). Do NOT serialize.

Each prompt should include:
- The current round's range (step 1 "Two ranges"), as the git command to run
- The pre-classified file list relevant to that specialist (so the agent doesn't waste tokens re-discovering)
- A reminder to output in the specialist's documented format

Never pass the implementer's report, the branch summary or this conversation: reviewers judge the code at the sha, not claims about it. The approved design (its `design.md`) may go along; the user's `agreed.md` always does.

The cross-check's one prompt file, shared by Codex and Gemini (launch, directories and exit codes per CLAUDE.md "Orchestration") names the repo path, the current round's range as the exact git command to run (`git diff <BASE>` for round 1 and closing, so the working tree is included; the tail range otherwise) and the approved design with `agreed.md`, asks for defects only (wrong C++, silent divergence from CPython, a missed sibling position within `agreed.md`'s In scope list, a parallel implementation of an existing decision, a missing test), each with `file:line`, in the same Critical / Warning / Suggestion sections. A reviewer still unavailable after that is named in the report header with its reason.

Example prompt skeleton:

```
You are reviewing: <the current round's range, as the git command to run>.
Branch base: <BASE> (<original-name>); this round: <round 1 | tail | closing>
Files in your scope:
  <list of files from classification>

Follow your documented process and output format. Do NOT run pytest or update_snapshots.py.
```

### 5. Aggregate

Once all specialists return, synthesize a unified report. Be terse -- one bullet per finding, a single short sentence. NO code excerpts, NO "Fix:" sub-bullets. The user will ask for details on any finding they want to drill into; surfacing every detail up front is noise.

- **Dedupe**: when multiple specialists flag the same `file:line` with related issues, merge into one entry crediting all contributing specialists.
- **Mark cross-family agreement**: a finding a cross-check reviewer and a specialist, or Codex and Gemini, both raised is tagged `[both]` -- the strongest signal in the report; name the sources (`[both: codex, safety-model]`, `[both: codex, gemini, safety-model]`). A cross-check-only finding gets no extra weight: it goes through the same severity and confidence handling as a specialist's.
- **Group by severity**: Critical first, then Warning, then Suggestion.
- **Silent CPython divergence outranks**: a `cpython-parity` finding that TPy behaves differently from CPython with no warning and no source-level spelling is a Critical, whatever `no_cpython.txt` says (except the known, postponed divergences the parity reviewer lists, graded as it says) -- keep it Critical even if it would otherwise read as a minor cost. A divergence that is warned or spelled is fine as a Suggestion. This is principle #2 (`docs/PRINCIPLES.md`); do not downgrade a silent divergence to a perf nit.
- **Filter noise**: if Suggestions total > 10 across all specialists, drop the lowest-signal ones (vague, duplicative of a Warning at the same location).
- **Carry confidence tags**: specialists may append ` (low confidence)` to a finding they couldn't fully verify. Keep the finding but preserve the tag -- it feeds the meta-review's confidence pass (step 8). Don't silently drop low-confidence findings here.
- **Note clean specialists**: list them explicitly so the user sees what was checked.
- **Minimize code references**: include `file:line` only when the user needs it to find the issue. Generic findings don't need a line reference.

- **Scope check**: besides the findings, list each change in the round's range that delivers a shape not on `agreed.md`'s In scope list and not an approved addition -- by test section and changed function, not by file; a fix to a defect the branch introduced is in scope. Each is a Warning, "outside agreed scope", set aside for the user (step 9) as a one-line question: keep it as an addition, or revert it and file it. Never filed while the change stays.

### 6. Present the unified report

Severity carries the action. Make it explicit in the section headers so the user can triage at a glance:

- **Must fix** (Critical) -- blocker; resolve before commit.
- **Should fix** (Warning) -- address before commit if cheap; otherwise file a follow-up in `BUGS.md` (defect) or `TODO.md` (gap) so it doesn't get lost.
- **Track or skip** (Suggestion) -- not a defect. File in `TODO.md` if worth remembering; else skip.

```
# /tpy-review report

Base: <BASE> | HEAD reviewed: <SHA> | round <n> of <m>: <round 1 | tail | closing> | <diff --stat one-liner of the round's range>
Size: <the /tpy-status "Size" line>   (past the overrun mark, one more line: what used the lines -- scope or a bad estimate)
Dispatched: <list> | Clean: <list> | Cross-check: Codex ran / unavailable (<why>), Gemini ran / unavailable (<why>) / not this round (tail)

## Must fix (Critical, <N>)
- short description [<specialist>] (file:line if specific)

## Should fix (Warning, <N>)
- short description [<specialist>]

## Track or skip (Suggestion, <N>)
- short description [<specialist>]
```

Omit empty severity sections. If everything is clean: `# /tpy-review report: all dispatched specialists clean`.

### 7. Recommend a sign-off plan

After the report, add a short **Recommendation** section: a single flat bullet list the user can scan in one pass, without re-reading the findings above. This is the skill's takeaway -- the user shouldn't have to synthesize the report themselves.

Each bullet: one action + one short reason. No file:line refs here (they're in the report above), no per-specialist attribution, no severity tags. Order by what should happen first.

Cover three buckets, but only as bullets -- do not use sub-headers:
- **Handle now**: every Critical, plus any Warning cheap enough to fix before commit -- each passing step 10's defect-or-scope test (its shape is on `agreed.md`'s In scope list, or the branch broke it); one that fails it goes to File and defer, whatever its severity. A defect the branch introduced is Handle now whatever its severity, never deferred or skipped.
- **File and defer**: Warnings worth tracking in `BUGS.md` / `TODO.md` but not blocking; Suggestions worth remembering.
- **Skip**: Suggestions not worth tracking (say so explicitly so the user knows they were considered).

If the list does not scan in one pass, the report itself is too noisy -- collapse related items.

Example:

```
## Recommendation

- Fix the `Optional[T]` borrow-form mismatch before commit -- miscompiles existing code.
- Add a regression test for the empty-tuple case alongside the fix.
- File the `@auto_readonly` doc gap in TODO.md -- not blocking, but easy to forget.
- Skip the naming nits -- bikeshed, not worth a follow-up.
```

If everything is clean or only trivial suggestions remain, a one-liner is fine: `## Recommendation: nothing to do; safe to commit.`

### 8. Optional: meta-review the recommendation

Draft the Recommendation in step 7 but DO NOT print it yet -- decide here whether to run a meta-review first, then print the (possibly folded) section.

For routine reviews -- few findings, no Critical, no design-doc changes -- skip and print as drafted. For larger or design-heavy reviews, dispatch a meta-reviewer that challenges the recommendation list before the user sees it.

Trigger meta-review when ANY of these holds:

- More than ~10 findings across all severities
- One or more Critical findings
- The diff includes design docs (`docs/*_DESIGN.md`, `docs/ARCHITECTURE.md`, `docs/IR_DESIGN.md`)

State the trigger reason in one short line ("Meta-review: triggered (Critical present)" or "Meta-review: skipped (routine)"). Note: routine compiler work routinely touches `tpyc/sema/`, `tpyc/codegen_cpp/`, and dispatches several specialists, so don't gate on those alone -- gate on signal in the findings themselves.

When triggered, dispatch ONE fresh-context `general-purpose` Agent with the *aggregated report (findings, with any `(low confidence)` tags) + drafted recommendation list + diffstat of the current round's range (`--stat`) + the file-bucket classification from step 2*. Do NOT pass the raw diff. The diffstat and file list let the agent spot-check severity claims and "hallucinated issue" suspicions without re-discovering scope.

Prompt it to do two things:

**(a) Confidence-score each finding.** Assign every finding a confidence using this rubric, then act on it:

- **High** -- verified against the actual code; clearly introduced by this diff; will bite in practice. Keep.
- **Medium** -- plausible and real but not fully verified, or minor/infrequent. Keep, marked.
- **Low** -- couldn't verify; may be a false positive, pre-existing, or toolchain-caught. **Auto-drop, UNLESS the finding is Critical** -- never auto-drop a Critical; instead downgrade it to a "verify manually" note so a real blocker is never silently discarded.

Honour the specialists' own `(low confidence)` self-tags as a strong prior toward Low. Show every dropped finding with a one-line reason so the user sees what was cut and why.

**(b) Challenge the recommendation list.** Flag:

- over-zealous suggestions disproportionate to actual impact
- recommendations that contradict project conventions in `CLAUDE.md`, `docs/LANGUAGE_FEATURES.md`, `BUGS.md`, or `TODO.md`
- hallucinated issues -- claims that refer to code or behavior that doesn't actually exist
- severity/bucket mismatches (e.g. a Critical that's really a Suggestion, or vice versa)

Output: the recommendation list with each item annotated `[meta: keep]`, `[meta: downgrade -> <bucket> because <reason>]`, or `[meta: drop because <reason>]`, PLUS a short "Dropped (low confidence)" list of findings cut in (a) with their reasons.

Fold the verdicts into the printed Recommendation. Keep the meta-reviewer's one-line reason next to any downgraded or dropped item so the user sees the dissent rather than a silent edit. Append the "Dropped (low confidence)" list (if any) under the report so cuts are visible, not silent.

### 9. Apply by default

Do not ask which subset to act on: go straight to step 10 with every "Handle now" and "File and defer" bullet; "Skip" bullets are dropped.

Set aside only bullets that need the user -- those CLAUDE.md "Decide what the user would decide" sets aside. Step 10 applies and commits everything else first; the turn then ends with those decisions, one at a time.

### 10. Execute

- Apply each "Handle now" item in order. If an item turns out to need real design analysis or root-cause work (not a mechanical fix), STOP and surface to the user -- recommend a re-plan via `/tpy-align` (`/tpy-start` "Re-plans") when it changes the approved design, or `/tpy-start` when it is a unit of its own, rather than improvising.
- The same stop applies when an item's fix would make a verdict depend on analysis or source order, or add an exception to a rule the user sees (the "Stop rule", `docs/DESIGN_CHECKLIST.md` section 3): that fix is at the wrong layer. Present the missing fact and its home instead of applying the patch, even when the patch is small -- a review round's fixes are where symptom patches accumulate.
- **Rule and twin first.** Before an item is triaged as a regression or a fix is chosen, write one line for it: the language rule for the shape, its twin(s) -- a `@native` stub and the user class with the same declaration, a generic and its concrete version, a union member and its scalar, a tuple element and its scalar -- and what each gives today, probed. That line decides the fix; "it worked on master" is an input to it, never the reason on its own, and an option is never chosen because it changes nothing against master or avoids asking the user. The line goes into the fix brief verbatim.
- Each applied item is stated with its probe before it is handed to an implementer or applied: the shape the finding names, the generated C++ line or output the fix must produce (checked with `uv run tpy --dump-code` on the current tree, not predicted), and the nearest shape that must keep working. Both shapes become test sections in the round's commit (`docs/PITFALLS.md` `review-fix-probed`).
- **A fix covers the finding's scope, not its line -- inside the agreed scope.** Before applying a fix, walk the finding's shape through the scope matrix (`docs/DESIGN_CHECKLIST.md` section 4), over the shapes on `agreed.md`'s In scope list (with approved additions) only -- the positions, the sibling forms (loop / comprehension / generator, a nested literal, a walrus), the generic and binding twins -- and decide each cell the same defect reaches by the defect-or-scope test below: fix the in-scope cells and the cells the branch broke, each with a test section (an `error_` case keeps its one representative position), and file the rest. A finding fixed at the one line it names leaves its siblings for the next round.
- **A fix that removes or replaces an existing mechanism is not a review fix.** Stop and surface it as a re-plan (`/tpy-align`): it changes the approved design, and its effects land far from the round that made it.
- **Defect, or new scope?** A finding (or a scope cell) is fixed in the branch when its shape is on `agreed.md`'s In scope list (with the additions the user approved), or the branch broke it -- a regression is always fixed. A shape outside it that the branch did not break -- a new position, form or rule -- is new scope: file it as a followup unit (`TODO.md` / `BUGS.md`) instead of widening the branch. The branch keeps its approved size.
- File each "File and defer" item into `BUGS.md` or `TODO.md` using the existing structure of each file (one-line summary, short context, `file:line` where relevant). Don't double-file.
- Run targeted `uv run pytest -k <pattern>` for cases plausibly affected as you make changes. After all items are applied, run `uv run pytest` once to confirm nothing else regressed.
- Snapshot churn on *existing* tests follows CLAUDE.md's snapshot policy: covered when the approved plan listed it; beyond it, neutral or improving churn is noted in the round's summary, a regression or behavior change stops for the user.

Once all items in this round are applied and the suite is green, commit them as a SINGLE commit, following the branch-aware policy in CLAUDE.md (auto-commit on a temporary working branch; ask first on `master`/`main` or any branch tracking a remote). One commit for the whole review round -- never a separate tiny commit per finding/item. Do NOT push. (The single-commit rule is the point: this is an automated review pass, so batching its applied fixes into one commit is fine and expected -- what to avoid is the per-remark commit spam.) End with one line: what was applied, what was filed, and the HEAD this round reviewed -- where the next tail round's range starts (`<BASE>` itself does not move).

## Important

- During the review phase (steps 1-8), do NOT run `uv run pytest`, regenerate snapshots, or make code changes. Specialists are forbidden from these and so are you. The developer runs the suite before requesting review; flag concerns rather than verifying via pytest.
- Step 10 is the ONLY phase where code changes and pytest are allowed; it runs by default (step 9).
- Never commit during the review phase (steps 1-8). Commit only at the END of step 10, once, for the whole round (branch-aware per CLAUDE.md: auto-commit on a temporary working branch, ask elsewhere). Never make a separate commit per finding/item, and never push.
- In step 10, regenerate snapshots only for the cases an applied item changes; the churn follows CLAUDE.md's snapshot policy.
