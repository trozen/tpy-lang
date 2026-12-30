# Architecture

Cross-cutting design notes for the tpyc compiler. Feature-specific
design docs live alongside this one (e.g. `ENUM_DESIGN.md`,
`MATCH_CASE_DESIGN.md`); see `README.md` / `CLAUDE.md` for the tool-
level and usage overview.

## Compilation pipeline

```
parse              -> AST with TypeRefNodes              [parse/]
collect DTOs       -> workspace-wide AST snapshot        [compiler.py]
canonicalize       -> import table -> defining modules   [compiler.py]
resolve            -> TypeRefNodes -> TpyType            [parse/resolve_refs.py]
finalize decls     -> records / sigs / globals (per mod) [sema/, sub-phases 1-3]
close component    -> macro expansion, expanded facts   [sema/analyzer.py close_component]
analyze bodies     -> per-function/method body sema      [sema/, sub-phases 4-5]
lower              -> LoweredModule per module           [codegen_cpp/generator.py lower_module, thir/lower/]
MIR                -> verdicts + warnings (build, tests) [mir/, Compiler.emit_program]
print              -> C++ .hpp / .cpp per module         [codegen_cpp/generator.py print_module]
```

`Compiler.emit_program` runs the last three for a whole program: every module
is lowered -- every body kind, under that module's own `RenderEnv` (the
tables its C++ names types by, a value per module: `decl`, and `body` with
the module's own plain union aliases, which spell by name after the header
declares them) -- into a sealed `LoweredModule` (`thir/module.py`); MIR runs
where the caller asks (the build, the test harness) and its warnings wait
for printing to succeed; then each module prints on a fresh generator from
its `AnalyzedModule` (lowered module plus verdicts), reading only what
lowering stored: a missing frame, leaf body, constant or default is an
internal error, never a lowering at print time. The printer still REFUSES
in a few places, each a located diagnostic: frame field ordering
(`frame_fields.order_frame_fields`), a structural-protocol global's type
(`FunctionGenerator._global_cpp_type`), a malformed `@cpp_template`
expansion, and the extension glue's own checks (an ext module name that
is no CPython identifier, needed for `PyInit_`; a reference-typed Optional
with a non-None default). The single-module entry
points (`generate_code*`, `generate_module_sources`) run the same phases on
one module.

A Typed High-level IR sits between sema and codegen: THIR (`tpyc/thir/`) lowers
a body to immutable IR and emits from it with no analyzer reference. It is the
SINGLE sema->codegen boundary for every body, in every module -- user code,
`lib/tpy` and the stdlib alike -- and `codegen_cpp/` is the printer/skeleton
layer around it (module driver, headers, signatures, record/protocol/enum
drivers, the printer of the resumable frames THIR publishes, type rendering). There is no second body
emitter: a body THIR cannot lower is a compile error (`ThirRejectError`), not a
reroute. The landed half of the IR direction in `docs/IR_DESIGN.md`.

Every definition-side spelling of a callable's parameters and result -- its
own signature and template head, a constructor's, an operator shim's, an
`extern "C"` declaration, a concept requirement's probe, a `@dynamic`
virtual and its Adapter overrides, a resumable frame's factory, constructor
and field and its template head and result slot -- comes from one speller,
`tpyc/thir/emit_signature.py`, keyed by position (`PARAM_POSITIONS`,
`RESULT_POSITIONS`) and reading only the declaration record (`ParamDecl`,
`thir/signature.py`); the C++ names a declaration cannot know (the module's
type renderer, concept and `@dynamic` base names) come in through one
`SignatureRender`. Defaults, a rebound parameter's incoming name and the
const a frame holds a capture at (`THIRResumableFrame.const_params`) are body
facts the printer passes in or adds around it. A frame's head keeps its own
dialect (`frame_template_parts`: `F_<p>` per `Fn`, no `requires`) over the
same `ParamDecl.deduced`. A nested def, as a closure or as a frame member,
and a lambda spell their parameters and result through the same speller
(`nested_signature_cpp`, `lambda_signature_cpp`): a closure's signature under
the naming its enclosing body was lowered in (`LoweredModule.body_namings`),
a frame member's under the naming of the declaration or definition it is
printed in.

A generator or coroutine body is two THIR publications. The FRAME
(`THIRResumableFrame`, `tpyc/thir/frame.py`) is decided by the frame builder
(`tpyc/thir/lower/frame.py`, CFG in `frame_cfg.py`) when its module is
lowered, with the shape the function is (generator or async), before any of
its leaves is lowered:
parameter capture kinds, the await-lift pre-pass, the frame
locals' placement, the loop / with / pointer-slot / try-finally holders, the
coarse CFG (blocks split only at suspensions and their joins, each with its
region stack), the case entries, the abandonment cleanup and the frames it
embeds by value. Every position where user source renders -- a block's leaf
statement, a condition, a return, an await's operands, a loop or `with`
header expression, a finally helper's statement, a nested def -- is a
`THIRLeafSlot` of the frame, with a role that fixes its leaf's form and flush
right; the machinery fields are `THIRFrameHolder`s that leaves reference. The
builder answers name questions from its own environment (`FrameBuildEnv`),
never from a body emitter's scope. The LEAVES (`THIRResumableLeaves`) are
lowered at the frame's first leaf use: an `IdentityMap` from the frame's slots
to the lowered THIR, with the params as `THIRParam`s. `gen_async` prints the
state machine from both; its own state (case labels, redispatch, the
constructor's loop seed, field order) is printer state keyed by the frame.

`tpyc/mir/` provides an internal CFG builder, verifier and dump for scalar
leaves, borrowed/owned plain records, flat tuples, selected Optional payloads
and nonrecursive unions of scalar leaves or borrowed plain records. A scalar
leaf is a value the loan classifier (`typesys.loan_class`) proves inert at
its representation: every fixed-width int, `float`, `float32`, `bool`,
`char`, and enum values (`thir/scalar_leaves.storage_leaf`; the rules are
the B1 contract in `MIR_ANALYSIS_PLAN.md`). An owned leaf is a value type
whose TypeDef declares `owned_leaf` (`int`, `str`, `String`, `bytes`): owned
storage at rest and a readonly borrow at a `const T&` / view parameter,
modeled as a record with an opaque interior (`thir/scalar_leaves.owned_leaf`;
the B2 contract there).
THIR carries immutable borrowed-parameter,
alias-binding, owned-storage and direct-field facts from the existing lowering decisions.
Ordinary monomorphic instance methods also carry a borrowed receiver fact with
the finalized method readonly verdict. MIR maps THIRSelf to the first borrowed
parameter slot and reuses local alias, tuple and field-place operations; reseating
the receiver is forbidden. Bounded constructors have an explicit receiver
initialization before the CFG: every scalar-leaf field comes from a scalar
parameter or literal, then existing body operations run on that same storage.
Initialization is separate from record replacement. Constructor-call summaries
still require an empty tail; body coverage does not imply call-effect coverage.
A record with plain struct bases is the same model: a field is keyed by its
DECLARING record (`THIRFieldIdentity.owner`), a layout spans the inherited
fields in C++ construction order and lists the struct-base ancestors, and a
subclass constructor's definition composes its base's
(`MIR_ANALYSIS_PLAN.md`, inherited records).
Defaults, partial initialization, consuming/generated method variants,
properties, the lifecycle hooks (`__del__`, `__copy__`, `__move__`) and
resumables retain their separate coverage boundaries; other dunder bodies carry
the receiver fact.
MIR uses body-scoped reference holders and explicit alias transfers; scalar
global slots instead carry a qualified module/binding identity and refer to
caller-supplied shared storage. THIR carries the selected scalar global binding
and write permission; MIR does not infer either from C++ names. Same-module
scalar-leaf globals and direct module attributes are covered; from-import names,
reexports, native globals and module initialization remain uncovered.
MIR scalar field places contain dereference and qualified field projections. Distinct
holders can reference the same object, and readonly access does not imply
an immutable referent. THIR also carries selected ordinary free-function
declaration identities and semantic signatures at calls and definitions;
these do not supply call effects or admit general MIR calls. Registration
retains a unique ordinary declaration for signature/identity checks; overloads,
redefinitions and stale cycle signatures stay uncovered. A plain record's
ordinary instance method publishes the same fact at its definition and at each
call that statically resolves to it: the identity names the declaring record
(`THIRFunctionIdentity.owner`; a subclass receiver binds at it) and the
signature's parameter 0 is the receiver,
so MIR schedules and summarizes methods beside free functions
(`MIR_ANALYSIS_PLAN.md`, B3 contract, second half). The body a call runs
comes from `Compiler.callable_body(owner, name, accessor)`, which selects by
role (method, property getter `fget`, setter `fset`; `typesys.accessor_role`)
and collapses an `@auto_readonly` clone pair -- linked where sema makes it,
`TpyFunction.clone_of` on the mutable clone -- to its const clone;
`single_method_body` keeps its one-body-or-None rule for sema's with-exit
check. One builder, `thir/lower/callables.method_callee`, resolves every role
from that body, its declared parameters passing as the body's own
`THIRParam.passing` reads them (`ParamDecl`, `thir/signature.py`). A getter or
`@auto_readonly` def is one callable whose receiver passes `const_ref` and
whose borrowed result follows the receiver's access at the call
(`THIRCallableSignature.result_follows_receiver`); the call records the
access its receiver is emitted at (`THIRMethodCall.receiver_access`), its
mutable clone publishes the same callee as an access twin, and MIR requires
the two clones to summarize alike. The codegen pass checks a module's
definitions together (`thir/validate.validate_definitions`). Structural module keys
remain independent of rendered C++ namespaces. Selected lambdas and nested defs
also carry complete capture inventories, distinguishing scalar binding references,
scalar snapshots, borrowed record referents and receiver aliases. Closure occurrence
and capture-slot identities are scoped to the enclosing body; source bindings retain
their parameter/local/receiver category. Unsupported inventory is distinct from a
proven empty one. Capture metadata grants no MIR execution or lifetime coverage.
The verifier checks access and definite assignment,
including initialized bases for field stores, but proves no lifetimes. Owned
record slots have explicit construct/copy/move/borrow operations, and a
resolved call handing over an `Own[R]` result (`MIRCall`) initializes or
replaces one as a construct does; a body returning `Own[R]` moves its own
record storage out (`MIR_ANALYSIS_PLAN.md`, owned record results). Supported
pointer-form Optional locals use the same slots: construction borrows distinct
record storage into a nullable holder, OWN replacement redirects that holder,
IN_PLACE replaces its present referent and None clears only the holder. THIR
records payload ownership at the constructor-backed declaration producer;
MIR consumes the effective replacement verdict and retains presence checks.
Their layouts contain only scalar-leaf fields and have no custom special members.
`MIRDefinitions` indexes and checks the emitted `THIRConstructor` and
`THIRInheritedConstructor` artifacts as record certificates -- layout, special
members, copy/move facts, member and container-element certificates -- and the
constructor a construction calls, without reaching back into sema; it holds no
initializers. A constructor is an ordinary body building and returning its
record, and `R(...)` an ordinary call of its summary (docs/MIR_ANALYSIS_PLAN.md
"Constructors are ordinary bodies"). Each replacement site has distinct
storage, an owned sum slot built empty at the body level; repeated execution
refills that site's sum. IN_PLACE replacements preserve referent identity.
Positive MIR record-write facts distinguish initial construction from in-place
replacement. Verified scalar-field record construction, copy and move can
fill owned sum slots and write IN_PLACE referents in CFG cycles. Fresh scoped
backing uses region initialization; body initialization in a cycle remains
uncovered. Source eligibility and retained aliases are checked independently.
The debug dump exposes write events and possible retained-object conflicts,
using incoming referents and post-write liveness. It exempts the deliberately
rebound holder but retains other aliases, including aggregate payloads.
External origins may alias. These results make no physical lifetime-end or
general safety claim (`MIR_M3_REUSE_PLAN.md`).
Inline scalar Optional/union writes carry initialization or assignment facts
in the same typed `MIRAssign.storage_write` field. The existing selection
solver supplies feasible-point tag sets for a possible payload-end inventory.
Internal inspection combines it with incoming referents and post-write
liveness, reporting retained payload aliases separately from strict freshness
failures. Inspection rejects structural, definite-assignment and selection
errors; all existing public validators/analyses still reject stale aliases.
Same-tag scalar assignment preserves payload lifetime but does not relax that
freshness policy. Record pointer-wrapper writes do not end the pointee.
`--dump-mir` exposes these results only for already covered source bodies;
general cleanup and lifetime safety remain future work
(`MIR_M3_PAYLOAD_LIFETIME_PLAN.md`).
Tuple construction/copy snapshots scalar leaves and borrowed record identities;
reseating one tuple holder leaves copies independent. THIR carries finalized
element capture/capability layouts and normalized constant indices. Tuple field
places compose index, dereference and field selection, checked by a typed
projection walk. Empty payloads and local tuple construction from readonly record
sources are tested at the internal IR boundary because their source forms still
fail existing frontend gates. Flat tuple parameters carry explicit payload layouts, including per-element
access; wrapper constness does not imply readonly pointees. Selected standalone
record-element captures borrow the dereferenced parameter element, independently
of any later wrapper replacement. Parameter/element replacement, tuple returns,
unpacking, nested/owned elements and wrappers remain uncovered. Existing frontend
gates still exclude standalone local-tuple captures, reseated captures and
record-tuple parameter copies into later-reseated locals. An auto copy of a
declared-readonly tuple parameter carries its readonly payload and is covered.
Optional scalar leaves and nullable borrowed plain records
have explicit absent/present construction, whole-value copies, presence tests
and typed payload projections. THIR records the selected payload layout and
whole-wrapper versus extracted-name reads. Presence verification propagates
finite holder facts and boolean-test implications through CFG joins and loops;
holder writes invalidate their old implications. Presence permits payload
selection only, never a lifetime proof. Nonrecursive unions use the same finite
selection analysis for scalar-leaf alternatives or borrowed plain-record
alternatives, optionally including None. Record extraction captures the referent;
scalar extraction aliases the wrapper payload and any wrapper replacement
invalidates that alias until re-extraction. Live projections require a current
selection proof. Mixed scalar/reference unions, owned/nested/recursive wrappers,
wrapper parameter replacement, calls/results and runtime-checked extraction
remain uncovered. Borrowed nested record paths use consecutive inline field
projections after the root dereference. THIR storage-borrow facts distinguish
capturing a field subobject from copying a name holder; MIRBorrow takes a place
and captures its current storage identity. Holder reseats cannot retarget a
captured field, and readonly access propagates down the path. Scalar leaves
may be written. An inline record member is a place of its record's storage:
a whole-member write replaces that place in place, a record's verified
definition composes its member records' definitions, and a summary's
parameter path runs through one or more members, each hop checked against
the layout of the record it reads (`MIR_ANALYSIS_PLAN.md` "Nested
records"). These borrowed paths require no eligible owning constructor. Tests
feed it the exact THIR returned by `Compiler.generate_code_and_thir()`, together
with body identity and declaration kind. The `--dump-mir` debug option uses
the same emitted THIR caches, collecting constructor definitions across user
modules before lowering their bodies. It reports coverage failures explicitly
and does not write generated files. MIR does not run during normal
compilation or affect emission. Unsupported bodies return `MIRNotCovered`, which
is distinct from malformed MIR and never constitutes a safety proof. Broader
place/loan analysis remains planned in `docs/MIR_ANALYSIS_PLAN.md`.

M4.1/M4.2 add a bounded call-summary consumer to this debug path
(`MIR_CALL_SUMMARY_INTERFACE_PLAN.md`). Local evidence comes from validated
acyclic MIR with explicitly audited operations. The post-THIR workspace adapter
inventories all call dependencies and schedules leaves before callers; it does
not reuse the parameter-flow-filtered mutation graph. Pending, opaque and
known-empty remain distinct. Known reader-only, normal-returning scalar-result
calls become `MIRCall` operations, with argument liveness and unknown result
values. Each body retains its immutable summary entries for standalone
validation and analysis. Recursion and general effects/exits remain outside
this slice. No summary feeds back into production
sema, and no new checker authority is introduced.

M4.3/M4.4 add typed parameter-relative scalar-field may-writes and void setters
(`MIR_CALL_EFFECTS_PLAN.md`). Existing dependency facts resolve writes through
aliases at their program points; call-site inspection and forwarding summaries
share that substitution. `MIRCallStmt` represents void calls without a result
slot. Their arguments stay live, while scalar-field writes preserve holder
dependencies and sum selections. Eager operand order and named-argument
materialization retain conservative effect-aware gates. Layouts and mutable
access are checked before these richer summaries can be consumed.

M4.5 adds whole-parameter borrowed-record return evidence
(`MIR_BORROWED_RETURN_PLAN.md`). The resolved THIR signature retains emitted
result access (a follows-receiver signature publishes its definition's;
MIR derives each call's from the receiver it binds); MIR carries that
fact into standalone return validation.
Leaf summaries collect origins from pre-return dependency states, preserving
alias joins independently of read/write effects. M4.6 substitutes those origins
through actual holders during dependency transfer, before overwriting any
destination. Returned holders feed the existing storage and retention analyses;
forwarding reuses those dependency states. Unsupported origins never certify
an empty result dependency set.

Covered MIR means a complete representable body, not a lifetime-safety
certificate. Workspace analysis and `--dump-mir` can report coverage while
separate storage evidence reports a conflict. Owned record storage is private
to the body and publishes nothing in its summary when the body returns or
hands it over with no borrow of it live at that transfer, or keeps it to its
end and uses it only through its own holders, field accesses, copies and loans
at borrowing passings (`mir/summaries._private_records`).

Verified readonly constructor arguments of an existing borrowed-call
declaration feed the returned-origin substitution through their named holders;
borrowed-expression MIR lowering shares the scalar path's initialization
anchors and evaluation-order proof, and the caller's local backing is its
private storage (`MIR_BORROWED_ARGUMENT_STORAGE_PLAN.md`). `PTR_ADDR` pointer
declarations and reseats share the declaration flush contract in the emitter,
validator and temporary planner; lowering grants them no temporary arguments.
The flush contract describes well-formed emission of THIR, independently of
source admission and the separate lifetime proof.

Every lowered function, constructor and module-init body publishes
`THIRStorageFacts` (`thir/storage_facts.py`) beside its optional temporary plan
(`MIR_STORAGE_ORIGIN_DESIGN.md`). Each backing names one materialized storage
producer by THIR identity: a `THIRArgTemp` or `THIRSlotEmplace` linked to its
plan placement, or an inline full-expression constructor with its enclosing
full expression. The shared plan preserves separate anonymous argument and
named select declaration channels: while-head select slots remain in the
parent scope even when argument temporaries occupy a rewritten iteration.
Select initialization stays at its conditional operand. Missing placement carries an explicit
uncovered reason; full-expression backing needs no temporary-plan placement.
`storage_facts is None` means unpublished.
Supported plain-record local bindings and reseats record obligations even
when their values are names or field paths. Eligible free-function borrowed
returns use the selected callable's borrowed-result contract. Previously
recorded unsupported sinks remain in the inventory. The facts carry no
admission authority; consumers validate them by recomputation against the
exact body, plan and selected return contract, like `validate_plan`.

`mir/storage_adapter.py` binds these facts to internal lifetime evidence.
`MIRStorageRequest` captures the exact THIR function or constructor, plan,
definitions and summary snapshot. The ordinary MIR builder exposes the
backing places as it allocates them and maps each borrowed sink to its final
holder write or return terminator; no second lowering or name-based matching
is involved. `certify_thir_storage` validates the inventory and composes
`mir/storage_evidence.py` over those operations and actual roots, retaining
both THIR and MIR identity. Operation evidence retains the exact demanded
points and explicit backing roots, resolving dead destinations too. It adds
reached local storage to the whole-body checks; parameter-only operations
need neither new backing nor a temporary plan. Storage-only evidence retains
its separate nonempty-root contract. Scope ends, replacement, payload ends and explicit returned origins
must all be supported and free of conflicts. Unknown origins withhold
certification. Covered inline
constructor temporaries map to their actual MIR roots and use the existing
full-expression lifetime; this correspondence needs no named-argument plan.
Mixed plain-record ternaries hold the fresh arm in an owned sum slot (a
by-value `std::optional<T>`), initialized empty at declaration and filled at
the exact selected operand from a record its full expression built
(`MIR_ANALYSIS_PLAN.md` "Owned sum slots").
They share the existing borrowed-expression CFG and lifetime evidence, with
hook-free movable scalar-leaf-field constructors and stable scalar operands.
Readonly holders retain readonly access to mutable backing. This consumer
allows one emplacement per declaration activation, including fresh loop-body
activations; repeated while-head emplacement and record and/or remain
uncovered. The known plain branch-local alias escape is an internal Conflict
with no gaps. Internal tuple/Optional/union witnesses retain the actual select
root; source wrapper sinks remain unplanned (`MIR_SELECT_STORAGE_PLAN.md`).
Bodies with neither backing nor obligations are distinguished from missing
facts and unknown-origin obligations; none receives an empty proof. Unmapped
or pruned obligations stay uncovered. Production emission does not call
this API. Its gate and compatibility policy remain a separate future decision.

Named scalar-field record arguments additionally share a prepared THIR storage
plan with C++ emission (`MIR_NAMED_ARGUMENT_STORAGE_PLAN.md`). The shared queue
retains declaration scopes and ordered eager/lazy initialization anchors;
emission verifies its actual events against those identities. MIR consumes
that plan for pure constructors at known readonly reader calls, including
synthetic elif scopes and fresh while-condition activations. An outer-region
backedge bridge ends one activation before the next begins. Ordinary range
and native loops also map planned body/else scopes to existing MIR regions;
range counter scope remains the body's parent, while native iterator storage
keeps its outer residence (`MIR_FOR_ARGUMENT_STORAGE_PLAN.md`). An argument
temporary under a lazy operand is an owned sum slot, its fill read from
presence's selection like any other sum's. Unknown producers leave the body
unplanned; no C++ names, strings or emission logs supply MIR storage facts.

`mir/liveness.py` computes backward may-liveness over validated MIR with a
predecessor worklist. Its immutable result includes block entry/exit sets,
statement boundaries (index equal to statement count denotes the terminator),
and constructor initialization entry uses. A projected store reads its address
root; a live scalar payload alias also keeps its wrapper live. The debug dump
prints these sets. Production AST last-use and provenance decisions are
unchanged.

`mir/dependencies.py` propagates possible referents per reference-bearing
holder leaf, then selects live dependencies using those liveness sets. Copies
capture referents independently of later source reseats. Origins are local
backing IDs or symbolic external inputs with inline field paths; external
origins may alias. Explicit BODY/CALLER duration facts describe backing roots.
Missing duration or recursive inline paths produce an uncovered result. The
debug dump exposes this inventory, without storage-release or safety authority.

Tuple local bindings register their borrowed payloads with the existing sema
`BorrowTracker`, including its statement records consumed by alias-rebind
analysis. Declaration/reassignment capture modes distinguish borrowed elements
from last-use owned captures; walrus literals retain their target borrow form.
Tuple-returning calls use the existing return-borrow contracts. Consequently a
record replacement preserves storage retained by a tuple, while copying scalar
tuple members does not create loans. This is production sema behavior and does
not depend on MIR coverage.

The sema half runs one import component (Tarjan SCC,
`Compiler.compile_components`) at a time in dependency order -- each
component behaves as its own layer. A module outside a cycle is a
one-module component. Each member finalizes its declarations
(`bind_imports`, `register_records_and_protocols`, `register_signatures`);
then `close_component` runs four steps, each for every member before the
next: the settled declarations (an import cycle's field, parameter and
overload-copy defaults, a stage at a time over every member; the declared
type-argument bounds), the eager macro expansion (`expand_bodies`:
the module-level call macros and builder trace, then one worklist of
function macros, call macros and builder traces over every written or
emitted definition, then the suspension desugar and the seal that spells
the module's generated names; a module `Final` / class constant's macro
call expands where the constant step types it), the facts decided on the expanded tree
(`publish_body_facts`, ending at the `expanded` seal: C++ member order,
`__enter__` self-borrow, cleanup-method checks, the rebound globals) and the
module-level statements. A component closes only once every component it
imports is fully analyzed (the
implicit-stdlib front declares and closes its components in order, then
analyzes their bodies). `analyze_component_bodies` then drives the body
phases over the component: every member's bodies are
analyzed before any of the component's post-body
settles -- generic yield slots, deferred escapes, one frame-close
fixpoint -- and before its Phase 2 runs once over the union of the
members' functions; only then does each member publish the inferred
const-ness onto its AST. A phase-counter assertion enforces the
ordering per analyzer. Inside `register_signatures`, right after the
annotated globals are registered and before parameter defaults resolve
and the component closes, the **constants step**
(`_analyze_constants`) types every constant from its declaration: the
module's `Final` globals in source order, then each class's constants
(`Final` / `ClassVar`), a base's before its subclasses'. A constant's
initializer reads only literals and earlier constants, so its type depends
on declarations alone. That is decided at name resolution: a module
`Final` or class-constant binding carries its declaration
(`NameBinding.constant`, a `ConstantDecl`: kind, location, whether it is
computed at program start), and while an initializer is analyzed
`SemanticContext.constant_reads` admits a read only of a constant of a
kind it allows declared before it (`check_constant_read`, call-macro
arguments included; a member read is refused), and a head name or a
module `Final` it reads must be the binding in force where the constant
runs, by the module's source-order bindings (`check_head_binding` over
`run_bindings.ModuleBindings` as written, `written_bindings`; a head some function rebinds through
`global` is refused once the close has decided the rebound globals over
the expanded bodies, `check_constant_heads_not_rebound`); a bare `Final` / `ClassVar` (`Final[_]`) is a
`TypeHole` the step fills from the value (`TypeOps.fill_type_holes`, the
binder a call's `f[_](v)` uses) before anything reads the declaration.
Field defaults that read a class constant are checked once the step is
done. No set records which bodies are still to come:
a callee's borrow fact is pending while it is unset and sema analyzes
a body for it (`typesys.return_borrow_fact_pending`: the def the
FunctionInfo was registered from -- a `typing.overload` stub's is its
copy of the implementation), judged by the same `typesys.analyzes_body` the body passes skip
by. That covers a later body of the component and, while module
statements run (when the component closes, before its bodies), any
function of the module or its import component. A pending call answers with its
callee's contract, each source flagged assumed. The ModuleInfo
`registry.modules` dict is shared across all analyzers in a single
compilation; per-module short-name bindings (records / functions /
protocols / enums / type aliases) stay per-analyzer.

That loop runs once per import-ordered **layer** (`Compiler._analyze_layer`).
`Compiler.compile()` is `prepare()` + `finish()`: `prepare(root_groups)`
analyzes the implicit stdlib as the first layer, then the closure of each root
group as one more layer, each holding the modules no earlier layer reached;
`finish(entry)` discovers the program, analyzes the remaining modules as the
last layer and runs `_finalize_workspace` once. Within a layer the import
components are ordered by their imports and otherwise in the order module
discovery finished them, CPython's load order (`Compiler._order_components`,
docs/MACRO_DESIGN.md "Macro-module state"). The compile order is the
concatenation of the per-layer orders (each layer puts its own implicit-stdlib
modules first, together with the modules they import, so the order stays
topological and can differ between splits), a layer is closed under
imports (an import cycle spanning layers asserts), and each module registers its
own `ModuleInfo` at the end of its declaration pass. The invariant: a program's
diagnostics and C++ do not depend on how its modules are split into
import-ordered layers; `_finalize_workspace` runs once, after the last layer
(`tpyc/test_layered_analysis.py`). One exception: the CPython load order
macro-module state follows holds within one layer only, so state a module in a
later layer writes -- even one inside the reader's import closure -- may be
unordered across layers, and a split may change what a macro reads
(docs/MACRO_DESIGN.md "Macro-module state"). Another: a package attribute an
earlier layer's module reads is what that layer's own imports left it, so a
submodule only a later layer loads over it is not seen (no caller prepares a
layer of program modules; the stdlib has no such package). The test harness relies on it to analyze the
stdlib once per worker and fork a prepared compiler per case (`tests/README.md`
"Forked compiles"): `finish(entry, reuse=True)` re-points a prepared compiler at
another program and raises `LayerReuseRefused` when the entry point is named
like a prepared module, when a resolution the prepared layers made -- a module
name, hit or miss, or a macro probe miss -- comes out differently from the
program's directory (`modules.resolver.resolution_drift`, the replay the build
cache also runs), or when the program changes a prepared module's C++
namespace. Any later layer, reused or not, refuses a prepared module that has
since gained a package initializer, which CPython would run first
(`Compiler._check_late_packages`). A layer
still writes into earlier layers' state (the builtin reindex, the
workspace-wide passes, importers re-registering their dependencies); a per-file
analysis cache needs those writes gone first (TODO.md).

