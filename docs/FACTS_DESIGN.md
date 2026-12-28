# Fact separation design

The design behind the fact model: the invariants, the decisions that hold
for every later unit, and what was deliberately left out. The mechanism
(`@fact`, `Fact.publish`, seals, the provider rule, the solve engine) is
described in docs/ARCHITECTURE.md "Fact model"; the facts themselves are
listed in docs/FACTS.md (generated). The units still to do are in TODO.md
"[facts] Fact-model units after the pilot (M1-M10)".

## Goal

Every compiler fact is written once, by one owner, and is auditable:
anyone can ask what a fact's value is, who published it, when, and why.
The first application was the record traits (nocopy, Send, Sync), which
were derived in one pass in definition order, so a class holding a class
defined later read that class's default answer.

## Invariants

1. **One fact, one meaning.** A declaration and an inference never share
   a slot (`declared_nocopy` vs the effective `is_nocopy`; later declared
   vs inferred readonly, direct vs transitive mutation, `cpp_template` vs
   operator spelling).
2. **One provider, published once.** A managed fact has one provider and
   is published once, at a named seal. Before that it is absent: a read
   raises `FactNotFinal` (inside the provider's own solve, the provisional
   value answers). A second publish raises.
3. **Derived facts read only sealed inputs and are solved per dependency
   group**, so the answer does not depend on definition order.
4. **Macros produce syntax** for their own target. They never write an
   info object, a side table, an expression type or a C++ string.
5. **Stages pass frozen products forward.** Sema's per-body results reach
   only THIR lowering; MIR and codegen read the frozen THIR module and
   sealed declared facts; codegen decides nothing and writes nothing.
6. **Ratchets only shrink.** Every existing unowned write, layer-crossing
   import and post-sema AST write is in a committed allowlist
   (`tpyc/facts/ratchet/`, `tpyc/test_layering.py`); a new one fails a
   test, and growing a list needs a stated reason.

## Decisions that hold for later units

