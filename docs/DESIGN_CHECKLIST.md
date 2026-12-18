# Design checklist

What a written design covers once `/tpy-align` has settled the direction
with the user. The writer follows it (the designers at architectural
scope, one writer at localized scope); the design critics and the
cross-check check the design against it and against `agreed.md`. It
holds for defects and features alike: a defect fix is designed as the
rule it restores, a feature as the rule it adds.

The agreed points are the contract. A section below that cannot be
satisfied without changing one of them is not settled by the writer: it
goes back to the user through `/tpy-align` as a reopened point.

**Scope.** Every section applies inside `agreed.md`'s `## Scope`: the
scope matrix, the sibling survey and "fix the class" cover the in-scope
shapes. A shape outside it enters the design only through the
"Widening only in the open" list of `/tpy-start` section 5; otherwise it
is filed.

## 1. The rule and its root

- **The rule, in one sentence** -- what a user reads to predict the
  behavior. Everything the implementation cannot yet honour goes in a
  "current limitations" list pointing at its unit, never into the rule.
- **Defect: the violated invariant, at the architectural level** -- not
  the line that crashed. Trace how data reaches the symptom (what is in
  scope, which prior phase set or failed to set it, which invariant the
  failure site assumes); the bug usually lives at the site that was
  meant to establish the invariant. Well-formed: "`current_ns` is None
  during member-init hoist, so binding-based dispatch in field access
  falls through silently."
- **Feature: the invariant it establishes** that other phases must
  respect. Well-formed: "every `OptionalType(P_ref)` carries a
  `pointer_repr` flag if `P` is a reference type."
- **Missing capability, not a violated invariant** -- when a defect's
  root is that the behavior was never designed, say so: the design is a
  feature design, and the rule it adds is an agenda point for the user.

## 2. Precedent, and one mechanism per concept

- **Precedent check** -- name the existing helper, emit path, predicate
  or tracker that already solves the sub-problem, and reuse or extend
  it; or state why none fits. "I didn't look" is not a reason.
- **One mechanism per concept** -- a variant of an existing construct
  (containers vs records, lambda vs nested def, constructor vs function,
  property vs method call, generator vs other frames) goes through the
  shared path, with the one real difference at the single site that
  consumes it. A shared path that cannot take it within this unit is a
  finding for the user, not a reason to fork.
- **Fix the class, not the instance** -- within the agreed scope, a
  chokepoint every site routes through beats per-site patches. A single-instance fix needs a stated
  reason and a BUGS.md entry for every sibling left unfixed.