A second invariant holds for codegen: a module's generated C++ is a function of
the module, its own import closure and the codegen options, never of the other
modules the program compiles. The closure is `Compiler.module_import_closure`:
the module, the implicit roots (`typing`, `tpy`, `builtins`) and, transitively,
each one's imports, reached modules, macro deps and parent packages.
`_run_codegen` hands codegen that set as the modules it may consult
(`ctx.all_user_modules`, `ctx.implicit_stdlib_modules`), so the implicit
`tpy.*` includes, the cross-module short-name registrations and the imported
recursive-union aliases come from it, and `_inl_modules_for` filters it.
`tpyc/test_compiler.py` pins it (programs sharing library modules emit them
byte-identically), and the forked test compiles rely on it to write a
template's library C++ generated once (`tests/README.md` "Forked compiles").
One workspace-wide input remains: the include-path collision rename
(`Compiler._build_include_path_map`) looks at every module the program
compiles, so a module's include path, and with it the C++ that includes it,
can depend on another module of the program (a module declaring
`"cpp_namespace": "tpystd::typing::_typing"` moves `tpy._typing`'s header); the
forked reuse guards it by comparing the template modules' include paths.
What still leaks across modules by short name is filed: an imported
module's recursive alias, or a native record of the closure, sharing its
short name with the importer's own alias takes it over (BUGS.md), and the
compiler-wide maps keyed by bare name (`union_display_names`,
`protocol_modules`, `return_exception_names`; TODO.md "Per-file analysis
cache").

Cyclic imports between user modules are detected via Tarjan SCC over
the import graph. Cycle members must be import + declaration only at
top level (no executable statements); package `__init__.py` and
native-module re-export facades may participate as of the
per-module attribute table refactor. All `from b import X` shapes
(record, function, protocol, enum, plus re-exports through cycle
peers) work: skeletal `RecordInfo` / `FunctionInfo` / `ProtocolInfo`
are minted from parsed ASTs before any module's full sema runs (so
peer `bind_imports` finds stable references), and the registration
paths adopt the skeletons via in-place mutation so peer registries
that captured a reference see the freshly-finalized fields.
Protocols also pre-attach a `TypeDef.protocol` entry under the
canonical qname so the parser-level type resolver detects cycle-peer
protocol references as `is_protocol=True` even before the defining
module's `register_protocol` runs. A second pre-pop pass
(`_pre_populate_reexport_bindings`) fixpoint-resolves cycle re-export
bindings on the per-module attribute table so a cycle peer's
`bind_imports` finds names re-exported from another peer (whose own
`bind_imports` may not have run yet). Variable re-export *from* a cycle
peer is a remaining gap (BUGS.md). Type alias declarations are published
into their modules' TYPE_ALIAS attribute cells (`alias_step.publish_aliases`)
before this pass. A bare alias name in a body reads the module's cell
(`SemanticContext.bound_alias`). In an annotation the module's own alias
answers for a bare name nothing imports; an import or a dotted path reads the alias
its source module declares (`Compiler.own_alias_decl`), so an alias is
imported only from its declaring module, as before the binder
(BUGS.md#alias-reexport-not-found); a star import still binds one.
A cycle member's parameter defaults are resolved after the last member
is finalized (`TypeRegistrar.resolve_defaults`), and a default reading a
peer's storage has no C++ spelling in the member's header, which sees
the peer only through its forward declarations, so it is filled at
each call (`Compiler.cycle_peer_defaults`).

TPy pre-registers every name of every cycle member, so a cycle member
can read a peer that CPython would still have partially initialized.
`tpyc/import_order.py` is one interpreter of CPython's import run,
set up by `Compiler._start_import_order` before the program layer is
analyzed and run at its first `drain`, once every read is known. (Module
discovery is an earlier run of the same interpreter, `ImportRun`, over the
statements as written: "Package attributes and submodules" below.) It
runs each program module's top-level statements as CPython does
(`TpyModule.run_statements`, recorded by the parser's one walk over
`tree.body`: a span per statement and the node the parser built for
it -- an `ImportRecord`, a definition, an `__all__` update, the
statement's `TpyStmt`s): from the entry module, depth first, dotted
parents first, a module already started returning at once. It keeps
each module's namespace over time (a name bound at a step, a compound
statement's names taken as bound from its step, a submodule bound on
its package when it finishes, a bare declaration binding nothing) and
the frame each module is suspended at. Imports are its own: a
from-import loads the whole from-list, then binds it, and takes a
started submodule not yet bound on its package from the modules being
imported; a star import reads the source's `__all__` as it stands at
the step (a package's listed submodules are imported first), and one
run while that `__all__` is not a literal is not judged: TPy's star
names are bound, with no warning. Library
and plugin modules are opaque: complete at their first import, with
TPy's surface as their namespace. The read sites that already resolve
a peer read queue it on the module's `ReaderView` with its location
and evaluation kind: `TypeResolver` for a dotted type path (eager for a
base, annotation unless `from __future__ import annotations`, lazy for
a quoted ref, a `type` alias value or a bound), and sema's default and
macro-decorator resolution. A read is judged at the reader's own step,
the run statement whose span holds it, and fails only when the module
it misses the name in (or the submodule it needs) has started and not
finished. `Compiler._warn_import_order` hands each failure to its
module's analyzer as a warning; the remedy is checked against what the
other cycle members read at import (reordering the entry module's
imports is offered only where it provably helps). A star import binds
the same names whatever the import order (`Compiler._complete_chains`);
one whose names CPython's copy lacks, where TPy's final binding of a
name in the reader is the one that star brings, is warned.

**Package attributes and submodules.** What a package's name means beside a
submodule of that name is read off one record, `module_run.ModuleRun`: per
module and name, the ordered binding events of the program's imports -- a
statement's binding, one that may not run, a submodule bound on its package
when it finishes, a `del`. `ImportRun` (`Compiler.import_run`) writes it while
modules are discovered: each import loads its modules through
`ModuleRun.load`, so what a from-list item takes, and whether it loads a
submodule at all, follows from the events so far. Every reader asks through
`Compiler.module_attribute` (a dotted path: `module_path`) or, for the
module's own bare names, `OuterNames.lookup`, which puts a submodule bound last
over the statements. `Compiler.settle_read` / `settle_name` / `_settle_import`
refuse a read that may run before the last binding (`_settle`, one text); a form
the parser chose from a name is logged (`ParseRead.module`) and checked once the
run is complete. A function that writes the name through `global`
(`prescan.global_names_in`) may do so at any time from its `def` on. A module's C++
namespace is its Python path or its own setting, never renamed. Where C++ has a
namespace of a name the package only imports, the package's header declares no
alias of it (`Compiler.cpp_namespaces`); a function, class, enum or variable the
package itself defines is refused (`_check_submodule_clashes`).

A native module (`"mod": "native"`) generates no header (at most a .cpp
holding its init), so it is never a C++ cycle peer: the C++ cycle is an import SCC's regular members, and
only when at least two remain (or one imports itself). A regular module
whose only cycle peers are native is compiled like any other module.
The executable-statement gate still covers the whole import SCC; a
native member passes it because sema keeps a native module
declaration-only.

The C++ back-end emits `<mod>_fwd.hpp` per C++ cycle peer with
forward declarations of the module's records / enums / `@dynamic`
protocol bases; cycle peers `#include` the fwd header in their
`.hpp` and the full header in their `.cpp`. Non-template method
bodies on C++ cycle peers emit out-of-line in `.cpp` so a small body's
inline-in-header optimization doesn't reach into a peer's complete
type from the .hpp; a template member's body (a generic class's
method, a member template) stays in the `.hpp`, as every template
does. A small non-template generator's `__next__` (at
most 40 rendered lines) is the one body that still emits `inline`, in
`<mod>_inl.hpp` -- a file nothing includes from a header, only from a
`.cpp` whose headers are all complete (see docs/ASYNC_DESIGN.md "Body
placement", which also covers where a generator expression's frame
goes).

A completeness-graph reject gate, the per-component
`_check_component_completeness` run in `_close_and_check`, runs
after decl finalization and before body sema. For every C++ cycle (above) it
walks each member's record fields and parents and rejects
positions that would require a peer's *complete* type (concrete
inheritance, by-value record fields, by-value containers, value-
variant unions, static-protocol template constraints). The
diagnostic names the offending field/parent + the import cycle's
members (native ones included) and
points the user at `Ptr[T]` as the workaround.

