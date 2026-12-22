# CPython Interop -- Design

**Status: v1.0 in progress.** Free functions marshalling every scalar
(`int`/BigInt, `float`, `bool`, all fixed-width int types `int8`..`int64` /
`uint8`..`uint64`) plus void return (`-> None`) and `str`/`bytes` (copy-in;
owned-form marshalling, the borrow-form param converted at the call) are
implemented -- see "v1.0 resolved design" below and `tests/interop/`; the rest
of this doc is the agreed design ahead of implementation. Companion to `PROJECT_TOOLING_DESIGN.md`, which reserves the
*tooling* hooks (the `ext` target kind + TPy as a PEP 517 build backend);
this doc is about the *interop semantics* that doc deliberately defers.

This is distinct from `NATIVE_INTEROP.md` (the `@native` system, which
declares C++ functions/types visible to TPy). CPython interop is the
inverse and a separate concern: moving values across the boundary between
TPy's native representation and CPython's `PyObject*` world.

## Scope

Two directions, both wanted; **extension leads**, embedding follows
behind reserved hooks:

| Direction | What | Use case | Priority |
|---|---|---|---|
| **Extension** | CPython imports a TPy-built `.so` | speed up a hot path in an existing Python program (the Cython / PyO3 flow) | **v1** |
| **Embedding** | a TPy binary links libpython and calls Python | reuse an unported Python library during migration | reserved hooks only |

v1 deliverables (the user-facing goal):

1. Write CPython extensions in TPy.
2. Expose free functions.
3. Expose classes and methods.
4. Expose enums and constants.

Async (bridging TPy's resumable-frame model to `asyncio`) is **out of
scope for v1** but must not be locked out -- see "Reserved hooks."

## v1 plan and status

**v1.0 (first shippable MVP) = phases 1-3** -- write extensions, expose free
functions, and numeric buffer input (copy-in; zero-copy deferred to 3.5). **v1.1 = phases
4-5** -- classes + methods, enums + constants. Staging the release keeps the
heavier class machinery (`tp_new`/`tp_dealloc`, dunders, aliasing) off the
first-ship critical path (per the co-validate review); all four original
goals still land in v1. Phases 3.5 / 6 / 7 / 8 are **beyond v1** (later or
IR-gated) and do **not** block it. Step-by-step detail is in "Suggested
phasing" near the end; this table is the at-a-glance tracker.

Status legend: 🔬 designed (captured in this doc, not started) -> 🚧 in
progress -> ✅ done.

| Phase | Deliverable | Scope | Status |
|---|---|---|---|
| 1 | Marshalling layer + cpython facade (abi3) -- the keystone | **v1.0** | 🚧 all scalars (int/BigInt, float, bool, fixed-width ints) + void return + str/bytes (copy-in) + list/dict/set/tuple (copy-in, recursive) + `Optional[T]` over every admitted type (the None gate) done |
| 2 | Extension codegen; **free functions** end-to-end; local `.so` build | **v1.0** | 🚧 every scalar arg/return + void return + str/bytes + container arg/return + `Optional[T]` arg/return (fn, method, `__init__`, property; `= None` defaults) done; positional + keyword args, defaults, keyword-only + positional-only params (PyArg_ParseTupleAndKeywords) |
| 2.5 | PEP 517 backend -> abi3 wheel (packaging) | **v1.0** | 🔬 |
| 3 | Buffer input -- numeric (copy-in in v1.0; zero-copy -> 3.5) | **v1.0** | ✅ done: `Span[readonly[T]]`/`Span[T]` (fixed-width int/`float`) as an @export fn or exposed-class method PARAM only, via `PyObject_GetBuffer`; copy-in for both forms (no write-back for either); a mutated `Span[T]` param warns (copy-in, not visible to caller) |
| 4 | **Classes + methods** (`PyType_FromSpec`; dunders per Q4) | **v1.1** | 🚧 baseline done: construct + plain methods + annotated fields as getset (scalars/str/bytes/exposed-enum/exposed-value-type; a value type is exposed read-only; a *never-reassigned* reference class-typed field crosses as a READ-ONLY aliasing borrow-view getset, a *reassignable* one is rejected -- its view would read the storage slot through the rebind -- and a `_`-prefixed **internal** field of any type is kept as payload state and never crosses, so a class can hold reference-class/container members reached through methods), instances as free-fn/method params (borrow) + returns (identity-preserving when the returned reference is `self`/a param -- the original PyObject crosses back; an aliasing registry-deduped borrow VIEW when it is a never-reassigned field of one; copy otherwise); dunders (Q4) DONE -- all three checkpoints (repr/str/eq/ne/lt/le/gt/ge/hash; arithmetic/ordering operators incl. in-place; container protocol) landed; @property DONE (computed getset, full method boundary set); inheritance DONE (single exposed same-module base -> real `tp_base`) |
| 4.5 | Docstrings -> `__doc__` (module / function / class / method / property / enum / user exception) | **v1.1** | ✅ done: the text crosses into `m_doc`/`ml_doc`/`Py_tp_doc`/`PyGetSetDef.doc`/`PyErr_NewExceptionWithDoc`, so `help()` works; undocumented stays None. The crossing text is DEDENTED as CPython's own compiler dedents it (3.13+, `_PyCompile_CleanDoc`: the first line's leading whitespace and the common indent of the rest come off) -- so on a CPython 3.12 host the exposed `__doc__` differs from what that interpreter reports for the same source, which is deliberate: tpyc must emit the same TU on every host, and 3.13+ is the behavior worth matching. Excluded by design: a DUNDER's docstring (slots carry no doc field -- see below), an EMPTY docstring on a function/method (CPython reads an empty ml_doc as absent), and a NUL-bearing docstring (dropped with a warning; no doc slot can carry it) |
| 5 | **Enums + constants** | **v1.1** | 🚧 `@export` enums recreated as real CPython IntEnum/Enum (functional API, module= set); enum values cross as @export fn params/returns (member round-trip, strict-by-type IN); `Final` scalar/str constants as init-time module-attribute snapshots; nested/cross-module enums deferred |
| 3.5 | Foreign-borrow primitive -> zero-copy str + buffer input | post-v1.0 (next) -- IR-gated | 🔬 |
| 6 | Containers (`list`/`dict`/`set`/`tuple`, by-copy) | v1-adjacent | 🚧 done: list/dict/set/tuple cross as @export fn AND exposed-class method/`__init__` params/returns, O(n) recursive copy-in/out (str/bytes elements + arbitrary nesting); strict-by-container-kind IN; a mutated container param warns (copy-in, not visible to caller); a borrow-form container return warns (copy-out, Own[...] acknowledges); a *container* getset field stays rejected (an enum or value-type field IS admitted -- see row 4); exposed enum/class *top-level elements* now cross (deferred: class as a tuple element, nested-in-a-container element, @nocopy element, class set-element/dict-key) |
| 7 | `nogil` / `with gil` (parallelism + GIL checking) | later | 🔬 |
| 8 | Embedding, callbacks / opaque `PyRef`, async <-> `asyncio` | later | 🔬 |

The keystone is **phase 1** (marshalling layer + facade); it unlocks
everything else and is the natural `/tpy-add-feature` entry point.

## v1.0 resolved design (grilling pass, 2026-06-24)

A design-interview pass over phases 1-3 resolved the open shape questions
and reframed the build as a single **vertical thread** (one function
imported from CPython, end to end) rather than a marshalling layer built in
a vacuum. The THIR migration was in flight when this pass ran and has
since landed: THIR is the single sema->codegen boundary for every body.
That did not move any surface this work touches -- the `(hpp, cpp)`
`generate()` contract + `generate_fwd_header` sibling, `all_cpp_paths`,
`ModuleDirectives` (read by `tpyc/parse/module_settings.py`), `FunctionLinkage` /
`RecordLinkage`, the string-keyed `BorrowTracker` -- all of which live in
the skeleton layer the migration kept. v1.0 stays IR-independent by design
(copy-in, no foreign-borrow primitive), and the interop compiler footprint
is a sibling `generate_extension_glue()` plus parser hooks, disjoint from
body lowering. (Post-v1.0,
interop's deferred zero-copy foreign-borrow converges with THIR's form
design -- the same long pole.)

### The slice-1 ladder (build in this order)

- **Rung 0 -- `def answer() -> int64: return 42`** (`METH_NOARGS`). The
  thinnest import: exercises `ext_module`, `@export`, the glue TU,
  `PyMethodDef` / `PyModuleDef` / `PyInit_`, the `.so` build, import, and
  `to_py(int64) -> PyLong`, with **zero argument marshalling**.
- **Rung 1 -- `def add(a: int64, b: int64) -> int64`** (`METH_VARARGS`).
  Adds `from_py<int64>` (`PyLong_AsLongLong` + overflow -> `OverflowError`).
- **Rung 2 -- `int` / BigInt marshalling**, on its own (see below). TPy
  `int` is BigInt, whose `PyLong <-> BigInt` path is the *hardest*, not the
  easiest -- so it is deliberately last, not the lead.

### Locked decisions

- **First milestone is the vertical thread, not the marshalling layer
  alone** -- a `to_py`/`from_py` layer with no caller cannot be validated;
  the cheapest way to be wrong about a C-API detail is to not run it.
- **Packaging (PEP 517 / wheel) is a separate, later milestone** (the
  existing phase 2.5) -- disjoint failure surface from interop correctness;
  the test harness builds the `.so` via `tpyc` directly, so the verification
  path never goes through packaging anyway.