- **An early read is an internal error in every compile**, not a fallback
  value. A fallback would let a missed reader refuse programs that compile
  today, and reordering classes is no workaround for a user. Exceptions are
  reviewed sites with a BUGS.md slug (import-cycle peers today:
  BUGS.md#import-cycle-peer-record-traits).
- **Providers live in sema or the driver.** THIR, MIR and codegen only
  read facts. `@provides` enforces it against the layer classifier
  (`tpyc/layers.py`). A synthetic carrier def that lowering builds (a
  constant initializer's, a field default's) gets its `body_yields` from
  the sema factory `TypeRegistrar.synthetic_def`, a sema provider called
  as the def is constructed.
- **Facts are declared on their owner classes**, not in a central
  catalog: `@fact` on a bodyless method, so the declaration sits next to
  the fields it is derived from and a reader finds the fact on the type.
  The overview (docs/FACTS.md, `--dump-facts`) is generated from the
  registry. `publish` takes no location argument (the seal comes from the
  open solve or the provider's seal scope) and there is no instance-side
  proxy: providers publish through the `Fact` object.
- **A provider reuses the existing per-type rule** (`record_copy_needs`,
  the `TpyType.is_send` / `is_sync` family) with provisional values during
  the solve; it never restates the rule. Dependency edges come from
  running the rule and recording which records it asked about, not from a
  second walker. Eager per-group solves were chosen over on-demand
  queries, which probes showed could not be made order-independent.
- **One fixed-point engine** (`Solve`, per strongly connected group, then a
  confirmation sweep) serves every derived and fixpoint fact.
- **Registration order** (declaration sub-phase 2): a shape step for all
  records (bases classified, circular inheritance checked, `__init__`
  fields inferred by name base-first, recursive aliases), then the record
  trait solve and the `types` seal, then the inheritance step base-first
  (MRO, overrides, Throwable, inherited constructor parameters), then the
  queued checks (`after_types`) in the order they were queued. Every check
  that reads a trait runs after the seal, so declared-protocol conformance
  and bound checks are queued. An immediate declaration error may be
  reported before a queued one.
- **Builder-emitted records** are solved as one late group per builder
  expansion, with their names promoted first.
- **Send/Sync markers** are not validated against traits before the seal:
  a rebuild before the seal is structural, and every substitution of a
  type parameter or `Self` after the seal canonicalizes the marker through
  one helper (`typesys.substitute_inner_types`). A marker takes its
  movability and nocopy from the wrapped type. Keeping markers unvalidated
  across the whole pre-seal window was tried and backed out: every check
  in the window then saw non-canonical types.
- **`may_interrupt` is a fact about analyzed bodies**: published at the
  body's analysis; a function without a body is answered from its
  declaration by `FunctionInfo.may_interrupt_answer`, the one accessor.
- **No cause is stored**: the generated C++ comment, the diagnostics and
  `--explain-fact` walk the parts the verdict was decided on (`copy_parts`)
  when they need one.
- **Auditing costs nothing when off**: publishes and seals are recorded
  only under `--dump-facts` / `--explain-fact`; reads are never recorded.
- **Checks under tests** (`TPY_FACT_CHECKS`, on in the suite): assignment
  or deletion of a managed fact raises, a publish by another module than
  the provider raises, and a trait query on a record whose module has not
  reached the seal raises.

## Deliberately out

- **Movability** belongs to the tuple line's movability unit, as a fourth
  trait of the same solve after a sema relocation check
  (BUGS.md#nomove-forward-field-relocated). Until then it is folded in
  source order after the inheritance step.
- **Trait queries from class macros** are postponed until the compiler
  structure is more stable (M7): refusing every query may not be the
  final rule, an allow-list is possible (BUGS.md#class-macro-trait-query).
- **Import cycles** need the export-preserving split of
  `_finalize_declarations` (M4); a cycle peer read before its seal
  answers a default today.
- **Phase-2 facts** (call-graph propagation) are not managed yet (M6,
  after the readonly work).
- **Generic = concrete twin** for Send / Sync (M10; copyability has it).

## Known residue

- BUGS.md#kept-marker-structural-rebuild-refuses: a marker rebuilt before
  the seal and never substituted afterwards (a `Self` substitution, a
  `U: ValueType` bound attach) stays a marker, so a tuple behind it is
  not indexable. A false refusal, accepted; fixed by TODO.md "Explicit
  structural marker rebuild" together with
  BUGS.md#written-marker-same-module.
- BUGS.md#protocol-member-relation-unsound-arms: the protocol return check
  accepts a base where the requirement names a subclass (now in both
  definition orders).

## Layering target

```
driver      compiler, cli, repl, build_cache   (parse -> sema -> lower -> MIR -> codegen)
backend     codegen_cpp/ (+ thir/emit.py)       reads ModuleTHIR, declared facts, MIR results
mir         mir/                                reads ModuleTHIR, declared facts
thir.lower  thir/lower/                         reads sema via per-body facts + declared facts
thir core   nodes, forms, frame, reject, validate, module (ModuleTHIR)
sema        sema/, value_category, prescan, macro_api, param_abi, record_traits
frontend    parse/parser, frontend_ir           ast: parse/nodes
shared      typesys, type_def_registry, facts/, diagnostics, identity_map, cpp_spell
```

Codegen reads the declaration skeleton, `ModuleTHIR` (signatures with
rename and passing, complete frames, lowered defaults) and the optional
MIR result; no analyzer, no AST bodies. Today's crossings are listed in
`tpyc/facts/ratchet/layering.txt`.

## Phase-boundary items

The TODO.md units cite these by number:

| # | Item | Verdict |
|---|---|---|
| b1 | the skeleton copy of new roots (`_adopt_skeleton`) | move later (M4) |
| b2 | function infos normalized by their readers | the owner normalizes its own infos (M5) |
| b3 | importers need inferred global types during declarations | split initializer typing from statement analysis (M7, last) |
| b4 | builder expansion | after class headers, through ordinary registration (M7) |
| b5 | `signatures` seal of a cycle | after cycle defaults, with the export-preserving split (M4) |
| b6 | name tables, `type_factory` / `extends_protocols` writes | the owner writes them (M4) |
| b7 | generator expressions | a child of the enclosing body (M7) |
| b8 | the class-macro contract | a decision (M7) |
| b10 | body and Phase-2 facts | forwarded to the function root (M6) |
| b17 | the function signature | normalized once on the info (M5) |
