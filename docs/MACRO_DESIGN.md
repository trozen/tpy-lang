# Macro System Design

## Progress

| Phase | Description | Status |
|-------|-------------|--------|
| 1 | Class macros: `@class_macro` decorator, `ClassInfo`/`FieldInfo`/`TypeInfo` API, `__tpy__ = {"mod": "macro"}` marker, `@dataclass` replacement | Done |
| 1b | Macro kwargs validation: typed macro signatures with automatic validation via `inspect.signature` | Done |
| 1c | Generic `field()` handling: `Field` descriptor + `field()` function in macro module, `call_macro_field_function` infrastructure | Done |
| 2 | Call-site macros: `@call_macro` functions are handed the written argument syntax (`MacroArg`: expr + declared type) and return the replacement `TpyExpr`, which takes the call's slot before analysis, or an `ast.block` of statements (see "How Call-Site Macros Work"). Resolver macros (`@resolver_macro`) pick a plain call from the operands' types. Use cases: `struct.unpack` / `calcsize`, logging, query expressions (`asdict` / `astuple` are not supported yet: TODO.md "dataclass conversion") | Done |
| 3+4 | Source-based macro authoring: `quote()` / `add_method_from_source` for writing macro output as TPy source strings instead of AST builder calls | Done |
| 5 | CPython compatibility: `lib/cpy/tpyc/macro_api.py` backend targeting Python `ast` module | Dropped |
| 6 | TpyMini VM: tree-walking interpreter for self-hosted compiler | Not started |
| 7 | Builder-trace macros: `@builder_macro` / `@builder_method` / `@builder_returns` / `@builder_terminal`, `BuilderContext`, sema sub-pass. First use case: `argparse` | Done |
| 8 | Function macros: `@function_macro` on a free function or record method, `FunctionMacroContext` (read-only introspection + body mutation, `is_method`/`self_type` for methods), the expansion step of an import component's close (see "Phase order"). Motivating use case: local-variable type deduction | Spike (mechanism + mutation work and are tested; the type-resolution surface and the motivating use case are not yet built -- see below) |

### Macro System Future Work