- **Trigger: the `"mod": "ext"` module setting** (`__tpy__`; originally a
  `# tpy: ext_module` comment directive), not a CLI flag -- "this module is
  a CPython extension" is a code-coupled fact. Naming is filename-derived: `foo.py -> PyInit_foo ->
  foo.so`.
- **Exposure: bare `@export`, anchored by `ext_module`.** `@export` means
  "this module's public *foreign* surface"; the module kind picks the ABI
  (normal -> `extern "C"`; `ext_module` -> generate the Python wrapper).
  Conflicting forms inside an `ext_module` (e.g. `binding="C"`) are **loud
  compile errors**, so the reinterpretation can never silently miscompile.
  Recorded as an `exposed_to_host` marker **on the function AST node**
  (linkage stays `DEFAULT`; the function is a normal TPy function, the
  wrapper is separate) -- the IR-aligned placement that lowers to a THIR
  field. No new `RecordLinkage.EXPORT` until classes (phase 4).
- **Marshalling is three layers**, not one: (1) the **generated
  per-function wrapper** (the glue TU); (2) **hand-written C++ template
  per-type marshallers** `tpy::interop::from_py<T>` / `to_py` in the runtime
  facade, selected by codegen emitting the C++ type name it already knows
  (no per-type `if`-chain in codegen); (3) the **`@native`
  `lib/tpy/_bindings/cpython.py`** raw C-API bindings, reserved for the
  TPy-written library-type side (`PyRef`/registry/`PyType_FromSpec`), *not*
  the hot per-arg path.
- **Error path: NULL/-1 sentinel + a `try/catch` boundary scaffold built in
  slice 1** even though `answer`/`add` cannot raise (retrofitting the
  try/catch into every wrapper later is a rewrite). The scaffold also maps
  **built-in TPy exceptions -> their `PyExc_*` counterparts via a runtime
  C++ table** (free: `raise<E>()` already throws a catchable `BaseException`,
  no runtime change). User-defined exception *classes*, `@error_return`
  Err->raise, and panic->exception are **deferred** (the last needs the
  macro-gated throwing `TpyPanic` runtime change).
- **Build mode** reuses the existing compile/link path + `--no-main`; Python
  include dir via in-process `sysconfig`; `-DPy_LIMITED_API=0x030c0000`
  **from the first `.so`** (so a non-stable symbol is a compile error, never
  a retrofit); **Linux and macOS** (undefined Python symbols resolve at
  import, so the link recipe is per-target: ELF `-shared`, Mach-O `-bundle
  -undefined dynamic_lookup` -- CPython's own `LDSHARED` there; function and
  data symbols alike resolve at load); bare `<module>.so` (the `.abi3.so` tag
  is a packaging concern, and a bare `.so` is importable on both). Windows
  remains out (MSVC, and no statement-expression extension). The glue `.cpp`
  joins `all_cpp_paths`.
- **GIL: dropped from slice 1 entirely.** With no `nogil` and no user-facing
  `PyRef` (Q3), a `gil_held` flow-fact is a tautology that produces zero
  diagnostics. The only invariant kept: cpython bindings stay
  **metadata-declarable**, so `requires_gil` slots in when `nogil` is built.
  That property -- not a no-op check now -- is what keeps `nogil` "purely
  additive."
- **Facade: hand-mirrored `tpy/interop/cpython_h.hpp`, no `Python.h` in any
  real TU.** The marshalling helpers intrinsically mix `tpy` types and
  `PyObject*`, so the facade buys real macro-collision safety exactly there,
  not just hygiene. Guard the hand-mirrored struct layouts with a
  **`static_assert` self-check TU that includes real `Python.h`**, compiled
  as a build-time test and never linked into the shipped `.so`. Slice-1
  symbol set is small and all stable-ABI: opaque `PyObject`, `PyMethodDef`,
  `PyModuleDef`, `PyModule_Create`, `PyArg_ParseTuple`, `PyLong_*`,
  `PyErr_SetString`, `PyExc_*`. (`Py_buffer` waits for phase 3.)
- **Verification: two runs, identical driver.** A plain `driver.py`
  (`import main; print(main.add(2, 3))`) runs unchanged against both the
  built `.so` (new **ext-exec** variant) and the TPy *source* interpreted by
  CPython (the `__tpy__` dict is inert there, `@export` resolves to a
  `lib/cpy` identity stub) -- giving TPy-vs-CPython parity for free. Build
  the thread with a **throwaway script first** (de-risk the `.so` build in
  hours), *then* harnessify. Defer the exec-cache extension; guard CPython
  >= 3.12. Action item: verify the `lib/cpy` `@export` stub works bare in an
  ext module.
- **Glue mechanics:** single-phase init (`PyInit_` returns
  `PyModule_Create`, calling `__tpy_init` for module globals);
  `METH_VARARGS | METH_KEYWORDS` (defer `METH_FASTCALL`);
  `PyArg_ParseTupleAndKeywords` splits args + kwargs into `PyObject*` slots
  (`"OO...:name"`, the `:name` suffix so a parse error names the callable)
  against a `kwlist` of the param names, so an exposed callable has Python's
  positional-or-keyword semantics; a zero-arg callable stays `METH_NOARGS`.
  (An arg-count / unknown-keyword error still raises the right *type*
  -- `TypeError` -- but the C parser's message text differs from CPython's own
  argument parser; a caller inspecting `str(e)` sees different wording, the
  same kind of cosmetic divergence as the scalar marshallers' error messages.)
  **`from_py<T>` owns every conversion -- never format codes**
  (format codes don't generalize to BigInt/records/str and would create a
  second, competing marshalling path). The keyword wrapper's 3-arg shape is
  cast into the `PyCFunction` slot via the facade's `as_pycfunction` (CPython's
  own `_PyCFunction_CAST` idiom, warning-clean under `-Wcast-function-type`).
  Default values, positional-only (`/`) and keyword-only (`*`) params all
  cross: the format string opens its optional run with `|` and its
  keyword-only run with `$`, a positional-only param takes an EMPTY `kwlist`
  entry (CPython's own idiom for refusing a name match), and a slot the parser
  leaves null binds the default -- materialized per slot rather than by
  dropping trailing arguments, since a caller may skip an earlier defaulted
  param and still pass a later one by keyword. `$` is only legal after `|`, so
  a REQUIRED keyword-only param cannot be enforced by the parser at all; the
  wrapper parses it as optional and reports the omission through
  `tpy::interop::require_kwonly`, whose text reproduces CPython's own
  (`f() missing 2 required keyword-only arguments: 'b' and 'c'`, Oxford comma
  included). Both that message and the C parser's own name the callable the
  way CPython does -- a bound one QUALIFIED (`Pair.__init__()`, `Pair.weigh()`),
  via the `:name` suffix the two share. `*args`/`**kwargs` stay rejected at
  compile time (loud, not silently mishandled) -- neither has a fixed slot to
  unpack into. The boundary does NOT police a default's type: a default is a
  constant or a value-type expression (no reference type, no view, pointer
  or callable), which the glue builds into its by-value local when the
  argument is omitted; an Optional-valued one lands in the whole optional. (The
  nonsense spelling `x: Point = None` is not a boundary problem -- `None` is
  not a `Point` with or without `@export` -- and is caught by the parameter-
  default type check sema applies to every declaration.) A dunder keeps rejecting every non-plain
  form: it reaches CPython as a type slot that supplies its operand directly,
  so there is no argument tuple to parse. A defaulted parameter placed BEFORE a required
  keyword-only one (`def f(a, b=10, *, c)`) builds: C++ requires default
  arguments to be trailing, so that default has no C++ spelling and is
  materialized at the call site instead of emitted on the declaration.

### Dunder docstrings do not cross (measured, not assumed)

A dunder reaches CPython as a `PyType_Slot` entry -- a bare function pointer
with no doc field -- so a docstring on `__init__` / `__repr__` / `__eq__` /
the operators cannot cross, and CPython fills the gap with its own generic
wording. Three routes were tried and rejected at the abi3 3.12 floor:

- adding the dunder to `tp_methods` **alongside** the slot: no effect (the
  slot wrapper is installed first and wins);
- writing `__doc__` on the resulting descriptor: read-only, fails;
- a bare `PyCFunction` in the type dict: carries the doc but never receives
  `self`.

`PyDescr_NewMethod` + `PyObject_SetAttrString` **does** work (verified for
both `__repr__` and `__init__`: doc present, `self` bound, args delivered) --
but installing a dict entry re-points the slot at CPython's generic
dispatcher, turning a direct call into a dict lookup per invocation. Having
BOTH is not possible here: the only API that writes the type dict without
triggering slot fixup (`PyType_GetDict`) is absent under `Py_LIMITED_API`,
and there is no public slot setter. Since documentation is not worth taxing
operator dispatch, TPy keeps the fast slot and warns once per class.

The zero-cost place for that text is the **class docstring**, which is a
plain `const char *` in the type spec. CPython also parses a leading
`Name(sig)\n--\n\n` out of `tp_doc` into `__text_signature__`, so a class
doc can render a real constructor signature in `help()` -- the convention
CPython's own C types use.

### Rung 2 -- BigInt marshalling under the 3.12 limited API

The limited API hides the fast bigint paths (`_PyLong_From/AsByteArray` are
private; `PyLong_As/FromNativeBytes` are 3.13+, below the floor), so the
design is **two-tier** both directions:

- **Fast path (the common case):** `PyLong_AsLongLongAndOverflow` /
  `BigInt::to_i64_checked` -- near-native for values that fit int64.
- **Slow path (genuine bigints): hex string round-trip, not decimal.**
  Decimal is poisoned by CPython's `int_max_str_digits` guard (default 4300
  digits -- `PyObject_Str` on a larger int *raises*, a silent parity cliff);
  power-of-2 bases are exempt. In: `PyNumber_ToBase(obj, 16)` ->
  `PyUnicode_AsUTF8AndSize` -> `BigInt::from_hex_str`. Out: `to_hex_string()`
  (already exists) -> `PyLong_FromString(hx, NULL, 16)`.
- **Liberal coercion:** `PyNumber_Index` on the way in (accepts
  `__index__` / numpy scalars; genuine non-integers still -> `TypeError`).
- **Two small runtime additions**, each mirroring an existing pattern and
  unit-testable without CPython: `BigInt::from_hex_str(std::string_view)`
  (parse `[-]0x<hexdigits>`, base 16 -- `from_str` is base-10 only) and
  `bool BigInt::to_i64_checked(int64_t&) noexcept` (mirrors the existing
  `to_uint64_checked`, so the `to_py` fast-path test does not throw
  `FixedIntOverflow` for control flow).
- Slow-path refcount discipline: copy out of the `PyNumber_ToBase` string's
  UTF-8 buffer *before* `Py_DECREF`-ing it.

### POC build order (IR exposure -> near zero)

IR-immune parts first (pure win, no migration risk): the facade header + the
C++ template marshallers + the two `BigInt` runtime additions + the `.so`
build mode + the `@native` bindings. Thin compiler hooks last, kept minimal
and fact-on-node: the `ext_module` directive, the `@export` reinterpretation
+ `exposed_to_host` marker, and the sibling `generate_extension_glue()`.

## The governing constraint: the representation gap

TPy's value proposition is *unboxed, monomorphized, homogeneous* data:
`list[int]` is a `vector<BigInt>`, a record is a flat C++ struct, `str` is
a `string_view`. CPython is *boxed `PyObject*` everywhere*, refcounted,
heterogeneous.

These representations cannot be *shared* live. Handing Python a
`vector<BigInt>` and having it see a `PyList` would require boxing every
element. So:

> **CPython interop is a boundary-marshalling story, not a shared-memory
> story.** Every value that crosses pays a marshal (copy + box/unbox),
> per element for containers.

This single fact frames everything. Interop is cheap exactly where the
boundary is *thin* (primitives, bulk numeric buffers) and expensive or
semantically fraught where it is *thick* (nested containers, live mutable
objects, callbacks). The design leans into the thin cases first -- which
is also the "make this kernel fast" case that matters for the
performance-critical audience.

**Perf note (performance angle).** The speed win is the buffer/numeric path, not
arbitrary `int` kernels: TPy `int` is `BigInt` (arbitrary precision), so
`PyLong <-> BigInt` marshalling and BigInt math are *not* the fast path --
steer hot kernels to `int32`/`int64`/`float`. And v1 kernels run with the GIL
*held* for the whole call (no parallelism until `nogil`, phase 7) -- still a
native-loop speedup, but single-threaded.

## The shared marshalling layer (the keystone)

The single most important architectural decision: `to_py` / `from_py` are
**one direction-agnostic layer**, not part of the extension glue. The same
functions serve both directions:

- extension mode: `from_py` on the way in, `to_py` on the way out;
- embedding mode: `to_py` on the way in, `from_py` on the way out.

Building it standalone from day one is what makes leading with extension
cost embedding nothing later. It is *the* hook to reserve.

### Per-type mapping

| TPy | Python | Cost | Note |
|---|---|---|---|
| `int`/BigInt, `float`, `bool` | PyLong / PyFloat / PyBool | O(1) small int | trivial |
| `str` / StrView | PyUnicode | O(n) out; **copy-in (done)**, borrow later | see "str/borrow"; `str` done, `StrView` -> 3.5 |
| `bytes` / BytesView | PyBytes | O(n) out; copy-in (done), borrow later | see "str/borrow"; `bytes` done, `BytesView` -> 3.5 |
| `Span[T]` numeric | buffer / `memoryview` / ndarray | O(n) copy-in (v1.0); zero-copy later | see "buffer protocol" |
| `list`/`dict`/`set`/`tuple` | PyList / PyDict / ... | **O(n)*elem, by-copy** | see "container cliff" |
| record / class | extension-type wrapper | O(1) pointer | see "classes" |
| `Optional[T]` / None | None <-> None; a present value crosses as `T` | O(1) gate + `T`'s cost | **done** at fn/method params/returns and value-form fields (not a reference-class field, a dunder slot or a container element); see "The None gate" |
| `A \| B` union | tag dispatch | varies | |

> `str` / `PyUnicode` round-trip fidelity depends on the build's string width
> (`STRING_WIDTH_DESIGN.md`): width 4 round-trips any Python `str` losslessly,
> so Unicode extensions build at width 4; a narrower build (e.g. width 1 /
> Latin-1) accepts only strings in its range and errors otherwise.

### Ownership rule

A `PyObject*` entering TPy is an owned, refcounted resource -> model it as
`Own[PyRef]` (a `@nocopy` wrapper whose `.clone()` is `Py_INCREF` and whose
drop is `Py_DECREF`). Borrows of its *contents* (a str buffer, buffer
memory) are valid only within a scope provably outlived by the held ref.
Going out: TPy reference types become owned PyObject wrappers; value types
copy into fresh PyObjects. This folds entirely into the existing Own/borrow
model -- no new ownership concept.

### The str/borrow insight (and why it generalizes)

A `str` argument *into* an extension function can be a **zero-copy
`StrView` borrow**: Python owns the immutable buffer and holds its ref
across the call, so the borrow is valid for the call's duration. Only if
TPy *stores* it past the call must it copy to owned `str`. The
promote-borrow-to-owned-on-escape machinery already exists -- but it was
built for *TPy-owned* sources, so a borrow whose backing is *foreign* memory
(kept alive by Python for the call) is a genuine **new primitive**, not free
reuse (see "Design validation"). The buffer protocol (next) is the same idea
for numeric data and shares that gap.

**v1 default: copy-in (implemented).** For `str`/`bytes` args, v1 *copies on
entry* (always sound): the marshaller produces the owned form (`std::string` /
`::tpy::Bytes`) and the generated wrapper passes it to the function's
borrow-form param (`std::string_view` / `::tpy::BytesView`) by implicit
conversion, the owned local outliving the call -- so the boundary marshals a
type's *owned* form (`to_cpp()`) with no special-casing in the glue emitter.
The borrow forms `StrView`/`BytesView` are rejected for now (they need the
foreign-borrow primitive); the zero-copy borrow is the deferred optimization
that lands with it (phase 3.5). The rest of this section describes that end
state, not the v1 behavior.

### The buffer protocol -- copy-in in v1.0, the high-value zero-copy path later (phase 3.5)

**Implemented (the Span rung).** `Span[readonly[T]]` and `Span[T]` (`T` a
fixed-width int or `float`) bind to any object exposing the buffer protocol
-- `array.array`, `memoryview`, `bytes`/`bytearray`, numpy arrays -- as an
`@export` function or exposed-class method/`__init__` **parameter only**
(never a return type -- return numeric data via `list[T]` instead; see
"Resolved (Q2)" below).

- `span_from_py<T>` (`runtime/cpp/include/tpy/interop/marshal.hpp`) calls
  `PyObject_GetBuffer` requesting `PyBUF_ND | PyBUF_FORMAT` (shape + format,
  no strides -- the exporter must present a C-contiguous 1-D buffer or the
  call fails), validates `itemsize`/`ndim`/`format` strictly against `T` (no
  coercion across width/signedness/int-vs-float -- the same strict-by-kind
  family as containers/enums; a format/itemsize mismatch or a non-contiguous
  buffer is a `TypeError`), copies the bytes into a fresh `std::vector<T>`,
  and releases the buffer view before returning.
- The owned `std::vector<T>` implicitly converts to the function's
  `std::span<T>`/`std::span<const T>` param at the call site -- the same
  "owned local outlives the call" trick `str`/`bytes` use for
  `string_view`/`::tpy::BytesView` (no borrow/storage-form special-casing
  in the glue emitter).
- **v1.0 = copy-in (spike outcome), for BOTH `Span[T]` and
  `Span[readonly[T]]`.** The intended zero-copy path needed a *non-escaping*
  foreign `Span` borrow, but the ephemeral-borrow spike showed the escape
  machinery can't fence a foreign-source param at all sinks (see
  "Alternatives and spike outcomes" / Q6). So **v1.0 copies the buffer in
  unconditionally** -- there is no `PyBUF_WRITABLE` request and no write-back,
  even for a mutable `Span[T]` param; zero-copy input (read-only and
  writable) is deferred to phase 3.5 with the foreign-borrow primitive.
- **Acknowledged divergence: mutation through a `Span[T]` (non-readonly)
  param is invisible to the caller.** Unlike the container cliff (where the
  annotation never promised write-back), a *mutable* `Span[T]` -- as opposed
  to `Span[readonly[T]]` -- is TPy's own signal that the view is writable,
  so copy-in defeats that promise more sharply than a copied container does.
  The compiler WARNS wherever sema proves the param is mutated (the same
  `mutated_params` mechanism and bar as the list/dict/set container-mutation
  warning -- no escape hatch in v1, matching that precedent); a
  `Span[readonly[T]]` param can never trigger this (writing through it is
  already a compile error), and a read-only *use* of a mutable `Span[T]` has
  no observable divergence and stays quiet.

**Resolved (Q2):** *returning* a `Span` to Python is harder (TPy would
have to export its own buffer or copy). v1 accepts buffers as input only and
returns owned copies via `list[T]`; TPy-as-buffer-exporter is deferred.

### The container cliff (a declared divergence)

`list[int]` <-> PyList is a full O(n) marshal that produces a **copy** --
the two sides do **not** alias, so mutations do not propagate. This is a
CPython-parity divergence, but an *inherent, declarable* one (the project
rule: declared divergence is acceptable, silent is not). The doc states it
plainly and steers bulk/numeric users to `Span` + buffer protocol, which is
the same by-copy model in v1.0 (see "The buffer protocol" above) but is the
path zero-copy input lands on first (phase 3.5).

We do **not** build alias-preserving lazy proxies in v1 (a PyObject
wrapping the vector, boxing per `__getitem__`) -- high complexity, and it
fights the unboxing that is the whole point.

**Implemented (the container rung).** `list`/`dict`/`set`/`tuple` cross as
`@export` function params/returns -- and, since the method-boundary rung, as
exposed-class method and `__init__` params/returns (the method glue shares
the free-function marshal emit; a getset **field** admits scalars/str/bytes and
an exposed enum, but not a container, so an exposed class cannot store a
container) -- marshalled O(n) by-copy
recursively:
`std::vector` <-> PyList, `tpy::ordered_map` <-> PyDict (insertion order),
`tpy::ordered_set` <-> PySet, `std::tuple` <-> PyTuple. Elements are the
scalar/str/bytes leaves and arbitrarily nested containers of those. The
recursion is **glue-driven**, not C++-template-driven: the C++ storage type
cannot be trusted to name the leaf at every depth, so only the codegen glue --
which holds the unambiguous TPy element types -- picks the leaf marshaller. The
`marshal.hpp` helpers (`list_from_py`/`list_to_py`/...) take a per-element
conversion callable; `extension.py` emits nested lambdas bottoming out at
`from_py<leaf>`/`to_py`.

Three acknowledged, documented divergences from the aliasing CPython source:

- **Copy-in mutation (the cliff itself).** A param is an owned copy, so a
  mutation through it (`append`, `d[k] = v`) is not visible to the caller. A
  list/dict/set param that sema proves is mutated **warns** at the `@export`
  function or exposed-class method (`mutated_params`); a read-only container
  param has no observable divergence and stays quiet. tuple is exempt (value
  type, immutable). There is no write-back escape hatch in v1; the zero-copy
  *read* path is `Span` + buffer protocol (phase 3.5). The OUT direction has
  the same cliff: a *borrow-form* container return (`-> list[T]`, not
  `-> Own[list[T]]`) marshals a fresh copy, so write-through aliasing is
  lost -- warned at the return, mirroring the exposed-class `-> Cls` alias
  warning, with `Own[...]` as the acknowledged spelling. A tuple whose element is itself a mutable
  container (`tuple[list[int], str]`) does not warn either, and mutating the
  inner container is likewise invisible to the caller -- but this is the
  pre-existing TPy value-vs-reference model (a tuple is a value type, so `p[0]`
  copies the inner list on access; a pure-TPy caller wouldn't see the mutation
  through the tuple either), *not* a new boundary divergence, so there is
  nothing for the warning to fire on.
- **Strict-by-container-kind IN.** A non-list / non-dict / non-set / non-tuple
  arg (or a tuple of the wrong arity) is a `TypeError`, where the annotation-
  ignoring source would accept any iterable. Same class as the existing
  enum/str/bytes strict-IN contract.
- **Per-element scalar coercion.** Each element converts through the same
  `from_py<leaf>` the scalar params use, so `list[int]` coerces `True -> 1`
  (`__index__`) and `list[bool]` coerces via truthiness. A `dict[int, ...]`
  marshalled from `{True: ...}` returns a Python `int` key (`True == 1`, but
  `type(k)` flips) -- and two keys that collapse under the leaf conversion
  (`{1, True}` -> `set[int]`) merge.

Exposed enums and classes **are** admitted as TOP-LEVEL container elements
(`list[Color]`, `list[Counter]`, `dict[str, Counter]`, `set[Color]`,
`dict[Color, V]`, `tuple[Color, int64]`): each element marshals through its
module type handle threaded into the per-element converter, copy-in/out like
every other element. An enum element preserves the member singleton; a class
element copies (so a mutated class-element param is the same copy cliff -- the
mutated-param warning covers element mutation). An exposed enum crosses in any
position; an exposed **class cannot be a `set` element or dict key** (a class
doesn't conform to Hashable, so the general set/dict-key check rejects it).
**Deferred (each a located error, not a misbuild):** an exposed **class as a
tuple element** (a tuple's non-value element uses borrow form `const Cls*` while
the per-element marshal builds storage form -- use a list/dict, or a
value-type/enum tuple element), any exposed type **nested inside a container
element** (`dict[str, list[Counter]]` -- the per-element C++ render doesn't
qualify an exposed leaf below the top level yet), a **`@nocopy`** exposed class
as a container element (each element is copied at the boundary), a
**cross-module** exposed element (its handle lives in the defining module's
glue), exposed-class set/dict-key elements (need a copy-stable structural-hash
story), and `frozenset` (not a boundary type).

### The None gate (`Optional[T]`)

`Optional[T]` is not a type of its own at the boundary: it is `T`'s crossing
behind a None gate. IN, `None` (or an omitted slot whose default is `None`)
binds the null of `T`'s boundary form and anything else takes `T`'s own
strict conversion (so a wrong type is still a `TypeError`); OUT, the null
crosses as `None` and a present value as `T` does. Which null depends on the
Optional's own C++ form, decided by the language and only read here:

- a reference `T` (an exposed reference class, a `list`/`dict`/`set`) is the
  **`T*` form**: an exposed-class param borrows the live payload (mutation
  writes through, exactly as a plain class param), and an `-> Optional[Cls]`
  return goes through the same identity / borrow-view / copy ladder as
  `-> Cls` -- `return self` / a param hands back the original PyObject, a
  never-reassigned field an aliasing view, anything else a warned copy. A
  container behind the gate is the container cliff behind the gate: the
  param points into an owned copy (a mutated one warns), the return copies.
- a value `T` (scalars, `str`, `bytes`, an enum, a value class, a tuple) --
  or ANY `T` under `Own[...]`, which forces the value form -- is
  **`std::optional<T>`**, marshalled by `optional_from_py` / `optional_to_py`
  with `T`'s leaf callable, glue-driven like the containers.

Admitted at `@export` function and exposed-class method / `__init__` /
property params and returns, and as a getset **field** in the value form
(`limit: Optional[int32]`, `note: Optional[str]`, an enum, a value class:
`std::optional<T>` storage, the gate in front of the field's own leaf, so
`None` reads and writes as `None`). Not admitted (located error, the
"supported types" line names the rule): an Optional **reference-class
field** (`root: Optional[Node]`: a view through the gate is not supported
yet -- it would alias the storage slot across a `None`/value rebind, and
the never-reassigned case a bare class field crosses on is not tracked
through the gate -- keep it `_`-internal and reach it through methods), an Optional
inside a **dunder slot** signature (slots pin their operand shapes), and
an Optional as a **container element** (`list[Optional[int]]`). Two shipped limitations behind those rules: a
`__getitem__` / `__next__` RETURN of `Optional[T]` would already route
through the shared return ladder and is refused only by the slot rule
(the first slice to admit, slot by slot); and an exposed-class
`@property -> Optional[Cls]` over a reference class is admitted by the
boundary but fails in the module half --
`BUGS.md#property-getter-pointer-optional-return`, a plain-TPy bug the
boundary merely reaches. Tests: `tests/interop/optionals/`,
`tests/cases/interop/error_export_optional_*`.