A body's analysis facts (the Phase 1 mutation and return-borrow sets,
frame materials, the receiver write fact) live on the
`FunctionInfo` registered from that body, which names it in
`FunctionInfo.body`: each `@dispatch` variant (a `typing.overload`
stub's copy of the implementation among them), each clone of an
`@auto_readonly` / `auto_own` pair and each property accessor has its own.
Writers and readers find it with `typesys.body_function_info` /
`body_method_info` by identity, never by the callable's name.

Phase 2 mutation propagation runs once per import component:
`_propagate_mutation_facts` collects FunctionInfos from every member's
own registry (a genexpr's function is registered only there) and from
every ModuleInfo in the shared `registry.modules` dict (deduplicated
by `id()`), so cross-module mutating calls propagate facts uniformly
through the workspace call graph instead of getting conservative
defaults at module boundaries, and a call into a cycle peer reads the
peer's body facts. The edges are seeded during body sema
(`_record_mutation_call_edges`), so a callee's facts may be at
different maturity: `infer_method_const` has already run for an
earlier component's methods but not for this component's own, cycle
peers included. The facts live on the ROOT FunctionInfo: a call site's
view of it (a substituted generic, a filled-in `cpp_template`, a
synthetic constructor -- `canonical_fi` set) holds none of its own and
reads the root's, so a fact a body or Phase 2 settles later reaches
every view. An edge gate must never read `receiver_unwritten` -- a
RECEIVER fact that also arrives late (the write fact `infer_method_const`
sets; acceptance reads `declared_readonly`, and the C++ `const`
`emits_const` follows the declaration) -- as "the callee mutates nothing"; a
callee answers "writes no argument" by declaration (`@readonly` /
`@pure`) only when it has no analyzed facts at all
(`typesys.declares_no_writes`: a `native` / builtin stub, a protocol
method's signature). A callee with neither facts nor such a
declaration is conservatively taken to mutate every argument it is
handed, with one exemption: a slot bound through a call that LENDS the
caller's storage (`MutationCallEdge.lent` -- a combinator result, a
handle into it) propagates only the callee's element mutation
(`elem_mutated_params`), and a body-less callee has no body to write
through an element with, so `next(it)` over `it = zip(xs, ys)` leaves
`xs` and `ys` const.

A loop or comprehension element passed to a callee (or called a method
on) is an argument like any other: the edge recorder climbs it
(`SemanticContext.write_reach`) through the loop bindings it passes to
what they iterate. A parameter reached that way is mapped with an ELEMENT
step (`MutationCallEdge.elem_step`): whatever the callee writes through
the slot is a write of the parameter's elements. The bindings themselves
ride the edge in a parallel map (`MutationCallEdge.bindings`), outside
`param_map`, and are no fixpoint input: nothing propagates out of a
binding. Every binding's constness is decided once per component, after
propagation, the vararg readonly flip and the `@auto_readonly` facts
(`mutation_propagation.resolve_loop_bindings`): a binding binds const
unless the body writes through it (`mark_binding_written`) or an edge's
callee writes through a slot it reaches -- the same per-slot rule
`fold_edge` reads for parameters (`slot_writes`). So the verdict does not
depend on whether the writer was analyzed before the loop. A nested def's
write deferred to a callee replays onto the enclosing function as an edge
(`NestedMutationMark.callee`).

A write through a STRUCTURAL PROTOCOL parameter has its own lattice. A
parameter the body writes only through its protocol -- iterating it
(`MarkRequest.protocol_only`), calling one of the protocol's members on it
(`MutationCallEdge.protocol_receiver`), forwarding it, or a whole alias of
it (`SemanticContext.protocol_alias_param`), to a slot the callee writes
only that way and whose protocol it statically conforms to
(`MutationCallEdge.forward_slots`) -- is in
`protocol_only_mutated_params`, a subset of `mutated_params` seeded from
`direct_protocol_only_mutated_params`; `_Facts` folds "written" and
"written directly" as two monotone sets and stores the difference. For
such a callee slot an edge carries the call's record of what it writes
through each slot (`CallArgWrites`, built once where the call is
committed and read by every edge of the call and a nested def's replay),
whose twin members are the members of the argument's twin type
(`protocol_twin_slot`, else the argument's own type) the protocol's
methods resolve to (`CallArgWrites.twin_members`, from
`ProtocolChecker.protocol_members_on`, which reads the conformance
walk's requirements and takes every non-consuming same-name overload,
since C++ re-resolves the call inside the protocol's template), and the
slot writes the argument iff one of them needs a mutable receiver
(`receiver_must_be_mutable`), re-read every pass. Those members are
fixpoint dependencies like the callee: they join the component's Kahn
adjacency and its cycle iteration. Readers of a callee's own verdict
(`param_written`, the argument's form) keep the union.

A write through an alias of a member path (`q = p.cell; bump(q)`) reaches
the owner only when a write through that member writes the owner's own
storage: not past a handle field (`Ptr`, a view), a fresh or readonly
getter. That fact (`call_lends.member_holds_root`, from declarations
alone, so analysis order cannot change it) is decided where the loan is
taken, from the root's narrowed type there, and carried per loan and per
loop source as `LoanInfo.holds_root` (joined by OR across loans that may
be live, composed by AND along a chain). Its one reader is
`storage_climb`'s member arm on a write climb; a borrow or returned
reference climb ignores it and crosses every member but a handle field.

C++ `const` on a parameter or receiver follows the declaration only
(`typesys.declared_param`, published per parameter as `ParamDecl.const`
by `thir/signature.py` and read at every call site through
`thir/param_contract.param_const`; `emits_const`); the body never
decides it.
What the body decides is the write fact sema's effect questions read: the
finalized `mutated_params`, and for a method the receiver fact
`receiver_unwritten` (`mutation_propagation.infer_method_const`), which
follows the body's final `self_mutated` for every method its declaration does
not decide (`receiver_follows_body`: not a consuming, withheld or
`@auto_readonly` mutable-clone method), read off the root so a call site's
view answers as its root. The C++ const gates (constructors, in-place
operators, accessors, a return lending `self`'s storage) are
`const_inferable`'s alone, the question a `ValueType`'s inferred const
members ask. A readonly return marks no write on the root it borrows
(`SemanticContext.escape_marks`), and a parameter the body writes stays
written even when it is also returned. A method whose mutable return borrows
a parameter keeps that parameter in the mutated set. A DECLARED borrow (`result=` "borrow" / "element") is a mutable use
instead: a call whose result is a mutable reference into its operands marks
every lending operand mutated at the call
(`CallAnalyzer._mark_borrow_result_operands_written`), as an argument at an
open-`T` parameter of a user generic is, climbing an iterator to what it
walks; a read-only result (a readonly operand or container) marks nothing,
nor does a call whose C++ result is a copy. Precise const (operands const
until written through) needs whole-function analysis, not per-reader arms.

Result-representation readers share `typesys.classify_result_representation`.
An explicit position selects synchronous call classification, async payload
classification or the erased callable's declared return spelling. A
generator's yield slot is THIR's decision from the declared element alone
(`thir/lower/context.py:yield_result_representation`: `RESULT_TUPLE` for a
tuple in its result form, `YIELD_BORROW` for a reference element in
`val_or_ref<T>`, `YIELD_TRAIT` for an open `T` through `yield_slot_t<T>`,
`STORAGE` otherwise), which both the frame skeleton's `__next__` slot and
the yield value's result slot (`yield_slot`) read. The reader
preserves each position's wrapper handling and exclusions; `value_category`
adapts its answers and `CallableType` renders the erased result. These are
representation decisions, not ownership, access-permission or provenance proofs.

A bodyless binding's result borrows are DECLARED (`result=` "borrow" / "element",
`FunctionInfo.return_borrows_from` with `element_borrows_from` for the
element-of parameters, `borrow_declared`), and whether one CALL's result
binds as a borrow is decided once, in sema (`CallAnalyzer.stamp_result_borrow`,
for free and method calls alike -- a method's receiver lends as index -1 and
rule A marks it written:
`TpyCallLike.result_form` -- BORROW, REFERENCE_VALUE (a reference into the
operands for the statement), COPY (the C++ hands back a copy) or VALUE (a
value-shaped result handed back by value, lending nothing; lowering and
codegen ask `value_category.call_hands_back_value` /
`call_value_optional` of the node instead of re-deriving it) -- and
`copy_observable`, from the allow-list
`sema.call_lends.proven_lend_roots` (the MUST call policy) -- the one root set the lending verdict, the
loans the result files and the mutable use it makes of its operands all read
-- and the element-source classification `sema.iter_loans.iter_element_source`
the `for` statement shares, keyed on the declared element cursor
`NativeMembers.cursor`, or a record whose `__iter__` hands out a borrowing
view). The emitter wraps every call whose `THIRCall.result_form` /
`THIRMethodCall.result_form` is BORROW, at one site, in
`::tpy::assert_lent(...)` -- an identity that does not build when the C++
hands back a value, so the compiler's borrow verdict and the callee's C++
cannot silently disagree. Every other form renders the bare call (over a
lending source a helper still returns the element, which a holder copies).
Readers read the stamp: `is_rvalue_source` for the C++ value
category,
`value_category.call_result_holdable` for a holder that outlives the
statement and `call_result_is_reference` for an argument a mutable
parameter binds in place (a value the callee hands back binds there
through `::tpy::as_mut_lvalue`).

Parsing is mostly syntactic: the parser emits `TypeRefNode` (see
`parse/nodes.py`) for every annotation site and a dedicated resolve
phase binds them to `TpyType`. The parser's few remaining typesys
imports (`FieldInfo`, `RecordInfo`, `TypeRegistry`, `FunctionInfo`,
`MethodSignature`, `ProtocolInfo`, `TypeParamKind`, `LiteralValue`)
are bookkeeping only; zero `TpyType` constructors or singletons.

Error classes (`SemanticError`, `Scope`, `Diagnostic`,
`DiagnosticLevel`, `TypedExpr`) live in a neutral `tpyc/diagnostics.py`
that depends only on `typesys` and `parse.nodes`. Both the resolve
phase (`parse/resolve_refs.py`, `parse/type_resolver.py`) and the
analyze phase (everything in `sema/`) raise `SemanticError` so the
CLI emits `file:line: error: msg` uniformly across resolution and
analysis errors. The `tpyc.sema` package re-exports the diagnostics
classes for backward compatibility.

What a module-level name means is one object per module,
`OuterNames` (`tpyc/outer_names.py`), held as `resolver.chain`. It
answers in Python's order: the module's own definitions and explicit
imports, then the last star import that brings the name, then
`builtins`. The own layer is the module's binding rows
(`run_bindings.ModuleBindings`; until the module is parsed, the
parser's scan of its top-level statements), plus the names a builder,
a macro or a frontend plugin emitted. Imports and stars hold a
`Target`: the module and name, and whether it is known to be a class,
enum or protocol, a `type` alias, or a value.

`Compiler._complete_chains` completes the chains of an import
component before any annotation, alias body or sema pass reads them:
star names spread between its modules by a worklist
(`spread_star_names`), so a star of a star answers in a cycle too, and
each target is replaced by its definer (`tplib.ArrayList` ->
`tplib.array_list.ArrayList`), found by a search over the chains
(`definer_of`), the last star first. A module that a star, a
from-import or the root of `import a.b` supplies gives way there to a
binding of the module's own. An explicit import of an alias, a function or
a variable keeps the module it names, and records which of the three it is
(`TargetState`). None of this needs a dependency's sema, which is what
lets import cycles resolve, and `TypeResolver` mints a canonical
`_module_qname` on the first pass.

The parser needs a name's meaning before a user star's names are
known, to choose a node's form (`Enum` in a base list, `tuple[...]`, a
decorator). It reads through `ParseView`, which logs every such
question with the statement it was asked at;
`Compiler._check_parse_reads` asks them all again on the complete chain
and refuses a read whose answer changed. A type position logs its name
too: the statements above it and the whole module have to agree on
what it means. The brackets of a call log no such name unless a class is
called: they may hold an index, and CPython runs no function with type
arguments.

A call of a bare or subscripted name waits instead: `X[...](...)` and
`X[...].m(...)` keep their brackets both as types and as an index
(`BracketCall`, `tpyc/parse/open_calls.py`), and one step takes a form
once the chain is complete. The chain is not asked about a variable of a
function or class body (`brackets_on_own_names`, by Python's symtable):
it is indexed.

A type position takes the chain's answer and nothing else: the same
lookup refuses a name bound to a value or a module, and one nothing
binds (`TypeResolver.non_type_refusal`), so no registry is asked by
short name. `outer_name_miss` (`tpyc/parse/imports.py`) words the miss of
a name `tpy` or `typing` exports, for types and values. The builtins
layer holds the names CPython's `builtins` has, and `from m import x` is
checked against what module `m` binds (`Compiler.holds_name`).

Re-export attribution lives on the per-module attribute table
(`CompiledModule.module_attributes`): one `BindingCell` per local
name, with the binding's `defining_module` and `canonical_name`
already chain-flattened to the ultimate definer at install time
(sema's `_register_user_module_import` resolves variables via
`resolve_definer`; records/enums/functions take the ultimate from
`record_info.defining_module` / `EnumInfo.module_name` /
`func_info.originating_module`; `_pre_populate_reexport_bindings`
fixpoints cycle peers before any module's `bind_imports` runs).
Codegen, macro chain resolution and the cycle re-export pre-pop all
read this table through
`lookup_qualified` / `lookup_imported` / `resolve_definer` /
`walk_attribute_chain` helpers in `tpyc/symbol_binding.py`. The
per-kind `ModuleExports.{records, functions, enums, protocols,
variables, type_aliases}` dicts are supplementary lookup tables
keyed by name -- they share-point the underlying Info objects
(a `RecordInfo` lives once and is referenced by every re-exporting
module's `exports.records`) but do not carry attribution; the
table is where defining_module / canonical_name live.

A generic's type parameters are bindings in sema's `Namespace` chain: a
`BindingKind.TYPE_PARAM` level (its `type_params_of` is the class or
function declaration) between the scope enclosing the declaration and
the body's own level -- a method's root hangs under its class's level
and its own, a nested def's under the enclosing body's namespace and its
own level, a generator expression's frame under the levels visible where
it is written, rebuilt from their declarations, and a level of its own
for the type parameters the frame is generic over -- every one visible
there, those of the generics a nested def is written in included, so a
read in the frame reaches the same binding as one written beside it
(`SemanticContext.type_param_levels`). Every read
(`resolve_name`, calls, type heads, bounds, `global` / `nonlocal`)
decides from the binding it reaches; the declaration side (parser,
`resolve_refs`, the level builder) reads the visible type parameters
from one function, `parse.nodes.visible_type_params`.

Every dotted name of a class or enum (`m.Outer.Inner`, `pkg.sub.mod.Kind`,
`Outer.Err`) resolves through one walk over these tables,
`resolve_type_path`: each layer resolves the path's HEAD in its own scope
-- the parser's `TypeResolver` (given the tables by
`TypeResolver.attach_module_tables`) for annotations, bases and bounds,
sema's `SemanticContext.type_ref` (the scoped `Namespace`, so a local
shadows a module) for expressions, patterns, `isinstance` / `cast`,
defaults and `except` / `raise` -- and the walk follows each nested
member, keyed `"Outer.Inner"` in its defining module's table.

Only types backed by a real `TypeDef` entry (records, enums,
protocols, type-factory-backed generics) are canonicalized. Type
aliases, decorator names, and other non-nominal imports keep the
import's spelling; `Target.state` tells them apart. Blind qname minting on every
import would pollute bare `NominalType`s that the analyzer's alias
resolver uses as placeholders (it skips anything with
`_module_qname` set), silently breaking compile-time aliases like
`type float64 = float`.

## Type system

### Nominal vs. structural

Every `TpyType` falls into one of two shapes:

```
TpyType
  NominalType(qname, type_args)
    Anything with a name. Identity = (name, _module_qname, type_args).
    Covers primitives, containers, records, protocols, enums.
    All per-qname behavior sourced from TypeDef registry.

  StructuralType (abstract)
    Identity = shape of operands. No qname, no TypeDef.
      PtrType, OwnType, OptionalType, UnionType, TupleType,
      ReadonlyType, CallableType(is_template), IntLiteralType,
      FloatLiteralType, LiteralType, PendingStrType, ...
```

Use qname/category predicates (`is_list`, `is_fixed_int_type`,
`type_def_of(t).category == ...`) or explicit `NominalType.name`
comparison for nominal dispatch. `type(x) == type(y)` is only
meaningful between structural classes, because post-collapse every
container, primitive, record, and enum-class is a `NominalType` --
`type(list[int32]) == type(set[int32])` is `True` and they differ
only in `.name` / `.qualified_name()`.

### Value-form taxonomy

`TpyType.value_form()` classifies how a type behaves as a tuple element /
borrow slot (`ValueForm` in `typesys.py`): `VALUE` (copied), `OWN` (moved),
`TYPE_PARAM` (generic proxy, resolved at C++ instantiation via
`val_or_ptr_t<T>`), `PTR_OPTIONAL` (nullable `T*`), and `BORROW_REF`
(non-null `T*`). It drives the tuple borrow/storage form split --
`TupleType.has_pointer_repr_element()` and the per-element C++ renderings --
and is the sema-side anchor for the boundary conversions (element by
element, `convert.per_element`). The OWNERSHIP half of the same
taxonomy is `TupleType.is_owned_movable()` (every non-value element owned,
so the tuple is owned storage) versus `is_mixed_own()` (owned AND borrowed
elements, so it has no single form) -- `has_own_element()` alone answers
neither, and an owning slot must ask the former. Two more questions, kept
apart: whether the borrow form may differ from storage counting the open-`T`
proxy (`TupleType.has_pointer_or_proxy_element()`, read by the type-form
readers -- the THIR validator, call-result held forms, decl slot forms), and
whether a copy of the borrow form copies only pointers and bufferless
scalars (`TupleType.has_copy_free_borrow_form()`), which decides the binding
rows a tuple newly takes: an open-`T` local holding its source's form, a
concrete one bound in a block, rebound from a parameter or hoisted. Sema and
the return route keep `has_pointer_repr_element()`. See `LANGUAGE_FEATURES.md`
"Borrow Form vs Storage Form" for the user-facing semantics and
`IR_DESIGN.md` Open Questions item 9 for the planned IR-level form fact.
`Own[T] | None` is `OWN` too: `unwrap_optional_own` normalizes it (looking
through `readonly` / Send-Sync inside the Optional) and `owned_payload`
names what it owns, so it is owned exactly where `Own[T]` is; whether a
frame field of the tuple needs `frame_slot` wrapping (an OWN element held by
value, never a `std::optional`) is the separate `needs_frame_slot()`.
Unit-tested in `tpyc/test_value_form.py`.

### Expression origin

Whether an expression's value is a NEW object, a COPY a borrow-declared call
made from lent operands, SHARED storage the program holds, or an OPEN `T`
result is one function, `origin()` (`tpyc/value_category.py`), answered per
element path (`origin(e, (1,))` is element 1 of a tuple-typed value) and per
select arm. It reads types, callee signatures and the stamps sema leaves on
the node (`result_form`, `copy_observable`, `await_result_is_borrow`, the
coercion) -- never a callee body or a tracker -- so sema and THIR get the
same answer at the same node. A call's convention has ONE reader,
`classify_result_representation(SYNC_CALL)` (`typesys.py`), through
`call_returns_cpp_ref`. The consumers read origin through named readings --
`origin_new` (a copy of it copies nothing CPython would alias),
`origin_shared`, `origin_lends`, `origin_open` -- and the policies built on
top keep their own clauses: the aug-assignment hold (`result_is_fresh`), the
match-subject admission (`_subject_admission`, `thir/lower/match.py`: one
BORROW / OWNED / SNAPSHOT / REFUSE verdict per subject for its tier, from
origin and the root climb, which every tier reads) and the C++ category `is_rvalue_source`, which stays the render's
fact. A `typing.cast(T, x)` out of a non-`Any` value is its argument: every
coercion peel (`peel_coerce`, `peel_value_wrappers`, the storage climb
`storage_trace.trace`) steps over it (`past_cast`). Move permission (last-use
moves, `path_moves`) and lifetime (`place_dies`, the lend policies, MIR) are
separate facts. The MIR sections above use "origin" for a MIR place's referent,
a different notion.

### Default construction

Whether a type's C++ default construction exists and whether it runs user
code is one typesys fact, `cpp_default_init` (`CppDefaultInit`: `NONE` /
`USER_INIT` / `INERT`), computed over the storage walk `stored_parts`
(unwrap -> tuple -> a union's first alternative -> array -> a record's
fields and non-protocol bases) -- the walk the MOVE fact (`storage_move`)
steps too, each operation with its own boundary -- and memoized per record
instantiation on the `Compiler` (`default_ctor_facts`). Builtins the compiler cannot introspect declare it on
the `TypeDef` (`cpp_default_init`).

Codegen emits `X() = default;` by it, and a plain record without `__init__`
(no copy operations, no inherited `__init__`) declares it regardless -- C++
defines it as deleted when a field or base cannot default-construct, as for a
generic template; NONE is conservative -- so no plain
record is a C++ aggregate (a `std::tuple<R, ...>` default ctor probing
aggregate init of `R` would define `R`'s member destructors while a
recursive member type is incomplete); TypedDicts and enum companion structs
stay aggregates, built positionally, and so does a record with a field named
like the class, which C++ forbids once a constructor is declared -- and
sema's parent-initializer checks (single- and multi-base) and the demoted ctor-field check reject on NONE.
An open instantiation (a generic definition, or type args naming a type
parameter) answers what the template emits; a type parameter answers
INERT. The Python-level zero-argument rule (`Default` conformance, an
`__init__`-less record's `Record()`, and the constructor split-point check;
`_is_default_constructible` in `sema/protocols.py`) is a separate question:
whether TPy can build a fully initialized value from `T()` with no
arguments, which a record with a required-argument `__init__` fails although
C++ gives it `X() = default;`. The two readers differ on purpose: the
placeholder serves C++ positions, while the split point decides whether a
field `__init__` leaves unset may be default-constructed at all, and it
rejects one CPython could only build through a required-argument `__init__`
(or a union field). For an `__init__`-less record the rule differs from CPython, whose
`T()` leaves a field without a default unset.

A slot declared before its first value -- a hoist, a walrus
pre-declaration, an annotation-only decl, a match capture, an
`@error_return` bind, a frame field or pending return, a module global --
is built by that C++ default constructor. Every pre-declared position
renders its declarator through `emit_prims.placeholder_init`: `P p{};`
(value-initialized) where `typesys.placeholder_value_inits` holds -- a
`ValueType` record, reached directly or through a tuple, an array or a
union's first alternative, or a type parameter -- and the bare `T x;`
otherwise. A `ValueType` whose `__init__` can be called with no arguments
(USER_INIT) runs it there, once more than CPython; the contract asks such an
`__init__` to be free of observable side effects (LANGUAGE_FEATURES
"Placeholders run the default constructor").

### TypeDef registry

`tpyc/type_def_registry.py` holds a single `TypeDef` per qname with
all behavior (`cpp_formatter`, `is_send`/`is_sync`, `element_of`,
`subscript_borrows`, `is_value_type`, `is_indirecting`,
`boundary_marshal` (crosses the CPython `@export` boundary by copy --
queried by `is_boundary_marshallable`, replacing a C++-type-string set
that could not tell `bytes` from `bytearray`),
`is_borrowing_view` (every value is a borrow handle into storage it
does not own: `StrView`, `BytesView`, `Span`, `varargs`, `SpanIter`,
the dict views), `iter_yields_ref_tuple_proxies` (an
internal stopgap for dict_items, whose iteration yields proxy reference
tuples -- drives the resumable-frame borrow-tuple loop binding; set by the
private stub kwarg `_iter_yields_ref_tuple_proxies` and slated for removal), `needs_explicit_element_target`,
`param_kinds`, `type_factory`, the loan-model facts `loan_inert` (a
value holds no borrow and lends no storage), `owned_leaf` (a value owns an
opaque buffer a borrow can point into and holds no borrow), `owns_elements`
(a native container: it owns its type arguments' values as elements, holds
what they hold, and a borrow can point into its elements), `native_members`
(which type arguments an element-owning type or a borrowing view stores or
views as members: `NativeMembers(element, value, keyed, cursor)`, positions
among its type parameters), `copy_may_raise`
(copying it can throw a C++ exception a bare `except:` catches),
`compares_fixed_ints` (the runtime compares it with every fixed-width int),
`primitive_ops` (the primitive-operation contract: runtime operators that
may allocate, printed with no user method), `zero_value` (the value of
value-initialized storage), `param_passing` (the parameter convention,
where the default derivation from `is_value_type` does not spell it) and
`owned_from_view_explicit` (the owned buffer takes its own view form only
through an explicit constructor -- `::tpy::Bytes` from a `BytesView`, where
`std::string` assigns from a `string_view` -- so a view source reaches an
owned slot through a spelled copy; read by `thir/lower/convert.py`),
category payloads `int_traits`, `float_traits`, `enum: EnumInfo`,
`record: RecordInfo`, `protocol: ProtocolInfo`). `loan_inert`,
`owned_leaf` and `param_passing` are read through `typesys.loan_class`,
`typesys.is_owned_leaf` and `TpyType.param_passing` (`owns_elements`
through `typesys.loan_class` and `scalar_leaves.native_container_type`);
`zero_value` is read
directly (`zero_value_of`, by `mir/lower.py` and `mir/validate.py`);
`primitive_ops` and `compares_fixed_ints` through
`thir/scalar_leaves.primitive_leaf` and the `typesys.certified_primitive_*`
certificates; `copy_may_raise` by `mir/lower.py` and `mir/validate.py`. The `is_indirecting`
flag is set from `@native(..., indirecting=True)` on the stub class --
it flows parser -> `TpyRecord` -> `RecordInfo` -> `TypeDef` during
`attach_dynamic_type_def`. Cycle detection consults it to decide
whether a native wrapper type breaks recursive size cycles; structural
TPy records (with a `Ptr[T]` field) are recognized separately by
walking `RecordInfo.fields` under type-param substitution in
`tpyc/cycle_detection.py` and do not need the flag. The two borrow
facts and `owns_elements` follow the same path, from
`@native(..., borrowing_view=True)`, the internal
`_iter_yields_ref_tuple_proxies=True` and `@native(..., elements=True)` on
the stub (`_DECLARED_NATIVE_FLAGS`); no TypeDef declares `owns_elements`
statically, so the registry holds no list of containers. `native_members` is
computed once when the stub's record is registered
(`sema/registration._declared_native_members`: the type parameter the
readonly `__iter__` yields, the one `__getitem__` returns, whether that
subscript is keyed) and latched by `latch_native_members`; consumers read it
at a type's arguments through `scalar_leaves.declared_members` and
`scalar_leaves.binds_cursor`. A builtin
stub's declared facts are also latched onto its static TypeDef when the
stub is PARSED (`Compiler._pre_populate_decl_exports`), so no module's
registration order can read the unlatched default. The compiler holds no
list of view types: every borrow/lifetime consumer asks
`is_borrowing_view_type(t)`, which reads only the flag. The fact has one
render consumer too: a native template spells a `readonly[T]` argument
`const T` only when it is a borrowing view (`spells_readonly_arg_const` in
`tpyc/typesys.py`; a storage template keeps `T`). Both read the flag through
`declares_borrowing_view`. `Span`, `varargs` and `SpanIter` apply the same
rule in their `cpp_formatter` without reading it (they render before their
stub is latched), and `latch_declared_native_flags` rejects a stub for them
that does not declare the kwarg or names a different C++ template. Outside a
compilation (no stubs attached, e.g. unit tests) `is_borrowing_view_type`
answers False for every view while those formatters still spell `const T`,
which is why they remain until types render only from their stubs.
Dispatch is qname-based:

```python
type_def_of(t).subscript_borrows
type_def_of(t).category == TypeCategory.FIXED_INT
protocol_info_of(t)  # None-safe read of td.protocol
```

For string-only callers that can't synthesize a `TpyType` (parent-protocol
names in `TpyProtocol.parent_protocols`, `except`-clause exception types,
`isinstance(x, T)` second-arg TpyName, bare `protocol_name: str` params),
`TypeRegistry.scan_by_short_name(name)` resolves the name through the
current analyzer's module-local alias table. It is the only short-name
protocol lookup path; there is no parallel payload dict.

Nominal subtyping is decided through one helper: `is_subtype(info,
supertype_name)`. `ProtocolInfo` and `RecordInfo` both carry a
`transitive_supertypes: frozenset[str]` populated once during sema
registration (protocol closures over `parent_protocols`, then record
closures over `implemented_protocols` and the protocol closures already
in the registry). All record-implements-protocol and protocol-inherits-
protocol queries route through `is_subtype`; per-call filters such as
`is_dynamic` on the matching protocol or `is_native` on the record live
at the call site, not in the cache. Protocol-to-protocol conformance asks more than
membership: a protocol is its ancestor only at the type arguments its
declarations name, so the conformance arm asks `protocol_ancestor_at`
(an `Own`-only difference in the arguments goes to the member walk) and
`dyn_forward_ok` `protocol_is_ancestor_at` (exact arguments)
(`type_def_registry.py`), which read the protocol's method resolution order
(`protocol_mro`, C3 through `c3_over_parents`, the one builder records use
too) and are memoized on the compiler until a protocol registers.

Static entries (primitives, builtin generics, `tpy.Ptr` under
`TypeCategory.STRUCTURAL_WRAPPER`) are populated once at module load
via `_populate()` + `_populate_factories()`. Dynamic entries
(records, protocols, enums registered at sema time) are attached
via `attach_dynamic_type_def(qname, category, ...)` and reset
between compilations by `clear_dynamic_type_defs()`.

Conformance tests in `tpyc/test_type_def_registry.py` pin the
invariants: `PRIMITIVE_SNAPSHOT`, `ENUM_SNAPSHOT`, `FACTORY_SNAPSHOT`,
`PROTOCOL_SNAPSHOT`.

### Per-compilation state

State that belongs to one compilation lives on the `Compiler`
instance (added in `_init_shared`, read through
`get_current_compiler()`), not in module-level globals -- the
registry's dynamic slice above is the model.

A fact keyed on a specific *object* has a second requirement: **the
table must own its keys**. A side table spelled `{id(node): fact}`
keeps no reference to the node, so once the node dies CPython is free
to hand its address to the next allocation, and the table then
answers a fresh object with a dead one's fact. Two thirds of the
entries in `SemanticContext.expr_types` belong to nodes that are dead
by the end of a compilation, which is how the property-getter seam
came to read a stale type and reject a valid body in some runs.
That identity is also what lets sema change a node's KIND in place: a
`@property` read becomes its getter `TpyMethodCall` at the end of the
read analysis (`become_method_call`, `tpyc/parse/nodes.py`), and every
fact already filed against the object -- its type, its loc, its
narrowing facts -- survives because the tables are keyed on the object
and not on a copy of it.
`tpyc/identity_map.py` provides `IdentityMap` / `IdentitySet`, which
store the key beside the value; every such table on
`SemanticContext`, `SemanticAnalyzer`, `CodeGenContext`, `Compiler`
and `THIRResumableLeaves` uses them, and their `__deepcopy__` carries
keys over by identity so a snapshot is still looked up with the live
node. The same holds for what a snapshot HOLDS, not just what it is
keyed by: `FunctionTrackingState.__deepcopy__` seeds its memo with
every parse node and registry `FunctionInfo` it reaches, so a restore
never installs a clone of something a later phase compares with `is`
or stamps a fact on. That walk stops at a `TpyType`, so a node
reachable only through one (`PendingGenericInstanceType.expr`) is
still cloned. The live scope, namespaces and function node
(`LIVE_HANDLE_FIELDS`) are not copied at all, for a stronger reason
than identity lookups: the enclosing analysis goes on binding into
them after the restore. A `WeakKeyDictionary` is not available: AST nodes are
plain `@dataclass`es, so they define `__eq__` and are unhashable -- which
is why `id()` was reached for in the first place. Raw `id()` keys
remain sound only where the container is a local recursion guard or
worklist whose keyed objects are alive for the whole call, or where a
live list / the module AST co-owns them; say which in a comment when
writing one.

### Identity invariants

1. **Nominal identity is qname-based; `_module_qname` is not a
   semantic shortcut.** Every builtin singleton -- primitives (int32,
   str, bool, ...) and builtin generics (list, dict, set, Array,
   Span, ...) -- has `_module_qname` set. Never branch sema
   validation on "has `_module_qname`" to skip registry/arity checks;
   that lets bare generics like `list` (no type args, factory
   demands one) pass validation. Validity and arity for a
   `NominalType` come from looking up its qname in
   `TypeDef` / `RecordInfo` / `get_type_def(...).param_kinds`, not
   from inspecting `_module_qname`.

2. **`NominalType.__eq__` / `__hash__` include `_module_qname`
   strictly** (transitive equivalence; set/dict behavior is
   insertion-order independent). "Same class" has ONE definition,
   `typesys.same_class`: by qualified name, by short name only where
   a side is a parser placeholder without one. `same_base_type`
   (same class at the same type arguments -- the inheritance walks,
   the `record_to_ptr` coercions, a `__copy__` / in-place dunder's
   return) and `TypeRegistry.is_instance_of` (a type against a
   `RecordInfo`) are thin cases of it. Protocols are keyed the same
   way: `ProtocolInfo.qualified_name()` keys the subtype closure
   (`is_subtype`), and `TypeRegistry.protocol_for_type` is the
   protocol twin of `get_record_for_type`.

3. **Never use `type(x) == type(y)` for nominal-kind dispatch.** Use
   qname/category predicates or explicit `NominalType.name`
   comparison. Two sites in `sema/overloads.py` (`type_matches_numeric`,
   `_structural_match`) used this anti-pattern pre-Phase-D and
   silently matched `list[int32]` against `set[int32]` overloads via
   element recursion after the subclass collapse.

4. **A class, enum or protocol is identified by the module it is
   written in**, private or not (`public_module_name` in
   `module_names.py`): two private modules of a package may each
   declare an `X`. The one exception is a private stub of the
   compiler's own package, which declares the names of a public module
   (`tpy._builtins._list` -> `builtins`), so `RecordInfo` carries two
   module fields: `RecordInfo.module` is the identity (used for
   `qualified_name()` and TypeDef key); `RecordInfo.defining_module` is
   the module of the file (used by re-export lookup and codegen C++
   namespace qualification). Mixing them breaks re-export lookups.

5. **Sema `ctx.module_name` vs. codegen `module_name` differ for
   `__main__`.** Sema uses `"__main__"` for the entry point; codegen
   uses the file-based module name (e.g. `"main"`).

6. **`TpyTypeRef` flows to `TpyType` via `resolve_refs`
   (in `parse/resolve_refs.py`)** which runs early in
   `compiler._resolve_types_for_module`. Downstream passes read `TpyType`. New
   passes that read annotation fields must run after this.

7. **Pending\* types share builtin qnames** with their resolved form
   (`PendingListType.qualified_name() == "builtins.list"`), so
   `is_list` / `is_dict` / `is_set` require
   `isinstance(t, NominalType)` guards. Use `_is_concrete_cat` when
   adding new predicates for qnames that have Pending counterparts.

8. **`OptionalType(...)` may return a non-`OptionalType`** due to a
   construction-time collapse: `OptionalType(PtrType(T))` and
   `OptionalType(ReadonlyType(PtrType(T)))` are replaced by their
   inner Ptr (or `ReadonlyType(Ptr)`) directly. `Ptr[T]` is already
   nullable; the wrapper would be redundant (would lower to
   `std::optional<T*>`) and split one C++ shape into two distinct
   TPy types. Callers that act on the returned object must
   `isinstance`-check before reading `.inner`
   / `.uses_pointer_repr()`. The parser emits a warning at the
   user's spelling site (`Ptr[T] | None`, `Optional[Ptr[T]]`, etc.)
   so the redundant form doesn't drift back in.

### Analysis lifecycle

An expression is analyzed once. Its analysis is kept beside its type
(`SemanticContext.analysis_records`, rolled back by a trial like the type table), and the entry
rule (`ExpressionAnalyzer.reenter`) meets a node again without analyzing it again: a node whose
analysis does not depend on its slot hands back its record; an OPEN one -- a shape typed from its
slot (`slot_typed_kind`: a select, a container literal or comprehension, a tuple, an f-string, a
function reference, an empty factory), one whose analysis read its slot (`ctx.slot_reads`), or a
carrier of such a child along the edges `read_slot` climbs -- runs only its slot step at the new
slot, its children met through their own records, replacing what its earlier step decided (its arm
and element coercions, its literal record's analysis fields). A carrier keeps its record when no
child's completed type changed; a call whose callee inferred type arguments (`GenericCallRoute`)
infers its one winner again from its arguments' records and the slot, and so does a generic record
construction (`GenericCtorRoute`), completed through the one helper a pending instance's late
resolution takes (`CallAnalyzer.complete_construction`), and a generic method call
(`GenericMethodRoute`) -- one completion step (`ExpressionAnalyzer._complete_call`) dispatching on
the route; a comprehension's step is its element's. The route a step takes again -- a generic
call's (through the builtin overload route or not), a generic construction's record, a generic
method's resolution, a comprehension's clause element types -- is a field of the node's record
(`AnalysisRecord.route`), and it is the one fact that says a call infers its type arguments.

A slot step writes the records its committed slot owns -- ownership records (owning reads, sinks,
copies registered for settlement (`register_copy`), consumed `Own` parameters), coercion nodes, pending settlements --
only where it commits (`SemanticContext.slot_step_commits`): always at the committed slot (a winner's
receive: `CallAnalyzer.receive_winner_args` is its ONE step for a ranked call, and the paths that
analyze their arguments themselves -- `isinstance`, a `list` / `filter` / `bool` / `str` construction --
do it in the same `CallAnalyzer.receive_scope`), never under a query (`ProbeSlot.QUERY`: a `@dispatch` fallback candidate validated, a
compatibility check asked as a query), and at an overload probe's slot (`ProbeSlot.PROBE`: ranking,
generic inference, Regime C, a constructor or `raise` group) unless the innermost step running is
that of a node open to its slot. Where it does not commit, a step decides types only:
`check_type_compatible` runs the committed check -- its source expression, its pre-checks and its
refusals -- with the ownership verdict and every write left for the committed slot, `coerce_expr`
hands its expression back, and a pending number forced there is the type the settle would decide. The one
record written there all the same is a literal's settled type ("Settled types" below): it decides nothing.
A node's body -- its children's analyses, a consuming call's receiver move, the pending gate a
consumer runs on its operand, a lambda's capture settlement -- runs once, at the committed slot's
effect context; under a query it stays a query, the trial around it rolling back what it
analyzed. A check that only asks inside a committed one (a union member tried, an element type
probed) runs under a query of its own. Still analyzed
again: a lambda met at another slot (a call macro expands before analysis, so its arguments are analyzed once, where the expansion places them). Under the test harness a second analysis of a node
outside a trial is an internal error (`TPY_ASSERT_ANALYZED_ONCE`), and so is a record written where
the step does not commit (`TPY_ASSERT_SLOT_EFFECTS`), both set by `conftest.py`; structural tests in
`tpyc/sema/test_analyze_once.py` and `tpyc/sema/test_slot_reads.py`.

### Operation records

Sema decides which function every comparison, membership test and loop runs, and records it on the
node: `SemanticContext.operation(node)` is a `Comparison` (its `how`, a `CompareHow`: a method,
which two numbers run at the one type they compare in, two numbers by value inside a union, two
texts, identity, a tuple's elements, an Optional's payload, a union's pairs of members, by the
values' types; two methods where the right operand's declared class is a strict subclass of the
left's, since which one Python asks first hangs on the objects, `left_first`),
`SemanticContext.loop(node)` is a loop's or comprehension clause's `LoopSteps` (the `__iter__` and
`__next__` that run, and whether the source is taken over). The walk registers an operation while
its operands' scope is open (`register_operation`); `OperationRecorder` (`tpyc/sema/operations.py`)
decides the records once the body has settled, over the settled operand types. It reads facts only:
a move or a copy decided there would come after everything that reads them. Its one verdict is the
pair of numbers that is refused (`Refusal`, `tpyc/sema/number_compare.py`): no type compares the two
exactly (`comparison_type`), or the lowering would answer them wrong or not at all where they stand (an
`IntEnum` or a `list[bool]` element inside a container's comparison, a bool beside a float where tuples
are ordered). `write_records` returns them, and the analyzer reports them in source order. A loop's
steps are a function of the source's type and its access (`loop_steps`, `tpyc/sema/iter_loans.py`).
Whether a loop calls `__iter__` at all is one test, `get_iter_element_type`
(`tpyc/modules/type_resolution.py`), which `loop_steps` and the loop's element type both ask; the
element type is read there without a `SemanticContext`, so it does not name the overload. `is`
between two objects has no record, and neither has a `match` value pattern
(BUGS.md#match-value-pattern-unrecorded).

The records are keyed by node, so a pass that copies a loop after sema carries its record to the copy
(`_map_compound_subbodies`, `tpyc/thir/lower/frame.py`). The lowering reads one bit of them: whether
a frame's loop steps the source by its own `__next__`. It still decides every other operation for
itself; until it reads the records, the test harness checks that every operation has one
(`tests/operation_records.py`) and compares them with what was lowered
(`tests/lowered_operations.py`, whose `EXCEPTIONS` name the filed differences).

### Placement table

Where sema places a body's locals is one fact per body, the placement table
(`tpyc/placement.py`, `PlacementTable`). Sema writes it during the body's walk:
`SemanticContext.record_branch_decls` is its one writer of the declarations it
puts in front of a statement (`ahead_of`, one dict per statement that every
later record on it extends, in record order, and the statements per name,
`front_names`) or in each arm of an `if` (`arm_decls`), and the scope-escape
hoist backs a local by a slot at the top of the body (`entry_backed_names`).
Whether a `for` head assigns a local declared before the loop (`assigns`) is
read off the head itself, which an await-lifted copy of the loop carries over.

The table lives on the function state (`FunctionTrackingState.placement`), so a
nested def starts a table of its own. A state snapshot (a nested def, an
overload trial) rolls back the statements per name and the entry backing, but
not the per-statement records (`PlacementTable.__deepcopy__`): those maps and
their dicts come back as themselves, because an incremental caller goes on
extending a dict, `resolve_all` settles the types in them in place
(`front_maps`), and a rejected trial's records stay as the AST flags they go
with (`TpyForEach.hoist_loop_var`) do. Their registration for settlement,
`front_maps`, is rolled back: the snapshot gives it a new list over the same
dicts, so a dict a rejected trial registers stays readable but is not settled
(BUGS.md#losing-trial-tuple-loop-local-refused). The table is
sealed and stored per body when the body's analysis ends
(`SemanticAnalyzer.function_placements`, every analyzed body, empty or not);
a record after that is an internal error. Lowering reads a body's placement
only through the table its prescan carries (`_Prescan.placement`): the
lowering and the binding planner swap it with the prescan when they enter a
nested def, a body without its table is an internal error, and a constant's
or default's synthetic carrier gets the empty table. Sema's walk-time readers
(the loop-head rules, the copy verdict, the owning-tuple seed) read the live
table of the body being analyzed.

The table records only where sema places today; the representation sets that
also reach placement (`hoisted_vars`, the owning-tuple seed's
`_loop_bound_names`) stay as they are. Rows for every local, and the
placements only lowering decides (a walrus's scope, the `with` root, rebind
slots), are TODO.md "Storage placement driven by MIR" step (2)'s next items.

### Fact model

A **managed fact** is an attribute of an info object (or of a def,
`TpyFunction.body_yields`, or a parsed module, `TpyModule.takings`) that one
provider computes and publishes once, at a named seal (`tpyc/facts/`; the list is
docs/FACTS.md, generated from the registry by `python -m tpyc.facts.doc`; the
invariants and standing decisions are in docs/FACTS_DESIGN.md). It
is declared on its owner class with `@fact` over a bodyless method -- the
method's name is the attribute, its return annotation the value type, its
docstring the doc:

```python
class RecordInfo:
    @fact(Seal.TYPES, Kind.DERIVED, cycle_peer_default=lambda r: r.declared_nocopy)
    def is_nocopy(self) -> bool:
        """The record cannot be copied: ..."""
```

`@fact` returns a `Fact[T]` descriptor (`__set_name__` registers owner,
attribute and the name `record.nocopy` in `facts.FACTS`); class access
(`RecordInfo.is_nocopy`) returns the `Fact`, an instance read returns a `T`.
Readers read the plain attribute (`rec.is_nocopy`, `info.has_runtime_init`;
`may_interrupt` through its accessor, below): the descriptor is a non-data
descriptor, so a published value in the instance `__dict__` shadows it and the
read costs what any attribute read costs. A miss reaches `Fact.__get__`, which
answers inside the provider's solve (`facts.solving`) with its provisional
value, otherwise raises `FactNotFinal` -- an internal compiler error in every
compile, naming the fact, its seal and the reader's file:line. It is neither
an `AttributeError` nor a `SemanticError`, so no `getattr` default or
diagnostic handler turns it into a silent default. The only write is
`Fact.publish`; a second publish raises `FactInvariantError`.

Kinds (`facts.Kind`):

| Kind | Example | Final at |
|---|---|---|
| derived | `RecordInfo.is_nocopy` (with `nocopy_params`, the type parameters whose arguments must be copyable) / `is_send` / `is_sync` / `is_storage_movable` (`sema/record_traits.py`; the last is MOVE over the shared storage walk `typesys.stored_parts`, read by the storage-write decider) | `types[M]`, between the shape step and the inheritance step of declaration sub-phase 2 |
| expanded | `RecordInfo.emitted_member_order`, `FunctionInfo.returns_self_borrow` (`SemanticAnalyzer.publish_body_facts`) | `expanded[M]`, close step 3: decided on the macro-expanded tree, once the module's eager macros have run |
| body | `FunctionInfo.may_interrupt` (`sema/may_interrupt.py`) | the end of the body's analysis (a nested def's with its enclosing body); a function with no body to analyze is answered from its declaration by `FunctionInfo.may_interrupt_answer`, the one accessor readers use |
| fixpoint | `FunctionInfo.frame_close_runs_user_code` (`sema/frame_close.py`) | `bodies[C]`, once every body of the import component is analyzed |
| workspace | `ModuleInfo.has_runtime_init` + `init_calls` (`Compiler._decide_init_work`) | `workspace`, the end of `_finalize_workspace` |

Phase-2 facts (call-graph propagation, `phase2[C]`) are not managed yet.

**Settled types** (`TpyModule.settled_types`, `sema/settled.py`, sealed at
`phase2[M]`) record, for each number literal and each tuple literal holding
one, the type it takes at each slot it enters, keyed by `landings.Boundary` and an element path, and the settled
type of each expression typed by a literal or a pending type. The deciders
write them where they decide -- the check's carrier on the
`UnionLanding`, and, where no check runs, the operator, comparison, select,
binding or store that decides -- through one `settled.write`, into
`FunctionTrackingState.body_settled`. A record follows the lifecycle of the
expression types: every analysis writes it but a query, an overload probe's
included, the last one stands, and a trial drops its own. Where two deciders
write one place, a check's record stands against any other decider's, except
one a probe wrote once a committing step decides the place
(`settled.check_stands`). The body's settle resolves their pending leaves and moves them into
`SemanticContext.module_settled`, which a trial and a default's
analysis keep apart in a table of their own. The publish step
(`settled.publish_settled_types`) resolves every slot to the literal's final
type and drops a literal's records held by nodes outside the module's tree
where it has one inside: a lambda analyzed twice rebuilds nodes over its
literals, and the first ones are no part of the program. The record is
beside the written type: the old lowering reads `expr_types`, nothing frozen reads the
record. The readers' interface is `expr_type` (any expression: by its record
where it has one, else by its analyzed type), `final_type`, `settled_at` and
`operand_types`; a literal whose slots disagree raises, as does one with no
record. One known shape answers a wrong type without raising
(BUGS.md#settled-reanalyzed-lambda-duplicate-boundaries); the first reader
that decides C++ closes it first.

**Seals** (`facts.Seal`) are the analyzer's phase points
(`SemanticAnalyzer._advance_phase`; `sema.context.PHASE_*` are the seals'
phases; the last phase a module completed is `SemanticContext.completed_phase`):
`types`, `signatures`, `expanded`, `bodies`, `phase2` per module, and
`workspace` once. A derived fact reads only inputs sealed before it, and each
provider asserts the phase its inputs need when it runs. `expanded` is passed
by close steps 1-3 (`sema.analyzer.close_component`): every step runs for
every member of an import component before the next, so in a cycle every
member is expanded and its expanded facts published before any member's
module-level statements or bodies are analyzed -- a body reads a peer's
expanded fact final, with no provisional value. The seal instance a publish records
(`types[main]`) comes from the open solve over the subject, or from the
provider's `facts.at_seal` scope.

**The provider rule.** A fact has one provider, the function marked
`@provides(RecordInfo.is_nocopy, ...)`; nothing else writes it. `@provides`
refuses a second provider of a fact, and a provider outside sema or the driver
(the layer classifier `tpyc/layers.py`, which the import ratchet reads too):
THIR, MIR and codegen only read facts. `facts.discover_providers()` imports
every module that declares a provider, for the docs and the tests (one
provider per fact). A provider reuses the existing per-type rules rather than
restating them: the record-trait solve runs `typesys.record_copy_needs` (COPY
over the storage walk: one list of parts, `copy_parts`, gives the verdict, the
cause a diagnostic or a generated C++ comment names, and the audit chain) and
the `TpyType.is_send` / `is_sync` family, which read `RecordInfo.is_send`
etc. -- during the solve those reads answer the provisional values and record
which records the rule asked about (the dependency edges). `Solve.solve` is
the one fixed-point engine: a least fixed point of a monotone rule from a
seed, per dependency group (`scc.strongly_connected_components`), then a
confirmation sweep, so an answer does not depend on definition order. The
frame-close fixpoint runs on the same engine.

The per-compilation state is one `facts.FactState` (`Compiler.facts`; every
stand-in compiler gets the same constructor): the solves in progress, the open
trait windows, the audit log, the import-cycle peers. A solve answers only on
the thread that opened it and only while it is open. A bare
`SemanticAnalyzer().analyze(...)` with no compiler active opens a standalone
fact scope (`facts.standalone_facts`).

**Component alias step.** Before any member of an import component (a
module, or an import cycle) resolves its other positions,
every `type` alias declaration of the component is published
(`sema.alias_step.publish_aliases`: its `TypeAliasInfo`, in its module's
TYPE_ALIAS attribute cell and exports; an import binds the declaring
module's, a star import of a module that only imported it the
declaration its cell records), and
`resolve_component_aliases` resolves the bodies in
one order across the component, and settles recursion per strongly
connected group of aliases (`settle_group`): an anchor's settled body
carries its declaration key (`UnionType.wrapper_key`), its wrapper is
indexed by that key (`Compiler.wrapper_of_key`), and a union read by name
carries the declaration it denotes (`UnionType.denotes`), which the one
`X | None` rule reads (`typesys.alias_optional`). Send / Sync assertions
in alias bodies are taken as holding and asked once the component's last
member is finalized (`check_deferred_markers`), when every record they
can reach is solved. A cycle member that read a peer's alias before the
peer decided its recursion through classes holds the flattened union
marked `alias_none_of`; the cycle's settle (`sema.alias_settle`) rewrites
it once every member is finalized. A second definition of a module-level
name (`ModuleBindings.redefinitions`) that is not an import is refused per
component before its star imports expand (`Compiler._check_one_definition`),
and so is a module-level `del` of a defined name (a `DELETION` event,
`ModuleBindings.deleted_definitions`), in source order with them; in a
function body sema's `del` refuses any `global` name, whatever binds it
(`binds_module_storage`). One after an
import that rebinds its name (not a repeat of the import right before it,
no star import between) waits for that import's judgement.
A later import is judged by `Compiler._check_import_rebinds` alone, from
the binding events of the layer's run of the imports (`ImportOrder`), after
sema, for the modules that run walks; the waiting definitions are refused
right after it -- in a prepared layer, which has no run of the imports
yet, at `finish`, whose last layer judges them for good even when it has
no module left to analyze. A module has two binding tables: as written
(`written_bindings`, built before sema rewrites a statement), which the
one-definition check, sema's head-binding check, `default_scope_name` and
the builder trace read; and reached at import (`reached_bindings`, built
after sema cleared dead arms, folded short-circuits and expanded call
macros), which the run of the imports and the import-rebind check read.
Names bind once per module, not per statement
(BUGS.md#import-rebinds-module-name-refused).

**Shape step, seal, inheritance step.** Declaration sub-phase 2
(`SemanticAnalyzer.register_records_and_protocols`) is split at the `types`
seal so that the record traits are solved before anything asks one:

1. Imported aliases are expanded in the module's annotations (they name only
   solved types).
2. The *shape step* (`_register_module_shapes`): enums, records (class
   macros), protocols; then, for all records, the bases classified
   (`TypeRegistrar.classify_record_bases`: `parents`,
   `implemented_protocols`, the ValueType flag), circular inheritance,
   the Throwable facts (`classify_throwable`), and the fields a subclass
   `__init__` declares, base first (`infer_init_fields`: by name, through
   `TypeRegistry.get_all_fields`, whose walk before the MRO exists goes
   over `parents` with the same `is_struct_base` filter as the MRO walk);
   then the recursive-union / recursive-alias block, which finalizes field
   and base types. Nothing here substitutes a type parameter or asks a trait.
3. The seal: `derive_record_traits` over the module's records, and the
   phase point itself (the seal is recorded and
   `SemanticContext.types_sealed` holds from here).
4. The *inheritance step* (`_register_module_inheritance`), each record
   after its bases (`TypeRegistrar.records_base_first`, as the field
   inference): `@dynamic` object safety, diamond, C3 / MRO, the Throwable
   rules, inherited constructor parameters, shadowing, overrides, the field
   protocol checks, the method variant names and the rest. Every generic
   substitution of the sub-phase runs here, after the publish. Movability
   is folded after it in one pass in source order, reading the records
   folded before (order-dependent, BUGS.md#nomove-forward-field-relocated).
   A class macro's added method bodies are resolved while the class
   registers, inside the trait window (BUGS.md#class-macro-trait-query).

Immediate errors of different steps may be reported in a different order
than their classes appear (every shape-step error before any
inheritance-step error); no program changes compile status.

**The trait window.** From a module's shape step to its `types` seal, the
module's records are being registered and are not solved
(`facts.records_unsolved`). Every check that may consult a trait -- the
declared-protocol conformance checks, the marker claims, the copyability
checks, the bound checks of a type spelled after the bound drain
(`TypeOperations.queue_bound_check`), the class formations a finalized
recursive alias names, and the validations after them -- is queued
(`SemanticContext.after_types`) and runs at the end of the sub-phase, in the
order it was queued. An immediate registration or declaration error (an
override annotation, the bases, inheritance / MRO) may be reported before the
queued ones. Under `TPY_FACT_CHECKS=1` every trait query itself
(`type_conforms_to_protocol`, `is_type_non_copyable`, `non_copyable_cause`, every
`is_send` / `is_sync` override, guarded at class creation) raises inside the
window outside a solve (`facts.check_trait_query`), whatever type it asks
about. The module's resolve phase is outside the window: a written
`Send[X]` / `Sync[X]` is validated where it is resolved, asking X's trait --
an imported X is solved, and a same-module X has no record yet and is refused
(BUGS.md#written-marker-same-module).

**Markers: structural rebuild, re-canonicalized at substitution.** A
`Send[X]` / `Sync[X]` is canonicalized where it is made (`make_send_marker`:
erased when X has the trait). A rewrite that is no substitution -- a bound
attached, a placeholder promoted, a recursive alias finalized, `Self`
substituted while the class registers -- rebuilds the marker structurally
(`SendType.with_inner_types` asks no trait), since it may run inside the
trait window. Every function that replaces a type parameter
(`substitute_type_params_structural` / `_simple`,
`TypeOperations.substitute_type_params` / `substitute_types`, the stdlib
method resolution `_resolve_type_or_param`) and the imported-alias expansion
step through `typesys.substitute_inner_types`, the one helper that
canonicalizes a marker again whose wrapped type changed. The one rule: no
marker rebuild asks a trait while records are registered and not solved
(`facts.records_unsolved`: a trait window open and no solve answering -- a
module's shape step, a builder group until its solve; the test-mode guard
reads the same fact), so that helper rebuilds structurally then too -- the
cycle detection substitutes a generic record's fields there, and
a builder group's constructor synthesis expands a recursive alias over its
own records. Every substitution whose result is stored runs after the seal
(a builder group's records keep what a rebuild inside the group made: no
canonicalization pass after the group's solve). Every trait walk -- the
nocopy rule, its cause walk, movability -- sees through a marker that stays
(`unwrap_send_sync`) to the storage it wraps.

**Builder groups.** A builder macro's records are registered after the
module's `types` seal. Each `BuilderTraceExpander.expand` run is one late
group (`TypeRegistrar.late_group`, held on `SemanticContext.late_group`):
inside it the run's own trait window is open, its emitted function bodies
are resolved (BUGS.md#macro-body-marker-guard-imprecise) and checks queue;
when it ends the group's macro-emitted names
(`types.named("Foo")`) are promoted in fields, constructor parameters and
method / function signatures (`sema.macros.promote_macro_types`), its records
solved as one group (so a record may hold one emitted after it by the same
run; one a later run emits is not seen, BUGS.md#builder-cross-body-nocopy)
and its queued checks run -- a bound check of a type the group spells
included, even
when the expansion runs before the layer's bound drain (a module-level
builder statement), so it reads the promoted names. A record registered after
the seal outside a group is an internal error.

A `FunctionInfo` fact forwards to the root: a view (`canonical_fi` set) reads
its root's, and a publish through a view lands on the root. Managed facts are
not dataclass fields, so `dataclasses.replace`, `_adopt_skeleton` and
dataclass equality never read or copy them.

The one allowlisted early read: while an import-cycle member finalizes its
declarations, a read of a peer's record trait answers the default its fact
declares (`cycle_peer_default`, read by `FactState.provisional_default`;
BUGS.md#import-cycle-peer-record-traits).

**Checks.** Under `TPY_FACT_CHECKS=1` (set by `conftest.py`) `@fact` makes a
data descriptor whose `__set__` / `__delete__` raise (a plain assignment or
`del`), and a publish checks that the caller is the fact's provider. Unit
tests that build an info object by hand publish through
`tpyc.facts.testing.publish_for_test`. Ratchets in
`tpyc/facts/test_ratchets.py` and `tpyc/test_layering.py` hold committed,
shrink-only lists (`tpyc/facts/ratchet/`): info-class fields not yet managed,
plain stores and deletions of a fact's attribute name, every `.__dict__`
(`getattr(x, "__dict__")` included), `vars(` and `object.__setattr__` outside
`tpyc/facts/` (each can write past the guard), stores to a parse-node field
name after sema (per enclosing def, operation and target text, a mutation
through a local bound to the field included), and imports against the layer
order (a package's lazy re-export counts as an import of the module defining
the name, `import tpyc` then `tpyc.Name` too; a star import of a tpyc module
is refused outright);
`test_fact_order_independence.py` compiles
programs with their classes permuted and compares the published traits and
the diagnostics.

**Copying a def.** A def is a fact subject of its own, so a copy of one is
a new subject: `fresh_copy` (`fresh_def` for a whole def,
`tpyc/parse/nodes.py`) is the one way a def -- or a statement holding one --
is copied. It deep-copies, keeps the defs the copied defs link to
(`clone_of`, `overload_stub`) shared unless the copy holds them too, refers
to the registry records and types the original refers to (a resolved
callee, a member's owner), and runs `forget_facts` on every fact owner it
copied, so each provider decides the copy. `copy_referring`, the copy of an
expression a macro duplicates (`ast.clone`, a quote fill), refers to the
same records and types but keeps the facts it copies and copies a linked
def outside the expression too (BUGS.md#macro-expr-copy-follows-def-link).
The `@auto_readonly` / `auto_own` / overload clones, `unshare`
and the parser's per-type `except` handler copy through `fresh_copy` too.
Every other `copy` / `deepcopy` call in tpyc/ is on a reviewed list
(`tpyc/sema/ratchet_node_copies.txt`, checked by `test_close_component.py`).

**Macro hand-in and hand-over.** A macro holds copies of the program's nodes,
and the program copies of the macro's. `hand_over` (`tpyc/macro_api.py`) is the
one way output enters the program: a class macro's methods and field defaults,
a builder's records, functions and `replace_call` arguments, a call macro's
helper and expansion, and a function macro's body, taken back as its callback
returns. It wraps `take_over` (`tpyc/parse/nodes.py`), one `fresh_copy` and one
walk, and locates the refusal of a def -- nested defs and generator-expression
frames included -- that carries a link: links between defs come only from
declarations, derived when the compiler expands a record's final method set
(`@overload` sets, `@auto_readonly` twins). What a macro only looks at (field
defaults, a call's arguments, a resolver's operands) is a `fresh_copy` too; a
function body and a builder's arguments are the program's own nodes until the
program takes its copy.

Each node has two slots (`_Handed`) beside its fields. `_tpyc_given` is what
the node was when it was handed out (`Given`: its written fields, child nodes
by identity). `_tpyc_home`, on a name of a field default, is where it is written
(`Home`: the module's context, the class and the location), set when a macro is
first handed the default and shared by every copy. `default_scope_name` (`sema/registration.py`), the one resolver of
a default's names, reads a name at its home, and a dotted one at its first
name's, so a copy means the same as any field's or parameter's default; in a
method body its module names are the new module's, a parent's class constant
still the parent's. The callee of a call it makes -- a class, a function, a
static method's class -- is bound there too (`DefaultReferent.ctor`), also for
a default no macro moved: a dataclass child's `__init__` calls what the parent
named. A refusal is at the field it is
placed on, or at the class or function given the parameter.
`left_as_given` is the one comparison with what was handed out: a name of a
default left as given keeps its home and what resolving found for it (`_FOUND`:
`default_referent`, `class_constant_owner`, ...); a changed name gets neither and
is judged where it is placed, and a changed member (`Lim.RED` to `Lim.BLUE`) is
looked up anew in the same `Lim`.

A resolver reads its operands after expansion, before analysis:
`ResolverSite.operands` saves them once the macros in them have expanded,
without what the expander found at their calls (`TpyCallLike.site`), anew when
another macro or a builder relays the call. Every run of the resolver gets its
own copy.

An inherited field's default is refused when it is set to anything but itself
(`FieldInfo._check_unchanged`): `same_default` compares what is written and the
homes of the names, so a copy kept before the parent's default changed is refused
too. A call macro may edit its copy of a default, to place it: only setting or
clearing one is refused there.

A macro sets no attribute of its own on a node: `_Node.__setattr__` refuses, while
`MACRO_NAME` names a running macro (or a macro module being imported), a name that
is neither a field of the node's class nor in `_MARKS`, the names the compiler
itself sets meanwhile; a new one of those belongs in `_MARKS`. The error is a
`MacroMisuseError`, as is the use of a closed context: a resolver's second run
reports those two, where any other failure counts as a changed choice.
`handed` (`tpyc/macro_api.py`) wraps each callback: it sets `MACRO_NAME` and
closes the context on exit. A new node field
that the compiler sets before a macro is handed the node belongs in
`_NOT_WRITTEN` (and `_FOUND`, if resolving a default's names sets it);
`tpyc/sema/test_macro_boundary.py` fails on one that is missing.

**Auditing.** `tpyc --explain-fact main.A.nocopy main.py` prints where a fact
was published, by which provider, and its cause chain (the existing cause
walks: `typesys.copy_parts`, whose first non-copyable part is what the
copy diagnostics and the generated C++ comment name, walked here to every
leaf without recursion, a shared subtree printed once; and `send_chain`);
`--dump-facts` prints every publish of the user's modules,
`--dump-facts-filter GLOB` those matching GLOB, and `--dump-facts-filter
seals` the seal events in order; `--explain-fact` with a dump, or either with
`--build` / `--exec`, is refused. A def's fact names the def by module,
lexical owner and name (`main.Box.__iter__.body_yields`, a nested def under
its enclosing def), as sema recorded it where the def's `body_yields` was
published (`Compiler.def_names`): the `expanded` seal's walk names each
def it meets, a generator expression's function is named under the def it
is written in (`main.C.m.__genexpr_m_1`; a module statement's under the
module), a function's facts by its def's name, and a synthetic
carrier by what it carries -- a module's statements `main.__tpy_init`, a
constant initializer `main.__tpy_const`, a field default by its class and
field (`main.C.x`). Defs sharing that name add `@<line>`, and `#<n>` when
they share the line too (an expansion's clones), and the shared name
explains them all. Both record a fact log on the `Compiler`
only when asked, and work on a compile that fails: a cause whose fact was
never published (a failed import cycle's peer) is named as such, and the
compile still reports its own error. A peer still a skeleton (no TypeDef
yet) answers a trait rule from a fallback rather than a `FactNotFinal`; the
rule records each such read (`facts.note_fallback_read`, kept only while
explain runs `recording_fallback_reads`), so explain names exactly the facts
the rule read that way.

## Design decisions

- **Nominal vs. structural** is the real axis, not "named vs.
  container vs. primitive." `NominalType` covers anything with a
  qname; structural types cover everything whose identity is
  operand shape.
- **`TypeDef` is one table, not many registries.** Scattering
  per-behavior sets (`_SUBSCRIPT_BORROWS_QNAMES`,
  `_IS_SEND_QNAMES`, ...) across modules scales poorly. One
  `TypeDef` entry per qname makes it easy to discover all behavior
  of a type in one place, and adding a new builtin means touching
  one line.
- **Primitives are `NominalType`.** Keeping a `FixedIntType`
  subclass with a `.name` field would be the hybrid trap. If
  behavior lives in `TypeDef`, the subclass has nothing left to
  justify its existence.
- **Enums are `NominalType`.** Members and underlying type belong
  on `TypeDef.enum`, not on a separate subclass. An enum's methods live on
  a companion record (`EnumInfo.companion`) that method and property
  lookup reach through `TypeRegistry.receiver_record`; `get_record_for_type`
  never answers it, so no record gate sees an enum as a record.
- **Wrappers stay structural.** `Ptr`, `Own`, `Optional`, `Union`,
  `Tuple`, `Callable`, `Readonly` all have structural identity.
- **Literal types are structural.** `IntLiteralType(value)` /
  `FloatLiteralType(value)` carry a value, not a qname.
- **Canonical import sources.** Import names are aliases;
  authoritative identity is the module where a type is defined.
  `Compiler._complete_chains` replaces each import's target by its
  definer so `TypeResolver` can mint canonical qnames
  on the first pass.

## Sema module layout

`tpyc/sema/` is partitioned by analysis concern, not by AST node.
The orchestrator is `analyzer.py`; everything else is an analyzer
component wired up through `SemanticContext` + a few ad-hoc
dependencies.

Top-level analyzers (one module each):
`type_ops`, `compatibility`, `protocols`, `narrowing`, `overloads`,
`operators`, `operations`, `number_compare`, `expressions`, `calls`,
`methods`, `statements`,
`match`, `registration`, `list_literals`, `local_deduction`,
`init_tracker`, `scope_tracker`, `iter_loans`, `flow_facts`, `value_range`,
`numeric_lattice`, `call_writes`, `mutation_propagation`, `method_expansion`,
`macros`, `builder_trace`, `function_macros`, `reach_analysis`,
`frame_traits`, `frame_close`, `loop_frames`, `own_copy`, `slot_hint`,
`storage_policy`, `pending_num`, `call_lends`, `dyn_erasure`,
`source_records`, `landings`, `context`.
`call_writes` builds, in Phase 1, the record of what one committed call
writes through each callee slot (`commit_call_writes` -> `CallArgWrites`)
and the signature walk a binding's record reads (`param_signature_writes`);
`mutation_propagation` is the Phase-2 fold of those records into the
callers' mutation facts, and the readers that ask a record once the facts
are final (`slot_written`, `call_param_written`).
`landings` records the union member a committing check lands a value in,
keyed by the boundary that receives it (a declaration's `init`, an argument
by its callee's parameter index, a default expression, ...) plus the
element path: sema's per-body table rolls back with a trial and settles
into `SemanticContext.union_landings`, which the THIR conversion and the
codegen default readers read -- nothing after sema chooses a member.
A union member's C++ form at a holder has one answer in typesys:
`union_borrow_form(t)` says whether a holder renders the union's borrow
form at all, `UnionType.member_is_pointer(borrow, m)` whether that holder
holds member `m` by pointer; no reader re-derives either from the members.
`dyn_erasure` decides how a source enters an `Own[@dynamic P]` slot (none,
`make_unique`, the owning Adapter, the coroutine handle's unwrap) and, at a
result, publishes it as one coercion per verdict (`into_dyn_*`).
`storage_walk` is the one climb from an expression to the named storage it
references (`storage_roots`, asked as HOLDER / PLACE / POINTEE) and the one
routine that marks those roots mutated (`mark_roots`). Its `trace` (the
syntactic climb, in `tpyc/storage_trace.py` below sema so the pre-sema
`prescan` reads it too, with the path roots `path_root` that need no fact)
ends at a call the way it ends at a select: a branch per operand, which a
projection climbs into only as far as the CALL POLICY it takes as an
argument answers -- the policy names the operands the call's result may
point into, or refuses (the call is then unknown). The LIFETIME loop
(`leaves`) is the one climb asking where a value's storage lives: per
operand the value may be, one classified `Leaf` (STATIC, NULL, CONSTANT,
GLOBAL, PLACE, TEMPORARY, UNNAMED, VIEWNODE, UNPLACEABLE) with its path as
steps -- a `CALL` step per call climbed into, carrying how the call lent
(`Lent`: a recorded fact, a borrowing constructor, a stub's convention, a
contract, an awaited call). Every lifetime question is a mapping of those
leaves: the HOLDER roots, the view leaves, the durability readers of
`compatibility` (`is_dangling_return`, `is_safe_to_return_expr`,
`is_param_derived_expr`, `borrow_temp_root`, the rebound-global roots)
under RETURN, and `view_source_is_temporary` under TEMPORARY. `call_lends`
defines the policies: MAY (what the result may point into, the default of
every storage question -- a borrowing constructor's first argument
included, `borrowing_ctor_arg`), MUST (what its form proves outlives the
statement), CONTRACT (what the callee may retain under its declaration),
VIEW (`ViewLend`: the operands a `str` / `bytes` view result may read --
the buffer question, where MAY asks the pointer one), RETURN (`ReturnLend`:
MAY with the durability overlays -- a fresh result, `call_result_is_fresh`,
is a temporary, a pending callee or a callable value is trusted), TEMPORARY
(`TempLend`: VIEW at a view result, MAY at a reference one, a fresh or
pointer-free result a temporary) and `NO_CALLS`. A
generator or coroutine frame is no policy: `frame_operands` selects the
operands its frame keeps (its method receiver and what
`return_borrows_from` names) and each frame reader keeps its own rule per
operand -- the binding fact a single proven root or a temporary, the
returned-frame marks and the alias-rebind replay one loan key per operand
(`frame_operand_keys`). `call_loans` is the loan
projection: one record per lent leaf of each call a binding reads its
value off, with the top-level operand and the policy's flags, which the
binding loans, the iteration loans and the alias-rebind replay file from.
`view_leaves` is the LIFETIME loop under VIEW, the leaves of the storage
a view reads; the view admission, source storages, hoist roots and
suspension staticness read it. It also owns
`StorageKey`, the one key type of the borrow tracker and the view keyspace:
a name plus the members hopped off it, compared with another key only (a
plain string raises; a binding name converts through `of_name` /
`as_name`).
Error classes live in `tpyc/diagnostics.py` (see "Compilation pipeline").

`storage_policy` holds `first_binding_storage`, the one storage verdict
(pointer over storage of its own, hoisted before the loop) for a reference
local's first binding whatever binder made it; the binding table, the
resumable frame layout and sema (the type check of a rebound owning `for` /
`with` target, the owning loop's copy warning) all read it.

`may_interrupt` decides, per analyzed body and at the end of its Phase-1
analysis (no fixpoint), whether running the body may reach a Ctrl-C check
point (`FunctionInfo.may_interrupt`, False only for an inert body: builtin
operations on types whose `value_ops_run_user_code()` is False and calls to
unmarked bodyless bindings); the record, hash and frame emitters read it to
open the `::tpy::DeferSignals` scope of a `noexcept` body.
`frame_close` decides, per generator or coroutine function, whether closing
its frame may run user code (`FunctionInfo.frame_close_runs_user_code`, a
module-end fixpoint); the frame layout and the loop rules read it through
`TpyType.drop_runs_user_code`. `loop_frames` rejects a generator held across
passes of a loop (or, in a generator or async body, past a `with` block) that
may write what it borrows, failing closed on anything it cannot trace -- the
interim rule until MIR owns that hazard (docs/IR_DESIGN.md, "Loop-bound generators that borrow storage
the loop writes").

`source_records` holds the per-leaf ownership record of every source an
owning sink checks -- a scalar is a tuple of one leaf, at path `()` --
(`SourceRecord`: per reference leaf path borrowed, slot-owned and a
permission -- PASS, MOVE, WARNED, HEDGED, EXPLICIT -- a select's
arms with records of their own), keyed by the peeled source node;
`read_record` is its one lookup (`verdict`: an empty record where no sink
checked the source). Each owning sink only registers its
source and slot where the slot holds a reference leaf
(`TypeCompatibility.register_sink`: the `Own` coercion, an `Own` return,
yield, lambda result or argument, a field or container store, a store into
`Any` with its concrete payload (a tuple payload included, its leaves a
tuple's), a consuming receiver, `check_owned_tuple_sink` and the name
checks), once per source -- a statement's own check stands over its
coercion's `Own`-slot check, and a tuple registers only from its per-leaf
check, or into `Any`; one builder (`build_source_records`) runs in
`settle_owning_reads`, which settles every body -- the module's top level
included -- once its walk is read. The builder reads only facts
that stand once the body is settled -- nothing in the scope the sink was
checked in, which is gone by then -- to decide whether each leaf COPIES: the
source's incoming lending (`tuple_lent_paths`, `member_lends`), the slot's
`owned_slot_paths`, an element read that moves out of its tuple
(`element_moves_out`), `copy()` nodes, and for a NAME read the one MOVE
formula below; a copied leaf is WARNED, or HEDGED for an open payload, by its
own type. The lowering reads the same record, through its one
classification (`source_records.read_record` / `verdict`: the per-path
`copied` / `moved` leaves and the `Disposition` over the whole -- NONE,
MOVE, COPY, MIXED), so the C++ moves exactly the MOVE leaves: a read
whose record moves a leaf moves whatever the binding's form
(`thir/lower/checks.py` `record_disposition`), and none moves a leaf its
record copies (`_assert_move_leaves_render_moves` checks both; the one
exception is a storage local whose rebind copied, which moves its own copy
on: BUGS.md#owned-local-rebound-from-lvalue-copies-silently). A read no
owning sink took moves by the lowering's last-use rule. The copy
diagnostics ask the place that took the source, whose answers come from this
record (`takings`, below); a name read a move-through claim or a container's
element copy takes registers its record too. No record means the source was never checked; no leaf for
a `T: ValueType` element means its copy is proven harmless.

`takings` holds the answer per PLACE rather than per source: `take` writes
one `Taking` for each boundary (`landings.Boundary`) whose slot owns a part
of the value it receives, and `answer_parts` turns the settled leaves into
what the place does with each part -- NEW, MOVED, COPIED or SHARED; a part
holding no object has no answer. The writers are `coerce_expr`, every
`register_sink`, the element of a container literal or comprehension
(`_warn_storage_element_copy`), the unpack of anything but a name, and
`take_capture`: each variable a lambda or nested def captures is a place of
the closure, whose entry has no source (`Taking.source` is None) and is
answered by `capture_copies`, which decides all of a body's closures at once
and words the capture warnings from the entries. A
walrus binding and the sink around it are two places of one source; any
other source has one. A body's entries roll back with a trial
(`FunctionTrackingState.body_takings`); the body's deductions settle their
slots (`_finalize_taking_slots`), its settlement answers them into
`SemanticContext.module_takings`, and the table is published as the managed
fact `TpyModule.takings`. `SemanticContext.taken_at` is the index from a
source to its place; a source with no place of its own (an arm of a select,
an open list) is answered from its record. Under the test harness
`taking_presence` classifies every expression field of the parse nodes and
checks that each place that takes was asked for its entry, but for the
operator positions listed in `EXEMPT`; that each captured variable has an
entry; that every entry's holder is reachable from
the module's tree; and that each entry has a settled slot, the one its place
declares (a parameter's or a container element's), and a source no other
entry has.

A name read's MOVE side is two facts. Fact 1, `binding_ownership`
(`BindingOwnership`), is which leaf paths of a binding's storage the binding
owns -- value leaves included, `()` for a scalar: handed over by the caller
(an ownership-transfer parameter's `owned_leaf_paths`, the consuming
receiver, a lambda's ownership-transfer parameter), copied or constructed
into it (`ever_owned_locals`; a generator object owns its frame,
`owned_generator_locals`; a by-value Optional parameter's copy,
`by_value_optional`; a copied iteration step; a value `with` target or
by-value `match` capture), or transferred from an iteration (a consuming or
`OwnIter` loop, an `Own` element, an owned loop-head target, an owning
clause), less what a later binding borrows. Every binding to existing
storage is noted once (`note_nonowning_bind`, into `nonowning_sites`, module
level and parameters included): a LOCAL's entry folds its notes for the
whole function (`nonowning_bind`), an iteration site subtracts only the ones
inside its own loop. A declaration that binds a call's `val_or_ref_t` result
itself owns nothing (`binds_val_or_ref`: a non-template callee returning an
open `T`, bound once, in no slot of its own -- not reassigned, hoisted,
moved through or a resumable frame's field, `generator_locals`); sema
decides it once (`val_or_ref_decls`) and the planner's `decl.tparam_call`
row reads the verdict, both sides resolving the declaration's type by one
rule (`sema/decl_types.py`, peeled by `typesys.peel_binding`). Parameters,
the receiver and lambda parameters are signature functions; locals are LOCAL
entries per function node (`BodyOwnership`, with the body's generator
objects and pointer-hoisted locals), and binding sites -- an iteration
binder, a `with` item, an `except` handler (which owns nothing), a `match`
case -- entries per site node; a name the body declares `global` is module
storage, no LOCAL entry and no statement site of it owns anything; all
written by one writer (`record_body_ownership`) at the end of
`settle_owning_reads`, into `SemanticContext.body_ownership` /
`site_ownership`. A read records the binding it resolves to where it is
analyzed (`SemanticContext.record_read_binding`, the one writer of
`read_bindings`; `sema/read_binding.py` classifies the scope
`Scope.lookup_owned` finds: a binding site through
`Scope.binders` -- a `with` item, handler or case for its block only --
which every statement binder registers through `register_binder` /
`unregister_binder` (`sema/scope_tracker.py`), the owner of the
declared-global rule and its comprehension exception
(`binds_module_storage`); a lambda's parameter through
`Scope.lambda_node`; a capture past a nested def's or a lambda's root;
module storage for a declared global, a statement's target of it included).
Fact 2, `TypeCompatibility.name_moves`, is the record's MOVE: the binding
owns the leaf, the read's type does not hold it readonly (`read_gives`,
recorded per read for the lowering as `SemanticContext.read_keeps`), and
the read is its final last use (`all_last_uses`, a hidden
borrower's demotion retracted), its comprehension clause's move
(`comp_moves`, which the lowering's last-sink move reads too) or the whole
return of an ownership-transfer parameter or of a lambda's parameter. There
are no move grants: the checks' `claim_name_move` is the walk's own stamp
(a consumption, a move-through binding, a capture mode) and the
hidden-borrow demotion. The binding planner (`thir/lower/bindings.py`)
reads fact 1 as the base of a record's `movable`: `movable = forced(rec) or
(owned and not exception(rec))`, each exception and forced row a named
`MoveRow` scoped to the rows it applies to, its `slug` the BUGS.md entry
where the row is a defect; an alias (`ALIAS`: an all-fresh Optional
select the planner plans as a call passthrough, which the lowering refuses),
a const pointer (`CONST_SLOT`: over an owning slot it owns a readonly
result it does not move) and module storage (`MODULE_STORAGE`: a name the
planner reads as a module global that sema did not declare global) are
rows only where fact 1 says the binding owns. The copy DIAGNOSTICS are
answered from the same record: the walk only registers the words of each
owning sink's copy (`context.CopyWords`, `SemanticContext.register_copy`),
with their text and the note naming the read's binding, and settlement
(`TypeCompatibility.project_copies`) emits them iff the entry of the place
that took the source says a part they speak for is copied
(`takings.copies_at`); a source no place took emits them. The first held
error (a `@nocopy` payload's copy) raises after the warnings registered
before it. A body whose walk fails emits none of its held diagnostics. The
record's tests name the rows where a record still disagrees with the final
diagnostics or with the render (`_DIAGNOSTIC_DISAGREEMENTS`,
`_RENDER_DISAGREEMENTS`).

`own_copy` holds the owning-slot copy contract of a body whose payload is
still a type parameter. The sinks warn at the body line, hedged, at
DECLARATION time (a library author has no instantiation to consult), and also
record the site as an obligation so that a non-copyable instantiation
(`@nocopy`, or a record with `__del__`) can answer it with the located
error, which takes the hedge's line when the declaring module composes its
diagnostics. A copyable instantiation answers nothing. It is a leaf module
(it imports only `diagnostics`, `typesys` and `identity_map`) so
`compatibility`, `statements`,
`expressions`, `type_ops` and `methods` can all reach it. The site that
records and the pass that answers ask one recursive copy predicate,
`typesys.contains_reference_type`, so they cannot ask different questions.
`Compiler._finalize_workspace` drives the discharge for every module before
any module collapses or withdraws its diagnostics.

It is a third deferral channel beside two that look similar, and the
difference is what each one defers:

- `FunctionInfo.representational_type_params` (recorded in a body by
  `compatibility`, discharged by
  `type_ops.compute_representational_subst_params`) carries a CODEGEN fact
  stamped onto each call node, so every call site can hold its own answer
  and nothing already emitted changes.
- `pending_borrow_checks` / `resolve_pending_borrow_checks` (`calls`) defers
  a CHECK the analyzer will run itself, once cross-module mutation facts are
  final.
- `own_copy` defers a PROMOTION the instantiation supplies to a diagnostic
  already in the list. The obligation is a frozen fact of the declaring body;
  the verdict is recorded in the compilation's `OwnCopyVerdicts` table, keyed
  on the obligation by identity, and the declaring module composes its final
  diagnostics from the two (`apply_own_copy_verdicts`), replacing the hedge
  at its own position. That keeps the line where the body put it without a
  program writing into the bodies it instantiates, so a library module's
  analysis carries nothing of any one program.

A further deferred verdict needs no fourth shape -- record the question as an
obligation, hold its diagnostic, and add a route that discharges it.

`reach_analysis` runs after body analysis as a small post-pass that
scans the analyzed module for cross-module `NominalType._module_qname`
references and stores the set of reached defining modules on
`SemanticContext.reached`. It does not enter what a node only refers to
(`Shared`, `tpyc/identity_map.py`: a module's type resolver leads to the whole
program). The qname-to-module mapping goes through
`module_from_qname` in `tpyc/module_names.py`: registered records
return `RecordInfo.module` directly (so a `@builtin_type` record whose
qname diverges from its defining file's `cpp_namespace` -- e.g.
`Poll`, qname `tpy.coro.Poll`, body in `tpy/_core/_types.py` -- still
routes through the correct header); unregistered qnames fall back to
a prefix walk over registered modules. Codegen consumes the reached
set to drive transitive `__tpy__` `"includes"` propagation through
native records: when a consumer reaches a native record only via a
field/method chain (and not via a direct import), the chain of
native-module headers it depends on is emitted into the consumer
header. Native-to-native chains are followed explicitly in codegen
since natives have no `.hpp` to chain through.

`pending_num` owns the type of an unannotated function local whose
bindings decide it (integer or float), the one numeric fact sema decides
after the fact rather than in source order: the local is the join of its
bindings under the widening relation, and bindings with no join (`uint32`
then `int32`) are refused. The prescan picks those locals by each local's
FIRST BINDING (`scan_first_bindings`): one statement, or the sibling arms
of one `if` / `match` / `try` that each bind the name the statement did
not see bound. It records those first-binding groups once, per function
(`ScanResult.first_bindings`, kept as
`FunctionTrackingState.first_bindings`), and `scan_pending_num_locals`
returns two sets. The PENDING locals are those whose first binding stores
a bare literal, that some binding widens, and that no form outside the
join binds (`with` / `except`, a nested `def`, `nonlocal` / `global`, an
annotation): the literal family's default widened by what is stored. A
loop target, an unpack target and a `match` capture count as a widening
store, a walrus as a store of its own value, so `x = 0; for x in ys:`
joins as `x = int8(0); for x in ys:` does. The REBOUND locals
(`LiteralLocals.rebound`, kept as `FunctionTrackingState.pending_num_rebound`)
are the others bound more than once by a form whose value sema records
into a cell -- a plain or augmented assignment, a `for` head, an unpack
target, a `match` capture (each arm's its own binding), a walrus (each its
own: `written_names(..., walrus=False)` plus `walrus_bindings`). The
`opaque` set stays out: a name a `with` / `except` target or a nested
`def` binds, an annotated one, a parameter, a `global` / `nonlocal` name.
A rebound local first bound to a fixed-width integer value, or to a value
a cell decides, gets a derived cell whose later bindings join it rather
than having to fit it (`PendingNums.joins_bindings`,
`PendingNumCell.joins_stores`), so `c = data[i]; c -= 48` is an `int32`
throughout, and a later literal store takes the local's type when it
fits it. Any other local first bound to a value has that value's type, a
numeric type constructor call included, and a wider store is refused
(`LocalTypeDeduction.refuse_wider_rebind`). Every binding of a cell's local records through
`PendingNums.record_binding`: a plain store (`_store_pending_num`), and
each other form rebinding an existing local (`PendingNums.rebind`). A new
local a binding declares without a store of its own -- a `for` head, an
unpack target, a capture, a walrus -- reads ONE declared-type decision,
`PendingNums.derived_binding`, which returns the type the local reads as
and the type it is declared at: a joining local is declared at its cell,
one over a pending value that does not join at the value's type, which a
nested scope can still read once the value's cells are dropped. A store
whose own value binds the name first (`x = (x := v) + 1`) is one more
binding of the cell the value created (`PendingNums.value_binds_first`).
A walrus inside a comprehension records into the enclosing body's cell.
One binding does not join yet: a `with` target
(BUGS.md#with-target-declared-type-ignores-join).

Which consumer takes a type that is still open is one record on the context,
`SemanticContext.open_at`: per node now being analyzed, a predicate over the
type found there. `PendingNums.open_sink` is its one writer (`sink`,
`list_sink` and `param_sink` are uses of it) and `PendingNums.stays_open` its
one reader, asked by the three gates (`ExpressionAnalyzer._pending_gate_at`,
`_pending_composite_gate`, `_cell_container_gate`); the innermost entry of a
node answers. A parameter's predicate is `PendingNums.param_takes_open`: it
converts the number itself once that settles (`receives_pending`), or it is a
protocol that says nothing about the number's type
(`ProtocolChecker.leaves_open`, which asks the ordinary conformance check at
every number type, `number_forms`). Of several versions it is asked of the one
parameter that every version which may take the value declares
(`CallAnalyzer.versions_agree`, `_may_take`), or of each of them
(`_left_open`); a container that some would leave open and some would not is
decided before they are ranked (`_decides_first`). A type constructor (`str(x)`) converts nothing later, so
it asks `leaves_open` alone. An operator's operand asks `receives_pending`
alone, of the version it resolves to (`_pending_dunder_operand`).

The module's statements are the body of one function, the `__tpy_init`
carrier (`SemanticContext.module_init_function`), analyzed on the
function-body path (`_prescan_and_analyze_body`), so a module variable
takes the cells and the join a function local does; the lowering and MIR
read that same function. Settlement records each module slot's settled
type through the one writer of the module's tables
(`SemanticContext.define_module_global`), before any other body reads it.
What stays module-specific is the slot: a name the statements bind at
depth 0 is a module global (`NameBinding.module_slot`), which other bodies
read later, so it is never moved at its last use (`_is_owned_var`). A store
from another body (`global` / `nonlocal`) converts into the owner's
settled type (`LocalTypeDeduction.declared_slot_type`) and, where the
owner inferred it, warns when it narrows
(`TypeCompatibility.warn_foreign_store_narrowing`).

The first-binding table also refuses an annotation that stands past a
local's first binding (`StatementAnalyzer._refuse_later_annotation`). Each
pending or joining local gets a cell on the context (not on the function state, so a settle inside a
rolled-back overload trial stays made) that collects the types stored in it,
and its reads are typed `PendingNumType`. A group of sibling arms shares one
cell, typed arms included (a derived cell whose evidence is the arms'
values; a later store must fit it), so the arm read first does not fix the
type; `PendingNums.check_arm_group` is the group's verdict -- the typed arms
join, and a bare-literal arm beside them is refused unless the family default
widens into their join -- run when the cell settles and again at
`settle_all`, where every arm has been seen. The type reaches only a consumer
that asked for it by naming the node it analyzes (`PendingNums.sink`,
checked at both expression entry points in `expressions`); every other
consumer settles the local on the spot. Operators and conversions over a
pending value are recorded as `DeferredIntOp`s and resolved through the
ordinary `OperatorResolver` / `check_type_compatible` once their operands
settle; `LocalTypeDeduction.resolve_all` settles the rest and rewrites every
recorded type, so nothing after sema sees a pending one.

The element of a list literal is the same kind of fact, decided per numeric
LEAF. A non-empty list literal whose element holds numbers bound to an
unannotated function local owns a cell per leaf: the element itself for a
list of scalars, each numeric member of a tuple, the element of a nested
row at each depth. The element of its `PendingListType` is a type tree whose
leaves are the `PendingNumType`s naming those cells, every part that holds
no number keeping the literal's type; `PendingListType.inner_types` exposes
the tree whenever it holds a leaf, so the settle sweeps and the finalization
rewrite reach leaves at any depth. The record names the leaves by path from
the container (`ContainerLiteralInfo.elem_cells`: `ELEM` the element, then
an int a tuple member, `ELEM` again a row's element), and
`PendingNums.container_cells` hands a reader the `ContainerCells`
descriptor -- the record, the tree (the record's pending type), the cells
in path order, and each cell's path in this container's tree (a row's own
record roots its leaves at the row, the cell's `path` is from the
container first bound, which the refusals name: *(tuple element 0)*,
*(row element)*). Birth
(`PendingNums.new_tree`) collects the values at every leaf path from
every element and every row -- not from the joined element, which keeps one
row only -- and classifies each leaf literal or typed as a scalar birth
does; the rows met on the way take their part of the tree. Rows at one
position are one C++ type, so the records of the rows at one position form
a REPRESENTATION group (`ListLiteralInfo.row_group`, `join_rows`); rows
that hold no number join it where the literal's sibling elements unify
(`TypeCompatibility._demote_pending_pair`, the peer-unify pair hook): a row
appended or stored later joins it, and every requirement for a vector on
one member -- a mutation through `g[0]`, a list context on one row, a
differing size, an empty row, an alias that needs one -- is closed over the
group before any record resolves (`LocalTypeDeduction._close_row_groups`,
asking the one predicate the resolution asks, `_container_form`), so the
outer list embeds the type all its rows get. Every copy of the list's
type refers to the same cells, so an element read (`ys[i]`, `xs[0][1]`,
`pop`) is typed by them and follows whatever decides them. ONE structural
zip pairs the tree with another type part by part (`pending_num.zip_parts`:
path, the tree's part, the other's part there), and every pairing walk is
that zip with its own leaf rule -- the family check of a store, the fit
with a typed container, the store itself, the adoption of a container's
non-numeric parts, the rows a `list` context reaches. Stores are each
leaf's evidence (`PendingNums.tree_store` -> `elem_store`; a row stored
through `g.append(v)` or `g[0] = v` alike), a list stored as a row is
linked to the row leaf by leaf (`PendingNums.link`, the one live link,
also a rebinding's and a birth value's that reads another list's leaf: a
shared type constraint, not aliasing -- the row is a copy), and a typed
list stored as a row is a typed container the row element meets. The
store records what it admitted (`ListLiteralInfo.stored_rows`), and the
store's own compatibility check reads that verdict instead of judging the
list again. A list with an undecided element reaches only a
consumer that named the node (`PendingNums.list_sink`: a subscript or method
receiver, `print`, a second name, a row read bound to a name, a `for`
statement's iterable unless the loop variable is read after the loop --
`TpyForEach.var_live_after`, TODO.md slice (7d)), a declared
slot the value is then coerced to that holds a typed container of numbers,
or, as a literal-element view (`PendingNums.adaptive_view`), the arguments
of a call whose candidates are scored or whose one candidate is generic
(`CallAnalyzer.open_call_args`, an `OpenCallArgs` scope on
`SemanticContext.open_call_args`); `_pending_gate` settles the cells for
every other consumer. Every path that scores candidates opens that scope
(user-function and builtin overloads, constructor and method groups, the
overloaded `raise` constructor, a record's operator dunder) and so do the
single generic method and the inferred generic record constructor. The
candidates are scored with nothing decided (the pure query of
`docs/OVERLOAD_DESIGN.md` "Undecided container arguments"); the ONE receive
step then takes the winner's arguments (`CallAnalyzer.receive_winner_args`):
a generic winner's resolved parameters decide the arguments as a generic
call's do (the scope's `resolved` flag, which also lets a resolved view such
as `Iterable[T]` decide), any other winner's parameter is a declared slot
(`OpenCallArgs.receiving`), so each container the scoring left open meets it
through its slot step (`analyze_arg_at_param`, with the scope no longer
handing it open) and the coercion decides it there -- what a call to that
one function does. The scope is a value: the gate and the coercion find the
scope that owns a node or a cell (`SemanticContext.call_scope_of_node` /
`call_scope_of`), never "the innermost one". An empty container written as
an argument (`[]`, `list()`, `{}`, `set()`) gets a record from the scoring
analysis; when the winner's slot step types it, that record takes the
slot's decision, or is dropped when the slot gives a typed container
(`ExpressionAnalyzer._drop_decided_literal`). Leaves
still open when a generic call ends are settled then, as an argument to
the call; a non-generic winner leaves nothing to settle, as a call to
that one function would; under an overload trial nothing is collected or
settled. A value that holds leaves by value -- a
tuple read from a list of tuples -- passes one composite gate
(`ExpressionAnalyzer._pending_composite_gate`, over
`pending_num.value_leaves`): a consumer that named it (the receiver of
`xs[0][1]`, `print`, a tuple unpack, which binds each target to its leaf,
a comparison operand) sees it undecided, every other settles all its
leaves; the declarations, unpack targets and return values that hold such
leaves are rewritten when they settle (`PendingNums.defer`). A target bound
to such a leaf without a value of its own -- a `for` head, a tuple-unpack
target -- is a local first bound over a pending read (`y = xs[0]`): it gets a
derived cell (`PendingNums.derived_binding`), so a store into it
never widens the container; a later `for` head declaring the same name
takes the name and the earlier cell settles with the function
(`FunctionTrackingState.pending_unowned_cids`); when the loop ends its head
cells hand the name back (`PendingNums.retire_loop_heads`). A head that
rebinds an existing local joins its cell when it has one, else is judged
against it once both settle (`_check_loop_var_rebind`). The deferral waits for every leaf of the types it names, and a type recorded at a value
that holds a row -- a call's signature at the element
(`PendingNums.when_elem_known`), a local bound to a row (`row = g[0]`) --
is recorded again once the rows' list types are resolved
(`FunctionTrackingState.after_list_resolution`), since that happens after
the settle. That is the single-pass rule numeric locals have
(this module's docstring: nothing is analyzed twice; a use that needs the
type decides it and a later wider store names that use), chosen on
2026-09-29 over re-analysis to a fixed point (TODO.md "Whole-function slot
and element facts"). The slot is the gate's parameter:
`ExpressionAnalyzer.analyze_at_slot` is the analysis whose caller coerces
the value to the hint, and a select or a tuple literal analyzed that way
hands the promise to its operands and elements, which are the values the
slot receives. Which slots hold such a container is ONE predicate,
`PendingNums.slot_containers` (the slot itself, an annotated list local,
the member of an optional slot, each member of a union slot), read by the
gate, by the decision and by the diagnostic spelling of the stored list
(`TypeCompatibility.diag_type`). The typed container decides the element in
ONE place, the coercion check (`TypeCompatibility._list_at_container` ->
`PendingNums.meets` / `elem_context`): the container's element is paired
with the tree part by part (`fits_container`; a part that holds no number
must be compatible as it is, and is then taken at the container's type),
each leaf's container type is one more the leaf holds, the leaves settle,
and each must then equal the container's, so a container confirms or
widens and never narrows. The whole candidate is validated before any leaf
is decided. That check decides only
under its `commit` argument, which `check_type_compatible` -- the call that
produces the coercion -- passes (and `list_at_slot`, for a select operand
the select's own coercion no longer reaches), and which `_check_compat`
hands down only where it peels a wrapper off the same value and slot,
pairs a tuple's elements, or re-checks the union member that admitted the
value; a query (`is_type_compatible`), a probe inside a producing check
and a check inside an overload trial get the verdict alone. A list handed
out undecided that no coercion reached is settled at its statement's end
from what it holds (`FunctionTrackingState.awaiting_container`, per
function state so a generator expression's body leaves its statement's
alone). A list whose first binding holds typed values has no cell to
widen: it is settled at that binding (`PendingNums.decide_at_birth`), as
a local first bound to a typed value has that value's type, and every
later store, container and generic context must fit it.
How a list method or a protocol uses the element -- not at all, as a
value in or out, inside another type, as values the list then holds
(`extend`, `__iadd__`: each is a store, `PendingNums.store_elements`) -- is
asked of the stub by the one container classifier
(`tpyc/sema/list_elem.py`, below).

An empty list (`[]`, `list()`) bound to an unannotated function local has
no family until something gives it one, so its cell is born at the first
evidence. `PendingNums.cell_list` answers "a cell list, born or not" -- the
cells, or the record of an empty list that may still take them
(`seedable`) -- and every store and context site switches on it once. One
birth helper (`PendingNums.new_tree`) serves the literal binding
(`StatementAnalyzer._bind_list_elem_cell`, a comprehension of rows
included, whose one row record is its element's) and the lazy birth alike:
a literal starts a default-based cell, a typed value decides it there, so
an empty list behaves as the literal its first value would have written --
a tuple or a row seeds a tree as `[(1, 2)]` / `[[1]]` would. The
evidence is a value stored into it (`seed_by_store` / `seed_by_stores`,
reached from the store chokepoint `LocalTypeDeduction.observe_store`, a
subscript store through `store_value`, and `store_elements` for `extend` / `+=`), a typed container
it meets under `commit` (`seed_by_context`, from
`TypeCompatibility._empty_list_at_container`, which also takes a declared
numeric view, and from the select pin), or a list literal it is rebound to
(`share_cell`). A value the sink let through pending because the list was
seedable, which then seeded nothing, is forced in one place
(`PendingNums.unseeded`). The alias and rebinding edges
(`ListLiteralInfo.source_literal_id`) point one way and are no rooted tree,
so birth sets the cell on every record connected to the seeded one
(`PendingNums._connected`, cycle-safe), and names the cell after the first
binding's record. A type taken before the birth -- a name read, or a
binding a loop scope restored -- still shows the unknown element; nothing
patches it in place: `list_cells` keys on the record, so any reader that
asks for the cells finds them, the cell-reading helpers (`list_as_known`,
`list_so_far`) replace the element, and finalization rewrites such a node
to the record's resolved type (`SemanticContext.set_expr_type` records it,
`LocalTypeDeduction._finalize_pending_in_bindings`). Lists no cell
covers (module-level, non-numeric, and an empty list a nested body stores
into first, `BUGS.md#empty-list-nested-first-store-rejected`) keep the
older element record on `ListLiteralInfo` and its read guard; no
function-local list whose element holds numbers reaches that path.

Dict and set literals bound to an unannotated function local take the same
cells, and the three kinds are ONE family. A container literal's type is a
`PendingContainerType` -- `PendingListType`, `PendingDictType`,
`PendingSetType`, written or empty -- carrying its record's `literal_id`
and the steps to its parts (`STEPS`: `ELEM` for a list or set, `KEY` /
`VALUE` for a dict); its record is a `ContainerLiteralInfo` (the list's
subclass adds the storage facts, Array or list), and the kind is the
type's class. Every record lives in ONE table by its literal id
(`SemanticContext.container_literals`), a function's records and its
names for them in one list and one map (`pending_resolutions`,
`variable_to_literal`); work for one kind filters that table (the list
storage facts through `list_literal`; the resolver resolves the lists
before the dicts and sets that may hold them). What differs per kind is a
fact of the pending type's class: its steps, the containers it is declared
as (`declares`), the literals it is written as (`written_as`), how a hint
spells it (`HINT_NAME`, `INITS`) and its empty record (`new_record`). A record's TREE is its pending type (`pending_type()`), so a
dict, a set and a list are rooted alike and every walk (`tree_leaves`,
`map_parts`, `zip_parts`, `at_path`, `path_words`, birth's `_collect`, the
pairing with a declared container by `pairs_as` and `container_parts`)
descends tuples and container nodes by their steps. `container_cells` is a
record lookup by the literal id (`SemanticContext.container_record`); a
dict or set inside another container's tree is a node with a record of its
own (`part_of` names the container whose cells it shares), so a read of it
(`dd["a"]`, `ls[0]`) finds the cells by identity too. A store is ONE ENTRY
(`Entry`: a type and the written expression per step), so `store_value`,
`tree_store` and birth treat a list's `append`, a subscript store of any
kind, `add`, `setdefault` and the entries of a written literal alike;
`extend` / `update` / `|=` store their source's entries through
`store_elements`: the source is read open, a container inside its entries
(a row, an inner dict) is linked to the receiver's part (`_link_source`)
-- or, typed, must be what that part is -- and then its numbers settle,
and the runtime update helpers take the source at its own instantiation
and convert each scalar entry, losslessly only (`dict_update`,
`set_update`, `set_symmetric_difference_update`, each constrained by
`widens_to` in `runtime/cpp/include/tpy/type_traits.hpp`). A dict or set
has no storage decision once its leaves settle: a settled one reaches a
consumer that did not name it at its settled form
(`PendingNums.settled_form`, the container its parts spell; a list keeps
its pending type for the Array/list decision), and a method on any
container is resolved at `receiver_form` (the dicts and sets inside it
spelled), so no consumer needs a pending dict or set arm. What a container
method does with an argument that names a part -- insert it, or only look
it up -- is the stub's own declaration, `@native(..., args=...)` "stored" / "compared"
(`FunctionInfo.native_element_effect`), read by ONE classifier over the
three stubs (`list_elem.container_call`, parameterised by the stub's
type-parameter -> step map); a method that names a part -- by an argument,
or by a bound of its own on a class type parameter (`def sort[T:
Comparable]`, which builds no type: `ContainerCall.bounds_parts`) -- with
no declared effect decides the container first (`sort`,
`intersection_update`). Every method call on a cell container goes through
`MethodAnalyzer._cell_container_method`; an argument that names an
unsettled leaf is passed at that leaf (`PendingNums.part_leaf` /
`pass_at_leaf`: a literal adapts to it, a typed value goes through the
pending conversion to it, judged once the leaf settles; another numeric
family is refused), and so are the operand of `in`, the key of a
`d[k]` read and of `del` when the stub's `__contains__` /
`__getitem__` / `__delitem__` declares an effect, so the shared
overload resolver needs no rule for a pending LEAF (its one pending rule
is for an undecided CONTAINER argument, `docs/OVERLOAD_DESIGN.md`
"Undecided container arguments"). A list has no
`__contains__`: `in` compares with the part its `__iter__` yields
(`list_elem.iterated_step`), a lookup as its `remove` / `index` /
`count` declare. A looked-up value is passed at the leaf only when the
part holds it losslessly so far; any other (a wider width, an `int`,
the other family, a pending local, a part that is no single number)
decides the container first, at every lookup spelling of the three
kinds, methods included (`PendingNums.lookup_decides`, asked by
`ExpressionAnalyzer.decide_for_lookup`), so the lookup then takes the
path a decided container takes and never converts its operand down; a
looked-up value reaches its leaf only while the part is open
(`PendingNums.lookup_leaf`). A `get` / `pop` default is handed back, not
compared (`ContainerCall.compares`), and stays a value passed at the
leaf. A call on a container
no cell decides -- an empty one, a module-level or non-numeric one -- goes
through
`MethodAnalyzer._join_container_method`, classified by the same
`ContainerCall`: the arguments that name every part are one entry stored
through `LocalTypeDeduction.observe_named_store` (the first numbers seed
the cells, anything else joins the parts), whatever the call does with
them. That path reads no effect on purpose: such a container is empty,
so the call's parts are its first evidence, or it is a module-level or
non-numeric one, whose parts are known and against which a looked-up
argument still type-checks -- it is not drift from the stub. An empty
container's `extend` / `update` / `|=` seeds through
`store_elements` on the cell path. The
resolved signature of such a call and of an in-place operator is recorded
again once the cells settle (`MethodAnalyzer._settle_elem_method_later`,
`StatementAnalyzer._resolve_inplace_later`), and a record resolves through
`finalize` of its tree (`_resolve_pending_dict_and_set_types`). An empty
container's first entry goes through one entry,
`LocalTypeDeduction.observe_store`: the cells take it (`store_value`,
which seeds through `seedable`), else the parts the container learned from
its uses join it -- the home of the module-level and non-numeric
containers no cell covers; the typed-context arms
(`mark_container_param_context`, `mark_container_return_context`) switch
on the cells once at their top.

Who owns what: the prescan decides which locals are pending, before the
body is analyzed. The `SemanticContext` holds the cells
(`pending_num_cells`), so a settle made inside an overload trial outlives
its rollback, as the scope it publishes to does. The per-function state
(`FunctionTrackingState`) holds the deferred operations
(`pending_num_deferred`) and the conversion placeholders that settled to no
conversion (`pending_num_splices`); a trial snapshots and restores them with
the rest of that state, so they resolve only outside a trial
(`SemanticContext.trial_depth`) -- a resolution inside one would be rolled
back and replayed. At the end, `settle_all` splices the empty placeholders
out of the body, checking that each was found, and `assert_settled` refuses a
body that still holds an unfilled one.

`slot_hint` holds the type-hint value. A `SlotHint` has one of two kinds:
DECLARED (the source states the slot's type; it converts an int into a float)
and INFERRED (the hint's type plus the unsubstituted pattern it came from, so
each position knows whether an inferred local decides it -- such a position
types what the value leaves open and converts nothing). The context carries one
(`SemanticContext.slot_hint_scope`); `ReturnSeed` (`type_ops`) builds every
argument hint from a call's return-hint seed. An INFERRED hint may be FILL-ONLY
(`SlotHint.fill`, its `fill_node` set): the one NON-GENERIC overload candidate
an inferred local alone would pick hands each argument its declared parameter
type that way. A fill-only hint belongs to its argument node alone -- only
`SemanticContext.slot_hint_at(node)` returns it, `expr_slot_hint` hides it, and
no projection keeps it -- and is retargeted to a ternary's arms and an and/or's
operands. It types a literal's or empty constructor's open positions (as a
plain inferred hint, `as_local`), seeds a generic call's or record
construction's arguments, and in `TypeOps.result_bindings` binds only the type
parameters that neither the arguments nor a `@type_param_default` bind. A
lambda gets none, as a declared local's probe gives it no hint. A generic
candidate takes the local's type as its return-hint seed like any generic call.

A hint's structure is its `shape`; the type params `shape` and `pattern` name
are in its `params`, each SEEDED (an inferred local decides the position) or
OPEN (`PatternParam.OPEN`: still being inferred -- a single known callee's own
type parameter, a declaration's `_`). An OPEN position types nothing: while
`shape` names one, the hint is not closed and its `type` is None, so a
consumer of the whole type (a conversion, an empty construction, a call
macro's expected type) sees no hint and an open hint is never published to
`slot_hint_scope`; only the shapes that read a hint's structure (a tuple's
elements, a container's type arguments, a lambda's parameters and result) take
its closed parts, through `map`, whose projection of an open part is again an
open hint (`open_params`). A callable slot that is open is handed to the
argument it fits as declared, its open params the positions any type fits at
(`as_callable_fit`, `fitting`); the slot's `NodeBinding` carries only what one
argument node takes alone (a fill-only scope, the element-fed positions). The
per-argument operation of a single known callee, `CallAnalyzer.open_arg_type`,
types an argument under its parameter with the call's open params open (or
fits it at a callable parameter, `_callable_arg_type`); the call driver
(`_infer_arg_types_in`) and a holed declaration (`deduce_holes`, each `_` a
fresh type parameter) both go through it. Overload trials rank by closed hints
only (`seeded_arg_hint`).

A holed declaration keeps its written annotation (`WrittenAnnotation`: the
parse-form ref, its holes by site, the type parameters in scope,
whether a class body admits a bare `ClassVar`, and the resolver of the module
that wrote it, which resolves it wherever a macro places it) -- `TpyVarDecl.written_annotation`, a field's by name on
`TpyRecord.written_annotations`. The first resolve admits each `_` as a
`TypeHole` and defers construction checks on the parts holding one. Once
the binder fills the holes (`TypeOps.fill_type_holes`), the annotation is
resolved again as written (`TypeResolver.resolve_written`), each `_`
replaced in its slot by a `TpyResolvedRef` of its filled type (a raw int at
an `Array` length): every resolver construction rule, warning and refusal
meets the filled annotation exactly as it meets the spelled twin, with its
texts and locations, reported through sema
(`TypeOps.resolve_filled_annotation`); a field's marker assertion runs
after the types seal, as the spelled field's does. A field's `_` is filled
before that, at registration, from the type the early default typer gives
its default (`registration.field_hole_type`, a call typed by the class its
callee resolves to); the analyzer judges every field and parameter default
later, once, in `resolve_defaults` (`sema/default_judge.py`, the managed
fact `DefaultDecl.judged`), and every declaration and call reads that
judgment.

### Circular imports

The sema top-level import graph is a DAG except for one pair:

```
methods.py --(top-level)--> calls.py
calls.py   --(lazy)-------> methods.py    # cycle
```

`MethodAnalyzer` is invoked from `CallAnalyzer.analyze_call`
(the `super()` dispatch branch) and `CallAnalyzer._inline_function_call`
via `from .methods import MethodAnalyzer` inside the method body.
The inverse direction (methods depending on calls at module load)
is load-bearing; both modules hold a `CallAnalyzer` /
`MethodAnalyzer` instance and call each other at analysis time.
This is the only genuine cycle; other lazy imports have been
hoisted to the top of their respective modules.

### Why `calls.py` is one module

`calls.py` is ~3400 lines with a single `CallAnalyzer` class
(~50 methods) plus ~20 module-level helpers. The class dispatches
on `TpyCall` shape -- record constructor, generic function,
builtin overload, special builtin (`isinstance`, `tpy.copy`,
`own_iter`, `try_parse`), dunder (`__init__`, `__call__`),
macro, fn/callable value, recursive-union constructor, expression
callee, etc. The methods share:

- `self.ctx` (SemanticContext) and its many fields,
- `self.type_ops`, `self.expr`, `self.protocol_checker`,
  `self.compat`, `self.deduce`, `self.methods`,
- the module-level helpers (`validate_generic_defaults`,
  `validate_type_param_bounds`, `_enrich_literal_types`) which are also
  imported directly by `methods.py`, and the argument binding
  (`sema/arg_binding.py`: one `bind` per call, read through
  `CallAnalyzer.bind_args` / `commit_args`; the arguments
  `receive_winner_args` receives are the binding's slots, its filled
  defaults among them). A call holds ONE argument list: the source as
  written until its first commit, then the parameter-ordered layout
  (defaults filled, `*args` packed, the `**kwargs` region last) its
  committed binding describes by indices and names. What the call was
  written with is derived from the two (`source_view`) whenever it is
  bound again, so any rewrite of an argument node in place survives; a
  layout change goes through `commit_args` or `relayout` only
  (`sema/test_arg_binding.py` scans for any other writer). A step that
  does not commit (`SemanticContext.slot_step_commits`: an overload
  probe, a query) binds and reads: `commit_args` hands it a detached
  layout with no default filled and the call keeps what was written --
  a builtin's `key=` / `reverse=` included, which the ranking reads
  placed by position. Only the committing step lays the call out, and
  only there does `receive_winner_args` receive filled defaults.

Every per-call callee view (a `FunctionInfo` copy of its root's signature,
`canonical_fi` set) carries the `CallBinding` it was built by -- the record
declaring the root at the call's receiver (`owner`), the class arguments of
that record, the root's own function arguments and per-parameter
refinements -- written by the one binder (`typesys.bind_view`) where the
view is built, never re-derived by a reader. `sema/call_binding.py` checks
it: under `TPY_ASSERT_CALL_BINDINGS` (on under the test harness) every
view an analyzed module holds -- on its parse nodes and on the resolution
results they hold (`ResolvedBinop`, `ResolvedUnaryop`, `PropertyInfo`) --
must have its root's parameters under that binding, an owner that is the
record declaring the root at the binding's class arguments
(`TypeOperations.binding_owner`), and no argument for a type parameter
neither that record nor the root declares. Its result must be the root's
result under the same substitution its parameters take
(`call_binding._bound_type`), for every bound view but a constructor's,
which hands out the record it builds rather than its `__init__`'s None.
A free function binds no owner and no class arguments. A protocol
requirement's view is bound at the protocol it is called through, a
field constructor's at the class it builds; no record declares either
root, so neither owner is checked. A requirement's root is already the
protocol's declaration at its arguments, so its view binds no class
argument.

Splitting `CallAnalyzer` by call-shape would either require mix-ins
(all assembled back into one `CallAnalyzer` -- no structural gain)
or delegate objects each holding the same 6-way dependency set. The
module-level helpers could move to a `call_utils.py` but that is
cosmetic. Left as one cohesive module.

## Safety techniques

- **Conformance tests** in `tpyc/test_type_def_registry.py`:
  `PRIMITIVE_SNAPSHOT`, `ENUM_SNAPSHOT`, `FACTORY_SNAPSHOT`,
  `PROTOCOL_SNAPSHOT` pin intrinsic per-qname behavior
  (`is_value_type`, `is_send`/`is_sync`, `subscript_borrows`,
  `to_cpp`, trait accessors, factory param-kinds, per-protocol
  `cpp_concept` / `is_marker` / `is_readonly` / method-name set).
  Compared against the live `TpyType` instance; values are
  independent of the implementation path.
- **Registry-vs-runtime value-type parity** in
  `tests/test_runtime_value_type_parity.py`: `is_value_type` is
  decided twice -- by the registry for the front end and by
  `tpy::is_value_type` in the C++ runtime for every generic body --
  so the test re-derives both lists (each TypeDef rendered through its
  own `cpp_formatter` -- or, for the dict views, which are spelled from
  their stubs' `@native` names, through its factory and `to_cpp()`
  once an empty compilation has attached the stub records -- and the
  specializations found by scanning every header under
  `runtime/cpp/include/tpy/`) and fails on a value type
  the runtime would give a mutable `T&` slot. The same scan holds
  the `is_send` / `is_sync` overrides, which default to
  `is_value_type` and so must spell out a False.
  `T*` -- the borrow form the runtime mints for a non-value `T` --
  is the one declared exception; user value
  records are out of scope, since codegen emits their
  specialization next to the struct. A runtime type declares its own
  value-ness beside its definition (`span_iter.hpp`, `slice.hpp`,
  `range.hpp`, `varargs.hpp`, `dict_ops.hpp`); `type_traits.hpp`
  holds the trait machinery plus the rows for types with no defining
  header of ours (the `std::` types, the enum-kind default).
- **Byte-identical generated C++** at any boundary: every case under
  `tests/cases/**/expected/` has pinned `include/*.hpp` and
  `src/*.cpp`, compared in the comp phase. The exec phase (build +
  run) skips via a local content-addressed cache keyed on the actual
  generated C++ plus toolchain, so changed codegen always re-execs --
  there is no fingerprint-collision blind spot. `pytest --force-exec`
  re-runs exec for every case regardless of that cache.
- **Root `conftest.py` autouse fixture** activates a stand-in
  compiler (`_TestCompilerContext`) carrying the per-compilation state
  helpers read through `compilation_context` (an empty `RenderEnv`,
  protocol modules, return-exception names, the dynamic slice of
  `_type_defs`) and clears the module-level remainder before every
  test. See `TODO.md` for the state still module-level.
- **Durable review check.** Grep future PRs for
  `isinstance(x, NominalType) and not x.is_protocol` -- most sites
  want `x.is_user_record` instead. User records are the only
  non-protocol `NominalType`s that bypass the TypeDef/factory
  system.

## Performance tradeoffs

Most type dispatch in the compiler is now Python-level predicate
calls and `TypeDef` dictionary lookups rather than C-level
`isinstance` checks. The architectural win is real -- one place to
add/change behavior per qname -- but the move has a per-call cost
worth tracking on large projects.

**Known hot paths where the cost concentrates:**

- **`coercions.py:resolve_coercion`** -- linear scan over ~39 rules,
  each evaluating two predicates (`from_type(actual)` and
  `to_type(expected)`) plus an optional `type_match`. Pre-collapse
  this was one C-level `isinstance` per rule (roughly two machine
  instructions); now it's a Python function call plus a `type_def_of`
  dict lookup per rule (tens of instructions each). For a compilation
  with N coercion resolutions the overhead is roughly `N * 39 * 2 *
  (Python call + dict lookup)`. Unmeasured.
- **`type_def_of`** on every `is_*_type` call. Each hit is
  `qualified_name()` + `dict.get`, called from many predicates.
  `qualified_name()` is an instance-method indirection that branches
  per subclass.
- **Tag-based predicates** (`is_numeric_type`, `is_primitive_type`,
  `is_any_str_type`, ...) formerly were `t.tag in _TAGS_FROZENSET`
  (one attribute + one set lookup). They now compose
  `is_fixed_int_type(t) or is_big_int_type(t) or ...` with up to
  four `type_def_of` lookups per call.

**Mitigations available if measurement shows a problem:**

1. **Hash-table dispatch in `resolve_coercion`**: when both sides
   are qname-resolvable, the rule can be indexed by
   `(from_qname, to_qname) -> Coercion`. Fallback to linear scan
   only for rules whose side is `_match_any_side`. Could cut
   per-call cost by >10x.
2. **Per-instance tag cache on `NominalType`**: store
   `TypeDef.category` on the instance at construction (one
   `type_def_of` lookup per singleton, then O(1) attribute access
   thereafter). Would let tag-based predicates return to the
   original frozenset-lookup speed.
3. **mypyc**: the current shape (small pure predicates calling
   other predicates) is mypyc-friendly -- mypyc can inline
   predicate calls and specialize `type_def_of` dispatch. The
   Python-level overhead should mostly vanish under mypyc.
4. **Conservative profiling before optimizing**: the compiler
   isn't in a tight loop -- most work is I/O (reading source,
   writing C++) and semantic analysis that's dominated by other
   costs. Benchmark before assuming dispatch cost is the
   bottleneck.