Compiler-side macro infrastructure. Per-macro-module future work
(e.g. argparse's v2 list) lives with that macro's use-case section
below.

| Feature | Notes |
|---------|-------|
| Hygiene | Call macros: every binder an expansion builds is renamed and every name it builds resolves in the macro module (see "How Call-Site Macros Work"). A caller reference a binder captures is an error until macro references carry their binding identity (TODO.md "macro references carry their binding"). Class / builder / function macros: not yet |
| `--expand-macros` flag | CLI flag to dump macro expansions for debugging |
| Macro expansion trace in errors | Currently errors from macros point at the decorator site (user's class), not the macro source file + line. Diagnostics should include a trace: `in macro 'builder' at builder.py:6` so both the macro author and the user can locate the problem. Also applies to quote/add_method_from_source errors. |
| `static_read()` | Compile-time file I/O (e.g. reading `.proto` schemas). Needs caching/rebuild triggers |
| `macro_note()` | Informational diagnostic hint (shown with related errors) |
| Macro ordering / composition | Multiple macros on one class, inner-to-outer application order |
| FieldInfo.metadata | Typed metadata for macro-specific field annotations (e.g. `proto.Field`) |
| API tightening | `set_match_args()` is boilerplate -- auto-derive from init params. More broadly, reduce exposed compiler internals; common patterns (field management, method generation, match support) should be automatic |
| Blocks where a value is needed | `ast.block` in `x = m(...)` and inside expressions; the statement forms are built ("Blocks" below). TODO.md "`ast.block` where a value is needed" |
| AST splicing in `quote()` | Embed computed `Expr`/`Stmt` objects into quoted source via `${expr}` syntax. Requires custom parse pass. Enables mixing static method shapes with dynamic AST fragments (e.g., computed comparison chains). Deferred -- f-string interpolation covers common cases |
| Top-level companion records / functions | Lift the module-level emission methods (``emit_record``, ``emit_function``, ``replace_call``, ``fresh_module_name``) from ``BuilderContext`` into a shared ``ModuleEmitter`` helper held by ``ClassInfo`` and ``CallMacroContext`` too. Lets a class macro generate sibling records and free functions next to the decorated class (e.g. a key enum for JSON field dispatch, or a factory helper). Implementable today -- the BuilderTraceExpander prototype already does the work; only the home of the API would change. Caveats: the emission ordering caveats in ``emit_record``'s docstring (skipped inheritance / value-type validation) apply here too |
| Nested companion types | ``cls.add_companion_type(name, ...)`` -- generate types nested *inside* the decorated class (rather than as siblings). Requires nested-class support in parser/sema/codegen first; the top-level companion item above is the simpler precursor |
| CPython macro compat | CPython backend for macro API was dropped -- maintaining parity between compiler AST and CPython `exec`-based codegen (frozen fields, factory defaults, `super()` in exec'd code) was not worth the effort. Could be revisited if CPython test coverage of macro-generated code becomes important |
| Eval Final-typed kwargs | `BuilderContext.eval_literal_or_final()` advertises Final-constant support but the resolver returns `_UNSET` for any name today. Threading the module's Final-init expressions through to the expander would let macro authors accept `Final[str]` etc. as kwarg values |
| ~~`macro_deps` for builder-trace macros~~ | Done. `_populate_macro_deps` now also fires for any imported module that has `@builder_macro` classes registered, and binds the dep module name itself (via `bind_module`) so synthesized code can use the qualified form (`sys.argv`, `tpy.copy`) |
| Branch-aware terminal proof | Builder-trace v1 forbids tracked symbols inside conditionals/loops; a structural check that every reachable path contains exactly one terminal would relax this |
| Cross-function builder helpers | Allow factored helpers (`def add_common(parser): parser.add_argument(...)`) via a decorator that marks the parameter as a tracked builder symbol the macro can dispatch into |
| Builder state caching | Cache top-level builder-trace state by binding name so e.g. `ArgumentParser(parents=[base])` can replay `base`'s registrations -- prerequisite for `argparse` `parents=` support |
| ~~Move builder-trace expansion to a dedicated pre-pass-6 pass~~ | Done. Every eager expansion -- the top-level builder trace first, then function macros and builder traces over one worklist of written and emitted definitions -- runs when the import component closes (`SemanticAnalyzer.expand_bodies`, a step of `close_component`), before any body or module statement is analyzed. Synthesized records / functions appended via `emit_record` / `emit_function` are analyzed like user-written ones, so emitted method bodies get full sema treatment (overflow checks, mutation facts, type resolution). **Unblocks** the typed-union variant of argparse subparsers (Option A: store `_subcommand: A \| B` + emit `@property` forwarders that match over it). Side benefit: synthesized `__init__` member-init lists now use `std::move(field)` for non-value-type fields instead of a copy. Smoke test: `tests/cases/macros/builder_method_body/`. The pre-existing caveats on `emit_record` / `emit_function` (skipped inheritance / value-type / factory-default validation, missed `_normalize_function_info_refs` and `_analyze_class_constants`) are unchanged by this move |
| Cascade-close for `@builder_returns` sub-builders | Done. Sub-builders spawned via `@builder_returns` track their parent (`_TrackedSymbol.parent_var`); when the root `@builder_terminal` fires, every descendant is closed transitively. Without this, sub-builders that never reach their own terminal trip the "trace never closed" check (they're not supposed to have terminals -- they contribute to the root's). Required for argparse subparsers (`add_subparsers().add_parser(...)`) |
| Default `__init__` auto-injection on `emit_record` | Done. `emit_record(name, fields, methods=...)` now auto-injects the default positional `__init__` unless one is already present in `methods`. Previously a non-empty `methods` list disabled the default-init synthesis, forcing macro authors to either re-implement init or skip extra methods. Lets builder-trace macros emit property forwarders / helper methods alongside the auto init (used by argparse internally; when the body-analysis hook above lands, this is the natural callsite for forwarder emission too) |
| `_build_default_init` Union exception | Done. The framework's default `__init__` skips Own-wrapping `Union[A, B]` field params (uses the bare type as the param so codegen lowers it to pointer-variant; Own-wrapping rendered the param as `value_variant&&` which the auto-generated body's `to_value_variant` call couldn't ingest). Mirrors the convention user-written ctors follow for union-typed fields (`s: A \| B`, not `s: Own[A \| B]`) |

---

## Goals

- Enable library-level code generation without compiler changes
- All macro definitions must be valid Python (runnable in CPython)
- Three macro kinds: class macros (Phase 1), call-site macros (Phase 2), builder-trace macros (Phase 7)

## Architecture (Phase 1)

### Key Files

| File | Purpose |
|------|---------|
| `tpyc/macro_api.py` | Public API: metadata (`ClassInfo`, `FieldInfo`, `TypeInfo`, `BuilderContext`), builders (`ast`, `types`), type aliases (`Expr`, `Stmt`, `Function`, `Type`), decorators (`class_macro`, `call_macro`, `resolver_macro`, `builder_macro`, `builder_method`, `builder_returns`, `builder_terminal`) |
| `tpyc/macro_loader.py` | `MacroRegistry`, `validate_and_call_macro`, `call_macro_field_function`, `expand_call_macro`, `validate_builder_macro`, `expand_builder_method`, `expand_builder_terminal` |
| `tpyc/sema/call_expander.py` | `CallExpander` -- the call-macro expansion walk (run by `expand_bodies`): the one callee lookup per call site, hygiene, the held diagnostics of a failed expansion and the staged helpers (`tpyc/sema/call_sites.py` holds the verdicts a site keeps) |
| `tpyc/sema/builder_trace.py` | `BuilderTraceExpander` -- the expander (run by `expand_bodies`, see "Phase order") that detects builder constructor calls, dispatches method calls to handlers, and splices synthesized records and parse functions back into the module (Phase 7). |
| `lib/tpy/_macro_helpers.py` | Shared macro helpers: `build_init`, `build_eq`, `build_repr`, `build_hash`, `build_order` |
| `lib/tpy/dataclasses.py` | `@dataclass` class macro, `Field`/`field()`; `asdict`/`astuple` are a located "not supported yet" error |
| `lib/tpy/enum.py` | `Enum`, `IntEnum`, `auto()` -- resolved via import tracking, not yet macro-driven |
| `lib/tpy/argparse.py` | `ArgumentParser` builder-trace macro (Phase 7); first user of the `@builder_macro` mechanism |

### How It Works

1. Parser sees `from dataclasses import dataclass` -- treats it as a regular file import
2. Compiler discovers `lib/tpy/dataclasses.py` via normal module resolution
3. Before parsing, reads the module's `__tpy__` settings -- `"mod": "macro"`
4. Loads it via CPython into `MacroRegistry` (not compiled to C++)
5. During sema registration, `_apply_class_macros()` looks up the macro and invokes it
6. Field defaults that are calls to macro-module functions (e.g. `field()`) are
   called via `call_macro_field_function`, returning descriptor objects (e.g. `Field`)
   stored on `FieldInfo.default_obj`
7. The macro receives a `ClassInfo` wrapper, inspects `default_obj` on fields,
   adds methods, sets flags
8. `ClassInfo.apply_to_record()` writes mutations back to the `TpyRecord`
9. Macros that depend on the *final* method set (e.g. `@total_ordering`
   choosing an anchor among ordering ops a peer macro may have added)
   call `cls.defer_until_macros_complete(callback)` from their eager
   handler. After all eager macros have run, `_apply_deferred_class_macros()`
   invokes those callbacks with a fresh `ClassInfo`, lets them mutate
   the record, and writes the results back -- so decorator order
   doesn't matter for composition with peer macros like `@dataclass`.
   The callback uses the `ClassInfo` it is passed: the eager handler's is
   closed by then (see "Copies")
10. Registration and codegen proceed normally

### Phase order

Every eager macro runs when its module's import component closes
(`close_component` in `tpyc/sema/analyzer.py`, called by the compiler for
every import component, a single module too). Each step below runs for
every member of the component before the next step starts:

1. **Prerequisites.** Every member has registered its declarations (class
   macros already ran there, at class registration) and typed its
   constants; the declarations are settled, an import cycle's defaults
   resolved (fields, then parameters, then overload copies, each stage over
   every member) and the declared type arguments checked against their
   bounds.
2. **Expansion** (`expand_bodies`). The module level first: its call
   macros, its builder trace, then the call macros of the trace's output;
   then one worklist over every method and free function: the function
   macros of every definition of a round (written or emitted by an earlier
   expansion) run first, then per definition its call macros, its builder
   traces and the call macros of their output, exactly once. A definition that keeps emitting
   definitions is refused after a fixed number of rounds. Last, the body
   type references (local annotations, a call's type arguments, nested-def
   signatures) are resolved on the expanded bodies, each in its
   definition's scope, and the `await`s in conditional positions are
   desugared over every expanded async body.
3. **Facts on the expanded tree** (`publish_body_facts`): first whether
   each def is a generator (a macro may add or remove a `yield`) and what
   follows from it -- the generator refusals, the `Iterator[T]` return and
   its yield type, a frame's argument retention, a generator's default
   arguments; then each class's C++
   member order (the order its final constructor initializes its fields
   in), the `__enter__` self-borrow verdict, the `__del__` / `__move__`
   checks, the `raise ... from` warnings, the generator `return value`
   check, the module's header-genexpr verdict and the globals some
   function rebinds. This is the module's `expanded` fact seal.
4. **Module-level statements**, then (after the close) the bodies.

So every macro sees the declarations of its whole import component, and a
body is analyzed only once every macro of its component has run: what a
macro writes into a body is checked like written code. What a builder
emits is an ordinary module declaration -- bound in the module, visible to
the module's bodies and statements and importable by other modules. Two
limits: a signature or annotation of the same module naming an emitted
declaration is an unknown type (a local annotation too, although it is
resolved after expansion), and a same-module
`lookup_function_signatures` misses a name a *body* builder emits (a
module-level builder runs first, so its output is seen). Body type
references are checked on the expanded body: a written one that resolves
is resolved before expansion, so a function macro reads a local
annotation as its type; one that does not stays as written, and a line a
macro discards is never checked; what is left is resolved, or refused at
its line, once expansion is done, macro and builder output included. A
module `Final` constant's initializer is the exception: it is typed
before the close, so its references are resolved then.

**Macro-module state.** A macro module may keep Python state between
invocations (a registry a class macro fills, a list a function macro
appends to). Its contract is the execution order: modules are compiled in
CPython's load order, the order module discovery finishes them. Discovery
walks the imports depth first as CPython runs them, from the implicit
stdlib (or each `prepare` layer's roots, in the given order), then the
entry module: a package's `__init__` first, then each import statement in
source order -- its modules, then the submodules its from-list (or the
`__all__` a star import reads) names, in that order, a name the package
binds at that point loading none; a macro module, a macro-only package initializer
included, loads its `macro_deps` (transitively) at its statement -- a module
already loading skipped. A frontend module's imports load in the order the
frontend emitted them. The coroutine runtime an `async def` needs loads at
its first `async` module, before that module finishes. A module finishes
once its package initializers and all its imports have. The import
components are compiled in that finish order as far as imports allow:
imports are the only hard constraint (a `macro_deps` module is an import of
every module importing the macro module), and the import cycles come from
them. So the macros of a module CPython finishes
first -- an imported module outside the importer's cycle, an earlier
sibling import, the package initializer of a loaded submodule, a
`macro_deps` module -- finish before the next one's eager macros run.
The same order places the runtime inits: each import statement runs the
inits of what it loads, in CPython's order -- a module's package
initializers before it, a from-list's submodules after its module, a macro
module's `macro_deps` (a macro-only package's too) in its place, so
`import before, mac, after` runs `before`, `mac`'s deps, `after` -- and a
module at the first statement loading it. Limits:
- the members of one import cycle share each phase, in module-name order;
- a module's own class macros run after all its imports, where CPython
  interleaves them with the statements;
- the order holds within one `Compiler.prepare` layer, so a split that
  analyzes a module before one CPython loads earlier changes what it sees;
  a package initializer (compiled or macro-only) that appears for a module
  an earlier layer analyzed, or for a macro-only module it imports, refuses
  the reuse (`LayerReuseRefused`);
- the import wins over the load order: a package CPython finishes before a
  module that the imports force to compile first compiles after it (`D`
  imports `q.sub`, `q/__init__.py` imports `X`, `X` imports `D`: `q`
  compiles after `q.sub`), and when `pkg/__init__.py` imports `helper` and
  `helper` imports `pkg.sub` and reads state a class macro of `pkg` wrote,
  `helper` runs first and misses it, even when the class precedes the
  import (BUGS.md#package-state-read-while-package-loads);
- the implicit-stdlib front declares and closes its modules before it
  analyzes their bodies: the modules a front module imports join it (its
  `macro_deps` included), and so does what else loading it loads -- its
  package initializer, that of a macro-only module it imports, the
  `macro_deps` of a macro-only package -- but only where the component
  order already places that module before the front module (a package
  initializer before its compiled submodule; one the imports force later
  stays behind, BUGS.md#front-leaves-package-of-front-import). A front module the program imports
  late is analyzed with its import closure ahead of the program's earlier
  imports: with `import zzz` then `import tpy.extra`, where `tpy.extra`
  imports `aaa`, `aaa`'s class macros run before `zzz`'s (CPython: `zzz`
  first);
- a `macro_deps` module initializes at the macro import, so its import-time
  code runs before statements the importer wrote ahead of its own explicit
  import of it; under CPython `macro_deps(...)` imports the module there too,
  so both runs agree (whether this is the contract is still open,
  BUGS.md#macro-deps-init-at-macro-import); a target that
  imports the macro module runs the next target's init inside its own
  (BUGS.md#macro-deps-target-imports-macro-init-order), and a module that
  imports the macro module and is reachable from a target closes an import
  cycle (BUGS.md#macro-deps-edge-closes-cycle).
A plugin-owned dotted name names no package, even when a real package
shares its prefix, and is never a from-list submodule; a plugin-owned
package has no submodules, so a from-list of it (`from . import x` in a
module below it included) binds its names. To make a reader see
a writer whatever the layering, import the writer from the reader's module,
or name it in the reader's macro module with `macro_deps(...)`.

### How Call-Site Macros Work (Phase 2)

A call macro is a syntax macro: it rewrites the call before anything about
the call's body is analyzed (`tpyc/sema/call_expander.py`, a step of
`expand_bodies`).

1. The expander walks each definition (nested defs, lambdas and
   comprehensions push their scopes; a def's local set is taken once, from
   the written tree) and looks every call's callee up once: the caller's
   scopes (a local of that name shadows the macro, `global` names the
   module's), then the module's bindings and the builtins under them, then dotted
   paths through bound
   modules and re-exports. Arms whose test is a `True` / `False` literal
   (and its `not` / `and` / `or`) and decides them dead are not walked.
   A builtin that is a macro (`print`) is none where the module assigns its name
   anywhere, by any form or through `global`: the name is then the module's own in
   the whole file, as with a `def` or `class` of it (`ModuleBindings.assigns`; what
   never runs assigns nothing). An imported macro still expands there
   (BUGS.md#call-macro-name-binding-in-force).
   The head of a constant is judged where the constant stands instead
   (`check_head_binding`).
   Module `Final`s and class constants expand where the constant step types
   them, inside the constant context.
2. A macro call is handed a copy of its written argument syntax only:
   `MacroArg.expr` (and, for an f-string or a module `Final[str]`, its parts through
   `as_fstring()`, each with its format spec and whether it is static
   string storage). A call macro sees no argument types: reading
   `MacroArg.type` is a located error ("call macros see syntax only; choose
   by type in a @resolver_macro"); a choice by type belongs in a
   `@resolver_macro`, whose operands have types. `ctx.first_param` still
   gives the enclosing definition's first parameter with its declared type.
   Simple-typed keyword parameters (`str`, `int`, `bool`) are extracted from
   literals. `*args` / `**kw` at the call site are refused.
3. The expansion replaces the call in its slot (after hygiene, below) and is
   walked again, outermost first, so a pasted inner macro call expands at
   its real slot; depth 16 per site and a node cap per call the program
   writes, the helpers it emits included, bound the recursion. A call macro cannot see types its analysis decides:
   reading `ctx.expected_type` or `ctx.expected_slot` is a located error
   (choose by type in a `@resolver_macro`).
4. Sema then analyzes the expansion as written code: it behaves and renders
   as the hand-written expansion would (`r = m_id(q)` binds `P& r = q`).

**Contract.** The expansion must agree with the macro's CPython fallback
(the decorated function called with the runtime values): each argument it
pastes evaluates where the expansion places it; an argument pasted twice is
evaluated twice and one it drops is never evaluated -- nor analyzed. Both
are the macro's defect, not checked yet (TODO.md "call-macro argument paste
lint"). The order between arguments follows the evaluation-order policy.

**Failures.** A macro that raises does not stop compilation where it runs:
the call stays unexpanded and keeps its error and every diagnostic the
expansion emitted (`TpyCallLike.site`, a `FailedSite`); sema reports them if
and only if it reaches the call, so a failing expansion in an arm sema
decides dead (`mode = False; if mode: struct.calcsize("Z")`, a narrowed
`isinstance`) is never reported.

**Names.** Every name in an expansion has its meaning fixed by the API
call that built it; a name built any other way (a bare `ast.name("x")`, a
literal binder string, a name a quote spells) is a located error naming
the forms below. The forms:

| Form | Meaning |
|---|---|
| a pasted argument (`arg.expr`, and each node `ast.clone` copied from it) | the caller's syntax, resolving where the caller wrote it; a node the macro put into a clone afterwards is macro-built |
| `ast.fresh_tmp(hint)` | a generated name: a handle for any binder or read (`ast.name(h)`, `names=` of a quote), spelled when minted as `__tpy_m_<hint>` (suffixed `_2`, `_3`, ... among the module's generated names) under the prefix the compiler reserves, so no caller binding captures it or is captured by it -- a name the program itself spells `__tpy_m_...` is avoided, any other user name spelled `__tpy_...` is the user's error, not checked; never text -- `str(h)`, `f"{h}"`, `+`, `%` are errors |
| `ctx.module()` / `ctx.module("dep")` | the macro's own module or one its `macro_deps` declares, the root of a member access or method call (`ast.method_call(ctx.module("dep"), "f", ...)`), through a hidden binding (`<md:dep>` / `<mm:mod>`) no program can write; of a macro module only its call macros and resolvers |
| `ctx.builtin("len")` | the builtin, whatever the caller binds (a shadowed `iter` call or builtin value is not supported yet: BUGS.md#macro-built-print-under-caller-binding) |
| `ctx.caller_ref(name)` | the caller module's binding of `name` (or a builtin); a local shadowing it at the call, or a name the module does not bind, is a located error |
| `ctx.first_param` / `ctx.self_field(name)` | the innermost enclosing definition's first parameter; refused from inside a lambda or comprehension between the definition and the call |

The builders take the forms where a name goes: `ast.call(func, args, *,
kwargs=, type_args=)` (`func` a name form, a handle or any expression),
`ast.method_call(obj, m, args, *, kwargs=, type_args=)`,
`ast.lambda_([h, ...], body)`, `ast.raise_(E, args)` and
`ast.except_handler(E, h, body)` (`E` a builtin form or a member of a module
form). `ast.quote / quote_expr / quote_fun(src, names={...})` fill the
listed placeholder identifiers: a handle at a binder or a read, an
expression (a form, an argument) at a read. The two spellings build the same
tree, so a builder and a quote of one expansion behave alike.
`MacroArg.position` is the argument's written position (positional, then
keywords), for a macro that must keep the caller's evaluation order.

Boundaries a macro may not cross (located errors): an emitted helper's body
takes caller values only through its parameters (no pasted argument or
caller reference inside it); a `Helper` handle is valid only in the call
that emitted it; a constant initializer (module `Final`, class body)
expanding a macro takes no `caller_ref` and no generated name; a macro that
another macro's expansion calls takes no caller reference (the outer macro
passes the value as an argument); a dotted macro call is only
`module.macro(...)` (a longer package path is refused until
BUGS.md#dotted-package-path-binding); a call macro builds no `:=` (a
walrus the caller wrote, which the parser's order rule judged, may be
pasted; the macro binds with `ast.fresh_tmp` and an assignment in a block
or an emitted helper), and a pasted walrus moved into a comprehension's iterable
is refused as in written code; syntax kept from another call's expansion
is refused.

Generated names in the other macro kinds: a function macro's
`ast.fresh_tmp` handle is spelled when the module's generated names are
decided (after the last pass producing body syntax; a post-analysis
callback may reuse a handle but not mint one); a class macro's is spelled
at once, so it can also name a member (`ast.function(h, ...)`,
`ast.method_call(self, h)`). A builder macro deals in strings throughout:
its `ast.fresh_tmp` returns a spelled string (`__x_1`, as before handles),
beside its string-returning `fresh_module_name` / `emit_function`; a handle
another macro kind made, passed to a builder as a declaration's name, is
spelled at once.

**Blocks.** A call macro may also give statements, with an optional result:

```python
@call_macro
def clamp(ctx, x):
    v = ast.fresh_tmp("v")
    return ast.block(ast.quote("v = X\nif v > 10:\n    v = 10",
                               names={"v": v, "X": ctx.bind(x)}),
                     ast.name(v))

return clamp(n + 1)     # x = n + 1; v = x; if v > 10: v = 10; return v
```

`ast.block(stmts, result=None)` takes statements from `ast.quote` or the
`ast.*` builders. They run where the call stands, which must be alone on its
line or the whole operand of a `return`; anywhere else (`y = m(...)`, a call
inside an expression) a block is refused (TODO.md "`ast.block` where a value
is needed"). A block behaves as the body of a called function: the names it
generates end with it, and so do the borrows they hold. `return m()` of a macro
without a result is accepted where the function returns nothing.

In C++ the statements stand in braces where the call stood, without them where
they declare no variable, and a result under `return` is what the last of them
returns (the variables are called `py__tpy_m_x` and so on, shortened here):

```cpp
{
    int32_t x = ::tpy::add_check<int32_t>(n, 1);
    int32_t v = x;
    if (v > 10) {
        v = 10;
    }
    return v;
}
```

What the code generation has no C++ for yet is refused at the line of the call,
as in any other statement.

An argument goes into a block in one of two ways:

| | What it is | When it runs |
|---|---|---|
| `ctx.bind(arg)` | the argument's value, as a function's parameter has it | once, before the block's statements; bound arguments run in the order the caller wrote them, whatever the order of the `bind` calls, one that is never used included |
| `arg.expr` | the argument as written | where the macro puts it, as often as it puts it there |

What `bind` gives may be put in any number of places. It is a variable named
after the macro's parameter; `ctx.bind(arg, types.str)` declares it with a type
the argument has to fit, and only a string literal at `str` is then written in
place. Without a type a constant needs no variable and is written where it is
read: a literal, number literals combined by `+`, `-`, `*`, `<<` and `~`, a
lambda, and the name of a function, class or module that nothing else binds, bare
or through a module (`m.f`). A `Final`'s name and `1 / 2` get a variable.

`ctx.in_place(arg)` is `bind` for an argument that the block reads exactly once on
every path. It is written at that read, without a variable, where the read gives
the same value: a local or parameter of the caller that no other code assigns
while the block runs, or any argument where the read is the first thing the block
does -- the first operand of a call of a function -- and the others only hold a
value: none is converted to a type, which could raise before this one runs. A read
that is an argument of another macro may land anywhere, so it is no such read.
Elsewhere it is the variable of `bind`. With a type, `ctx.in_place(arg, types.str)`, only a string
literal is written in place; anything else gets its variable, which has that type.
`print` uses it, so `print(n, s)` has no variable and `print(n, g())` has one.

A diagnostic never names the variable, as the program has none: a type that does
not fit is said of the argument, and a copy into it goes "into a temporary".
A macro that returns an expression
cannot bind: the variable needs a statement.

Refused in a block, at the call and naming the macro:

| In the block | Instead |
|---|---|
| an assignment to an argument, bound or as written (`A = 1`, `A += 1`); changing the object (`A.append(1)`) is fine | copy it to a generated name first |
| an assignment to any other name of the caller | a generated name (`ast.fresh_tmp`) |
| `return`, `yield`, and a `break` / `continue` of a loop around the call | the block's result; loops of its own |
| `def` | `ctx.emit_function` |
| `import` | `macro_deps` |
| `class`, `global`, `nonlocal` | -- |
| `:=` the macro builds | an assignment to a generated name |
| `await`, `async for` or `async with` the macro builds | the caller writes the `await` in an argument |
| a block inside other syntax | the block is what the macro returns |

Limits:

- A bound argument has a type of its own, as in `a = <argument>`: `[]` and a
  choice between two lambdas are refused.
- A caller's `@nocopy` local that is bound cannot be given away as `Own`; paste
  `arg.expr` for that.
- A `:=` the caller wrote, pasted under an `if` of the block and read after the
  call, is refused without naming the macro. Bound, it works.
- A macro that swaps the callee of a call it was handed for a block macro and
  returns that call is refused; one that builds the call works.
- `raise A` and `except A` with a name put in for `A` (a bound argument or
  `arg.expr`) are refused; `raise A()` works.
- A `raise` in a block at module level is refused, as a written one there is.
- The name of a nested `def`, bound before that `def` runs, is refused only if
  the block reads it.

**Not supported yet.** Valid Python that a macro has no code for yet is
`raise MacroNotSupportedYet("log() with 'level='")`: *compiling log() with
'level=' is not supported yet*. `MacroError` is for what is wrong with the call. A `*` or
`**` argument, and a block where the call is only a part of its statement, are
refused that way by the compiler.

**A builtin that is a macro** (`print`) is a function to whoever calls it. No
message calls it a macro or names a function its expansion calls: *No matching
overload for 'print' with argument types (None)*.

An error sema finds in what a block's macro built ends in *(in the expansion of
call macro 'a', used by 'b')*; one in an argument is the caller's own and names
neither the macro nor the variable that holds the argument.

**Single evaluation.** A macro that returns an expression and reads an
argument twice expands to a helper call (one that returns a block uses
`ctx.bind`): `ctx.emit_function(name, params,
return_type, body)` with `params` `(handle, type)` pairs returns a `Helper`
handle (`ast.call(h, args)`, `ast.name(h)`; a keyword argument is labelled
by the parameter's handle). Equal definitions share one private function;
two different definitions of one name that the program both uses are a
located error; the helper is compiled only if sema reaches a call to it.
`struct.unpack` emits one helper per (operation, offset mode, format).

**Resolver macros.** `@resolver_macro(metadata=("digest",))` marks
`def f(ctx, *operands: ResolverArg, **kwargs: ResolverArg)`. At a resolver
call sema strips the leading metadata literals into `ctx.metadata`, types
each other operand without a target (`ResolverArg.type`, None for an operand
only its slot types: a lambda, an empty literal, a call inferring its type
arguments) and calls the resolver once; it answers `ctx.function(name)` (the
calling module's binding, an import followed) or `ctx.method(name,
receiver=i)` (`i` counted after the metadata), with `ctx.module_data` and
`ctx.error` available. The site becomes that plain call over the operands,
analyzed as written.

`ResolverArg.expr` is a copy of the operand after expansion, before analysis:
with `unit()` expanding to `6`, `select(unit())` shows the literal `6`, as
`select(6)` does, and `select(b.p)` a `TpyFieldAccess` even when `p` is a
property. That holds where another macro or a builder relays the resolver call:
the operand is shown as that macro left it. Editing an operand changes nothing.
A macro that needs the call as the caller wrote it is a call macro. In a module
`Final` or a class constant a macro call in an operand is still shown unexpanded
(BUGS.md#resolver-constant-operand-unexpanded).

 A resolver's operands are never taken by
address, so answering a function that takes an argument by address is a
located error. A local whose type is still being inferred (`k = 0`, `ys =
[1, 2]`) is shown at the type it has so far and left open; once it settles
the selection runs again, and a different answer is a located error asking
for the annotation. So a selection must be deterministic and free of side
effects over the operands and metadata: it may be re-run, each run over
fresh copies. Under CPython the decorated name re-runs the selection over
stand-in types (the value's class name) and makes the call: a documented
restriction, the stand-ins are not TPy's types.

### How Builder-Trace Macros Work (Phase 7)

1. Parser sees `parser = ArgumentParser(...)` -- parses as a normal call + assignment
2. `BuilderTraceExpander` runs in the expansion step (`expand_bodies`, see
   "Phase order"): the module-level statements first, then every
   record-method and free-function body, those a function macro or another
   builder emitted included, so synthesized records / functions are
   first-class participants in body analysis
3. The expander scans body statements for assignments whose RHS is a constructor
   call to a class registered as `@builder_macro` in the macro registry. The
   callee is the import the parser stamped on the written call
   (`resolved_import`): a call a macro rewrote or built is matched by that
   stamp, or not at all (BUGS.md#builder-trace-stale-callee-stamp)
4. Each match instantiates the macro state class and binds the LHS name as a
   tracked symbol. `__init__(self, ctx: BuilderContext, args: list[MacroArg])`
   stores macro-evaluated kwargs in plain Python attributes. Each method gets a
   `ctx` of its own; one stored in `self.ctx` is closed when its method returns
   (see "Copies")
5. Subsequent statements are walked linearly. Method calls on tracked symbols
   dispatch to the corresponding handler:
   - `@builder_method` -- void; mutates state
   - `@builder_returns(ChildClass)` -- returns a sub-builder; LHS becomes a
     new tracked symbol bound to a fresh `ChildClass` instance
   - `@builder_terminal` -- closes the trace, emits synthesized declarations
     (records and module-scope functions), and replaces the call site
6. Any other use of a tracked symbol (passed to a function, returned, indexed,
   used in a conditional, reassigned) is a hard error with a precise diagnostic.
   v1 also forbids the symbol appearing inside conditionals/loops/`try`
7. Synthesized records and functions are registered through the existing
   registrar (`registrar.register_record`, `registrar.register_function`) on
   terminal expansion, before normal sema continues -- this is what lets
   `args = parser.parse_args()` type-check with `args` as the synthesized
   record type
8. The original builder-call statements are deleted from the body; the rewritten
   body proceeds through normal `_prescan_and_analyze_body()`
9. Phase 2 (call-graph fixpoint) sees the synthesized parse function as
   ordinary; no special-casing in mutation propagation or codegen

### Macro API

Macros receive type info through thin public wrappers over compiler internals:

```python
from tpyc.macro_api import ClassInfo, FieldInfo, TypeInfo, class_macro

class TypeInfo:
    name: str                      # "int32", "list", "str"
    type_args: list[TypeInfo | int]  # an `N: int` generic binding is a plain
                                     # int -- match with isinstance(ta, int)
    is_optional: bool
    is_value_type: bool
    is_record: bool
    is_enum: bool
    enum_name: str                 # enum class name (only when is_enum)
    enum_members: tuple[str, ...]  # member names in declaration order (only when is_enum)
    _tpy_type: TpyType             # escape hatch for round-tripping

class FieldInfo:
    name: str
    type: TypeInfo
    has_default: bool
    default_expr: TpyExpr | None   # raw AST for programmatic use
    is_factory_default: bool
    loc: SourceLocation | None

    # is_factory left out: a factory when `expr` is one already
    def set_default(self, expr, is_factory: bool | None = None) -> None: ...
    def clear_default(self) -> None: ...

class ClassConstantView:           # a class-body Final / ClassVar (read-only)
    name: str
    type: TpyType | None           # None when taken from the value (bare `Final`, `_`):
                                   # class macros, deferred callbacks included, run at
                                   # the class's registration, before values are typed
    is_final: bool
    in_class_var: bool             # written inside `ClassVar[...]`
    loc: SourceLocation | None

class ClassInfo:
    name: str
    qualified_name: str            # "module.Name": the class's identity
    parent_qualified_name: str | None  # the same of its first base that is a class
    fields: list[FieldInfo]        # own fields only
    class_constants: tuple[ClassConstantView, ...]  # own class constants, not in `fields`
    type_params: list[str]
    parent: TypeInfo | None
    is_frozen: bool                # settable

    def add_method(self, func: TpyFunction) -> None: ...
    def has_method(self, name: str) -> bool: ...
    def get_parent_fields(self) -> list[FieldInfo]: ...   # their defaults cannot be changed
    def set_match_args(self, names: list[str]) -> None: ...  # kept until a later macro sets others
    def warning(self, msg: str, loc=None) -> None: ...
    def error(self, msg: str, loc=None) -> NoReturn: ...

class Signature:                                 # one version of a function or method; the marks count in `==`
    params: tuple[SignatureParam, ...]           # without the receiver
    return_type: TypeInfo | None                 # None when no return type is recorded
    is_readonly: bool                            # declared to run on a readonly receiver
    is_staticmethod: bool                        # also set on a classmethod, as in MethodInfo
    is_classmethod: bool
    is_consuming: bool                           # takes its receiver over (`self: Own[Self]`); an
                                                 # `@overload` stub has its implementation's receiver,
                                                 # whatever its own `self` says
                                                 # (BUGS.md#overload-stub-own-self-dropped)

class SignatureParam:                            # a tuple (name, type); the flags do not count in `==`
    name: str
    type: TypeInfo                               # as the body reads it (see "Type introspection")
    has_default: bool
    keyword_only: bool
    positional_only: bool
    is_variadic: bool                            # *args; `type` is the pack's
    is_kwargs: bool                              # **kwargs; `type` is the TypedDict
```

Call-site macros receive a `CallMacroContext` with call-site context and type
introspection:

```python
class CallMacroContext:
    # Call site context
    in_method: bool                                     # inside a method body?
    self_type: TypeInfo | None                          # current class (methods)
    first_param: tuple[Expr, TypeInfo | None] | None    # caller reference to the innermost def's first param (self for methods) + its declared type
    module_data: Any                                     # plugin's opaque per-module payload (FrontendModule.macro_data), or None

    # Type introspection
    # (a member's type is the one the compiler gives it at that receiver: `Box[int32]`, a
    #  subclass of it and a built-in generic answer with their type arguments filled in)
    def get_field_type(type_info, name) -> TypeInfo | None: ...        # field type (incl. inherited; the nearest declaration)
    def get_method_return_type(type_info, name) -> TypeInfo | None: ...  # method return type (incl. inherited; None when its versions return different types)
    def lookup_method_signatures(type_info, name) -> list[Signature] | None: ...  # every version of a method (incl. inherited); None if it has none
    def get_iterable_element_type(type_info) -> TypeInfo | None: ...   # what iterating the type yields
    def qualified_name(type_info) -> str: ...            # "module.TypeName"
    def get_record_fields(name: str) -> list[FieldInfo] | None: ...    # for match_args records; read-only
    def lookup_imported_name(name: str) -> TypeInfo | None: ...        # module-visible record/enum by name
    def lookup_function_signatures(name: str) -> list[Signature] | None: ...  # visible free function's versions; None if unknown

    # Name forms and emission (see "Names")
    def self_field(name) -> Expr: ...                    # caller reference self.<name>
    def caller_ref(name) -> Expr: ...                    # the caller module's binding of `name` (or a builtin)
    def module(name=None) -> Expr: ...                   # own module / a macro_deps module, a member-access root
    def builtin(name) -> Expr: ...                       # the builtin, whatever the caller binds
    def emit_function(name, params, return_type, body) -> Helper: ...  # params (handle, type); private helper, compiled once a reached call uses it
    def bind(arg) -> Expr: ...                           # an argument's value, run once before the returned ast.block's statements (see "Blocks")

    # Diagnostics
    def warning(msg, loc=None) -> None: ...
    def error(msg, loc=None) -> NoReturn: ...
```

A call macro's `MacroArg` is syntax only: reading `MacroArg.type` is a
located error (builder macros keep a literal's or a type reference's type,
read through `ctx.kwarg_type`).

A call macro has no destination type: it expands before analysis, and
reading `ctx.expected_type` or `ctx.expected_slot` is a located error. A
selection by type belongs in a `@resolver_macro` (TODO.md "`@resolver_macro`
receives the expected slot type").

`add_method` injects a `TpyFunction` AST node (power user API); the def is a
method of the class whatever the macro built it as (a quoted nested def, an
`ast.function` left at `is_method=False`), as is every method a builder's
`emit_record` takes. It is the one way a class macro adds a method: the list
of added methods is not part of the API.

#### Copies: what a macro may edit

A macro changes the program only through what it returns, adds, sets or emits
while its callback runs. What it looks at is a copy, and what it hands over is
copied into the program. So a node a macro keeps is the macro's own: editing
it later does nothing.

```python
KEPT = []

@function_macro
def keep(ctx): KEPT.append(ctx.body)

@function_macro
def poke(ctx): KEPT[0].reverse()          # another def: the first one's body is unchanged

@call_macro
def arg(ctx, x):
    x.expr.value = 8                      # the macro's copy; counts only where it is returned
    return x.expr
```

| What | The macro gets | What counts |
|---|---|---|
| `ctx.body` (function macro) | the body itself, its types resolved | the body as the callback leaves it |
| `FieldInfo.default_expr` of the class's own field | a copy | edits in place and `set_default` / `clear_default`, as the callback leaves them |
| a default from `get_parent_fields()` or `ctx.get_record_fields()` | a copy | nothing; the copy may be edited (a call macro) or cloned, then placed elsewhere |
| `MacroArg.expr` (call macro) | a copy | the returned expression or block |
| `ctx.bind(arg)` (call macro) | a name for the argument's value | the argument as the caller wrote it; edits of `arg.expr` do not reach it |
| `MacroArg.expr` (builder) | the argument itself | what the builder emits or passes to `replace_call` |
| `ResolverArg.expr`, `ctx.metadata` | a copy per run | the answer |

`add_method`, `emit_record`, `emit_function` and `replace_call` copy at the
call, so an edit of the def or the expression after it is not seen.
`set_default` is taken when the callback returns, so `e.value = 5` after
`f.set_default(e)` sets 5. Assigning `f.default_expr = e` does not change the
field. One def
(a module-level `ast.quote_fun`, an `ast.function` built once) may be handed
to several classes, records or functions: each gets its own copy, so `self.v`
is each class's own field, a parameter default reads each module's own
constant, and the macro's def is never changed.

**Names keep their module where a default is left alone.** With `VAL` 7 in
`dep` and 100 in `main`, and `d` the default `int32(VAL)` of a field in `dep`,
a class macro on a class in `main` gets:

```python
f.set_default(d)                          # 7: untouched, still dep's VAL

e = ast.clone(d)
e.args[0] = ast.name("VAL")               # 100: a new node, judged where it is placed
f.set_default(e)
```

A name is read in the module, the class body and at the line it was written,
whatever later macros did to the field it came from, and also within one
module:

```python
@keep                                     # keeps the default
class A:
    x: int32 = VAL                        # the module's VAL, 7

@place                                    # sets it on `y`
class B:
    VAL: Final[int32] = 60
    y: int32 = 0                          # 7, not 60
```

A name the macro edited means what it names where the default is placed; the
others of the same default keep their module. With another member, `Lim.RED`
made `Lim.BLUE`, `Lim` is still the one written. A name that cannot be read
where it was written is an error at the field it is placed on, or at the class
whose new method has it as a parameter's default.

A function or static method the default calls is likewise the one named where
it is written. That holds without a `place` too, for a factory a child takes
over from its parent:

```python
# dep.py, where make() returns 3          # main.py, where make() returns 100
@dataclass                                @dataclass
@make_from(source="Item(make())")         class Child(Parent):
class Parent:                                 pass
    made: Item                            # Child().made.v is 3
```

A factory calling a method of the class it is written in by its bare name
(`Item(size())` with `size` a static method of that class) is refused, there
and wherever it is placed; write `Item(Template.size())`.

A name a macro changes in a default and places as a parameter's default must
be bound before the new `def` runs, as a written one must.

The module a default is placed in must import the one it was written in, else
the C++ build fails (BUGS.md#moved-default-home-not-imported).

This holds for a default placed as a field's default (or a parameter's). In a
method body its module names are read in the new module
(BUGS.md#macro-moved-name-reads-new-module); a parent's class constant is still
the parent's. Likewise a pasted annotation
holding a `_`, such as `d: dict[Num, _] = {...}`, means the types of the
module that wrote it, as any annotation that resolved there does.

**A context is closed when its callback returns.** Using a class, call,
builder, function or resolver context afterwards, or a method kept from one,
is an error in the macro that uses it:

```python
@class_macro
def names(cls):
    cls.defer_until_macros_complete(lambda c: c.add_method(make(cls.name)))   # refused: use `c`

@builder_macro
class Make:
    def __init__(self, ctx, args): self.ctx = ctx
    @builder_terminal
    def build(self, ctx, args): self.ctx.replace_call(...)                    # refused: use `ctx`
```

*macro 'names' uses the class context of 'C' after its callback returned; use
the context passed to this callback.* Field views are not contexts: a class
macro may keep `cls.fields` and read them later (`set_default` on a kept view
then does nothing).

**Inherited defaults are read-only.** Other subclasses read the parent's
default too, so setting, clearing or editing it from a child's macro is
refused: *macro 'adjust' cannot set the default of inherited field 'x' of 'C';
redeclare 'x' on 'C' with that default* (*clear ... without a default*).
Setting it back unchanged is fine; a copy kept before a later macro of the
parent changed the default is no longer that default, and is refused.
(Redeclaring a field in a `@dataclass` subclass does not build yet,
BUGS.md#dataclass-subclass-redeclared-field-cpp-error.) A call macro cannot
change any field's default: *a call macro reads fields and cannot change the
class*.

**Factory defaults.** `set_default(e)` with `is_factory` left out keeps what
`e` is: another field's factory default, or a clone of it, stays a factory. An
explicit flag is taken as given, and belongs to the field: one expression set
as a factory on `a` and with `is_factory=False` on `b` makes `b` the written
`b: Item = Item()`, which is refused.

**An edit does not reach an `__init__` already built.** `edit` sets the first
field's default to 89 in place; decorators run from the bottom up:

```python
@edit                                     # runs second: P() has its 17 already
@dataclass
class P:
    x: int32 = 17                         # P().x is 17; a @dataclass subclass reads 89

@dataclass                                # builds __init__ from the edited default
@edit
class P:
    x: int32 = 17                         # P().x is 89
```

`set_default` behaves the same, and so do an edit in a
`defer_until_macros_complete` callback of a macro below `@dataclass` (17) and
one after the macro built its own `__init__` from `f.default_expr`.

**A macro's own data stays in its module.** A macro may set the fields a node
has (`node.value = 8`). Any other attribute is refused where the macro is
applied, a misspelled field (`node.vlaue = 8`) included: *macro 'mark' sets
'note', which is no field of IntLiteral; keep a macro's own data in its
module.* A node the macro built, or got from `ast.clone`, is no exception, nor
is one built while the macro module is imported.

What one macro tells another goes through the state of their module (see
"Macro-module state" for the order they run in):

```python
UNITS = {}                                # (class, field) -> unit

@class_macro
def unit(cls, *, field, name):
    UNITS[cls.qualified_name, field] = name

@class_macro
def show_units(cls):
    for f in cls.fields:
        if (cls.qualified_name, f.name) in UNITS:
            f.set_default(ast.str_lit(UNITS[cls.qualified_name, f.name]))
```

```python
@show_units                               # runs second: Timer().delay is "ms"
@unit(field="delay", name="ms")
class Timer:
    delay: str = ""
```

Keys that work: `cls.qualified_name` and the field name in a class macro
(`cls.name` is the bare name, which classes of two modules may share;
`cls.parent_qualified_name` is the base's key); in a function macro
`fn.module_qname` with `fn.function_name`, and with `fn.self_type.name` for a
method, as methods of two classes may share a name; within one module a written
node's `loc.line`, `loc.column`, `loc.end_line` and `loc.end_column` (`1 + 2`
and its `1` start at the same column).

Not checked: a write through `vars(node)`, an attribute on a list or a
context, and the names the compiler itself sets on nodes.

`TypeInfo.raw_type` is not covered: it is the compiler's own object
(BUGS.md#typeinfo-raw-type-reaches-internals).

A diagnostic that reads the installing macro (the warning for a synthesized
`__init__` that does not call its base's) names the macro that first
installed the def: a def an earlier macro installed, taken from the class's
record through `raw_type` and installed again, keeps the earlier macro's name
(BUGS.md#macro-reinstalled-def-names-first-macro). An error in an installed
body names no macro. In a quoted statement a class or function macro installs,
its line is the statement's line within the quote, read against the host file
(BUGS.md#quoted-readonly-method-error-line); a body built with `ast.function`
or `ast.*` nodes reports at the declaration it was installed into, and in a
call macro's emitted helper a statement or expression the installer stamps
reports at the call -- a def nested in the helper reports its own line within
the quote, read against the host file.

**Links come only from declarations.** An overload set's members and an
`@auto_readonly` method's twin are linked to each other by the compiler, when
it expands the record's final method set after the macros ran -- from the
declarations: quote `@overload` stubs and their implementation, or an
`@auto_readonly` method, and hand each over (`add_method`, `emit_record`). A
def handed over that already carries such a link -- one a macro set by hand,
or a method taken from the compiler's record -- is refused where it is handed
over (*macro 'add' sets an overload link on 'get'; write @overload on the
def in the quoted source instead*, or *... sets a readonly link on 'get';
write @auto_readonly ...*; a def the compiler named is "a generated
function"), at the class (class macros, eager and
deferred), the def (function macros; its class for a method a class macro
built with `ast.function`, which has no line) or the call that runs the builder
step or call macro (TODO.md "Macro diagnostics at the decorator line"). It is
located exactly where any other error raised at that site is, and has no line
only when the site has none after its fallback: a function macro on an
`ast.function` method falls back to its class, but a call macro or builder
step on a macro-built call has no location at all
(BUGS.md#macro-built-call-diag-no-line). Raised while
the macro runs (`add_method`, a builder's `emit_record` / `emit_function`, a
call macro's `emit_function`), it is a `MacroError` the macro may catch. It
covers a method a class macro adds, a record or function body a builder
emits, a call macro's helper or expansion, and the body a function macro
leaves -- every def in it, nested defs and generator-expression frames
included -- a field's default and the arguments of `replace_call`.
Migration: a macro
that set `overload_stub` / `clone_of` itself writes the decorators in its
quoted source instead.

Not yet: an overload set a builder's `emit_record` installs renders unlike its
class-macro twin (BUGS.md#builder-record-overload-render). For common patterns,
use the shared builder functions from `_macro_helpers` (`build_init`, `build_eq`,
`build_repr`, `build_hash`, `build_order`) to generate complete method bodies.

A macro may place one node at several sites of its output (`build_order` puts a
field access in both the `!=` test and the returned compare; `__init__`'s
parameter defaults are the fields' default nodes). Each site is an evaluation
of its own, so where unanalyzed macro output enters the compiler -- a class
macro's added methods with the fields' defaults, a builder's `emit_function` /
`emit_record`, a function macro's body -- every node met again is replaced by a
copy (`unshare`, `tpyc/parse/nodes.py`). A call macro's expansion is
unshared the same way: an argument it places twice is copied, and evaluated
twice (the macro's contract, above).

Builder-trace macros (Phase 7) receive a `BuilderContext` carrying macro-time
literal evaluators, code emission helpers, and diagnostics:

```python
class BuilderContext:
    # Diagnostics
    def warning(msg, loc=None) -> None: ...
    def error(msg, loc=None) -> NoReturn: ...
    @property
    def call_loc(self) -> Loc: ...
    @property
    def function_being_traced(self) -> str: ...

    # Macro-time literal evaluators (the primitives)
    def eval_literal_or_final(expr) -> object: ...
    def eval_sequence_of_literal_or_final(expr) -> list[object]: ...

    # Typed kwarg / positional extractors (over the primitives above)
    def positional_strs(args) -> list[str]: ...
    def positional_str(args, i) -> str: ...
    def kwarg_str(args, name, default=None) -> str | None: ...
    def kwarg_int(args, name, default=None) -> int | None: ...
    def kwarg_bool(args, name, default=False) -> bool: ...
    def kwarg_str_or_int(args, name, default=None) -> str | int | None: ...
    def kwarg_type(args, name, default=None) -> TypeInfo | None: ...
    def kwarg_list_literal(args, name, default=None) -> list[MacroArg] | None: ...
    def kwarg_macroarg(args, name, default=None) -> MacroArg | None: ...

    # Code emission
    def fresh_module_name(hint: str) -> str: ...
    def emit_record(name, fields, methods=None) -> TypeInfo: ...
    def emit_function(name, params, return_type, body) -> str: ...
    def replace_call(fn_name, args) -> None: ...
```

`AstBuilder` (`ast`) and `TypeBuilder` (`types`) are reused unchanged; emission
helpers thread synthesized records and functions through the existing registrar
so codegen sees them as ordinary declarations.

### Macro Module Format

```python
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (
    ClassInfo, FieldInfo, TypeInfo, MacroError, MacroNotSupportedYet,
    class_macro, ast, types, Expr, Stmt, Function,
)
from _macro_helpers import build_init, build_eq, build_repr, build_hash, build_order

@class_macro
def my_decorator(cls: ClassInfo, *, option: bool = False) -> None:
    # inspect cls.fields, cls.type_params, etc.
    # build methods via ast.function(), ast.assign(), ast.call(), etc.
    # add methods via cls.add_method()
    # set flags via cls.is_frozen, etc.
    # emit diagnostics via cls.warning() or cls.error()
    pass
```

Macro modules declare `__tpy__ = {"mod": "macro"}`. They are executed via CPython
during compilation and never compiled to C++. Import restriction enforces that
macros import only from `tpyc.macro_api` and other macro modules (files with
`"mod": "macro"` found in lib search paths). Dangerous builtins (`open`,
`exec`, `eval`, etc.) are also blocked.

## Use Cases

### 1. Pydantic-like model types

```python
@model
class Order:
    symbol: FixStr[8]
    price: float64
    quantity: int32
```

The `@model` macro inspects fields+types, generates `__init__`, `validate()`,
`to_json()`, `from_json()`, `__eq__`, `__repr__`. Validation and serialization
compile to efficient C++ with no runtime reflection.

### 2. Protobuf serialization (`tplib.protobuf`)

Compile-time protobuf code generation via class macros. Messages are defined as
Python classes with type annotations and `field(N)` descriptors. The macro
generates `serialize()` and `parse()` methods that compile to efficient C++ with
no runtime reflection.

**Prior art**: betterproto (dataclass-based, generated from .proto files),
pure-protobuf (pure Python, `Annotated[T, Field(N)]`), proto-plus (Google wrapper).
Our API is closest to betterproto's ergonomics but with types from annotations
and `field(N)` reusing the existing descriptor infrastructure.

#### API

```python
from tplib.protobuf import Message, field

class Point(Message):
    x: float64 = field(1)
    y: float64 = field(2)

class Trade(Message):
    id: int64 = field(1)
    symbol: str = field(2)
    price: float64 = field(3)
    tags: list[str] = field(4)
    origin: Optional[Point] = field(5)

# Serialize
buf = t.encode()           # -> bytes / bytearray

# Parse
t2 = Trade.decode(buf)          # -> Trade
```

#### Wire type mapping

TPy types map to protobuf wire types:

| TPy type | Proto wire type | Encoding |
|----------|----------------|----------|
| `bool` | varint | 0/1 |
| `int32`, `int64` | varint | signed varint (zigzag) |
| `uint32`, `uint64` | varint | unsigned varint |
| `float32` | fixed32 | IEEE 754 single |
| `float64` | fixed64 | IEEE 754 double |
| `str` | length-delimited | UTF-8 bytes |
| `bytes` | length-delimited | raw bytes |
| `list[T]` | length-delimited (packed) | repeated, packed for scalars |
| `Optional[T]` | same as T | presence tracked via field bitmask |
| `Message` subclass | length-delimited | nested message |
| `IntEnum` | varint | enum value |

#### What the macro generates

The `Message` class macro:
- Validates field numbers (unique, positive)
- Validates field types (must map to a wire type)
- Generates `__init__` (via `build_init`, same as `@dataclass`)
- Generates `__eq__` (via `build_eq`)
- Generates `encode(self) -> bytearray` method (field-by-field serialization)
- Generates `decode(cls, data: bytes) -> Self` classmethod (field-by-field parsing)
- Calls `set_match_args` so a positional class pattern works

#### C++ runtime support

Small runtime in `runtime/cpp/include/tpy/proto.hpp`:
- `proto::encode_varint(buf, value)` / `proto::decode_varint(data, pos) -> (value, new_pos)`
- `proto::encode_zigzag(value)` / `proto::decode_zigzag(encoded)`
- `proto::encode_tag(field_number, wire_type)` / `proto::decode_tag(data, pos)`
- `proto::encode_length_delimited(buf, bytes)` / `proto::decode_length_delimited(data, pos)`
- `proto::encode_fixed32/64(buf, value)` / `proto::decode_fixed32/64(data, pos)`

The macro generates method bodies that call these primitives directly -- no
virtual dispatch, no reflection, no field table lookups at runtime.

#### Implementation phases

1. **Scalar fields**: `int32`, `int64`, `uint32`, `uint64`, `float32`, `float64`,
   `bool`, `str` -- covers the core wire types
2. **Nested messages**: `Message` subclass fields, recursive encode/decode
3. **Repeated fields**: `list[T]` with packed encoding for scalars
4. **Optional fields**: `Optional[T]` with presence bitmask
5. **Enums**: `IntEnum` fields as varint
6. **Maps**: `dict[K, V]` as repeated key-value pair messages (proto3 convention)
7. **Oneof**: union fields (maps to TPy `A | B` union types)

#### Infrastructure needed

- `add_method_from_source` (Phase 4) or manual AST construction for
  `encode()`/`decode()` bodies -- these are complex method bodies with loops
  and conditional logic
- `bytes` / `bytearray` type support in TPy (or `Span[uint8]` as the buffer type)
- C++ runtime header for protobuf encoding primitives

#### Open questions

- **Buffer type**: `bytearray` (Pythonic) vs `Span[uint8]` (zero-copy, existing
  TPy type) vs `list[uint8]` (simple but slow). Probably `bytearray` as the
  API type, backed by `::tpy::Bytes` in C++.
- **Streaming**: should `encode()` accept an output buffer/writer for zero-copy
  serialization, or always return a new buffer? Could offer both:
  `encode() -> bytearray` and `encode_into(buf: Span[uint8]) -> int32` (returns
  bytes written).
- **Compatibility**: should we support reading proto2 messages (required fields,
  groups)? Probably proto3-only for simplicity.
- **`.proto` file import**: future extension via `static_read()` macro -- read
  and parse `.proto` files at compile time to generate message classes
  automatically.

### 3. Zero-alloc logging (call-site macro, Phase 2)

```python
log(INFO, "user {} traded {} @ {}", user_id, symbol, price)
```

Expands at compile time to type-aware writes into a fixed buffer.

### 4. Derive-style method generation

```python
@derive(Eq, Hash, Repr)
class Point:
    x: int32
    y: int32
```

### 5. Builder pattern (class-macro form)

```python
@builder
class Config:
    host: str
    port: int32 = 8080
    timeout: float64 = 30.0
```

A class macro that emits fluent `set_*` methods. Distinct from builder-trace
macros (use case 7), which trace a builder pattern at the call site rather
than annotating the class.

### 6. Compile-time regex validation (call-site macro, Phase 2)

```python
r = regex("[a-z]+")       # ok
r2 = regex("[invalid(")   # compile error: malformed regex pattern
```

### 7. CLI parsing (builder-trace macro, Phase 7)

`argparse` mirrors CPython's surface as a builder-trace macro:

```python
from argparse import ArgumentParser

def main(argv: list[str]) -> int32:
    parser = ArgumentParser(description="Frobnicate")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("-n", "--count", type=int, default=1)
    parser.add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    if args.verbose:
        print(args.count, args.files)
    return 0
```

The macro synthesizes a per-call-site record (`verbose: bool`, `count: int`,
`files: list[str]`) and a parse function. `args` is statically typed; IDEs see
the fields; no runtime reflection.

v1 surface (done): `add_argument` with `store` / `store_true` /
`store_false` / `count` / `append` / `extend` / `store_const` actions;
`nargs` in `?` / `*` / `+` / integer; `type=` from `int` / `float` /
`str` plus all eight fixed-width ints (`int8`..`int64`,
`uint8`..`uint64`); `default=` (scalar literals + list literals for
list-typed actions) / `const=` / `choices=` / `required=` / `help=` /
`dest=` / `metavar=`. Optional scalar flags without `default=` produce
`Optional[T]` fields. ArgumentParser kwargs `description=` / `prog=` /
`usage=` / `epilog=` / `add_help=` are honored; `--help` / `-h` are
auto-emitted (with an `add_help=False` opt-out). The synthesized
parse-error path prints `<usage>\n<prog>: error: <msg>` to stderr and
exits with `sys.exit(2)`.

#### argparse Future Work

Priority-ordered. STDLIB_ROADMAP.md mirrors this as the per-feature
status table for the `argparse` module.

| Tier | Feature | Notes |
|------|---------|-------|
| 1 | ~~`--help` / `-h` auto-generation~~ | Done. The terminal handler synthesizes a help-printer fn (pre-rendered usage + sections, no macro state retained at runtime). The parse fn opens with a prelude that scans argv for ``-h`` / ``--help`` and calls the help fn (which prints + ``sys.exit(0)``). User add_argument calls that re-use ``-h`` / ``--help`` are rejected at macro time |
| 1 | ~~`type=` for fixed-width ints~~ / `float32` | Fixed-width ints (`int8` / `int16` / `int32` / `int64` / `uint8` / `uint16` / `uint32` / `uint64`) done. `float32` blocked on a codegen gap: `float32(runtime_str)` doesn't lower to `float32_from_str` the way `int32(runtime_str)` lowers to `from_str_check<int32_t>`. Land that lowering, then add `"float32"` to `_ALLOWED_TYPES` |
| 1 | ~~Subparsers~~ | Done. `add_subparsers()` returns a `_SubparsersAction` sub-builder via `@builder_returns`; each `add_parser(name)` returns a `_SubparserBuilder` collecting its own arg specs. Synthesis emits one record + parse-fn per sub-parser; the top record carries common args, a `cmd: str` (`Optional[str]` when `required=False`) for the chosen subcommand name, and every per-sub field as a flat `Optional[T]` (CPython argparse Namespace shape). The parse fn dispatches the subcommand keyword, calls the matching sub-parse-fn, and copies the chosen sub record's fields into the corresponding flat locals. **Future option (typed-union escape hatch):** a stored ``_subcommand: A \| B`` + `@property` forwarders that match over it would replace the flat-namespace shape on non-active per-sub fields. The pre-pass-6 builder-trace move (now landed) unblocked this: synthesized record method bodies are now sema-analyzed in pass 6, so property forwarder bodies are no longer "Could not infer type". Still gated on `__tpy_builder_` private records being reachable for `match`/`case`, plus emitting per-sub forwarders alongside the flat fields. **Other CPython divergence:** TPy preemptively populates every per-sub field on the top namespace as `None`; CPython only sets attributes for the chosen sub. Code that reads non-active per-sub fields under both backends needs `getattr(args, ..., None)` |
| 2 | ~~`add_help=False`~~ | Done. Suppresses the auto help printer + prelude when False, and lifts the `-h` / `--help` reservation so users can register their own |
| 2 | ~~`metavar=`~~ | Done. Per-arg display-name override; flows through `_metavar_for` into both usage and help-section rendering |
| 2 | ~~`prog=` / `usage=` / `epilog=`~~ | Done for the explicit kwarg path. `prog=` substitutes through usage and the `<prog>: error:` parse-error prefix; `usage=` overrides the auto-generated tail (CPython prepends `"usage: "`); `epilog=` appended after the options block |
| 2 | **TODO: runtime-derived `prog` default** | When `prog=` is omitted, CPython uses `os.path.basename(sys.argv[0])`; we hardcode the literal `"prog"`. Closing this needs (a) a `basename`-equivalent helper in the TPy stdlib (currently absent) and (b) a refactor of the help printer from a fully pre-rendered literal to a runtime template (`"usage: " + basename(sys.argv[0]) + " " + <rest>`). Test cases that depend on the help output currently carry `no_cpython.txt` to skip the cpy phase; once this lands, those can drop the file |
| 2 | `add_mutually_exclusive_group()` | At-most-one constraint across a set of flags; fail at parse time if more than one is seen |
| 2 | Custom `type=` via `ArgType[T]` | Protocol with `from_arg(s: str) -> T`. Lets users plug `Path`, `datetime`, custom records without macro changes |
| 2 | ~~List-literal defaults~~ | Done. `default=[...]` accepted for list-typed actions (`append` / `extend` / `store + nargs=*/+/<int>`); `_eval_literal_or_final` recurses into tuple / list literals, and the synthesized list-typed init renders the literal with type-appropriate element constructors |
| 3 | `parents=` | Compose parsers by replaying a base parser's registrations. Needs the **Builder state caching** macro-system feature |
| 3 | `BooleanOptionalAction` | Python 3.9+: paired `--foo` / `--no-foo` from a single `add_argument`. Synthesis is straightforward; defer until users ask |
| 3 | `add_argument_group()` | Help-formatting feature; hooks into the `--help` printer once it lands |
| 3 | `allow_abbrev` | Long-flag prefix matching (`--ver` matches `--verbose`); non-trivial collision rules |
| 3 | `fromfile_prefix_chars` | Read additional args from a file prefixed with `@`. Niche |
| 3 | Custom formatter classes | `RawDescriptionHelpFormatter` etc.; depends on the help printer being pluggable |
| 3 | `action=<callable>` | CPython's escape hatch for arbitrary action classes. Hard to model under builder-trace because the action object is opaque to the macro |

Known v1 divergences from CPython argparse:

| Divergence | TPy v1 | CPython | Unblock |
|------------|--------|---------|---------|
| ~~Absent optional list-typed args~~ | resolved | field is `None` | done -- accumulator + post-loop `tpy.copy(acc)` reconciliation |
| ~~`parser.parse_args()` with no args~~ | resolved | uses `sys.argv[1:]` | done -- bare call rewrites to `synth_parse(list(sys.argv[1:]))` |
| ~~Parse-time errors~~ | resolved | prints usage + ``prog: error: ...`` to stderr and `sys.exit(2)` | done -- the synthesized parse fn ``print(usage, "prog: error: " + msg, sep="\n", file=sys.stderr)`` then ``sys.exit(2)``. Wording / prog name still differ from CPython; covered by ``panic_argparse_*`` cases (cpy phase auto-skips for ``panic_*`` tests) until ``prog=`` and message parity land |

## Macro Kinds

### Class macros (decorator macros) -- Phase 1, done

Applied as decorators on class definitions. The compiler loads the macro module
via CPython, invokes the function with a `ClassInfo` wrapper, and applies the
mutations back to the class AST before sema registration.

```python
@class_macro
def model(cls: ClassInfo) -> None:
    for field in cls.fields:
        ...  # inspect field.name, field.type
    cls.add_method(...)
```

A builtin that a class or builder macro writes by its bare name
(`ast.quote_expr("repr(self.x)")`) is looked up in the module the macro is
used in, so it is that module's own `repr` where it has one, and it is
refused in a package's `__init__.py` that also loads a submodule `repr`,
above that import and below it. The library's own macros are no exception
(BUGS.md#library-macro-bare-builtin-beside-submodule).

### Call-site macros (expressions and statements) -- Phase 2, done

Look like function calls but expand inline at the call site, before
analysis. The macro receives `MacroArg` wrappers (written AST expr + declared
type) and returns a replacement `TpyExpr`, or an `ast.block` of statements
("Blocks" above).

```python
@call_macro
def calcsize(ctx: CallMacroContext, fmt: MacroArg) -> Expr:
    if not isinstance(fmt.expr, TpyStrLiteral):
        ctx.error("struct.calcsize() requires a string literal format")
    return ast.int_lit(_size_of(fmt.expr.value))
```

Kwargs annotated with simple types (`str`, `int`, `bool`) are auto-extracted
from literals. Macros raise `MacroError` for compile errors, `MacroNotSupportedYet` for valid code they do not handle yet.

A call macro composes another one either by calling its Python function
(`return log_macro.log_debug(ctx, logger, fs)`) or by expanding to a call of it
(`ast.method_call(ctx.module("log_macro"), "log_debug", ...)`).
`macro_deps` does not carry over from the macro it wraps: the wrapper lists
every module its expansion names (`docs/FSTR_DESIGN.md` "Wrapping a call macro").

### Builder-trace macros (call-chain macros) -- Phase 7, done

Applied to a class whose constructor opens a *trace*: the compiler tracks the
bound symbol through the enclosing function body and dispatches method calls
on it to handlers on a Python state class. A `@builder_terminal` method
closes the trace and synthesizes module-level declarations (a typed record +
a parse function), splicing the result back into the body.

```python
@builder_macro
class ArgumentParser:
    def __init__(self, ctx: BuilderContext, args: list[MacroArg]) -> None:
        self.description = ctx.kwarg_str(args, "description")
        self.arguments: list[ArgSpec] = []

    @builder_method
    def add_argument(self, ctx, args) -> None:
        self.arguments.append(_parse_arg_spec(ctx, args))

    @builder_terminal
    def parse_args(self, ctx, args) -> TypeInfo:
        ns = ctx.emit_record(
            ctx.fresh_module_name("args"),
            [(s.dest, s.field_type) for s in self.arguments],
        )
        fn = ctx.emit_function(
            ctx.fresh_module_name("parse"),
            [("argv", types.list(types.str))],
            ns,
            _emit_parse_body(self),
        )
        ctx.replace_call(fn, args)
        return ns
```

v1 trace rules (hard-error otherwise):

- Tracked symbol may only appear in method calls handled by registered handlers
- No reassignment, no escape, no use inside conditionals/loops/`try`
- Exactly one `@builder_terminal` reached on the linear path through the body
- Macro-time kwargs (`default=`, `type=`, `choices=`, ...) must be literals or
  `Final` constants; non-literal expressions are a hard error

Use cases beyond argparse: any builder pattern with statically-knowable
configuration (logging setup, route registration, schema declaration).

### Function macros (body-rewriting macros) -- Phase 8, mechanism + mutation done

Applied as a decorator on a free function. The compiler runs the macro in
the expansion step (see "Phase order"; before the body is type-checked) with a `FunctionMacroContext`
that exposes the function's signature and body and lets the macro mutate the
body in place. Unlike a call-site macro (one call) or a builder trace
(one call chain), a function macro sees the *whole body* across statements --
the granularity a cross-statement resolver (e.g. local-variable type
deduction) needs.

```python
@function_macro
def deduce_bool_locals(ctx: FunctionMacroContext) -> None:
    for stmt in list(ctx.body):
        if (isinstance(stmt, VarDecl) and stmt.type is None
                and isinstance(stmt.init, StrLiteral)
                and stmt.init.value in ("true", "false")):
            ctx.replace_expr(stmt.init, ast.bool_lit(stmt.init.value == "true"))
            ctx.annotate_local(stmt.name, ctx.return_type)  # retype the local
```

Context surface:

- *Read-only introspection:* `function_name`, `module_qname`, `params`
  (resolved `(name, TypeInfo | None)` -- `None` for unannotated params),
  `return_type`, `body` (walkable statements).
- *Type minting:* `resolve_type(name)` returns the `TypeInfo` for a
  primitive/builtin type name (`"bool"`, `"int32"`, `"float64"`, ...), or
  `None` -- so a macro can hand a type to `annotate_local` without borrowing
  one off a param/return. For imported user types (records/enums), use
  `lookup_imported_name` instead.
- *Type introspection* (shared with `CallMacroContext` via `_MacroContextBase`):
  `get_field_type(type, name)` resolves a field's type (an inherited field
  included, the nearest declaration first) or `None`;
  `get_method_return_type(type, name)` resolves a method's return type or
  `None`, also when the method has several versions (`@dispatch`, `@overload`)
  that return different types: `dict.pop` answers, `dict.get` does not, since
  only the call's arguments say which version runs (a readonly version with a
  mutable twin does not count, unless its object parameter is spelled
  `readonly[...]` -- always so in a pair the compiler generated -- where the
  pair is `None`: BUGS.md#macro-return-type-pair-object-param);
  `lookup_method_signatures(type, name)` returns every version of the method
  as a list of `Signature`, nothing merged or left out: a readonly pair is two
  entries, whether the compiler generated it or it is written by hand (the
  generated mutable one comes first), and `dict.get` lists three. A
  constructor (`__init__`) is listed like any method; a class with only the
  implicit one answers `None`. So does a name that is no method: unknown, a
  field, a class constant, a nested class or a property (its setter's name
  included), also where one hides an inherited method. An `@overload` set
  lists its stubs. `is_readonly` says the version runs on a readonly receiver
  by declaration: `@readonly`, `@pure`, `self: readonly[Self]`, the readonly
  half of a pair, a frozen class's method, a dunder readonly by default
  (`__len__`). A mutable receiver may run it as well (`d.get(k, 0)` has no
  other version), and an undeclared method that merely writes nothing is not
  marked;
  `get_iterable_element_type(type)` resolves what iterating the type yields or
  `None`. The answer is the type the compiler itself gives the member at that
  receiver, type arguments filled in: `T` reads `int32` on `Box[int32]` and on
  a subclass of it, and `ctx.self_type` of a generic class answers in that
  class's own parameters. A method's own type parameters stay open in the
  answer, possibly renamed (`U_1`). Built-in receivers (`list[int32]`) answer too;
  `readonly[...]`, `Optional`, union, protocol and enum receivers have no
  field or method answer (`None`), nor do a `TypedDict`'s methods, members
  reached through a `Ptr` or a `__deref__`, or the fields of a `slice`.
  `qualified_name(type)` renders a type's module-qualified name;
  `lookup_imported_name(name)` resolves a module-visible record or enum
  (module-local or imported under that local name/alias) to a `TypeInfo`, or
  `None`; `lookup_function_signatures(name)`
  returns a module-visible free function's overloads as a list of `Signature`,
  the entries `lookup_method_signatures` returns for a method,
  or `None` when the name is not a known function -- so a value flowing into a
  typed call slot can be typed by that slot (or by the function it is returned
  from). The caller picks the overload policy: take the single-overload case,
  or inspect them all (e.g. overload-aware query matching). A parameter's type
  is the one the body reads, as `first_param` gives it: in a `@readonly` or
  `@pure` function or method, a frozen class's method and a dunder readonly by
  default, an object parameter is `readonly[Item]` and a pack
  `varargs[readonly[int32]]`, while a number stays plain. `self:
  readonly[Self]` leaves the parameters as spelled, and an `Own[T]` parameter
  reads as `T`. Two signatures are equal when their parameters, return type
  and marks are; a parameter's flags do not count, so versions differing in
  a parameter's kind alone are equal.
- *Mutation:* `annotate_local(name, type)` sets a local's declared type at its
  introducing statement (TPy parses `x = expr` as an untyped `TpyVarDecl`, so
  this sets that decl's `.type`; a typed declaration declares, so an
  assignment-built one stops requiring an existing binding).
  `replace_expr(old, new)` replaces a node by identity anywhere in the body
  via a generic reflection walk.
- *Name bindings:* Python has one name binding, and TPy one node for it, the
  `VarDecl`. `ast.assign(ast.name("x"), v)` returns a `VarDecl` flagged as
  written by an assignment (`rebinds_existing`); an `Assign(Name("x"), v)` a
  macro constructs itself becomes the same node when the macro returns. It
  writes a binding that must already exist where it runs -- a local, a
  parameter or a `global`-declared name -- and binds it exactly as the
  written `x = v` does (same accepted values, same aliasing). A name nothing
  binds there is refused with the diagnostic a read of the name gets (worded
  as an unassigned read, BUGS.md#assign-node-unbound-name-wording); it is
  never made a new local. `ast.assign` on a field or an element target
  returns an `Assign`.
- *Tuple assignments:* a written `a, b = 1, 2` is one `TupleUnpack` whose
  `value` is a `TupleLiteral` -- the node `ast.tuple_unpack(targets,
  ast.tuple_lit(...))` builds. It is lowered into one binding per target
  after the last eager macro (`tpyc/sema/desugar_tuple_unpack.py`), so its
  form follows the body as the macros left it: when every element is a name
  or a literal and none reads a target, the targets bind directly; otherwise
  (a swap, an element that reads a target or may raise) every element is
  evaluated first, as Python does. `annotate_local` on a target declares that
  target's lowered binding; a builder terminal may be an element and runs in
  element order, and a builder method whose element a `_` target discards
  runs in its place (the element is dropped); a `@builder_returns` result
  a `_` target discards is refused as a bare call's is (*must be assigned
  to a name*).
- *Diagnostics:* `warning` / `error`.
- Statement/expression node aliases (`Assign`, `VarDecl`, `TupleUnpack`,
  `TupleLiteral`, `Name`, `StrLiteral`, `BoolLiteral`) are re-exported from `tpyc.macro_api` so a
  body-walking macro can recognize node kinds without importing
  `tpyc.parse.nodes` (the macro import sandbox only allows `tpyc.macro_api`).

Resolution: an unrecognized *resolved* (imported) decorator on a free function
OR a record method is collected as a pending function macro and resolved
against the registry at sema (errors if unregistered). Genuinely unresolved
decorator names still error at parse.

**Methods.** The expansion step walks record methods (including nested
records) before free functions, mirroring the builder-trace expansion walk, so a function
macro runs on method bodies under the same contract: signature resolved,
body not yet type-checked. The context adds two method-aware properties
(mirroring `CallMacroContext`): `is_method` (True for any record method,
including staticmethods) and `self_type` (the enclosing record's `TypeInfo`
for non-static methods; `None` for staticmethods and free functions).
`ctx.params` excludes `self`, as everywhere else in sema.

Plugin-emitted functions get the same treatment: a frontend plugin sets
`Function.decorators` to typed `Decorator` IR nodes, and lowering
(`frontend_ir/lower.py`) resolves each through the decorator registry
(`frontend_ir/decorators.py`), threading `MACRO`-routed ones into
`TpyFunction.pending_macros` -- the parser-side decorator path never runs for
lowered functions, so this is how a frontend plugin applies a function macro to
a function it emits. A plugin can also hand its macros an opaque, module-scoped
Python payload via `FrontendModule.macro_data`; lowering threads it onto
`TpyModule.macro_data`, and the function-macro phase exposes it as
`ctx.module_data`.

`lookup_imported_name` (identifier -> resolved `TypeInfo` for *module-visible
user types* -- the load-bearing downstream-slot signal) and `enum_members` are
now in hand via the shared `_MacroContextBase` / `TypeInfo` surface, alongside
field and method-return introspection on a *resolved* type (param/return) and
method-body function macros (above). Not yet built: `is_subtype_of`.
Motivating use case driving the remaining work is local-variable type
deduction.

#### Choosing by inferred type

A function macro runs before the body is analyzed, so `ctx` has no inferred
expression types. A choice that needs an operand's analyzed type (dispatch on
an argument's inferred type) belongs in a `@resolver_macro` (see "Resolver
macros"): its operands are typed before it chooses, and the site becomes
the plain call it answers, analyzed as written -- a mutating method it picks
makes the parameter mutable as the written call does.

## Execution Model

### Current (compiler in Python)

Macros execute as regular Python functions inside the compiler process.
The "macro VM" is just CPython.

### Self-hosted (compiler in TPy) -- Phase 6

**TpyMini VM** (preferred): A tree-walking interpreter embedded in the compiler
that supports a restricted subset of TPy:

Supported:
- Basic types: `int`, `str`, `bool`, `list`, `dict`
- Control flow: `if`/`elif`/`else`, `for`, `while`
- Functions (no generics, no overloads)
- String operations (essential for codegen)
- The AST/type introspection API

Not supported:
- Generics, type parameters (macros don't need to be generic)
- Ptr/Own/Span and the memory model
- C++ interop

## Custom Diagnostics

Macros emit their own compile errors and warnings via `ClassInfo`:

```python
@class_macro
def model(cls: ClassInfo) -> None:
    for field in cls.fields:
        if field.type.name == "str" and not field.has_default:
            cls.error("str fields in @model must have a default", loc=field.loc)
        if field.type.name == "list":
            cls.warning("consider using Array[T, N] for fixed-size data", loc=field.loc)
```

## CPython Compatibility (Phase 5)

**Goal**: Same macro source code works under both tpyc and CPython. Macro authors
write one implementation; user macros get CPython compatibility for free.

**Approach**: `lib/cpy/tpyc/macro_api.py` provides a CPython backend that
implements the same public API (`ast`, `types`, `ClassInfo`, `TypeInfo`, etc.)
but targets Python runtime objects instead of compiler AST nodes.

### How it works

Under **tpyc**: `@class_macro` runs at compile time. `ast.*` builders produce
TpyAST nodes. Sema analyzes them, codegen emits C++.

Under **CPython**: `@class_macro` runs at class definition time (as a decorator).
`ast.*` builders produce Python AST nodes via the `ast` stdlib module, which are
`compile()`'d into function objects and attached to the class.

```
Macro source (model.py)
    |
    +-- tpyc path: ast.* -> TpyAST -> sema -> C++
    |
    +-- CPython path: ast.* -> Python ast -> compile() -> function objects
```

The macro logic (field discovery, validation, type dispatch, method structure)
is identical. Only the AST backend differs.

### CPython macro_api components

**`lib/cpy/tpyc/macro_api.py`** must provide:

| Component | tpyc behavior | CPython behavior |
|-----------|--------------|------------------|
| `@class_macro` | Registers macro for compile-time invocation | Returns a decorator that runs at class definition time |
| `ClassInfo` | Wraps `TpyRecord` | Wraps Python class + `__annotations__` |
| `TypeInfo` | Wraps `TpyType` | Wraps Python type annotations (`int`, `str`, `list[X]`, etc.) |
| `FieldInfo` | Wraps compiler `FieldInfo` | Wraps `(name, annotation, default)` tuples |
| `ast.*` builders | Produce `TpyExpr`/`TpyStmt` nodes | Produce Python `ast` module nodes |
| `types.*` properties | Return `TpyType` singletons | Return Python type objects or markers |
| `ast.function()` | Returns `TpyFunction` | Returns compiled Python function via `compile()` + `exec()` |
| `macro_deps()` | Registers compile-time module deps | Imports each module, so it initializes at the macro module's import as in the compiled program |

### TypeInfo under CPython

TypeInfo predicates inspect Python type annotations:

```python
# CPython TypeInfo wraps a Python type annotation
TypeInfo.from_python_type(int)        # is_int = False (Python int = BigInt)
TypeInfo.from_python_type(int32)      # is_int = True (from lib/cpy/tpy/)
TypeInfo.from_python_type(str)        # is_str = True
TypeInfo.from_python_type(list[str])  # is_list = True, type_args = [TypeInfo(str)]
```

Uses `typing.get_type_hints()` and `typing.get_args()`/`typing.get_origin()`
for generic types.

### ClassInfo under CPython

```python
@class_macro
def model(cls: ClassInfo, *, frozen: bool = False) -> None:
    # cls.fields -- from __annotations__ + defaults
    # cls.add_method(func) -- func is a compiled Python function
    # cls.set_match_args(all_fields)
    ...
```

`ClassInfo` wraps a Python class. `add_method()` attaches compiled functions.
`apply_to_record()` applies mutations back to the class.

### AST builders under CPython

The key challenge. `ast.*` builders must produce Python `ast` module nodes that
can be compiled into executable functions.

Example -- `ast.method_call(reader, "read_str")` produces:

```python
# tpyc: TpyMethodCall(obj=reader, method="read_str", args=[])
# CPython: ast.Call(func=ast.Attribute(value=reader, attr="read_str"), args=[])
```

`ast.function()` collects all body statements, wraps them in an `ast.FunctionDef`,
calls `compile()`, and returns the function object.

### Runtime dependencies

Macro-generated methods may reference runtime types (e.g., `JsonReader`).
Under CPython, these must exist as Python classes:

- `lib/cpy/tplib/json/parser.py` -- `JsonReader` backed by Python's `json` module
- `lib/cpy/tplib/json/writer.py` -- `JsonWriter` backed by Python's `json` module

These are NOT parallel implementations of the macro logic -- they're runtime
support classes that the generated code calls. The macro logic is shared.

### Implementation phases

1. **CPython `ClassInfo`/`TypeInfo`/`FieldInfo`** -- wrap Python classes and
   annotations. Support `set_match_args`, `add_method`, field discovery.
2. **CPython `ast.*` expression builders** -- produce `ast.Name`, `ast.Call`,
   `ast.BinOp`, `ast.Attribute`, literals, subscript, comprehensions.
3. **CPython `ast.*` statement builders** -- `ast.Assign`, `ast.Return`,
   `ast.If`, `ast.While`, `ast.For`, `ast.Raise`, `ast.Try`, `ast.Match`.
4. **CPython `ast.function()`** -- assemble body into `ast.FunctionDef`,
   `compile()`, `exec()` into function object.
5. **CPython `types.*`** -- return Python type objects or marker classes.
6. **`@class_macro` decorator** -- intercept class definition, construct
   `ClassInfo`, invoke macro, apply results.
7. **Runtime stubs** -- `JsonReader`/`JsonWriter` CPython implementations.
8. **Remove `no_cpython.txt`** from `@model` tests, verify the CPython compatibility phase in `test_case` passes.

### Design constraints

- **No parallel logic**: The macro module (`model.py`) is the single source of
  truth. The CPython backend implements the `ast.*`/`types.*`/`ClassInfo` API,
  not the serialization logic.
- **Forward-compatible with TpyMini VM** (Phase 6): The CPython backend is a
  prototype of the macro VM. The API surface it implements is what TpyMini must
  support.
- **Minimal runtime surface**: Only `tpyc.macro_api` is importable in macros
  (enforced by import restriction). The CPython backend must provide exactly
  this surface.

## Source-based Macro Authoring (Phase 3+4)

**Goal**: Let macro authors write generated code as TPy source strings instead of
AST builder calls. The AST builder remains the power-user API for core modules
(`dataclasses.py`, `model.py`) where full control matters. Source-based authoring
is for user macros where readability and ease of writing matter more.

### Motivation

The AST builder API is verbose for methods with static structure. A `@builder`
macro generating setter methods requires ~8 builder calls per field for what's
naturally a 3-line function:

```python
# AST builder (current)
for field in cls.fields:
    body = [
        ast.assign(ast.field_access(ast.name("self"), field.name), ast.name("value")),
        ast.return_(ast.name("self")),
    ]
    cls.add_method(ast.function(
        f"set_{field.name}", [("value", field.type.raw_type)],
        self_type, body, is_method=True,
    ))

# Source-based (proposed)
for field in cls.fields:
    cls.add_method_from_source(f"""
def set_{field.name}(self, value: {field.type.name}) -> {cls.name}:
    self.{field.name} = value
    return self
""")
```

### Performance

Macro expansion is <2% of total compile time (benchmarked: 15 `@model` classes
with ~50 fields total = 3.5ms out of 200ms). Adding `ast.parse()` calls for
small method bodies adds microseconds -- negligible vs sema, codegen, and C++
compilation.

### API

Three `quote` methods on `AstBuilder`, plus a convenience on `ClassInfo`.
Each takes `names={...}`: the listed placeholder identifiers are filled
with a handle (at a binder or a read) or an expression (at a read), which a
call macro needs for every name it builds ("Names" above):

**`ast.quote(source: str) -> list[Stmt]`** -- parse TPy statements:

```python
stmts = ast.quote(f"""
x = self.{field.name}
if x is None:
    raise ValueError
""")
```

**`ast.quote_expr(source: str) -> Expr`** -- parse a single expression:

```python
default = ast.quote_expr(f"{field.type.name}()")
```

**`ast.quote_fun(source: str) -> Function`** -- parse a complete function
definition:

```python
func = ast.quote_fun(f"""
def validate(self) -> bool:
    return self.{field.name} > 0
""")
cls.add_method(func)
```

**`cls.add_method_from_source(source: str)`** -- convenience, equivalent to
`cls.add_method(ast.quote_fun(source))`:

```python
@class_macro
def builder(cls: ClassInfo) -> None:
    for field in cls.fields:
        cls.add_method_from_source(f"""
def set_{field.name}(self, value: {field.type.name}) -> {cls.name}:
    self.{field.name} = value
    return self
""")
```

### Interpolation model

**Phase 3+4**: f-string interpolation only. Macro authors splice names, type
names, and literals as strings. The source string must be syntactically valid
Python after interpolation.

```python
# Works: splicing names and type names
f"def get_{field.name}(self) -> {field.type.name}:"

# Works: splicing literal values
f"x = {default_value}"

# Does NOT work: splicing AST node objects
f"x = {some_expr_node}"  # produces "<TpyName object ...>"
```

**Future extension -- AST splicing**: Embed computed `Expr`/`Stmt` nodes into
quoted code via an `$unquote()` or `${expr}` mechanism. This enables patterns
like building a chain of comparisons for `__eq__` from a dynamic field list:

```python
# Future: splice computed AST nodes
eq_body = ast.quote(f"""
return ${{comparisons_expr}}
""")
```

This requires a custom parser pass (not just f-string + `ast.parse()`) and is
deferred to a later phase. The current f-string approach covers the common case
of static method shapes with varying names/types.

### Implementation

Both `quote` and `add_method_from_source` use the same underlying primitive:

```python
# In tpyc/parse/parser.py
@classmethod
def parse_fragment(cls, source: str, kind: str = "function") -> ...:
    """Parse a TPy source fragment without full module context.
    kind: "function" | "statements" | "expression"
    """
```

Creates a throwaway `TpyParser` with minimal state. Type annotations in the
fragment are left as unresolved names -- sema resolves them later, same as
AST builder nodes like `ast.name("int32")`.

The CPython backend (`lib/cpy/tpyc/macro_api.py`) implements the same methods
using Python's `ast.parse()`, consistent with how `ast.function()` already
works there.

### What this doesn't replace

The AST builder remains necessary when:

- Method structure depends on runtime macro logic (e.g., `build_eq` chains N
  comparisons based on field count)
- You need to build AST nodes conditionally per field type (e.g., `model.py`
  type-dispatching read/write logic)
- Core library macros where the builder's explicitness is preferred

The recommended pattern: use `quote`/`add_method_from_source` for the overall
method shape, and the AST builder for computed fragments within it. Full
integration of both (via AST splicing) is a future extension.

## Limitations

Macros explicitly can NOT:

- **Create new syntax** -- macro calls and decorators must be valid Python
- **Modify code outside their scope** -- a class macro can only modify the
  decorated class, not other classes or module-level code
- **Run at runtime** -- macros are strictly compile-time
- **Depend on runtime values** -- macro inputs must be statically known

## Open Questions

1. **Macro ordering**: Can macros compose? If a class has both `@model` and
   `@proto.message`, what's the application order? (Probably: inner-to-outer,
   like Python decorators.)

2. **Compile-time file I/O**: Should macros be able to read files (e.g. a
   `.proto` schema)? Useful but needs caching/rebuild triggers.

3. **Performance budget**: Should there be limits (max execution time, max AST
   size) to prevent runaway macros?

## Prior Art

- **Rust proc_macro**: Three kinds (derive, attribute, function-like). Operate
  on token streams. Separate crate requirement.
- **Nim macros/templates**: Written in Nim itself, operate on typed AST.
  Executed by an embedded VM (nimvm).
- **Zig comptime**: No separate macro language -- same Zig code runs at compile
  time. Types are first-class values at comptime.
- **Swift macros** (5.9+): Freestanding and attached macros. Operate on
  SwiftSyntax trees. Written in Swift, run as compiler plugins.
- **C++26 reflection** (P2996): `consteval` functions that inspect types via
  `std::meta::info`. Can iterate struct members, generate code.