## abi3 / limited API commitment

v1 targets the **limited API / stable ABI** (floor **3.12**, empirically
validated -- a real `Py_LIMITED_API` extension compiled, imported, and ran;
see "Alternatives and spike outcomes"), for two reasons that compound:

1. **One wheel, all CPython versions** (`cp3X-abi3-<plat>` tag) -- a plain
   Python user `pip install`s and `import`s, never touching TPy.
2. **It makes the facade discipline feasible.** TPy must keep `Python.h`'s
   macro soup out of generated TUs (same hazard the pcre2 facade avoids).
   The limited API treats `PyObject` as **opaque, accessed via functions
   not macros**, so a facade header (`tpy/interop/cpython_h.hpp` mirroring
   only what we use; real `Python.h` only in a separate `.c` TU) stays
   clean. The minor cost -- function calls vs inline macros -- is noise at
   a marshalling boundary.

Consistent with the project aesthetic ("types in Python, tiny C++
helpers"): the C-API binding is a thin `@native` layer
(`lib/tpy/_bindings/cpython.py`), and per-type marshal wrappers are
*generated*.

## Extension mode mechanics

- **Declaration:** the module setting `__tpy__ = {"mod": "ext"}` (one value of
  the `"mod"` key, beside `"native"` / `"macro"`).
  Exposure is **explicit opt-in** so the ABI surface is never accidental --
  but note `@export` *already exists* (meaning C-ABI `extern "C"`, and
  forbidden in `native_module`), so CPython exposure must *extend* that
  linkage machinery (a `binding=` mode or a distinct linkage; CPython export
  needs far more than `extern "C"`), not introduce a new decorator. Exposing
  **classes** is the one genuinely new piece (no `RecordLinkage.EXPORT`
  today). See "Design validation".
- **Codegen (a new, backend-relative emit mode):** the normal `.hpp`/`.cpp`
  for the TPy logic is unchanged, plus a glue TU: per-function
  `PyArg`-parse -> `from_py` -> call -> `to_py` wrappers, the
  `PyMethodDef[]` table, `PyModuleDef`, and `PyInit_<name>`; extension-type
  definitions for exposed records.
- **Build / packaging:** TPy as a PEP 517 build backend
  (`turbopython.build`); `uv build` / `pip wheel` produce the abi3 wheel;
  the header-only runtime compiles in (no TPy install for consumers).
  Linux does not link libpython (resolved at load); Windows would need
  clang/MinGW (MSVC is unsupported -- no GCC statement expressions).

### The four v1 exposure kinds

**1. Free functions** -- easiest. Each becomes a generated wrapper once the
marshalling layer exists. The exception bridge is needed even here.

**2. Classes + methods** -- the meat, but mechanical. Each exposed record
becomes a CPython heap type (`PyType_FromSpec`, abi3-friendly). The TPy
struct lives *inside* the instance memory after the PyObject header;
`tp_init` runs the TPy constructor (placement-new over the GenericAlloc'd
storage; a re-`__init__` destroys the prior payload first), `tp_dealloc` runs
the C++ destructor (so `Own`/`Box`/`Rc`/container fields clean up correctly).
Payoff: because the
PyObject **owns** the instance, multiple Python references alias and see
mutations -- exposed classes get *correct Python reference semantics*,
unlike containers. A method call unwraps `self` to a borrow valid for the
call (same borrow story as `str`).
*Scope dial:* baseline = `__init__` + plain methods + annotated fields as
getset properties; then all four dunder groups (`__repr__`/`__str__`,
`__eq__`/`__hash__`, ordering + arithmetic operators, container protocol --
see Q4), landed roughly in that order; then containers + `Span` at the
method boundary (method/`__init__` params and returns admit the same
boundary set as free `@export` functions); then `@property` as a *computed*
getset (the getter is a zero-arg method return site, the setter a one-param
method param site; getter-only = read-only, `del` raises `AttributeError`;
class-typed and `Span` setters are located errors -- a setter stores its
value, which the borrow/copy-in cannot survive). A getset **field** admits
scalars/str/bytes, an **exposed enum**, and an exposed **value-type** class
(all value-correct: an enum member round-trips through the module enum type
singleton-preserving, a value type copies its immutable value out via
`instance_to_py`). An exposed value type is itself exposed **read-only** (no
setter descriptors -- matching the rule that its fields are set only in
`__init__`), so on the holder the value field is r/w for whole-value
*replacement* (`b.origin = Point(3, 4)`) but a nested-field mutation
(`b.origin.x = 5`) loud-fails with `AttributeError`, and each read is a fresh
copy (`b.origin is b.origin` is `False`). A **never-reassigned reference
class-typed** field crosses as a **READ-ONLY borrow-view getset**: the getter
mints (or, via the per-module registry, re-returns) a PyObject aliasing the
live field with a keepalive ref on the holder, so `outer.inner.x = 5` writes
through and `outer.inner is outer.inner` holds -- exactly plain-Python
attribute semantics for reads; the missing setter is what keeps the
never-reassigned gate honest (a Python-side rebind raises `AttributeError`
where plain Python would rebind -- acknowledged, loud). A *public* container
field or a **reassignable** reference class-typed field stays rejected -- the
container was copied in (no PyObject to alias), and a rebindable field's view
would read the storage SLOT through the rebind; the diagnostic steers to
dropping the post-`__init__` reassignment or making the field **internal**
(see below) plus an accessor method (mutating through `self`) or an explicit
`copy()`.

**Internal (`_`-prefixed) fields.** A field whose name begins with `_` never
crosses as a Python attribute -- it stays live C++ payload state (readable and
mutable from the class's own methods) but is absent from the exposed type. This
enforces at the boundary what Python's own `_private` convention only advises,
and it is precisely what lets an exposed class hold a member of *any* type,
including the container and reassignable reference-class fields the getset
path rejects: name it `_inner` and reach it through a method rather than an
attribute. The rule is
uniform and has no override -- it applies identically to the exposed-class
getset and to the exception data-fields below. Divergence (acknowledged, like
`e.message`): under plain Python `_inner` is an ordinary attribute, so it is
readable there but not on the `.so`; tests must not read a `_`-field across the
boundary.
**Implemented** (inheritance rung): an `@export class Derived(Base)` whose
single base is itself an `@export` class in the same module crosses as a real
CPython subtype (see the inheritance block in phase 4). Multiple exposed bases
stay a located error permanently (CPython rejects two bases with distinct C
instance layouts). **Defer** cross-module
exposed classes (a foreign exposed class used as a param/field/return -- or as
a base -- is a located error, mirroring the cross-module enum guard below).

**3 + 4. Enums + constants** -- mostly bookkeeping at `PyInit`. **Implemented**
(this rung): an `@export` enum is rebuilt at `PyInit_` as a **real** CPython enum
via the stdlib `enum` functional API -- `enum.IntEnum(name, {member: value}, module=...)`
for an `IntEnum`, `enum.Enum(...)` for a plain `Enum` (the `runtime/cpp/include/
tpy/interop/enum_bridge.hpp` `make_enum` helper hides the import + call). Passing
`module=` pins `__module__`/`__qualname__` so the constructed type is observably
identical to a source-level `class Color(IntEnum)` (CPython-parity-verified: members,
`.name`/`.value`, singleton identity, iteration, value/name lookup, and the
IntEnum-vs-Enum `== int` distinction all match). Module-level `Final` constants of
a boundary scalar (`int`/`IntN`/`bool`/`float`/`str`) become module attributes --
a one-time snapshot read after `__tpy_init` (Final => immutable, so the snapshot
can't go stale). `@native` enums (values come from C++) and nested enums are
rejected with a located error; non-boundary `Final` types (`char`, `tuple`) are
simply not exposed (like a non-`@export` function). An exposed enum is also a
valid `@export` **function param/return type** -- the value crosses as its
CPython member (`runtime/cpp/include/tpy/interop/enum_bridge.hpp`
`enum_from_py`/`enum_to_py`, against the module-static enum-type handle): OUT
reconstructs the member via `EnumType(value)` (singleton identity preserved), IN
is **strict by type** (the arg must be an instance of the enum; a bare int is a
`TypeError`, unlike a lenient `int` param and unlike the untyped Python source
where `f(1)` runs -- documented, ext-only-tested divergence). **Deferred:**
nested/cross-module enums (a cross-module enum param is a located error),
enums with methods (the recreated CPython enum would lack them; a located
error), `bytes`/`BytesView` constants. Data-carrying (algebraic) enum variants do not
exist in TPy (members are always int-valued), so there is nothing to
wrapper-per-variant.

**Feasibility verdict:** all four are feasible. The dominant cost is the
shared marshalling layer and the extension-type generator; the four kinds
layer cheaply on top. Substantial (multi-week), not a research problem; the
scope dials above are how size is controlled.

## Exception and panic bridge (load-bearing even for free functions)

TPy has two runtime failure channels; both must bridge to CPython's
thread-state error model.

**Status:** the built-in-exception half is **implemented**. A built-in TPy
exception escaping an `@export` body (or `PyInit_`) crosses as the matching
`PyExc_*` type with `e.what()` as the message: the glue catches
`const tpy::BaseException&` and routes it through the runtime cascade in
`runtime/cpp/include/tpy/interop/exc_bridge.hpp` (`set_py_err_from` ->
`py_exc_for`), which maps the dynamic type most-derived-first and degrades an
unlisted subclass to its nearest listed base. `SystemExit` is the one built-in
that crosses by its data instead of its message: the host gets `SystemExit`
with the same `code` (an int, a str or `None`) and CPython's `args` -- `()` for
`SystemExit()`, `(None,)` for `SystemExit(None)` -- and a user subclass of it
builds its Python instance from that code rather than from the message, then
marshals its own fields as below. Divergence: the args are built from the
`code` at the raise, not from the constructor arguments, so a code reassigned
before raising (`e = SystemExit(3); e.code = None; raise e`) crosses as
`(None,)` where CPython keeps `(3,)` (the C++ exception holds no args tuple,
BUGS.md#exception-args-missing). Still **planned** from the list
below: `@error_return` Err -> raise and panic -> exception.

**User exception classes are implemented, including their instance data.** Each
user exception class defined in an ext_module gets its own Python type at
`PyInit_` via `PyErr_NewException` (inheriting its built-in base's `PyExc_*`, or
an already-created user base, topo-ordered), added to the module
(`PyModule_AddObjectRef`) so it imports as `mymod.MyError`, and recorded in an
`ExcRegistry` (`typeid -> PyObject* + setter`) the glue passes to
`set_py_err_from`; the registry is consulted by exact dynamic type before the
built-in cascade, so a user `class MyError(ValueError)` surfaces as `MyError`
(catchable as `ValueError` too) instead of degrading. A **data-carrying** user
exception's instance fields cross as **instance attributes**: the registered
setter constructs an instance from the message (`pytype(e.what())`), marshals
each data field (scalar / str / bytes / exposed-enum) to an attribute via
`PyObject_SetAttrString`, then `PyErr_SetObject`. A `_`-prefixed field is
**internal** (same rule as the exposed-class getset above) -- it is skipped, so
an exception may keep private state that never crosses; an exception whose only
fields are internal is treated as message-only. The crossing is *transitive*
(registry-driven, fires wherever the exc is raised). **Acknowledged divergence:**
`str(e)` and `e.args` reflect the message field only, not the full constructor
argument tuple -- the C++ exception object holds typed fields, not the original
call tuple, so `args` cannot be faithfully reconstructed (CPython-native keeps
`args = (message, *fields)` for a multi-arg constructor). This is a documented
divergence, not a warning: it is unavoidable under TPy's exception model (there
is no escape hatch and no author-side action), so a per-raise warning would be
non-actionable noise. Container and exposed-class data fields, full `args`
fidelity, and exception chaining are the deferred rungs; so are cross-module
user exceptions.

- **Exceptions (`raise` / `except`).** A TPy `raise` that reaches the
  boundary sets a Python error and the wrapper returns the C-API error
  sentinel (`NULL` / `-1`). Built-in TPy exception types map directly to their
  Python counterparts (`IndexError`, `ValueError`, ...). User exception types
  get a generated Python class per type at `PyInit` (`PyErr_NewException`),
  preserving the inheritance chain; a runtime registry (TPy exc type ->
  `PyObject*` class + setter) drives the boundary `catch`. A data-carrying user
  exception crosses its instance fields as attributes (`PyErr_SetObject` over a
  constructed instance, per-field `PyObject_SetAttrString`); `str(e)`/`e.args`
  reflect the message field only (acknowledged divergence). See the status note
  above and "Resolved design questions" Q1 for the full mechanism.
- **`@error_return`** functions exposed across the boundary: the `Err`
  branch surfaces as a *raised* Python exception (the natural Python idiom),
  the `Ok` branch as the unwrapped value.
- **Panic (`tpy_panic`).** A panic would otherwise `abort()` the *host
  interpreter* -- hostile. **Decision: at the CPython boundary a panic is
  converted to a Python exception** (`SystemError`, or a dedicated
  `TpyPanic`), not an abort. This bends the "panic = unrecoverable" model,
  but aborting the host is unacceptable. The conversion happens only at the
  boundary wrapper; intra-TPy panic semantics are unchanged. **Spike outcome:**
  `tpy_panic` is `std::exit(1)` today (uncatchable), so this needs a runtime
  change -- a macro-gated throwing `TpyPanic` (non-`BaseException`) for `.so`
  builds, plus a `catch (...)` audit; default builds keep `std::exit(1)`.
  Effort S. See "Alternatives and spike outcomes".

## The GIL capability model

### The hazard

When CPython calls an extension, the interpreter holds the GIL; while held,
PyObjects may be touched. Real parallelism requires *releasing* the GIL,
running pure-native work, then re-acquiring. **Iron rule: while the GIL is
released, no PyObject may be touched** (read, write, incref, decref, call).
Violations are data races and heisenbug crashes -- and completely
invisible. This is the top footgun in C/Cython extensions.

### How the leaders handle it

- C extensions: zero checking.
- Cython (`nogil`): partial -- some calls are rejected, but you can still
  segfault.
- PyO3 (Rust): a *compile error*. A `Python<'py>` capability token gates
  nearly every C-API call; `py.allow_threads(|| ...)` runs without the token
  so the type system forbids GIL-requiring calls inside, and PyObject refs
  are lifetime-bound so they cannot leak in.

### The TPy model: an ambient capability tracked as a flow fact

This is a **flow-sensitive fact**, the same family as `flow_facts.py`'s
existing `init_terminated` / narrowing state (set on a branch, merged at
joins) -- *not* the Send/Sync / `frame_send` family, which is flow-insensitive
type-trait inference over type shapes (the two share vocabulary, not
machinery; keeping them straight matters so implementation targets the right
subsystem). Model:

- A **`Gil` capability** = "this thread currently holds the GIL." Every
  *Python-touching* operation requires it.
- A scoped **`with nogil:`** block *removes* the capability for its body, so
  any Python-touching op inside is a **compile error** (the way a moved-out
  `Own` becomes unusable, or `readonly` removes mutation). A `PyRef` may
  neither be used inside (using one needs `Gil`) nor escape into it (existing
  escape analysis).
- A nested **`with gil:`** re-acquires (the Cython inverse) for callbacks
  into Python from within `nogil`.

**Ambient, not a token parameter.** Unlike PyO3's explicit `py` argument,
the capability is a **flow-sensitive fact** (`gil_held`) carried in the
`flow_facts.py` per-branch snapshot: `true` at extension entry, `false`
inside a `nogil` body, restored after; `with gil:` sets `true`. This is
PyO3-grade safety with Python ergonomics and no token-passing noise -- the
north star.

**"Python-touching" is library-declared, not hardcoded.** Rather than an
`if`-chain in codegen, the cpython binding functions declare
`requires_gil=True`, and the checker propagates that fact (matching the
"push per-op properties into library-declared metadata" guidance). The
Python-touching set is then exactly: construct/convert a PyObject, incref/
decref, call a Python callable, `PyErr_*`, touch module-level Python state.
Everything native (values, vectors, BigInt math, `Span` over raw memory) is
GIL-free by construction.

### Layering: v1 ships the demand, not the removal

The capability earns its keep only once extensions *release* the GIL (the
parallelism feature). A single-threaded "make it fast" extension never
releases, so the capability is trivially always-present and the check is a
no-op. Therefore:

> **v1: the capability exists and is ambient-always (no `nogil` blocks yet),
> but the marshalling layer and PyRef ops *require* it by construction.**

Then `nogil`/`with gil` later is purely additive: add the *removal*
mechanism (strip the ambient fact for a scope) + the escape check. The
marshalling layer does not change -- it already demands what `nogil`
withholds, so code that marshals inside a `nogil` block fails to typecheck
automatically, with no new plumbing.

v1 GIL work is thus small insurance: (a) the capability exists, (b) it is
ambient-always, (c) marshalling + PyRef ops require it. None of
`nogil`/`with gil`/escape-out-of-nogil is built in v1.

### The diagnostic bar

Ambient capability is more "magic" than an explicit token, so error quality
is part of the feature's definition of done:

```
error: cannot use Python object `on_done` while the GIL is released
 5 |     with nogil:
   |          ----- GIL released here
 7 |         on_done(result)
   |         ^^^^^^^ calling a Python object requires the GIL
help: re-acquire the GIL:  with gil: \n    on_done(result)
```

### Illustrative source (future, with nogil)

```python
@export
def parallel_sum(data: Span[readonly[float]]) -> float:
    with nogil:                  # GIL released
        total = 0.0
        for x in data:           # OK: Span over raw memory, not a PyObject
            total += x
    return total                 # GIL re-held; float -> PyFloat marshal is fine
```

## Reserved hooks (do not lock these out)

- **Embedding direction.** Covered by the direction-agnostic marshalling
  layer + `Own[PyRef]` + the GIL capability + the bidirectional exception
  bridge -- all built for v1 anyway. Embedding adds the *entry* side
  (acquire-GIL-and-marshal-in) and a libpython link mode; no marshalling
  rework.
- **Callbacks / opaque passthrough** (`obj: PyObject`, `on_done:
  PyCallable`). `PyRef` is essentially internal in v1; user-held PyRefs are
  this feature. The GIL model already covers them uniformly.
- **Async <-> asyncio.** Out of scope for v1, **eventually implemented.**
  Keep the boundary wrappers free of any "synchronous-only" assumption so a
  future awaitable-returning export can slot in. Separate deep design.
- **Free-threaded CPython (PEP 703, 3.13+).** No-GIL builds change the GIL
  model (the `gil_held`/`nogil` design) fundamentally. Confirmed by the abi3
  spike: **abi3 and free-threading are currently mutually exclusive** -- the
  stable-ABI flag is ignored on free-threaded builds and `abi3t` is unfinished
  (PEP 803), so a free-threaded `.so` must be built **per-version (non-abi3)**.
  Keep the GIL capability abstract enough that a free-threaded target can map
  it to per-object locking / "always parallel" rather than a single global lock.
  Relevant to the parallelism angle; revisit when `nogil` (phase 7) is
  designed.

## Design validation (architecture fit)

Six read-only investigations checked this design against the actual `tpyc`
sources. Headline: **the design is feasible and rests largely on existing
machinery** -- three assumptions hold with only minor caveats, two needed
corrections (folded in above), and one surfaces a real architectural
dependency.

**1. Markers / `@export` -- Holds, with a refinement.** The ext-module marker
(then a `# tpy: ext_module` comment, now `"mod": "ext"` in `__tpy__`) was a
near-free addition to the module-settings reader. Decorators are recognized by
resolved qname via library-declared stubs, so a marker is mechanical -- *but*
`@export` already exists (C-ABI `extern "C"`, forbidden in `native_module`).
CPython exposure must extend that linkage machinery, and exposing **classes**
needs a new `RecordLinkage.EXPORT` (functions-only today). *Implication:*
reuse/extend `tpy.extern.export`, don't add a decorator.

**2. Codegen emit mode -- Holds with caveats.** Output shape is decided by
what codegen's `generate()` returns; the driver already tolerates variance
(`native_module` returns `("","")`; cycle members emit an *extra* fwd header
via `generate_fwd_header`), and `all_cpp_paths` is a single link-set
chokepoint. The `--no-main` / `__tpy_init` / `__tpy_main` split is *directly*
the split an extension needs (`PyInit_` replaces `main`, still calls
`__tpy_init`). *Implication:* add a sibling `generate_extension_glue()`
(mirroring `generate_fwd_header`) rather than widening the load-bearing
`(hpp, cpp)` tuple. The actual `.so` build is new build-config surface (see
"biggest net-new" below).

**3. `Own[PyRef]` / `PyCallable` as library types -- Holds with caveats.** A
new instance of the `Rc` pattern, *not* a new compiler feature: `@nocopy`
move-only emit, `__del__`-into-destructor with the `__tpy_owned_` double-drop
guard, opaque `@native` types behind `Ptr`, and mutate-through-
readonly (readonly does not reach through a `Ptr`) all exist; `.clone()` is an ordinary method, so `clone()=Py_INCREF`
and `__del__=Py_DECREF` are just bodies over a tiny C++ facade. *Caveats:*
sharing must go through `.clone()` (the `Rc(other)` sharing-ctor gap applies);
`.clone()` works through a `readonly[PyRef]` because readonly does not reach
through the pointer.

**4. GIL as a flow fact -- Holds (correction applied).** `gil_held` is a
natural new boolean `FlowFacts` field modeled on `init_terminated` (AND-merge,
free loop/join handling). The correction: it is *not* the Send/Sync family
(those are flow-insensitive type-trait inference). *Caveat:* `with` blocks do
not currently save/restore flow facts, so `with nogil:` / `with gil:` needs
new save/set/restore scaffolding in `_analyze_with` (straightforward given the
if/loop machinery, but genuinely new wiring). Lowest-risk phase, and unchanged
for v1 (ambient-always).

**5. Facade pattern -- Holds with caveats.** The pcre2 facade header +
`@native` bindings transfer mechanically (`@native` already supports every
binding form CPython needs; abi3 keeps the no-macros invariant). The
`managed=True` / vendoring half does *not* transfer and should be dropped --
CPython is the host, not a bundled dep (no source, no SHA, no
`bundled/system/auto`). The only uncovered need is the shared-extension link
mode (below).

**6. Foreign-source borrow + Span -- Holds with caveats; the real
dependency.** Raw-pointer `Span(ptr, len)` over non-TPy memory *already exists
and is tested*, so the buffer-protocol Span is mostly a `from_py` front door
(extract `Py_buffer` -> `ptr+len`). But the zero-copy *borrow* story (str args
and buffer views valid for the call, promoted on escape) needs a primitive TPy
lacks: a **foreign borrow** -- a borrow whose backing is external memory
asserted valid-for-the-call. Today `return_borrows_from` is a *param-index*
domain (cannot name a foreign source) and `BorrowTracker` is string-keyed over
TPy storages. This is the *same* hole as lifetime-checked `@native -> V`
returns (`BUGS.md` borrow section; `docs/ESCAPE_ANALYSIS_DESIGN.md` "declared
borrow contracts for precompiled bodies") and belongs against the MIR
`Place`/`LoanInfo` plan, not bolted onto the string-key tracker.

### The two biggest net-new pieces

Everything else reuses existing machinery; two items are genuinely new, and
each recurred across investigations:

- **A CPython-extension build-output mode** (surfaced by #2 and #5): emit a
  `PyInit_`-exporting `.so` -- `-shared`, Python include dir, allow-undefined
  Python symbols on Linux/macOS, link `pythonXX.lib` on Windows, suppress
  `main`. This is the `ext` target / PEP 517 backend already reserved in
  `PROJECT_TOOLING_DESIGN.md`; it is *not* a `link()` extension.
- **A foreign-borrow lifetime primitive** (#6): only needed for the *zero-copy*
  str/buffer borrow path; a pre-existing escape-analysis gap, not
  interop-specific.

### Scope refinement this forces

Zero-copy borrow (promote-on-escape for str args; a non-escaping foreign
`Span` for buffer input) is gated on the foreign-borrow primitive (ultimately
the IR/region work). The ephemeral-borrow spike **confirmed** the cheap
interim can't make a foreign `Span` param sound -- the escape machinery treats
params as caller-owned/long-lived, and 0/8 sinks reject a foreign borrow. So
**v1.0 copies everything in** -- `str`/`bytes` args *and* buffer input (always
sound; matches the container-copy story). Zero-copy is the first post-v1.0
work (phase 3.5). All of v1.0 thus stays free of the IR dependency.

## Code organization, build, and testing

### Code organization

Most of the surface is **library + runtime, not compiler** -- consistent with
"types in Python, tiny C++ helpers" and the IR-migration guidance (keep facts
on AST nodes, don't sprawl interop logic across phases):

- **Library (the bulk).** `lib/tpy/_bindings/cpython.py` -- raw `@native`
  C-API bindings (`Py_INCREF`/`Py_DECREF`, `PyLong_From*`,
  `PyObject_GetBuffer`, `PyErr_*`, `PyType_FromSpec`, ...).
  `lib/tpy/tpy/interop/` -- TPy-native wrappers: `PyRef`/`PyCallable` (the
  `Rc`-pattern library types), marshalling helpers, the `@export` binding stub.
- **Runtime facade.** `runtime/cpp/include/tpy/interop/cpython_h.hpp` -- the
  hand-written limited-API facade (opaque `PyObject`, function decls, no
  `Python.h`).
- **Codegen (isolated).** `tpyc/interop/extension.py` (`ExtensionGenerator`,
  wired as `CodeGenerator.extension`) owns glue-TU emission: per-function
  `from_py`/`to_py` wrappers, `PyMethodDef`/`PyModuleDef`/`PyInit_`,
  `PyType_FromSpec` for classes, exception-registry init. Invoked via the thin
  `CodeGenerator.generate_extension_glue()` delegator, so the load-bearing
  `(hpp, cpp)` codegen contract is untouched. The shared boundary helpers
  (`boundary_cpp_type` / `boundary_unmarshallable_msg`, beside
  `is_boundary_marshallable`) live in `type_def_registry.py` so the sema
  validator and the glue import them from one neutral home. The boundary
  validators live beside the emitter in the same `tpyc/interop/` package
  (`sema_validators.py` for the per-module dunder/aliasing checks,
  `module_validators.py` for the whole-program export validation), invoked
  through thin hooks on the analyzer and compiler.
- **Thin compiler hooks.** Parser: the `"mod": "ext"` setting (read in
  `tpyc/parse/module_settings.py`) + the `@export` linkage extension (a small
  touch to the linkage map).
  `cli.py` / `BuildLayout`: the `.so` build-output mode. Everything reads facts
  off AST nodes -- no new analyzer->codegen side tables.

Net: a codegen **backend mode inside `tpyc`** (not a separate top-level
package), with the bulk pushed to library/runtime and the core getting thin,
fact-driven hooks.

### Build & packaging (user-facing)

Two paths, both reusing the Python ecosystem; mechanics live in
`PROJECT_TOOLING_DESIGN.md` (the `ext` target + PEP 517 backend, H2):

- **Primary: TPy as a PEP 517 build backend.** `pyproject.toml` sets
  `[build-system] build-backend = "turbopython.build"` and marks the ext
  modules; `uv build` / `pip wheel` invoke `tpyc` and package the `.so` into an
  **abi3 wheel** (`cp3X-abi3-<plat>`, one wheel for all CPython versions).
  Downstream users `pip install` + `import` -- **no TPy install required** (the
  runtime is header-only, compiled in).
- **Dev loop: the porcelain.** `tpx` builds an `ext` target locally (a `.so` in
  place) for quick `python -c "import mymod"`, no packaging. Optional --
  `uv build` must work on its own.

Build needs the C++ toolchain + Python dev headers (`sysconfig` include path) +
the `.so` link mode (phase 2). Binary-wheel distribution (manylinux, etc.) is
standard Python packaging, unchanged by TPy.

### Testing (ext-exec snapshot harness -- IMPLEMENTED)

Interop tests ride a snapshot harness modeled on the main one, with the
**same TPy-vs-CPython parity check** the `cpy` phase gives -- the right safety
net for interop. Shipped as a dedicated `tests/test_interop_exec.py` over
`tests/interop/<case>/` (the ext-exec cases have a different shape -- a bare
`<mod>.py` + `driver.py`, no `src/main.py` -- so they get their own module
rather than folding into `tests/cases/`); the comp-phase rejection cases stay
under `tests/cases/interop/`. See `tests/interop/README.md`.

- **Layout.** Under the case's `src/`: an `ext_module` `<mod>.py` (compiled;
  the filename is the import name) + a plain Python
  **`driver.py`** that imports and exercises it
  (`assert mod.add(a, b) == ...; print(...)`), plus an optional `ext_checks.py`
  for ext-only marshalling-error cases. The driver is *identical* across both
  runs below; only what `import <mod>` resolves to changes.
- **comp/snapshot** (always): snapshot the generated `.hpp`/`.cpp`, **the
  glue TU** (`<mod>_ext.cpp`), and the front-end diagnostics (`diag.txt`,
  with `# tpyc:` annotation validation) into `expected/`.
- **ext-exec** (cached, like the exec phase): build the `.so` via the
  first-class `.so` build mode (`tpyc -b` on an ext module), run the
  driver under CPython importing it, compare stdout to `output.txt`. Gated by
  a content-addressed marker in the shared `exec-results/` cache.
- **cpy parity** (always): run the *same* driver with
  `PYTHONPATH=<case>` (the `tpy` stubs come from the installed tpy-lang) so
  `import <mod>` loads the TPy **source** interpreted by CPython; compare the same `output.txt`. The compiled
  extension must behave like its source-as-Python. The `lib/cpy/tpy/extern.py`
  stub already makes `@export` an identity and `ext_module` a no-op.
- **facade self-check** (`test_facade_selfcheck`): compile the hand-mirrored
  facade against the real Python ABI once; skipped when `Python.h` is absent.

This driver-based parity is also the reference-vs-extension shape that
satisfies the project's reference-type test-adequacy rule (mutate-and-observe
across the boundary). Building the `.so` needs only the toolchain (facade
only -- no `Python.h`); the self-check additionally needs `Python.h`.

## Alternatives and spike outcomes

All three pre-implementation spikes have been run. Results below; the rest of
the doc reflects them.

**Alternative -- nanobind vs hand-rolled glue: RESOLVED (hand-rolled).** A
spike weighed emitting nanobind (header-only, covers most of phases 2-7)
against hand-rolling the raw C-API. Decision: **hand-rolled**, on three
grounds -- (1) TPy is a code *generator*, not a human, so nanobind's
hand-binding ergonomics buy little while inverting control over a surface TPy
already knows statically; (2) the project values minimal/auditable C++ and is
already C++-back-end-bound -- nanobind's template instantiation adds compile
time + a vendored dep; (3) nanobind has **no abi3 under free-threading** (the
stable-ABI flag is ignored on free-threaded builds; `abi3t` is unfinished --
PEP 803), so owning the glue avoids being blocked on upstream given the
free-threading interest. Revisit only if v1 grows toward rich automatic
marshalling. (`PyRef`/`Gil`/marshalling stay internal per Q3, so no public
abstraction is frozen either way.)

**Spike outcomes:**

- **abi3 limited-API audit -- RESOLVED (viable; floor = 3.12).** A real
  `Py_LIMITED_API=0x030c0000` extension exercising all four v1 mechanisms
  (`PyType_FromSpec` + a C struct embedded after `PyObject_HEAD`,
  `PyErr_NewException`, `PyObject_GetBuffer` consumption, `PyModuleDef`/
  `PyInit_`) compiled, linked, imported under CPython 3.12.3, and ran -- pure
  stable-ABI symbols (`nm -D` confirmed). **3.11 is the hard floor** (the
  `Py_buffer` struct only enters the limited API in 3.11); **3.12 is the
  committed target**. The **pre-PEP-697 embedded layout works**, so v1 needs
  no `PyObject_GetTypeData`/3.12-only machinery.
- **Panic interceptability -- RESOLVED (needs a small runtime change).**
  `tpy_panic` is `std::exit(1)` (`runtime/cpp/include/tpy/type_traits.hpp`) --
  uncatchable, so no boundary `try/catch` can convert it as-is. Fix: a
  macro-gated **throwing `TpyPanic`** (deliberately *not* `BaseException`-
  derived) compiled only for `.so` builds; default builds keep `std::exit(1)`
  (test/abort model unchanged). Effort **S**, plus an audit of every
  `catch (...)` in the runtime/codegen so none absorbs a panic in `.so` mode.
  (`raise<E>()` already throws a catchable `BaseException` -- the ordinary-
  exception bridge, separate from the panic path.)
- **Ephemeral-borrow soundness -- RESOLVED (insufficient; zero-copy
  deferred).** A foreign-buffer `Span` param **cannot** be soundly fenced in
  v1 by extending `ephemeral_borrow_vars`. The escape machinery is *built on*
  the invariant "a parameter names caller-owned storage that outlives the
  call" (`_name_is_param_or_global`); a foreign buffer dies at *call end*,
  inverting it -- and **0/8 escape sinks reject a foreign-borrow param today**
  (return/yield/closure actively classify it *safe*: a silent UAF, not a
  conservative reject). Sound zero-copy needs the **full foreign-borrow
  primitive** -- an interprocedural "callee must not stash this borrow"
  contract (pass-to-unknown-fn sink) + frame-promotion handling (generator/
  async sink), both IR-gated. **Consequence: v1.0 buffer input is copy-in;
  zero-copy buffer input is the first post-v1.0 work** (phase 3.5, with the
  primitive). The field/global/container sinks overlap a pre-existing
  `BUGS.md` view-lifetime gap and are wanted regardless.

## Decisions locked

- Panic at the boundary -> **converted to a Python exception**, not abort.
- Exposure is **explicit opt-in**, never implicit -- by *extending* the
  existing `@export` / `tpy.extern.export` linkage, not a new decorator.
- `PyRef`/`PyCallable` stay **internal-only in v1** (not in user-facing
  signatures); user-facing `PyRef` ships with `nogil` GIL checking, together.
- **v1.0 buffer input is copy-in.** A spike showed the ephemeral-borrow
  interim is insufficient (a foreign `Span` param can't be fenced at all
  escape sinks); zero-copy buffer input is the **first post-v1.0 work**, with
  the foreign-borrow primitive (phase 3.5). `str`/`bytes` args are copy-in too.
- **Panic -> exception needs a runtime change** (spike): a macro-gated
  throwing `TpyPanic` for `.so` builds (default builds unchanged) + a
  `catch (...)` audit. Effort S.
- GIL capability is **ambient (flow-fact)**, not an explicit token param.
- **abi3 / limited API: committed, floor = 3.12** (spike-validated; 3.11 hard
  minimum). Glue is **hand-rolled raw C-API**, not nanobind.
- Async is **out of scope for v1**, hooks reserved.

## Resolved design questions

- **Q1 user-exception -> Python-class generation -- RESOLVED (faithful).**
  At `PyInit`, generate one Python exception class per user TPy exception
  type (`PyErr_NewException`), preserving the inheritance chain (TPy
  `Exception` -> Python `Exception`; `class ParseError(ValueError)` ->
  `__bases__ = (ValueError,)`), registered as module attributes; data fields
  (scalar / str / bytes / exposed-enum) map to instance attributes. `str(e)`
  and `e.args` reflect the message field only, not the full constructor arg
  tuple (the C++ exception holds typed fields, not the original call tuple) --
  an acknowledged divergence. Built-ins map to their Python counterparts. A
  runtime registry (TPy exc type -> `PyObject*` class + setter) drives
  `PyErr_SetObject` from the boundary `catch` (and from the `@error_return`
  `Err` check). Generate for **all user exception types reachable in the
  extension** (thrown types aren't tracked per function; generation is cheap).
  Deferred: `__cause__`/`__context__` chaining, custom `__str__`.
- **Q2 returning a `Span`/buffer -- RESOLVED (reframe + defer).** A bare
  `-> Span[T]` can't own its backing, so the right shape is **an exposed
  class that exports a buffer** (`bf_getbuffer`/`bf_releasebuffer` over its
  contiguous storage, tied to `__span__`/`Spannable`); the PyObject is the
  exporter that keeps memory alive. Folded into the exposed-classes work,
  deferred until numeric-*output* demands it. v1 returns owned copies.
- **Q3 `PyRef` surface -- RESOLVED (internal-only, locked).** `Own[PyRef]`/
  `PyCallable` are library types but **not exposable in user-facing
  signatures in v1**. This is the invariant that keeps ambient-always GIL
  sound. User-facing `PyRef` (opaque passthrough / callbacks) arrives in the
  *same* later phase as real `nogil` GIL checking, not piecemeal.
- **Q4 exposed-class dunders -- RESOLVED (all four groups in scope).** Past
  the baseline (`__init__` + methods + getset properties): `__repr__`/`__str__`,
  `__eq__`/`__hash__`, ordering + arithmetic operators (rich-compare + `nb_*`),
  and the container protocol (`__len__`/`__getitem__`/`__setitem__`/`__iter__`).
  Suggested landing order by cost/dependency -- repr/str + eq/hash first
  (cheap, universal), then operators, then container -- but all four are
  in-scope for the classes work. Inheritance of exposed class *hierarchies*
  has since landed (single exposed base -> real `tp_base`); `@dynamic`
  protocols are not exposed as Python ABCs (and an exposed class declaring a
  @dynamic protocol base is a located error -- the vptr breaks the embedded
  payload layout). **All three checkpoints implemented** (repr/str
  + eq/hash; arithmetic/ordering operators incl. in-place; container
  protocol) -- see phase 4 above for the slot mapping and the one
  acknowledged divergence (a wrong-typed operand raises the
  operator-protocol `TypeError` before the method body runs, rather than a
  duck-typed error from inside it). Q4 is fully landed within its resolved
  scope.
- **Q7 `PyRef` through `readonly` -- RESOLVED (no field marker needed).** Unlike
  `Rc` (whose refcount cell is a TPy field), `PyRef`'s refcount lives in the
  foreign CPython object and is bumped via `Py_INCREF(ptr)` through the raw
  pointer -- outside TPy field-mutation tracking -- so `clone()` is a
  `@readonly` method needing no field marker. Largely moot in v1 (Q3). Phase-1
  check: passing a `readonly[PyRef]`'s ptr to a mutating native fn must be
  allowed (operates on the opaque pointee).

## Still open

- **Q5 GIL diagnostic quality** -- definition-of-done for the (later) `nogil`
  phase: released-here span + offending-op span + `with gil:` help + the
  specific reason (which op / which `PyRef`). Concrete message specs when that
  phase lands; nothing to decide before then.
- **Q6 foreign-borrow primitive** -- the spike resolved the *mechanism*
  question: the ephemeral interim is insufficient, and the full primitive is
  required for *any* zero-copy input (str args **and** buffer input). Still
  open is only its *timing* -- it is the first post-v1.0 priority (phase 3.5),
  IR-gated (MIR `Place`/`LoanInfo`; shared with the `@native -> V`
  borrow-contract gap).

## Suggested phasing

Detail for the tracker table in "v1 plan and status" (top). **v1.0 = phases
1-3** (free functions + buffers); **v1.1 = phases 4-5** (classes, enums);
3.5 / 6 / 7 / 8 are beyond v1.

1. **Marshalling layer + cpython facade (abi3).** The shared `to_py` /
   `from_py` for primitives (`str`/`bytes` **copy-in**, not borrow -- see
   scope refinement) + the `tpy/interop/cpython_h.hpp` facade and
   `lib/tpy/_bindings/cpython.py`. `Own[PyRef]`/`PyCallable` as `Rc`-pattern
   library types over a tiny C++ facade. Route every op through the (ambient,
   always-present) `Gil` capability. The keystone; unlocks everything.
2. **Extension codegen + free functions + local `.so`.** `ext_module`
   directive; *extend* the `@export` linkage; a sibling
   `generate_extension_glue()` (mirroring `generate_fwd_header`) for the glue
   TU (`PyMethodDef`/`PyModuleDef`/`PyInit_`); the **`.so` build-output mode**
   (`-shared`, Python include dir, allow-undefined symbols on Linux/macOS,
   `pythonXX.lib` on Windows, no `main` -- reuse `--no-main`); the
   exception+panic bridge. Tested hard via a local `.so` + driver parity (no
   packaging yet). End-to-end "import a TPy function from CPython."
2.5. **PEP 517 backend -> abi3 wheel.** Wrap the proven local `.so` build in
   the `turbopython.build` backend so `uv build` / `pip wheel` produce the
   abi3 wheel. Decoupled from phase 2 so packaging complexity does not gate
   interop correctness (per the co-validate review).
3. **Buffer input (`Span`), copy-in.** `PyObject_GetBuffer` -> read the bytes
   -> copy into an owned TPy `array`/`list` -> `PyBuffer_Release`, with dtype/
   format checks. Numeric input (numpy/`memoryview`) works but is **copied in**
   -- the ephemeral-borrow spike showed a zero-copy foreign `Span` cannot be
   made sound in v1 (see spike outcomes). Zero-copy is phase 3.5.
3.5. **(IR-gated) Foreign-borrow primitive -- the first post-v1.0 work.**
   Delivers *all* zero-copy input: non-escaping foreign `Span` buffers **and**
   promote-on-escape str args. The spike showed this is required even for
   read-only buffer input (the ephemeral interim can't fence a foreign param).
   Shared with the `@native -> V` borrow-contract gap; lands against the MIR
   `Place`/`LoanInfo` model, not the string-key `BorrowTracker`.
4. **Classes + methods.** `PyType_FromSpec` heap types, `tp_init`/
   `tp_dealloc` over the embedded TPy struct, methods + getset properties.
   **Baseline implemented**: `@export class` -> a CPython type whose instance
   embeds the TPy payload after the `PyObject` header (`Instance<T>`); `tp_init`
   runs `__init__`, `tp_dealloc` runs the C++ destructor; plain instance methods
   + annotated fields as read/write getset; instances cross as free-fn/method
   params (a borrow of the live payload -- mutation writes through) and
   returns. A borrow-form (`-> Cls`) return is **identity-preserving** when
   the returned reference is the receiver or a parameter: the glue
   address-matches it against the boundary-crossed objects in scope
   (`self` + the exposed-class params, restricted to classes
   inheritance-related to the return class -- an unrelated class can share
   the address via a first `_`-internal field) and `Py_IncRef`s the ORIGINAL
   PyObject, so `is`, write-through, and the dynamic type survive
   (`return self`, fluent chains, param pass-through -- as in plain Python).
   A **never-reassigned field borrow** (`return self._inner`, where sema
   proves the field is never assigned outside an `__init__` with a bare-self
   receiver -- `RecordInfo.fields_rebound_outside_init`) crosses as a
   **borrow view**: a PyObject of the field's exposed type whose payload
   points into the holder's live storage, holding a strong reference on the
   holder (the memoryview owner-keepalive pattern) and deduped through a
   per-module address registry -- so repeated accesses return the SAME view
   (`h.get_inner() is h.get_inner()`, `==`, `hash` all match plain Python)
   and mutation writes through both ways. The glue finds the owner by an
   address-RANGE scan over the boundary-crossed candidates after the exact
   identity matches (`within_payload`; a first field sits at offset 0 of its
   holder, so the range hit correctly mints a view of the UNRELATED holder
   rather than handing the holder back). The never-reassigned gate is what
   keeps the view honest: a view aliases the field's storage SLOT, so a
   rebindable field would show its replacement through a live view where
   CPython's rebind leaves the old object intact -- those fields stay on the
   copy path. The view admits only a field declared as EXACTLY the return
   class (no upcast views), and explicit `view.__init__(...)` is rejected
   with a TypeError (its storage belongs to the holder). Sema's warning
   suppression and the glue's view emission consult ONE classifier
   (`view_safe_borrow_returns` in tpyc/interop/export_shape.py), so a suppressed
   warning always has a runtime aliasing path behind it.
   The decision is per call: a return path whose source has no live object
   behind it (a reassignable field, a module global) still copies into a
   fresh instance via `instance_to_py` -- the warning fires on bodies with
   such a path (note the per-call split: the same function can alias on one
   input and copy on another, so tests must exercise every return path).
   Every marshalled-return DUNDER slot threads the same candidates (see
   the container-protocol block below); the in-place group returns `self`
   identity-preserved by construction. A `readonly[Cls]`
   self/param return takes the same identity path as the mutable form: the
   Python consumer receives the ORIGINAL object exactly as under plain
   Python (readonly is a TPy-side no-mutation-through-this-handle contract
   and is a no-op in the `lib/cpy` stubs), so mutations from Python write
   through; a borrow-form readonly return warns exactly like the mutable
   spelling when its source has no identity/view path.
   `Own[Cls]` stays the acknowledged always-fresh form. A leaf type is
   final (no `BASETYPE`; a class serving as another exposed class's base
   carries the flag -- see the inheritance block below) with no instance
   `__dict__`. `@property` crosses as a
   computed getset: the getter is a zero-arg method return site (full method
   boundary set, containers included), the setter a one-param method param
   site; a getter-only property is read-only (`AttributeError` on write, as in
   CPython -- message text differs) and `del` on any property or field raises
   `AttributeError` (no deleters); a setter typed as an exposed class --
   value-type or reference -- is a located error (the value arrives as a
   borrow, the setter param an ownership transfer -- use a plain method), and
   a `Span[T]` setter is rejected (the buffer copy-in dies at the call; store
   `list[T]`); `_`-prefixed properties are internal like `_`-prefixed
   fields; a borrow-return getter warns like a method. Deferred:
   class-typed fields, static/classmethods. Folds in faithful exception
   data-field crossing (exc TODO 1a -- same per-instance field marshalling).

   **Inheritance implemented**: `@export class Derived(Base)` -- with `Base`
   itself an `@export` class in the same module -- creates the derived type
   via `PyType_FromSpecWithBases` with the base's (already created,
   base-before-derived order) type as `tp_base`, so `isinstance`/
   `issubclass`/`__mro__` and attribute/method lookup are real CPython
   inheritance. Each type's tables carry OWN members only; inherited
   methods, getset fields, and dunder slots resolve through the base type
   (CPython slot inheritance + MRO). The layout contract making that sound:
   `Instance<T>` pins the payload at a type-independent offset
   (`alignas(std::max_align_t)`), and the base subobject sits at offset 0 of
   a derived payload (Itanium ABI, single non-virtual base -- GCC/Clang are
   the compiler floor; a polymorphic payload is rejected by a static_assert
   and, for a declared @dynamic protocol base, a located sema error).
   `tp_init`/`tp_dealloc` stay per-concrete-class (a derived class with no
   own `__init__` gets a tp_init built from the inherited ctor signature,
   matching `using Base::Base` on the C++ side). CPython packs several dunders
   into single slots, and a derived type's slot shadows the base's whole
   slot -- so every combined-slot family resolves MRO-faithfully: the
   richcompare dispatcher delegates ops the class doesn't resolve itself to
   the nearest ancestor dispatcher up front (before its own operand guard),
   and `__ne__` is derived from `__eq__` only when no ancestor defines an
   explicit `__ne__` (Python would dispatch `!=` to that body); the
   `__setitem__`/`__delitem__` pair (`mp_ass_subscript`) and each
   `__add__`/`__radd__`-style binary pair (`nb_*`) emit a slot only when the
   class itself defines a half, and each emitted half resolves through the
   MRO (the C++ call reaches the inherited method), so a partial override
   keeps the inherited other half working. `PyType_Ready` inherits
   `tp_hash`/`tp_richcompare` only as a PAIR (both unset), so a subclass
   defining only `__hash__` gets the ancestor's comparison dispatcher wired
   into its own slot explicitly -- inherited comparisons survive an own
   hash, as in plain Python. Two small strictness notes: an explicit
   `Base.__init__(derived_obj, ...)` call from Python raises `TypeError`
   (the tp_init exact-type guard; placement-new of a base payload into a
   derived instance would be unsound), and a derived field shadowing a base
   field (already compile-warned on the normal path) crosses as two distinct
   getset storages -- base-emitted code keeps reading the base field, unlike
   plain Python's single attribute. An exposed class that is another exposed class's
   base carries `Py_TPFLAGS_BASETYPE` (required by
   `PyType_FromSpecWithBases`), which also legalizes a Python-side
   `class Mine(mymod.Base)` statement -- its tp_init has an exact-type guard
   so instantiating such a subclass raises `TypeError` (a leaf exposed class
   stays final: the class statement itself is rejected). Rejected with
   located errors: multiple bases (CPython's C-layout conflict -- permanent),
   a non-`@export` base, a cross-module base. Divergences, both
   pre-existing/acknowledged: TPy's static dispatch means a base method (or
   a base-typed param) invoking an overridden method runs the BASE version
   inside the module -- the method-hiding warning fires at the override site
   (`@dynamic` is the hatch); and a borrow-form `-> Base` return sourced
   from something with no aliasing path (a reassignable field, a global, or
   a field declared as a DERIVED class -- the view requires an exact
   declared-type match) copies AND slices to the declared type (the
   return-alias warning names it) -- a `self`/param-sourced return hands
   back the ORIGINAL object, derived type intact, and a never-reassigned
   same-type field crosses as an aliasing view (see the
   identity-preserving-return rule above).
   Python-side calls of overridden methods dispatch via MRO and match
   CPython.

   **Dunders (Q4), checkpoint 1 implemented**: `__repr__`/`__str__` ->
   `Py_tp_repr`/`Py_tp_str` (must return `str`); `__eq__`/`__ne__`/`__lt__`/
   `__le__`/`__gt__`/`__ge__` -> one `Py_tp_richcompare` wrapper (must take
   exactly one param beyond self, typed as the record's OWN exposed-class
   type -- richcompare's single type-guard-then-switch shape means every
   comparison op shares one operand type, unlike arithmetic operators, so
   comparing against a scalar or a different exposed class is rejected at
   sema; return `bool`); `__hash__` -> `Py_tp_hash`
   (must return a fixed-width int, not `BigInt`). Each wired slot is present
   only if the record defines that dunder -- `PyType_FromSpec` otherwise
   falls back to `object`'s own (identity hash, no richcompare), same as a
   fresh heap type. `__ne__` auto-derives from `__eq__` when absent (mirrors
   the non-exposed operator path's own fallback); no other direction is
   derived. A richcompare dunder defined without `__hash__` wires
   `PyObject_HashNotImplemented`, making the type unhashable. A comparison
   against an unrelated type returns `NotImplemented` (CPython's own
   comparison-protocol fallback). **Acknowledged divergences**:
   (1) a wrong-typed operand raises the CPython operand-protocol `TypeError`
   *before* the method body runs (the C++ signature requires the declared
   type), where an unguarded plain-Python `__eq__`/`__lt__` would instead
   raise whatever error the body's first bad attribute access produces (e.g.
   `AttributeError`) -- this is TPy's pre-existing static-typing divergence
   from CPython's duck-typed dispatch surfacing cleanly, not a new one; no
   new escape hatch needed (declare the param type you want to accept, as
   TPy already requires). Inheritance makes the same guard reachable from
   ordinary polymorphic code: comparing a base-typed operand against a
   derived-typed dunder (`circle < shape` with `__lt__(self, other:
   Circle)`) returns `NotImplemented` at the guard where plain Python would
   run the body -- type the operand as the base (`other: Shape`) to compare
   across the hierarchy. (2) unhashable-without-`__hash__` is **not**
   `__eq__`-specific the way a plain Python class-statement's rule is:
   `PyType_Ready` (the mechanism `PyType_FromSpec` relies on) nulls
   `tp_hash` whenever `tp_richcompare` is populated AT ALL, because there is
   no per-dunder-name introspection available at the C level (unlike
   `type_new`, which specifically checks the class dict for an `__eq__`
   key) -- so a class defining only `__lt__` becomes unhashable once
   exposed, even though the same class as plain Python source stays
   hashable. Under inheritance the same mechanic can *revoke an inherited
   custom hash*: a derived class adding only an ordering dunder keeps its
   base's `__hash__` as plain Python but is unhashable on the `.so`.
   Unavoidable given `PyType_FromSpec`'s mechanics; no escape
   hatch exists (declare `__hash__` explicitly to keep the type hashable).

   **Checkpoint 2 implemented**: arithmetic/ordering operators ->
   `Py_nb_*`. Binary ops (`__add__`/`__sub__`/`__mul__`/`__truediv__`/
   `__floordiv__`/`__mod__`/`__pow__`/`__lshift__`/`__rshift__`/`__and__`/
   `__or__`/`__xor__`) each wire one `nb_*` wrapper handling both the
   forward dunder and its reflected counterpart (`__radd__`, ...) if
   defined -- CPython invokes the same slot function with `(a, b)` in the
   same order regardless of which operand is `self`, so the wrapper checks
   `a`'s type for the forward call and `b`'s type for the reflected one.
   Unlike checkpoint 1's dunders, the non-self operand is **not** restricted
   to the record's own exposed type: it marshals as whatever type the
   dunder declares (another `@export` class, or a scalar/enum), and a
   type mismatch downgrades to `NotImplemented` rather than propagating
   (the marshaller's `MarshalError` is caught and re-thrown unless
   `PyErr_ExceptionMatches(PyExc_TypeError)`, so a real error -- e.g.
   `OverflowError` from a right-typed-but-out-of-range int -- still
   surfaces). `__pow__`/`__rpow__` use the ternary `nb_power` signature and
   reject a real 3rd-arg modulus with `NotImplemented` (TPy has no 3-arg
   `__pow__`). Unary ops (`__pos__`/`__neg__`/`__invert__`) reuse the
   repr/str shape (no operand to marshal). In-place ops (`__iadd__`/...,
   the `CONST_PARAMS_METHODS` set) mutate `self` and hand back the *same*
   `PyObject` (`Py_IncRef(self); return self;`) rather than marshalling a
   return value -- TPy already requires these to return `self` (not
   `Own[T]`), so no new validation is needed; the borrow-return-copies
   warning is suppressed for this group specifically (identity is
   preserved by construction; every other marshalled-return slot threads
   the address-matched identity/view candidates -- see Checkpoint 3's
   dunder-return paragraph).
   **Checkpoint 3 implemented**: the container protocol -> `Py_mp_*`/
   `Py_sq_*`/`Py_tp_iter*`. `__len__` wires ONE wrapper to BOTH
   `Py_mp_length` and `Py_sq_length` (matching how CPython wires a plain
   `class C: def __len__(self): ...`); `__getitem__` -> `Py_mp_subscript`
   (no `NotImplemented` fallback -- subscripting has no reflected side, so a
   wrong-typed key's `TypeError` just propagates; `__getitem__(self, s:
   slice)` -- slicing -- is out of scope); `__setitem__`/`__delitem__` share
   ONE `Py_mp_ass_subscript` wrapper (CPython calls it with `value ==
   nullptr` for `del obj[k]`; if only one of the pair is defined anywhere in
   the hierarchy, the other direction raises `TypeError`, matching a plain
   Python class with the same shape -- an inherited half keeps working); `__contains__` -> `Py_sq_contains` (omitted entirely when
   undefined -- `in` then falls back to CPython's own iterate-via-`tp_iter`
   behavior, `PySequence_Contains`, for free); `__iter__` -> `Py_tp_iter`
   (goes through the same identity-preserving return as plain methods with
   `self` as the alias candidate: the canonical `def __iter__(self) ->
   "Cls": return self` hands back the SAME PyObject -- iterator state is
   shared and exhaustion sticks, exactly as in plain Python -- while `def
   __iter__(self) -> Own[Cls]: return Cls(...)`, the "returns a fresh
   iterator" shape, marshals a fresh instance like any other `Own` return;
   the borrow-vs-`Own` warning fires only for non-`self` borrow sources);
   `__next__` -> `Py_tp_iternext` --
   `__next__` is implicitly `@error_return(StopIteration)` (applied
   at method registration), so the compiled method returns `std::expected<T,
   StopIteration>` rather than throwing on exhaustion; the wrapper checks
   `.has_value()` and calls `set_py_err_from` on the `StopIteration` value
   directly (no throw/catch needed for that path -- `StopIteration` is a
   plain value that is never thrown, so it is not in the exception-bridge's
   thrown-type list; its own `set_py_err_from` overload sets
   `PyExc_StopIteration` with no value). `StopIteration` is the ONLY end
   signal an exported `__next__` may use: one carrying
   `@error_return(UserDone)` is rejected ("must end iteration with
   StopIteration"), because a user return-only exception is a plain value
   with no Python type to raise. For the same reason `@export` on a
   `ReturnException` class is refused -- unlike a thrown exception class,
   which is exposed automatically, it never crosses at all. A borrow-form
   `__next__` return (`-> Cls` / `-> list[T]`) is stored through the
   `val_or_ref` borrow slot (`std::expected` can't hold `T&`); the wrapper
   unwraps it and then dispatches like every other marshalled-return
   dunder slot. EVERY such slot (binary/reflected/unary arithmetic,
   `__getitem__`, `tp_iter`, `tp_iternext`) threads the same
   identity/view candidates a method wrapper does -- the branch's
   receiver plus its exposed-class operands -- so a borrow return of
   `self`, an operand, or a never-reassigned field crosses as the
   ORIGINAL PyObject / a registry-deduped borrow view (write-through,
   exactly plain Python's aliasing), and only the residue (reassignable
   fields, containers) copies with the standard warning (`Own[...]` is
   the quiet fresh-instance form). The arithmetic slots are live
   end-to-end: `(a + b) is a`, mutation through the crossed result, the
   `readonly[...]` spelling, and the class-typed `__getitem__` KEY
   identity are witnessed in `tests/interop/dunder_identity` (the two
   plain-TPy operator defects that used to reject borrow returns from
   these dunders -- the shim const-return mismatch and the
   `Own[readonly[Cls]]` operator-result binding -- are fixed). A `@nocopy`
   class's dunder borrow return is a located error (the copy is deleted),
   mirroring the plain-method reject; in-place dunders are exempt (their
   wrapper hands back the same `self` PyObject, no copy). `list(x)`,
   `iter(x)`/`next(it)`, and a `for` loop all round-trip through CPython's
   own sequence/iterator machinery once these are wired -- verified
   end-to-end via a manual `.so` build. `__call__`, `__bool__`, and
   async/context-manager/descriptor/pickle dunders are out of scope
   entirely (see TODO.md) -- Q4 is now fully landed.
5. **Enums + constants.** Module attributes; `IntEnum` for int-backed enums.
6. **Containers (by-copy, declared divergence).** `list`/`dict`/`set`/
   `tuple` <-> PyList/PyDict/... with the no-alias divergence documented.
7. **(Later) `nogil` / `with gil`.** Add capability *removal* + escape
   check + diagnostics; parallelism. Purely additive over phase 1.
8. **(Later) Embedding, callbacks/opaque PyRef, async <-> asyncio** behind
   the reserved hooks.