- **Where each piece lives** -- parser (`tpyc/parse/`), sema (which
  module, which new fact), type system (`typesys.py`, `coercions.py`,
  `type_def_registry.py`), lowering / emit (`tpyc/thir/lower/`,
  `tpyc/thir/emit.py`; a new sema->codegen fact goes on a THIR node or
  the lowering context), the printer skeleton (`tpyc/codegen_cpp/`),
  runtime (`runtime/cpp/include/tpy/` -- or TPy in `lib/tpy/`, principle
  #11), stdlib (`lib/tpy/`, with its `lib/cpy/tpy/` stub).

## 3. Facts first, and the stop rule

- **Stop rule** -- a design that makes a verdict depend on analysis or
  source ORDER (which binding came first, which arm is analyzed last, a
  use before or after a loop back edge), or adds an exception to a rule
  the user sees, is at the wrong layer. Name the missing fact and its
  home (a whole-function pass, the Phase-2 fixpoint, a slot verdict, a
  MIR Place) and present that unit as the fix.
- **Facts first, consumers after** -- list every gate the design puts on
  its rule ("only callees with one record parameter") and the missing
  fact each stands for. Such a fact is its own unit, ordered first; the
  design states what share of everyday code each remaining gate admits.
  Critic rounds that keep finding holes are never converged by narrowing
  the rule's domain.
- **Per-name verdicts are order-free whole-function facts** -- a verdict
  about a name that must hold for the whole function (whether a view of
  it owns, whether it lends, whether its storage dies with a block) is
  read from a fact (the pre-scan today, MIR later), never from a list of
  the statement kinds that can affect it or from tracker state at the
  event site: such a list has a hole per spelling it did not name.

## 4. Scope matrix and pitfalls

- **Pitfalls walk** -- each `docs/PITFALLS.md` entry that can apply, in
  one line: how the design respects it, or why it cannot apply.
- **Scope matrix** -- positions (free function, method, constructor,
  module-level statement, generator body, async body, comprehension,
  closure, context-manager body, `try`/`finally`, `@error_return` body,
  `match` arm) by shapes (scalar, tuple, `Optional`, union,
  `str`/`bytes`, `Own[T]`, `readonly[T]`, `Ptr`/`Span`, `Box`/`Rc`) and
  slot kinds (local, param, return, field, container element, global).
  Every applicable cell is covered-by-section, not-applicable-because,
  or gap-filed-as. Module-level cells rank last: their target is TODO.md
  "Module scope is the body of __tpy_init".
- **Sibling survey** -- type-shape siblings (`Optional` / union / `Ptr`
  / `Box` / `Own`; `list` / `dict` / `set` / tuple / `Array` / `Span`;
  records / enums / protocols), callable siblings (functions, methods,
  constructors, lambdas, async functions, generators), wrapper siblings
  (generators, async, context managers), the twins (a generic and its
  concrete version, a `@native` / `@cpp_template` binding and the TPy
  function with its signature).
- **Sliced scope** -- cells deliberately left out are listed in the
  design and filed in TODO.md / BUGS.md with the same go.

## 5. CPython parity

For every surface that is valid Python: CPython's observable behavior on
the same source, and a verdict per class -- reference-vs-copy and
mutation visibility (fields, container elements, tuples, unions,
captures, match bindings, walrus, loop variables); evaluation order and
side-effect count (ORDER is postponed: a new site joins
`BUGS.md#subexpression-right-to-left-eval` and its render is pinned;
COUNT is not postponed); exception semantics (catchable vs panic,
`finally` / `__exit__` ordering); scoping and binding lifetime; numeric
and string semantics; equality / identity / truthiness;
accepted-then-ignored syntax (never: error or warn).

- **Match** -- done.
- **Acknowledged divergence** -- requires all three: a compile-time
  diagnostic at the site, an explicit spelling that acknowledges or
  avoids it and silences the diagnostic (reuse `copy()`, `.clone()`, an
  annotation, a directive before minting one), and a
  `docs/LANGUAGE_FEATURES.md` note.
- **Silent divergence** -- never; it goes back to the user.

TPy-only surfaces (`@native`, `Ptr` operations, directives) say so and
skip the parity verdict.

## 6. Risks

- **Unification vs special case** -- does the design remove a parallel
  path or add one? A new special case says why no existing pattern
  extends.
- **Performance** -- new loops over types, methods or signatures;
  overload resolution, protocol conformance and mutation propagation are
  the usual size-proportional cliffs.
- **Blast radius** -- files, phases, and the existing snapshots that
  change (count, kind, one generated-C++ line before/after); the go
  approves their regeneration (CLAUDE.md snapshot policy).
- **Patch alternative** -- only when the real fix is too costly now:
  what new bug surface it adds, the BUGS.md entry that tracks the real
  fix, and why it does not complicate that fix later.

## 7. Tests and docs

- **Tests** -- the reproducer or minimal example as a snapshot case
  named by its mode (`error_`, `panic_`, normal); an inverse case (the
  nearest valid code that must keep compiling, keep its facts, keep its
  output); one condensed case with a section per covered matrix cell
  (CLAUDE.md "Condensed cases"); `error_` variants at the one most
  representative position; reference-type cases mutate after the
  boundary; CPython-compatible unless the case truly needs C++-only
  behavior.
- **Docs** -- `docs/LANGUAGE_FEATURES.md` in the same commit; the area's
  design docs grepped for claims the change falsifies;
  `docs/ARCHITECTURE.md` for type-system or sema-structure changes;
  `docs/STDLIB_ROADMAP.md` for stdlib coverage; `docs/TPY_FOR_AGENTS.md`
  when the user-facing surface coding agents rely on changes.

## 8. Confidence

- **High** -- verified in code; the sibling survey is done; no
  unverified assumption that could change the design's shape.
- **Medium** -- one material assumption unverified: name it and the
  cheapest probe that would settle it.
- **Low** -- rests on inference about how existing phases behave; the
  default is more analysis, not the build.

## 9. Definition of done

The final report states each:

- the reproducer or minimal example, re-run, shows the agreed behavior,
  before and after;
- the test plan landed and the full suite is green;
- `BUGS.md`: the entry the work closes is removed; residuals, unfixed
  siblings and sliced-out cells are filed;
- the docs are current (section 7);
- snapshot changes match what the go enumerated; neutral or improving
  extra churn is listed, a regression or behavior change goes back to
  the user.

## Throughout: adjacent issues

Nearby defects, missing diagnostics, duplicate logic, stale comments
found along the way are filed (`BUGS.md` for defects, `TODO.md` for
gaps), never left in a summary. One that blocks the work goes to the
user at once.
