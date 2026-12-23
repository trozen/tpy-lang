# Release plan

The milestone slice of `TODO.md`. Short bullets only -- each item's full
entry lives in the file it points to (search the quoted phrase there).
When a release ships, delete its section and promote the next one.

## Cadence and readiness gate

A release is a dated checkpoint of `master`: it ships what has merged by
the date. Trigger: about 200-300 commits or 4-6 weeks since the last tag.

Readiness gate, run from the commit to be tagged:

- full suite green with `--force-exec`;
- the `tpy-examples` corpus compiles and runs CPython-identical;
- clean-venv install smoke, `_buildinfo` stamp, private-name scan;
- the REPL from the installed wheel starts on a pty, with a history
  file present, under an editline interpreter (`uv run --python 3.14`);
- notes written: a Migration list for breaking changes, known
  limitations as classes.

Defects are fix priorities, not release criteria. The gate always runs
on the release commit itself, never the one before it: the version bump
changes the `harness/stdlib_render` snapshot (`tpy.version` folds
`__version__`), so regenerate it in that commit first. Tag after the
release commit (annotated; the build hook bakes `git describe`), then
`uv build --wheel` + `uv publish`.

## 0.9.0 (aim: 4-6 weeks after 0.8.0)

Ships what has merged by then. The first draft carries over the 0.8.0
targets that did not land; to be revised when 0.9 is planned.

sema: one implementation per concept

- Facts sema decides once and publishes, instead of the lowering working
  them out again: how a value enters a slot, which function an operator
  or a loop calls, whether an object is copied
- One binder for every binding, the rest -- TODO: "General binder: the
  remaining slices", "One binder: what remains"
- One readonly form
- A `Callable` type means what a `def` means, the spelled-generic twin --
  TODO: "Callable contract unit 2"
- `@overload` stubs as `@dispatch` variants, the rest -- TODO:
  "`@overload` copies: the residue"
- Tuples: `docs/TUPLE_COMPLETION_PLAN.md` U2 / U5 / U3 as far as they get

Lowering, MIR and the C++ printer: no 0.8.0 target carries over by
itself (lowering consolidation, storage placement decided by MIR, view
precision, fully qualified local type names); their plan follows the
release.

Features

- `dataclasses.asdict` / `astuple` back, refused since 0.8.0 -- TODO:
  "Dataclass conversion"
- SIMD foundations: the `Simd[T, N]` library type over vector extensions
  (spelling decided at design) -- TODO: "A `Simd[T, N]` library type"
- Unchecked access proved in numeric inner loops -- TODO: "Checks that
  cannot fail in numeric inner loops"
- Float results do not depend on the C++ compiler --
  `BUGS.md#float-contraction-depends-on-compiler`
- pyproject v0, extensions first -- TODO: "pyproject v0: build TPy",
  "Per-project compilation options in pyproject"

If a line has time: `collections.defaultdict` v1 -- TODO: "collections:
the rest of the module"; decide what `chr()` returns -- TODO: "What
`chr()` returns".

Also: the 0.8.0 known issues (`RELEASE_NOTES.md`), silent classes first.

Queue (not commitments; triage at 0.9 planning):

- Iterating a tuple (`for b in (b1, b2):`) -- TODO: "Iterating a tuple"
- Per-instantiation result form for a generic body, then iterator
  provenance (user, 2026-10-05) -- TODO: "Per-instantiation result form
  for a generic body", "Iterator provenance"
- Rejects the ports filed: `prebound-list-rebound-in-loop-from-comprehension`,
  `str-field-write-through-subscript-rejects`
- The other multi-`for` comprehension refusals -- TODO: "Lift: a name
  bound by two `for` clauses", "Lift: rebinding a capture" (MIR),
  "Lift: a walrus binding a reference inside a comprehension" (MIR)
- Tuples, the structural half -- `docs/TUPLE_COMPLETION_PLAN.md`, units
  U5-U7: one elementwise form rule in THIR, `str` / `bytes` view elements
  (ABI change), the loud tail. U8 (the general partial move: reading a
  tuple param's other element after one was consumed) waits on MIR.
- Borrow / provenance `HIGH` entries (loans that outlive their storage,
  silent copies where CPython aliases, borrow-form vs storage-form
  spelling mismatches),
  fixed against the analysis-only MIR rather than patched one by one in
  the AST borrow tracker
- Interop v1 wrap-up: PEP 517 backend -> abi3 wheel (phase 2.5),
  `from tpy import __ext_module__`, exposed-class static/classmethods +
  the `@export`-class validation consolidation
- Polymorphic `cls` -- FEATURE_ROADMAP: "Polymorphic `cls`
  (`type[Self]`)"
- Traits -- TODO: "No `AnyInt` protocol covering" + "trivially-
  relocatable / primitive-value trait"
- `namedtuple` -- TODO: "`collections.namedtuple` / `typing.NamedTuple`
  support"; `deque` / `OrderedDict`
- Extend the stale-capture warning to in-place mutation of captured
  containers (the fixable half of the closure-snapshot divergence; no
  TODO entry yet)
- Generic-record auto-derive bug (no repro on file; file the BUGS.md
  entry with one when picked up)
- Send/Sync enforcement phases 4-6 (`docs/SEND_SYNC_DESIGN.md`)
- Async remainder: async generators, multi-threaded executor,
  MPMC / `select` channels
- `pathlib` + filesystem bindings (STDLIB_ROADMAP P0)
- `subprocess` + process spawning (STDLIB_ROADMAP P1)
- pytest support (run TPy code under pytest)
- Generic variadic args (`def f(*args: T...)`)
- Missing mixin gaps; overloads x multi-inheritance interactions
- Streaming output dunder -- TODO: "`__stream__` / `__write__` dunder"
- Derive-style default protocols for hash/eq/compare/str
  (Rust-`#[derive]`-inspired; design pass)
- FrameType unification (lambda/coroutine); parser rewrite; CPython
  stubs review; fuzz tracks (borrow/escape/liveness, ownership);
  dead-code detection; multi-error diagnostics; drop-flag elimination;
  effects framework (`@nothrow`/`@pure`)
