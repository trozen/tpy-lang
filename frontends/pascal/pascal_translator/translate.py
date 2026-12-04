"""Pascal AST -> Frontend IR translator.

Walks the Pascal AST and emits a `FrontendModule`. Responsibilities:

- Hoist module-level `var` section into per-name IR `VarDecl`s.
- Map Pascal type spellings (`integer`, `boolean`) onto TPy builtins
  (`int32`, `bool`) and emit corresponding `from tpy import T` imports.
- Translate each procedure / function into an IR `Function`. For
  `function name ...: T;` Pascal's "return by assigning the function
  name" convention is rewritten via a synthetic `__result` local + a
  trailing `Return(__result)`.
- Translate Pascal `var` (by-reference) parameters via
  `PointerType(NamedType(T))`. Inside the routine body, reads of a
  var-param `p` become `deref(p)` and writes `p := v` become
  `unsafe_store(p, 0, v)`. At call sites, var-param arguments are
  wrapped in `take_ptr(...)`.
- Lower a record, array or set `a := v` to `a = copy(v)`: Pascal's
  assignment copies the value.
- Route `writeln(...)` to the per-type runtime overload
  (`writeln_int` for integers, `writeln` for strings).
"""

from __future__ import annotations

import ast as _pyast

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from tpyc.diagnostics import Diagnostic, DiagnosticLevel
from tpyc.frontend_ir import (
    Assign,
    Attr,
    BinOp,
    BinOpKind,
    BoolLit,
    Call,
    CallableType,
    CmpOpKind,
    Compare,
    Enum,
    EnumValue,
    ExprStmt,
    Field,
    FloatLit,
    ForRange,
    FrontendDirectives,
    FrontendModule,
    FromImport,
    Function,
    If,
    ImportName,
    IntLit,
    IntTypeArg,
    ListLit as IRListLit,
    Loc as IRLoc,
    Match,
    MatchCase,
    MatchValue,
    MatchWildcard,
    Name,
    NamedType,
    NoneLit,
    Param,
    PointerType,
    RangeDir,
    Record,
    RepeatUntil,
    Return,
    SetLit as IRSetLit,
    StarImport,
    StrLit,
    Subscript,
    TypeTypeArg,
    UnaryOp,
    UnaryOpKind,
    VarDecl,
    While,
)

from . import ast as pa


# Pascal type spellings -> TPy builtin names. Single source of truth so
# both var decls and writeln dispatch agree on the mapping. Booleans
# don't need a `from tpy import bool` entry because `bool` is in TPy's
# builtins namespace; the translator records the mapping so the static
# type env still tracks bool variables for writeln dispatch.
_TYPE_MAP: dict[str, str] = {
    "integer": "int32",
    "boolean": "bool",
    "char": "char",
    # TP7 numeric type aliases. `byte` is 0..255 (8-bit), `word`
    # is 0..65535 (16-bit), `longint` is the signed 32-bit alias,
    # `cardinal` / `longword` are the unsigned 32-bit aliases. The
    # POC collapses all of them onto int32 (signed 32-bit) so they
    # interoperate freely with the rest of the Pascal stdlib
    # (initgraph, etc., all use int32). The unsigned/byte/word
    # ranges are not enforced; programs that depend on
    # wraparound-on-overflow semantics will need explicit subrange
    # types once those land.
    "byte": "int32",
    "shortint": "int32",
    "word": "int32",
    "smallint": "int32",
    "longint": "int32",
    "longword": "int32",
    "cardinal": "int32",
    "int64": "int64",
    "qword": "int64",
    # TP `real` is a 6-byte float at the hardware level; we map both
    # `real` and `double` to TPy's `float` (IEEE 754 64-bit) for the
    # POC. Divergence documented in
    # `frontends/pascal/DESIGN.md`.
    "real": "float",
    "double": "float",
    "single": "float",
    "extended": "float",
}

# Types that should NOT trigger an automatic `from tpy import X` -- the
# entries that live in TPy's builtins module are visible without import.
_BUILTIN_TYPES_NO_IMPORT: frozenset[str] = frozenset({"bool", "float"})

# Pascal infix operators -> IR BinOpKind. Pascal `/` is the integer-or-
# real "true" division (real result for integers); `div` is integer
# division. M2 emits Pascal's `div` as IR `FLOOR_DIV` (TPy's `//`)
# because Pascal integer operands stay integers; `TRUE_DIV` is reserved
# for later when float operands enter the picture.
_BIN_OP: dict[str, BinOpKind] = {
    "+": BinOpKind.ADD,
    "-": BinOpKind.SUB,
    "*": BinOpKind.MUL,
    "div": BinOpKind.FLOOR_DIV,
    "/": BinOpKind.TRUE_DIV,
    "mod": BinOpKind.MOD,
    # Pascal word-spelled logical operators. M3 treats `and` / `or` as
    # logical because operands are boolean expressions from comparisons.
    "and": BinOpKind.LOGICAL_AND,
    "or": BinOpKind.LOGICAL_OR,
    "xor": BinOpKind.BIT_XOR,
}

_UNARY_OP: dict[str, UnaryOpKind] = {
    "+": UnaryOpKind.POS,
    "-": UnaryOpKind.NEG,
    "not": UnaryOpKind.NOT,
}

# Pascal comparison spellings -> IR CmpOpKind. `=` -> EQ, `<>` -> NE
# follow Pascal's syntax; the rest match Python's spelling.
_CMP_OP: dict[str, CmpOpKind] = {
    "=": CmpOpKind.EQ,
    "<>": CmpOpKind.NE,
    "<": CmpOpKind.LT,
    "<=": CmpOpKind.LE,
    ">": CmpOpKind.GT,
    ">=": CmpOpKind.GE,
}

# Pascal set-arithmetic remapping. Pascal spells set union / difference
# / intersection as `+` / `-` / `*` (overloaded with int arithmetic);
# when both operands are set-typed, the translator routes the IR op
# through this table so codegen reaches TPy's set ops (`|` / `-` / `&`).
_SET_OP: dict[BinOpKind, BinOpKind] = {
    BinOpKind.ADD: BinOpKind.BIT_OR,
    BinOpKind.SUB: BinOpKind.SUB,
    BinOpKind.MUL: BinOpKind.BIT_AND,
}


# Name of the synthetic local that carries a function's return value.
# Pascal's `function_name := expr` writes get rewritten to assign to
# this name instead; the function body ends with `Return(_RESULT_NAME)`.
# Underscored to keep it well outside any plausible Pascal identifier.
_RESULT_NAME = "__pascal_result"
# tpy's `copy`, imported under a name no Pascal identifier lowers to:
# the lexer lowercases every identifier, so none has an uppercase letter.
_COPY_NAME = "__pascal_Copy"


@dataclass
class _Sig:
    """Subroutine signature info needed at call sites."""
    name: str
    param_names: list[str]
    param_var_flags: list[bool]   # True iff the corresponding param is `var`
    return_type: str | None       # Pascal spelling, or None for a procedure


@dataclass
class _Ctx:
    """Shared translator state."""
    diagnostics: list[Diagnostic] = field(default_factory=list)
    # module -> {(imported name, local name)}.
    needed_imports: dict[str, set[tuple[str, str]]] = field(
        default_factory=dict)
    # Module names from Pascal `uses` clauses. Lowered to IR
    # StarImports; the compiler's `_expand_star_imports_for_module`
    # fans each module's public surface into the user's unqualified
    # scope at compile time.
    star_imports: set[str] = field(default_factory=set)
    # WorkspaceContext from the plugin's `parse()` call. Used by
    # `uses` resolution to locate `.pas` / `.py` units in the user's
    # project layout (search dirs minus the TPy stdlib root).
    workspace: object | None = None
    type_env: dict[str, str] = field(default_factory=dict)
    # Variable name -> kind of its declared type (`_type_kind`).
    type_kinds: dict[str, str] = field(default_factory=dict)
    signatures: dict[str, _Sig] = field(default_factory=dict)
    # User record type names (declared via Pascal `type X = record ...`).
    # The translator uses this set to distinguish user record types
    # from built-in scalar type spellings.
    record_types: set[str] = field(default_factory=set)
    # Field type map: record_name -> {field_name: pascal_type_spelling}.
    # Powers writeln-overload dispatch for `p.x` and similar field
    # access in expression position.
    record_fields: dict[str, dict[str, str]] = field(default_factory=dict)
    # Declared lower / upper bounds for each array variable, keyed
    # by variable name. The lower bound is subtracted from the index
    # so the lowered IR uses 0-based indexing; the upper bound feeds
    # the index-site range check (`check_subrange`).
    array_lower_bounds: dict[str, int] = field(default_factory=dict)
    array_upper_bounds: dict[str, int] = field(default_factory=dict)
    # Per-array-variable element-type spelling (record name, "string",
    # "integer", ...). Needed by compound-assign lowering (e.g.
    # `arr[i].field := 'lit'` -> `arr[i].field.assign('lit')`) to
    # locate the element's record field metadata.
    array_element_type: dict[str, str] = field(default_factory=dict)
    # Pointer-typed var name -> pointee Pascal TypeSpec. `New(p)` /
    # `Dispose(p)` need the pointee type at the call site to emit
    # `unsafe_alloc[T]()` / `unsafe_init(p, default(T))`.
    pointer_pointee: dict[str, object] = field(default_factory=dict)
    # Pascal-source-name -> mangled name for any nested subroutine
    # in scope while lowering a routine's body. Calls to a bare
    # name are looked up here first; if a mapping exists, the call
    # routes to the mangled top-level function.
    nested_renames: dict[str, str] = field(default_factory=dict)
    # Integer-valued constants known at translate time. Populated
    # from `const N = 42;` declarations (only the plain-int form;
    # typed-const arrays and records aren't compile-time-int
    # values). Consumed by callers that need a literal int where a
    # const name appears -- e.g. `array[1..N] of T` resolving via
    # `ArrayBoundRef`.
    const_values: dict[str, int] = field(default_factory=dict)
    # FixStr capacity per declared `string`/`string[N]` variable.
    # Used by assignment lowering (`s := 'lit'` -> `s.assign('lit')`)
    # and by string-literal-vs-FixStr disambiguation.
    string_vars: dict[str, int] = field(default_factory=dict)
    # Enum member -> enclosing enum type name. Pascal puts each enum
    # member in unqualified scope (`c := Red;`) -- the translator
    # rewrites a bare `Red` to `Attr(Color, "Red")` so the lowered
    # IR / TPy AST sees a canonical qualified access.
    enum_member_to_type: dict[str, str] = field(default_factory=dict)
    # Enum name -> list of member names (kept for diagnostics / future
    # checks like exhaustive case-arm analysis).
    enum_types: dict[str, list[str]] = field(default_factory=dict)
    # User-defined type aliases that don't materialize as IR Record /
    # Enum nodes. Today this carries subrange types (`type Byte
    # = 0..255` -> integer with bounds asserts) and set-of aliases;
    # later milestones can add string aliases, pointer aliases, etc.
    type_aliases: dict[str, object] = field(default_factory=dict)
    # Counter for synthetic locals introduced by lowering (case-subject
    # temps, etc.). Each fresh name is `__pascal_synth_N`.
    next_synth_id: int = 0
    # Subrange bounds for variables / parameters whose declared type is
    # a subrange alias. Keyed by var/param name -> (lo, hi). Used by
    # assignment lowering to wrap the RHS in `check_subrange(...)`.
    subrange_bounds: dict[str, tuple[int, int]] = field(default_factory=dict)
    # Field-level subrange bounds for record types whose fields are
    # declared with a subrange-aliased type. Keyed by (record_name,
    # field_name) -> (lo, hi). Used by compound-target assignment
    # lowering when the target is `record.field`.
    record_field_subrange: dict[tuple[str, str], tuple[int, int]] = field(
        default_factory=dict)
    # Per-routine state (saved / restored when entering / leaving each
    # subroutine; left at the defaults at module-body level).
    current_func: str | None = None
    current_func_return_type: str | None = None
    current_var_params: set[str] = field(default_factory=set)
    # SDL2 display mode resolved from `--dsl-opt pascal.sdl=on|off|auto`.
    # When True and the program uses Graph, the translator transparently
    # imports `_graph_sdl_hook` and prefixes each `closegraph` call with
    # a `_sdl_show_canvas()` so the canvas pops up in an SDL window
    # before teardown. Legacy `uses Graph` programs gain the window for
    # free; programs that compile with `sdl=off` (default in CI / when
    # libsdl2-dev is absent) stay SDL2-link-free.
    sdl_enabled: bool = False

    def add_import(self, module: str, name: str,
                   local: str | None = None) -> None:
        self.needed_imports.setdefault(module, set()).add(
            (name, local if local is not None else name))

    def fresh_synth_name(self, hint: str) -> str:
        i = self.next_synth_id
        self.next_synth_id = i + 1
        return f"__pascal_synth_{hint}_{i}"


def _resolve_sdl_mode(workspace) -> bool:
    """Decide whether SDL display is wired into Graph for this build.

    Reads the `pascal.sdl` plugin option (`on`/`off`/`auto`, default
    `auto`). `auto` probes for libsdl2 dev headers in the usual
    distro locations -- present means the user can have a real SDL2
    window, absent means PPM-only. Returns True iff the SDL2 path
    should be active.
    """
    mode = "auto"
    if workspace is not None and getattr(workspace, "options", None):
        mode = workspace.options.get("sdl", "auto").lower()
    if mode == "on":
        return True
    if mode == "off":
        return False
    # auto: probe a few canonical libsdl2-dev include locations. The
    # actual compile step still fails cleanly if the header turns out
    # to be missing, so a false-positive here just defers the error
    # by one phase.
    from pathlib import Path as _P
    for cand in (
        "/usr/include/SDL2/SDL.h",
        "/usr/local/include/SDL2/SDL.h",
        "/opt/homebrew/include/SDL2/SDL.h",
        "/usr/include/x86_64-linux-gnu/SDL2/SDL.h",
    ):
        if _P(cand).is_file():
            return True
    return False


def translate(program: pa.Program,
              module_name: str,
              workspace=None,
              ) -> tuple[FrontendModule, list[Diagnostic]]:
    ctx = _Ctx(workspace=workspace)
    ctx.sdl_enabled = _resolve_sdl_mode(workspace)

    # Pre-scan subroutines so callers can see their signatures even
    # when emitted before the callee in source order.
    for sub in program.subroutines:
        ctx.signatures[sub.name] = _Sig(
            name=sub.name,
            param_names=[p.name for p in sub.params],
            param_var_flags=[p.is_var for p in sub.params],
            return_type=sub.return_type,
        )

    # Pre-scan type blocks so all user record / enum names are known
    # before any var/param/return type is lowered against them.
    for tb in program.type_blocks:
        for td in tb.decls:
            if isinstance(td.type_spec, pa.RecordTypeSpec):
                ctx.record_types.add(td.name)
                field_map: dict[str, str] = {}
                for fg in td.type_spec.fields:
                    if isinstance(fg.type_spec, pa.NamedTypeSpec):
                        field_type: str | None = fg.type_spec.name
                    elif isinstance(fg.type_spec, pa.StringTypeSpec):
                        field_type = "string"
                    else:
                        field_type = None
                    if field_type is not None:
                        for fname in fg.names:
                            field_map[fname] = field_type
                # Variant records (flatten): the parent record
                # holds the common fields PLUS the discriminant and
                # every variant's fields as plain siblings. TP7
                # itself doesn't enforce the discriminant at
                # runtime, so a flat layout matches the source-
                # language semantics exactly; the storage cost is
                # the sum (rather than the max) of the variants
                # which is irrelevant for the kid-program record
                # sizes this POC targets.
                if td.type_spec.variant is not None:
                    if isinstance(td.type_spec.variant.tag_type,
                                  pa.NamedTypeSpec):
                        field_map[td.type_spec.variant.tag_name] = (
                            td.type_spec.variant.tag_type.name
                        )
                    for case in td.type_spec.variant.cases:
                        for vfg in case.fields:
                            v_field_type = (
                                vfg.type_spec.name
                                if isinstance(vfg.type_spec,
                                              pa.NamedTypeSpec)
                                else None
                            )
                            if v_field_type is not None:
                                for fname in vfg.names:
                                    field_map[fname] = v_field_type
                ctx.record_fields[td.name] = field_map
            elif isinstance(td.type_spec, pa.EnumTypeSpec):
                ctx.enum_types[td.name] = list(td.type_spec.members)
                for member in td.type_spec.members:
                    if member in ctx.enum_member_to_type:
                        ctx.diagnostics.append(_diag(
                            f"enum member {member!r} declared in both "
                            f"{ctx.enum_member_to_type[member]!r} and "
                            f"{td.name!r}",
                            td.loc,
                        ))
                        continue
                    ctx.enum_member_to_type[member] = td.name
            elif isinstance(td.type_spec, pa.SubrangeTypeSpec):
                # Subrange types lower to plain integer. The alias
                # name is recorded so var decls / parameter types can
                # reference it.
                ctx.type_aliases[td.name] = td.type_spec
            elif isinstance(td.type_spec, pa.SetTypeSpec):
                # `type IntSet = set of integer;` registers as an
                # alias; var decls / params route through the alias
                # back to the underlying `set[T]` IR type.
                ctx.type_aliases[td.name] = td.type_spec
            elif isinstance(td.type_spec, pa.PointerTypeSpec):
                # `type PNode = ^Node;` -- pointer type alias. The
                # pointee may refer to a record declared later in
                # the same type block (the canonical linked-list /
                # tree pattern); type lowering resolves the
                # pointee name after the prescan completes by
                # walking `ctx.record_types` / `ctx.type_aliases`,
                # so forward references work for free.
                ctx.type_aliases[td.name] = td.type_spec
            elif isinstance(td.type_spec, pa.ProcedureTypeSpec):
                # `type Fn = procedure(...)` / `type Fn = function
                # (...): R` -- procedural type alias.
                ctx.type_aliases[td.name] = td.type_spec
            elif isinstance(td.type_spec, pa.ArrayTypeSpec):
                # `type Vec = array[lo..hi] of E;` -- inline-array
                # alias. Var decls referencing the alias inline-expand
                # bounds/element-type via _record_var_metadata; the
                # IR-side type lowering substitutes through
                # _lower_type_spec.
                ctx.type_aliases[td.name] = td.type_spec

    # `uses` clauses: resolve each to a canonical TPy module name and
    # mark it as a star import. Bare names (`uses Crt`) resolve only
    # against the user's project search path; `py.X` (`uses py.math`)
    # is the explicit escape hatch into TPy stdlib / arbitrary Python
    # modules. For Pascal-source units we also peek at the
    # interface-section signatures and seed `ctx.signatures` so the
    # translator's writeln-dispatch / return-type-aware paths can see
    # cross-unit functions without waiting for sema.
    for uses_name in program.uses_clauses:
        resolved, resolved_path = _resolve_uses_name_and_path(
            uses_name, program.loc, ctx)
        if resolved is not None:
            ctx.star_imports.add(resolved)
            if resolved_path is not None and resolved_path.suffix == ".pas":
                _ingest_unit_signatures(resolved_path, ctx)
            elif resolved_path is not None and resolved_path.suffix == ".py":
                _ingest_py_module_signatures(resolved_path, ctx)

    # SDL display hook: when SDL mode is active and the program uses
    # the Graph unit, transparently add `_graph_sdl_hook` to the
    # star-imports. The hook module brings in the `-lSDL2` link
    # directive and the native `sdl_show_pixels` binding; closegraph
    # call lowering will prefix each `closegraph` with a synthetic
    # `_sdl_show_canvas()` call so the window pops up at teardown.
    if ctx.sdl_enabled and "graph" in ctx.star_imports:
        ctx.star_imports.add("_graph_sdl_hook")

    records: list = []
    enums: list = []
    top_level_stmts: list = []
    functions: list = []

    # Type blocks -> IR Records / Enums (in declaration order, so a
    # later type can reference earlier ones). Subrange aliases were
    # registered into `ctx.type_aliases` during the pre-scan and
    # don't materialise as IR nodes.
    for tb in program.type_blocks:
        for td in tb.decls:
            if isinstance(td.type_spec, pa.RecordTypeSpec):
                recs = _lower_type_decl(td, ctx)
                if recs is not None:
                    records.extend(recs)
            elif isinstance(td.type_spec, pa.EnumTypeSpec):
                enum_node = _lower_enum_decl(td, ctx)
                if enum_node is not None:
                    enums.append(enum_node)
            elif isinstance(td.type_spec, pa.SubrangeTypeSpec):
                pass  # registered in pre-scan as a type alias
            elif isinstance(td.type_spec, pa.SetTypeSpec):
                pass  # registered in pre-scan as a type alias
            elif isinstance(td.type_spec, pa.PointerTypeSpec):
                pass  # registered in pre-scan as a type alias
            elif isinstance(td.type_spec, pa.ProcedureTypeSpec):
                pass  # registered in pre-scan as a type alias
            elif isinstance(td.type_spec, pa.ArrayTypeSpec):
                pass  # registered in pre-scan as a type alias
            else:
                ctx.diagnostics.append(_diag(
                    f"unsupported type declaration "
                    f"{type(td.type_spec).__name__}",
                    td.loc,
                ))

    # Module-level const sections. Each Pascal const declaration
    # becomes an IR `VarDecl(init=...)` with a type inferred from the
    # initializer literal. Immutability is enforced at the source
    # level by the lack of any reassignment path that targets the
    # name (Pascal forbids `const X := ...`); a downstream sema
    # check is future work.
    for cb in program.const_blocks:
        for cd in cb.decls:
            lowered = _lower_const_decl(cd, ctx)
            if lowered is None:
                continue
            if isinstance(lowered, (tuple, list)):
                top_level_stmts.extend(lowered)
            else:
                top_level_stmts.append(lowered)

    # Module-level var section -> per-name IR VarDecls. Scalar globals
    # stay uninitialised in the IR (codegen emits `{}` zero-init).
    # Records need an explicit default-constructor init -- TPy rejects
    # uninitialised record globals.
    if program.var_block is not None:
        for decl in program.var_block.decls:
            for name in decl.names:
                ir_type = _lower_type_spec(decl.type_spec, ctx)
                if ir_type is None:
                    continue
                _record_var_metadata(name, decl.type_spec, ctx)
                top_level_stmts.append(VarDecl(
                    name=name, type=ir_type,
                    init=_default_init_module(decl.type_spec, decl.loc, ctx),
                    mutable=True, loc=_to_ir_loc(decl.loc),
                ))

    # Module-level body. For a `program X;` this is the main begin /
    # end block. For a `unit X;` it's the optional `initialization
    # ... end` section -- absent units have `block is None` and emit
    # nothing here.
    if program.block is not None:
        for stmt in program.block.statements:
            top_level_stmts.extend(_lower_stmt_to_tuple(stmt, ctx))

    # Subroutines (including any nested ones declared inside a
    # routine's local-decl section). Nested subroutines lower to
    # module-level functions with mangled names; their parent's
    # body sees the rename in `ctx.nested_renames`.
    for sub in program.subroutines:
        fns = _lower_subroutine(sub, ctx)
        if fns is not None:
            functions.extend(fns)

    # Emit imports in a deterministic order: star imports first (so
    # any name-collision diagnostics blame the explicit uses-clause
    # site), then the per-name imports for runtime helpers.
    star_decls = tuple(
        StarImport(module=mod)
        for mod in sorted(ctx.star_imports)
    )
    from_decls = tuple(
        FromImport(
            module=mod,
            names=tuple(sorted(
                (ImportName(original=n, local=local) for n, local in names),
                key=lambda im: im.local,
            )),
        )
        for mod, names in sorted(ctx.needed_imports.items())
        if mod not in ctx.star_imports
    )
    imports = star_decls + from_decls

    fm = FrontendModule(
        qname=module_name,
        source_language="pascal",
        source_lines=program.source_lines,
        imports=imports,
        records=tuple(records),
        enums=tuple(enums),
        functions=tuple(functions),
        top_level_stmts=tuple(top_level_stmts),
        directives=FrontendDirectives(),
    )
    return fm, ctx.diagnostics


# ---------------------------------------------------------------------------
# Type lowering

_PASCAL_STDLIB_DIR = (
    Path(__file__).resolve().parent.parent / "pascal" / "lib"
)


def _resolve_uses_name_and_path(uses_name: str, loc: pa.Loc,
                                ctx: _Ctx) -> tuple:
    """Resolve a Pascal `uses` target. Returns `(module_name, path)`.

    - `py.X`           -> `(X, None)` -- defer to TPy resolver; no
                          file-system lookup at translate time.
    - bare `Foo`       -> search user dirs first (then the Pascal-
                          frontend stdlib at `pascal/lib/`) for
                          `Foo.pas` / `foo.py`; returns the file's
                          stem and absolute path.  Returns
                          `(None, None)` and emits a diagnostic
                          when not found.

    The Pascal stdlib (Crt, ...) lives at `_PASCAL_STDLIB_DIR` --
    distinct from TPy's `lib/tpy/`, so bare `uses Math;` doesn't
    accidentally pick up `lib/tpy/math.py`. The TPy stdlib remains
    reachable via the explicit `uses py.X;` escape hatch.
    """
    if uses_name.startswith("py."):
        return uses_name[3:], None
    ws = ctx.workspace
    if ws is None:
        return uses_name, None
    stdlib_dirs = {d.resolve() for d in ws.stdlib_search_dirs}
    user_dirs = [
        d for d in ws.search_dirs if d.resolve() not in stdlib_dirs
    ]
    target = uses_name.lower()
    import os
    search_dirs = list(user_dirs)
    if _PASCAL_STDLIB_DIR.is_dir():
        search_dirs.append(_PASCAL_STDLIB_DIR)
    for d in search_dirs:
        try:
            entries = os.listdir(d)
        except OSError:
            continue
        for fname in entries:
            stem, _, ext = fname.rpartition(".")
            if ext not in ("pas", "py"):
                continue
            if stem.lower() == target:
                return stem, d / fname
    ctx.diagnostics.append(_diag(
        f"unit {uses_name!r} not found in project directories. "
        f"Use `py.{uses_name.lower()}` to import a TPy / Python "
        f"module by that name explicitly.",
        loc,
    ))
    return None, None


def _ingest_py_module_signatures(path, ctx: _Ctx) -> None:
    """Parse a Pascal-side TPy module (`.py`) and harvest top-level
    `def` signatures into `ctx.signatures`. Used so a Pascal bare
    name like `ch := ReadKey;` (no parens) can be recognized as a
    parameterless function call rather than a constant read.

    Only top-level `def`s are visited; classes / nested defs / async
    defs are skipped. The harvested signature uses a generic
    return-type marker (`'auto'`) -- the translator only needs to
    know that a name refers to a callable, not the precise return
    type."""
    try:
        source = read_pascal_source(path)
        tree = _pyast.parse(source)
    except Exception:
        return
    for node in tree.body:
        if not isinstance(node, _pyast.FunctionDef):
            continue
        if node.name.startswith("_"):
            continue
        if node.name in ctx.signatures:
            continue
        # Only count positional-or-keyword args without defaults --
        # default-valued args still let the user write the bare-name
        # form, but for translator dispatch we mirror only the
        # required parameters.
        args_obj = node.args
        param_names = [a.arg for a in args_obj.posonlyargs] \
                      + [a.arg for a in args_obj.args]
        # `*args` and `**kwargs` aren't supported on Pascal-callable
        # functions; skip such defs (likely Python-only helpers).
        if args_obj.vararg or args_obj.kwarg:
            continue
        ctx.signatures[node.name] = _Sig(
            name=node.name,
            param_names=param_names,
            param_var_flags=[False] * len(param_names),
            return_type="auto",
        )


def _ingest_unit_signatures(path, ctx: _Ctx) -> None:
    """Parse a Pascal `.pas` unit and add its interface-section
    subroutine signatures into `ctx.signatures`. The translator
    consults this map for writeln-dispatch and return-type
    decisions; without it, every cross-unit call looks unknown.

    Parse errors are swallowed -- they'll resurface when the
    compiler discovers and re-parses the unit through the normal
    path, at which point the user sees the real diagnostic.
    """
    from . import parser as pa_parser
    try:
        source = read_pascal_source(path)
        unit_program = pa_parser.parse(source, path)
    except Exception:
        return
    if unit_program.kind != "unit":
        return
    for sub in unit_program.subroutines:
        if sub.name in ctx.signatures:
            continue
        ctx.signatures[sub.name] = _Sig(
            name=sub.name,
            param_names=[p.name for p in sub.params],
            param_var_flags=[p.is_var for p in sub.params],
            return_type=sub.return_type,
        )


def _lower_enum_decl(td: pa.TypeDecl, ctx: _Ctx) -> Enum | None:
    """Lower a Pascal `type Color = (Red, Green, ...)` declaration to
    an IR `Enum`. Member values stay implicit; the IR lowering pass
    auto-numbers them starting at 0."""
    assert isinstance(td.type_spec, pa.EnumTypeSpec)
    values: list = []
    for member in td.type_spec.members:
        values.append(EnumValue(
            name=member, value=None,
            loc=_to_ir_loc(td.type_spec.loc),
        ))
    return Enum(
        name=td.name, values=tuple(values),
        loc=_to_ir_loc(td.loc),
    )


def _build_variant_init(variant, parent_name: str, parent_loc,
                          ctx: _Ctx):
    """Generate `__init__(self) -> None: self.<tag> = FirstLabel`
    for a flattened variant record. The discriminant field doesn't
    get a field-level default (TPy's `expr_to_cpp_default` doesn't
    recognise enum-attribute defaults yet), so this tiny init keeps
    the record default-constructible from the user side."""
    if not variant.cases or not variant.cases[0].labels:
        return None
    first_label = variant.cases[0].labels[0]
    if not isinstance(first_label, pa.Ident):
        ctx.diagnostics.append(_diag(
            f"variant record discriminant labels must be enum "
            f"members (got {type(first_label).__name__})",
            getattr(first_label, "loc", parent_loc),
        ))
        return None
    if not isinstance(variant.tag_type, pa.NamedTypeSpec):
        return None
    ir_loc = _to_ir_loc(parent_loc)
    assign = Assign(
        targets=(Attr(
            target=Name(ident="self", loc=ir_loc),
            ident=variant.tag_name, loc=ir_loc,
        ),),
        value=Attr(
            target=Name(ident=variant.tag_type.name, loc=ir_loc),
            ident=first_label.name, loc=ir_loc,
        ),
        loc=ir_loc,
    )
    return Function(
        name="__init__",
        params=(Param(
            name="self",
            type=NamedType(name=parent_name, args=(), loc=ir_loc),
            loc=ir_loc,
        ),),
        return_type=NamedType(name="None", args=(), loc=ir_loc),
        body=(assign,),
        is_method=True,
        loc=ir_loc,
    )


def _flatten_variant_fields(spec, ctx):
    """Pascal  -> a flat list of s
    that the parent record carries directly. The discriminant
    becomes a regular field of the tag type; every variant case's
    fields are added as siblings. TP7 itself doesn't enforce the
    tag invariant at runtime, so the flat layout matches the
    source-language semantics exactly: setting  after
     just writes a stale slot that won't be read
    until the user resets the kind. Returns None on error."""
    variant = spec.variant
    fields: list = []
    # Discriminant field. The tag name ( in )
    # surfaces as a plain enum/ordinal field; reads / writes route
    # through the standard FieldAccess / Assign paths.
    tag_ir_type = _lower_type_spec(variant.tag_type, ctx)
    if tag_ir_type is None:
        return None
    # No default here -- enum-typed defaults are handled by the
    # auto-generated `__init__` in `_lower_type_decl` (TPy's
    # field-default validator only accepts literal-ish constants).
    fields.append(Field(
        name=variant.tag_name, type=tag_ir_type,
        default=None, loc=_to_ir_loc(variant.loc),
    ))
    # Variant fields, flattened across cases. A name collision
    # across two variants is illegal in TP7; we surface a clean
    # diagnostic rather than emitting a duplicate field.
    seen: set[str] = set()
    for case in variant.cases:
        for fg in case.fields:
            ir_t = _lower_type_spec(fg.type_spec, ctx)
            if ir_t is None:
                return None
            default = _field_default_for_spec(fg.type_spec, fg.loc, ctx)
            for name in fg.names:
                if name in seen:
                    ctx.diagnostics.append(_diag(
                        f"variant field {name!r} declared in more "
                        f"than one case (flatten layout requires "
                        f"unique field names across variants)",
                        fg.loc,
                    ))
                    return None
                seen.add(name)
                fields.append(Field(
                    name=name, type=ir_t, default=default,
                    loc=_to_ir_loc(fg.loc),
                ))
    return fields




def _lower_type_decl(td: pa.TypeDecl, ctx: _Ctx) -> list | None:
    """Lower a single `type X = TypeSpec` declaration to a list of
    IR Records (one entry today; future variants of `record` could
    expand to several). Returns None on error."""
    if isinstance(td.type_spec, pa.RecordTypeSpec):
        fields: list = []
        for fg in td.type_spec.fields:
            ir_t = _lower_type_spec(fg.type_spec, ctx)
            if ir_t is None:
                return None
            default = _field_default_for_spec(fg.type_spec, fg.loc, ctx)
            for name in fg.names:
                fields.append(Field(
                    name=name, type=ir_t, default=default,
                    loc=_to_ir_loc(fg.loc),
                ))
        methods: tuple = ()
        if td.type_spec.variant is not None:
            variant_fields = _flatten_variant_fields(td.type_spec, ctx)
            if variant_fields is None:
                return None
            fields.extend(variant_fields)
            # TPy's field-default validator rejects `EnumName.MemberName`
            # as a non-const default (`expr_to_cpp_default` doesn't yet
            # recognise enum-attribute accesses), so the discriminant
            # field can't carry its first-variant default directly.
            # Generate a tiny `__init__` that assigns it instead;
            # everything else relies on per-field defaults.
            init = _build_variant_init(
                td.type_spec.variant, td.name, td.loc, ctx,
            )
            if init is None:
                return None
            methods = (init,)
        return [Record(
            name=td.name, fields=tuple(fields),
            methods=methods,
            loc=_to_ir_loc(td.loc),
        )]
    ctx.diagnostics.append(_diag(
        f"M5 type declarations only support `record` (not "
        f"{type(td.type_spec).__name__})",
        td.loc,
    ))
    return None


def _lower_type_spec(spec, ctx: _Ctx):
    """Lower a Pascal TypeSpec to an IR type. Returns NamedType (for
    builtins, user records, or strings) or NamedType("Array", ...).
    """
    if isinstance(spec, pa.NamedTypeSpec):
        # Built-in scalar (integer / boolean / char) routes through the
        # built-in mapping; user record types pass through as-is.
        if spec.name in _TYPE_MAP:
            tpy_name = _TYPE_MAP[spec.name]
            if tpy_name not in _BUILTIN_TYPES_NO_IMPORT:
                ctx.add_import("tpy", tpy_name)
            return NamedType(name=tpy_name, args=(),
                             loc=_to_ir_loc(spec.loc))
        if spec.name == "text":
            ctx.add_import("pascal.runtime.io", "TextFile")
            return NamedType(name="TextFile", args=(),
                             loc=_to_ir_loc(spec.loc))
        # TP7 BGI types that come from the Graph unit. Programs that
        # `uses Graph;` have these symbols in their star-import
        # namespace; we don't add an explicit `from graph import`
        # because the user already did. `pointer` maps to `BgiImage`
        # -- the legacy corpus only ever uses `pointer` as an image
        # save/restore buffer, so an alias is enough.
        # `fillpatterntype` flattens to `Array[int32, 8]` directly
        # (it's a TP7 `array[1..8] of byte`); `pointtype` resolves
        # to the matching `pointtype` record exported by graph.py.
        if spec.name == "pointer":
            return NamedType(name="BgiImage", args=(),
                             loc=_to_ir_loc(spec.loc))
        if spec.name == "pointtype":
            return NamedType(name="pointtype", args=(),
                             loc=_to_ir_loc(spec.loc))
        if spec.name == "fillpatterntype":
            ctx.add_import("tpy", "int32")
            ctx.add_import("tpy", "Array")
            return NamedType(
                name="Array",
                args=(TypeTypeArg(value=NamedType(
                          name="int32", args=(),
                          loc=_to_ir_loc(spec.loc))),
                      IntTypeArg(value=8)),
                loc=_to_ir_loc(spec.loc),
            )
        if spec.name in ctx.record_types or spec.name in ctx.enum_types:
            return NamedType(name=spec.name, args=(),
                             loc=_to_ir_loc(spec.loc))
        if spec.name in ctx.type_aliases:
            # Re-lower as the underlying type. M10 only carries
            # subrange aliases (integer-backed).
            return _lower_type_spec(ctx.type_aliases[spec.name], ctx)
        ctx.diagnostics.append(_diag(
            f"unknown type {spec.name!r}", spec.loc))
        return None
    if isinstance(spec, pa.ArrayTypeSpec):
        elem = _lower_type_spec(spec.element, ctx)
        if elem is None:
            return None
        lo = _resolve_array_bound(spec.lower, ctx)
        hi = _resolve_array_bound(spec.upper, ctx)
        if lo is None or hi is None:
            return None
        count = hi - lo + 1
        ctx.add_import("tpy", "Array")
        return NamedType(
            name="Array",
            args=(TypeTypeArg(value=elem),
                  IntTypeArg(value=count)),
            loc=_to_ir_loc(spec.loc),
        )
    if isinstance(spec, pa.StringTypeSpec):
        ctx.add_import("pascal.runtime.strings", "PStr")
        return NamedType(
            name="PStr",
            args=(IntTypeArg(value=spec.capacity),),
            loc=_to_ir_loc(spec.loc),
        )
    if isinstance(spec, pa.SubrangeTypeSpec):
        # The IR type is plain `int32`; subrange enforcement happens at
        # the assignment / parameter-entry sites by wrapping the RHS in
        # `check_subrange(value, lo, hi, name)`. Going via a runtime
        # helper rather than a new IR-level Assert node keeps the
        # subrange invariant fully inside the Pascal frontend.
        ctx.add_import("tpy", "int32")
        return NamedType(name="int32", args=(),
                         loc=_to_ir_loc(spec.loc))
    if isinstance(spec, pa.SetTypeSpec):
        elem = _lower_type_spec(spec.element, ctx)
        if elem is None:
            return None
        return NamedType(
            name="set",
            args=(TypeTypeArg(value=elem),),
            loc=_to_ir_loc(spec.loc),
        )
    if isinstance(spec, pa.PointerTypeSpec):
        pointee = _lower_type_spec(spec.pointee, ctx)
        if pointee is None:
            return None
        return PointerType(
            inner=pointee, loc=_to_ir_loc(spec.loc),
        )
    if isinstance(spec, pa.ProcedureTypeSpec):
        param_types: list = []
        for p in spec.params:
            pt = _lower_type_spec(p.type_spec, ctx)
            if pt is None:
                return None
            param_types.append(pt)
        ret: object | None = None
        if spec.return_type is not None:
            ret = _lower_type_spec(spec.return_type, ctx)
            if ret is None:
                return None
        return CallableType(
            params=tuple(param_types), return_type=ret,
            loc=_to_ir_loc(spec.loc),
        )
    ctx.diagnostics.append(_diag(
        f"unsupported type spec {type(spec).__name__}",
        getattr(spec, "loc", _zero_loc()),
    ))
    return None


def _lower_record_literal(lit: pa.RecordLit, record_name: str,
                          ctx: _Ctx):
    """Lower a Pascal record literal `(field1: v1; field2: v2; ...)`
    to a positional `record_name(v1, v2, ...)` constructor call.
    Used by array-of-record typed-consts where the array path needs
    one expression per element (can't run a build-then-assign
    sequence inline). The fields are passed in source order; the
    record class is expected to declare a positional `__init__`
    that matches (pointtype and friends do).
    """
    ir_loc = _to_ir_loc(lit.loc)
    arg_irs: list = []
    for _fname, fval in lit.fields:
        fv = _lower_expr(fval, ctx)
        if fv is None:
            return None
        arg_irs.append(fv)
    return Call(
        callee=Name(ident=record_name, loc=ir_loc),
        args=tuple(arg_irs), loc=ir_loc,
    )


def _lower_typed_const_decl(decl: pa.ConstDecl, ctx: _Ctx):
    """Typed-const form: `const name: T = <ArrayLit | RecordLit |
    scalar>`. The type annotation drives both the IR shape and the
    value form expected. Arrays accept a parens-list of scalars;
    records accept a parens-list of `field: value` pairs; scalar
    types fall through to the literal init path."""
    spec = decl.type_spec
    ir_loc = _to_ir_loc(decl.loc)
    # TP7's `FillPatternType` is `array[1..8] of byte`; the legacy
    # corpus declares fill patterns as `const wz: fillpatterntype =
    # ($aa, $55, ...)`. Expand the named type to its underlying
    # array spec so the array-typed-const path below handles it.
    if (isinstance(spec, pa.NamedTypeSpec)
            and spec.name == "fillpatterntype"):
        spec = pa.ArrayTypeSpec(
            lower=1, upper=8,
            element=pa.NamedTypeSpec(name="byte", loc=spec.loc),
            loc=spec.loc,
        )
        decl = pa.ConstDecl(
            name=decl.name, value=decl.value, type_spec=spec,
            loc=decl.loc,
        )
    _record_var_metadata(decl.name, spec, ctx)
    if isinstance(spec, pa.ArrayTypeSpec) and isinstance(
            decl.value, pa.ArrayLit):
        ir_type = _lower_type_spec(spec, ctx)
        if ir_type is None:
            return None
        lo = _resolve_array_bound(spec.lower, ctx)
        hi = _resolve_array_bound(spec.upper, ctx)
        if lo is None or hi is None:
            return None
        expected = hi - lo + 1
        if len(decl.value.elements) != expected:
            ctx.diagnostics.append(_diag(
                f"typed-const {decl.name!r} expects {expected} "
                f"element(s), got {len(decl.value.elements)}",
                decl.loc,
            ))
            return None
        elem_ir_type = _lower_type_spec(spec.element, ctx)
        if elem_ir_type is None:
            return None
        # Detect array-of-record (e.g. `array[1..N] of pointtype`).
        # Element RecordLits then lower as constructor calls with
        # per-field assignments rather than a flat value -- TPy
        # records don't auto-derive a keyword-arg ctor when fields
        # have defaults.
        record_elem_name: str | None = None
        if (isinstance(spec.element, pa.NamedTypeSpec)
                and (spec.element.name in ctx.record_types
                     or spec.element.name in ("pointtype",))):
            record_elem_name = spec.element.name
        elem_irs: list = []
        for elem in decl.value.elements:
            if (record_elem_name is not None
                    and isinstance(elem, pa.RecordLit)):
                le = _lower_record_literal(
                    elem, record_elem_name, ctx)
            else:
                le = _lower_expr(elem, ctx)
            if le is None:
                return None
            elem_irs.append(le)
        # TPy's hand-written `Array[T, N]([...])` idiom relies on the
        # parser-set `subscript_callee` plus type inference from the
        # LHS annotation; the frontend IR's typed Call shape with
        # `type_args` confuses the `Array has no __init__` guard
        # (the parser doesn't see the call as a generic-ctor
        # invocation in this path). Lower the const as a plain
        # `<annotation> = <ListLit>` instead -- TPy's analyze-with-
        # hint path on TpyArrayLiteral specialises to `Array[T, N]`
        # constructor directly when the hint is array-shaped.
        list_arg = IRListLit(
            elements=tuple(elem_irs), loc=ir_loc,
        )
        return VarDecl(
            name=decl.name, type=ir_type, init=list_arg,
            mutable=True, loc=ir_loc,
        )
    if (isinstance(spec, pa.NamedTypeSpec)
            and spec.name in ctx.record_types
            and isinstance(decl.value, pa.RecordLit)):
        # Typed-record-const: lowered as a default-constructed
        # record followed by per-field assignments. TPy doesn't
        # auto-derive a keyword-arg constructor when every field
        # has a default, so we can't fold the init into one call.
        # The end result is functionally identical for the kid-
        # program scope (TP7 itself doesn't enforce that consts are
        # immutable at the bytecode level either).
        ir_type = _lower_type_spec(spec, ctx)
        if ir_type is None:
            return None
        record_field_map = ctx.record_fields.get(spec.name, {})
        ctor_call = Call(
            callee=Name(ident=spec.name, loc=ir_loc),
            args=(), loc=ir_loc,
        )
        stmts: list = [VarDecl(
            name=decl.name, type=ir_type, init=ctor_call,
            mutable=True, loc=ir_loc,
        )]
        for fname, fvalue in decl.value.fields:
            if fname not in record_field_map:
                ctx.diagnostics.append(_diag(
                    f"typed-record-const {decl.name!r}: field "
                    f"{fname!r} is not declared on record "
                    f"{spec.name!r}",
                    decl.loc,
                ))
                return None
            fv_ir = _lower_expr(fvalue, ctx)
            if fv_ir is None:
                return None
            stmts.append(Assign(
                targets=(Attr(
                    target=Name(ident=decl.name, loc=ir_loc),
                    ident=fname, loc=ir_loc,
                ),),
                value=fv_ir, loc=ir_loc,
            ))
        return tuple(stmts) if len(stmts) > 1 else stmts[0]
    if isinstance(decl.value, (pa.ArrayLit, pa.RecordLit)):
        ctx.diagnostics.append(_diag(
            f"typed-const {decl.name!r}: value form doesn't match "
            f"declared type {type(spec).__name__}",
            decl.loc,
        ))
        return None
    # Scalar typed const: same path as the untyped form, but with
    # the user's declared type as the annotation.
    ir_type = _lower_type_spec(spec, ctx)
    if ir_type is None:
        return None
    init = _lower_expr(decl.value, ctx)
    if init is None:
        return None
    return VarDecl(
        name=decl.name, type=ir_type, init=init,
        mutable=False, loc=ir_loc,
    )


def _lower_const_decl(decl: pa.ConstDecl, ctx: _Ctx):
    """Lower a Pascal `const N = value;` (untyped) or
    `const arr: T = (...);` (typed) to an IR `VarDecl(init=value)`.

    The untyped form infers the IR type from the literal shape;
    the typed form uses the explicit type annotation and routes
    array / record value literals through the matching IR
    constructors. Compile-time constant expressions are future
    work; document the gap rather than partially support them.
    """
    if decl.type_spec is not None:
        return _lower_typed_const_decl(decl, ctx)
    value = decl.value
    type_name: str | None = None
    if isinstance(value, pa.IntLit):
        type_name = "integer"
    elif isinstance(value, pa.FloatLit):
        type_name = "real"
    elif isinstance(value, pa.BoolLit):
        type_name = "boolean"
    elif isinstance(value, pa.StrLit):
        type_name = "string_view"  # treat as str (TPy StrView)
    elif isinstance(value, pa.UnaryOp) and value.op in ("+", "-"):
        inner = value.operand
        if isinstance(inner, pa.IntLit):
            type_name = "integer"
        elif isinstance(inner, pa.FloatLit):
            type_name = "real"
    if type_name is None:
        ctx.diagnostics.append(_diag(
            f"const {decl.name!r} value must be a literal "
            f"(or use a typed-const form `name: T = ...`)",
            decl.loc,
        ))
        return None
    # Stash integer consts so later sites that need a compile-time
    # value (e.g. `array[1..N] of T`, where the array bound parser
    # captures `N` as an `ArrayBoundRef`) can look it up.
    if type_name == "integer":
        if isinstance(value, pa.IntLit):
            ctx.const_values[decl.name] = value.value
        elif (isinstance(value, pa.UnaryOp) and value.op in ("+", "-")
              and isinstance(value.operand, pa.IntLit)):
            sign = -1 if value.op == "-" else 1
            ctx.const_values[decl.name] = sign * value.operand.value
    # Map the inferred Pascal type to its IR shape. `string_view` is
    # the str/StrView path -- consts that hold a string literal stay
    # `str`-typed, not PStr; existing string-assign machinery already
    # routes a `str` source into a PStr lvalue when needed.
    if type_name == "string_view":
        ir_type = NamedType(name="str", args=(), loc=_to_ir_loc(decl.loc))
        ctx.type_env[decl.name] = "string_view"
        ctx.type_kinds[decl.name] = "string"
    else:
        spec = pa.NamedTypeSpec(name=type_name, loc=decl.loc)
        ir_type = _lower_type_spec(spec, ctx)
        if ir_type is None:
            return None
        ctx.type_env[decl.name] = type_name
        ctx.type_kinds[decl.name] = "scalar"
    init = _lower_expr(value, ctx)
    if init is None:
        return None
    return VarDecl(
        name=decl.name, type=ir_type, init=init,
        mutable=True, loc=_to_ir_loc(decl.loc),
    )


def _record_var_metadata(name: str, spec, ctx: _Ctx) -> None:
    """Update the static type env and per-variable metadata (array
    lower bounds, string capacities) based on a Pascal var's declared
    type."""
    ctx.type_kinds[name] = _type_kind(spec, ctx)
    if isinstance(spec, pa.NamedTypeSpec):
        # Resolve through type aliases (subranges, future aliases)
        # so writeln dispatch sees the underlying Pascal type rather
        # than the alias name.
        resolved = spec.name
        seen: set[str] = set()
        subrange_bounds: tuple[int, int] | None = None
        pointer_pointee: object | None = None
        while resolved in ctx.type_aliases and resolved not in seen:
            seen.add(resolved)
            target = ctx.type_aliases[resolved]
            if isinstance(target, pa.NamedTypeSpec):
                resolved = target.name
                continue
            if isinstance(target, pa.SubrangeTypeSpec):
                subrange_bounds = (target.lower, target.upper)
                resolved = "integer"
            elif isinstance(target, pa.SetTypeSpec):
                resolved = "set"
            elif isinstance(target, pa.PointerTypeSpec):
                pointer_pointee = target.pointee
                resolved = "pointer"
            elif isinstance(target, pa.ProcedureTypeSpec):
                resolved = "procedure"
            elif isinstance(target, pa.ArrayTypeSpec):
                # `type Vec = array[lo..hi] of E;` -- inline-expand
                # the alias into the var's metadata so index lowering
                # picks up bounds and element type.
                _record_var_metadata(name, target, ctx)
                return
            break
        ctx.type_env[name] = resolved
        if subrange_bounds is not None:
            ctx.subrange_bounds[name] = subrange_bounds
        if pointer_pointee is not None:
            ctx.pointer_pointee[name] = pointer_pointee
        return
    if isinstance(spec, pa.ArrayTypeSpec):
        ctx.type_env[name] = "array"
        lo = _resolve_array_bound(spec.lower, ctx)
        hi = _resolve_array_bound(spec.upper, ctx)
        if lo is not None:
            ctx.array_lower_bounds[name] = lo
        if hi is not None:
            ctx.array_upper_bounds[name] = hi
        if isinstance(spec.element, pa.NamedTypeSpec):
            ctx.array_element_type[name] = spec.element.name
        return
    if isinstance(spec, pa.StringTypeSpec):
        ctx.type_env[name] = "string"
        ctx.string_vars[name] = spec.capacity
        return
    if isinstance(spec, pa.SetTypeSpec):
        ctx.type_env[name] = "set"
        return
    if isinstance(spec, pa.PointerTypeSpec):
        ctx.type_env[name] = "pointer"
        # Remember the pointee spec keyed by var name -- `New(p)` /
        # `Dispose(p)` need the pointee type at the call site.
        ctx.pointer_pointee[name] = spec.pointee
        return
    if isinstance(spec, pa.ProcedureTypeSpec):
        ctx.type_env[name] = "procedure"
        return


def _resolve_array_bound(bound, ctx: _Ctx) -> int | None:
    """Resolve an array-bound expression captured by the parser to
    a concrete `int`. Integer literals pass through unchanged;
    `ArrayBoundRef(name)` looks up the named const in
    `ctx.const_values`, emitting a clean diagnostic when the name
    isn't a known compile-time integer."""
    if isinstance(bound, int):
        return bound
    if isinstance(bound, pa.ArrayBoundRef):
        if bound.name in ctx.const_values:
            return ctx.const_values[bound.name]
        ctx.diagnostics.append(_diag(
            f"array bound {bound.name!r} is not a declared "
            f"integer constant",
            bound.loc,
        ))
        return None
    ctx.diagnostics.append(_diag(
        f"unsupported array bound shape: {type(bound).__name__}",
        getattr(bound, "loc", _zero_loc()),
    ))
    return None


# Type kinds whose `x := v` lowers to a plain `x = v`, which holds the
# value Pascal's assignment does. Every other kind -- a set lowers to
# TPy `set[T]`, a reference type -- lowers to `x = copy(v)`.
_VALUE_KINDS: frozenset[str] = frozenset({
    "scalar", "string", "enum", "pointer", "procedural",
})


def _type_kind(spec, ctx: _Ctx) -> str:
    """Kind of a Pascal type spec, through its type aliases: scalar,
    string, enum, pointer, procedural, record, array, set or unknown.
    A name declared in this program is classified by its declaration
    before any builtin spelling."""
    spec = _resolve_alias_target(spec, ctx)
    if isinstance(spec, pa.NamedTypeSpec):
        if spec.name in ctx.record_types:
            return "record"
        if spec.name in ctx.enum_types:
            return "enum"
        if spec.name in _TYPE_MAP:
            return "scalar"
        if spec.name == "string":
            return "string"
        # The Graph unit's untyped `pointer` (an image buffer) aliases
        # what it is assigned, like any Pascal pointer.
        if spec.name == "pointer":
            return "pointer"
        return "unknown"
    if isinstance(spec, pa.SubrangeTypeSpec):
        return "scalar"
    if isinstance(spec, pa.StringTypeSpec):
        return "string"
    if isinstance(spec, pa.PointerTypeSpec):
        return "pointer"
    if isinstance(spec, pa.ProcedureTypeSpec):
        return "procedural"
    if isinstance(spec, pa.ArrayTypeSpec):
        return "array"
    if isinstance(spec, pa.SetTypeSpec):
        return "set"
    if isinstance(spec, pa.RecordTypeSpec):
        return "record"
    return "unknown"


def _resolve_alias_target(spec, ctx: _Ctx):
    """Walk through `type X = Y;` aliases until a non-NamedTypeSpec
    target is reached. Returns the resolved spec (which may still be
    a NamedTypeSpec if the name has no alias entry)."""
    seen: set[str] = set()
    while (isinstance(spec, pa.NamedTypeSpec)
           and spec.name in ctx.type_aliases
           and spec.name not in seen):
        seen.add(spec.name)
        spec = ctx.type_aliases[spec.name]
    return spec


def _default_init_for_spec(spec, loc: pa.Loc, ctx: _Ctx):
    """Zero-style default init for a function-local declaration.

    - Scalars route through `_default_init_for` (int 0, bool False).
    - User record types lower to a default constructor call `T()`.
    - Arrays / strings get their explicit type-args constructor.
    - Aliased composite types (e.g. `IntSet = set of integer`)
      resolve through `type_aliases` before defaulting.
    """
    resolved = _resolve_alias_target(spec, ctx)
    if isinstance(resolved, pa.NamedTypeSpec):
        if resolved.name in ctx.record_types:
            return _default_record_ctor(resolved.name, loc)
        # Graph-unit record aliases: bare `pointer` -> BgiImage(),
        # `pointtype` -> pointtype(). The user's program doesn't
        # declare these as record_types (they come from `uses
        # Graph;`), but they still need a default ctor call so the
        # var-decl init isn't left empty.
        if resolved.name == "pointer":
            return _default_record_ctor("BgiImage", loc)
        if resolved.name == "pointtype":
            return _default_record_ctor("pointtype", loc)
        return _default_init_for(resolved.name, loc)
    if isinstance(resolved, pa.ArrayTypeSpec):
        return _default_array_ctor(resolved, loc, ctx)
    if isinstance(resolved, pa.StringTypeSpec):
        return _default_fixstr_ctor(resolved.capacity, loc, ctx)
    if isinstance(resolved, pa.SetTypeSpec):
        # Empty `set()` constructor rather than `{}` literal -- TPy
        # treats the bare `{}` as a dict and would reject the assign
        # without an explicit set annotation; the constructor form
        # carries the type unambiguously.
        ir_loc = _to_ir_loc(loc)
        return Call(
            callee=Name(ident="set", loc=ir_loc),
            args=(), loc=ir_loc,
        )
    if isinstance(resolved, pa.NamedTypeSpec) and resolved.name == "text":
        ir_loc = _to_ir_loc(loc)
        ctx.add_import("pascal.runtime.io", "TextFile")
        return Call(
            callee=Name(ident="TextFile", loc=ir_loc),
            args=(), loc=ir_loc,
        )
    if isinstance(resolved, pa.PointerTypeSpec):
        # Default-init a pointer to `nil` (null). `Ptr[T]()` is the
        # nullptr constructor in TPy; we emit it with explicit
        # type_args so codegen knows the pointee type.
        return _make_nil_ptr(resolved.pointee, loc, ctx)
    return None


def _make_nil_ptr(pointee_spec, loc: pa.Loc, ctx: _Ctx):
    """Default-init of a pointer-typed variable -- `None` (Pascal
    `nil`). The variable's declared type (`Ptr[T]`) gives TPy the
    pointee type at the assignment / declaration site, so we don't
    have to spell `Ptr[T]()` here. Mirrors the idiom in
    `tests/cases/pointers/ptr_none_checks`."""
    return NoneLit(loc=_to_ir_loc(loc))


def _default_init_module(spec, loc: pa.Loc, ctx: _Ctx):
    """Default init for a module-level variable. Scalars get None (C++
    auto-zero-init applies); records, arrays, and strings require an
    explicit constructor call -- TPy rejects uninitialised non-value
    globals."""
    resolved = _resolve_alias_target(spec, ctx)
    if isinstance(resolved, pa.NamedTypeSpec):
        if resolved.name in ctx.record_types:
            return _default_record_ctor(resolved.name, loc)
        # Same graph-unit aliases as the function-local default path.
        if resolved.name == "pointer":
            return _default_record_ctor("BgiImage", loc)
        if resolved.name == "pointtype":
            return _default_record_ctor("pointtype", loc)
    if isinstance(resolved, pa.ArrayTypeSpec):
        return _default_array_ctor(resolved, loc, ctx)
    if isinstance(resolved, pa.StringTypeSpec):
        return _default_fixstr_ctor(resolved.capacity, loc, ctx)
    if isinstance(resolved, pa.SetTypeSpec):
        # Empty `set()` constructor rather than `{}` literal -- TPy
        # treats the bare `{}` as a dict and would reject the assign
        # without an explicit set annotation; the constructor form
        # carries the type unambiguously.
        ir_loc = _to_ir_loc(loc)
        return Call(
            callee=Name(ident="set", loc=ir_loc),
            args=(), loc=ir_loc,
        )
    if isinstance(resolved, pa.NamedTypeSpec) and resolved.name == "text":
        ir_loc = _to_ir_loc(loc)
        ctx.add_import("pascal.runtime.io", "TextFile")
        return Call(
            callee=Name(ident="TextFile", loc=ir_loc),
            args=(), loc=ir_loc,
        )
    return None


def _default_array_ctor(spec: pa.ArrayTypeSpec, loc: pa.Loc, ctx: _Ctx):
    """`Array[T, N]()` constructor call. The translator emits the
    type args explicitly via IR `Call.type_args`; lowering threads
    them into the resulting TpyCall's `call_type` so sema's type-
    instantiation path picks the right element type and count."""
    elem_type = _lower_type_spec(spec.element, ctx)
    if elem_type is None:
        return None
    lo = _resolve_array_bound(spec.lower, ctx)
    hi = _resolve_array_bound(spec.upper, ctx)
    if lo is None or hi is None:
        return None
    count = hi - lo + 1
    ctx.add_import("tpy", "Array")
    ir_loc = _to_ir_loc(loc)
    return Call(
        callee=Name(ident="Array", loc=ir_loc),
        type_args=(TypeTypeArg(value=elem_type),
                   IntTypeArg(value=count)),
        args=(), loc=ir_loc,
    )


def _default_fixstr_ctor(capacity: int, loc: pa.Loc, ctx: _Ctx):
    """`PStr[N]()` constructor call."""
    ctx.add_import("pascal.runtime.strings", "PStr")
    ir_loc = _to_ir_loc(loc)
    return Call(
        callee=Name(ident="PStr", loc=ir_loc),
        type_args=(IntTypeArg(value=capacity),),
        args=(), loc=ir_loc,
    )


def _default_record_ctor(name: str, loc: pa.Loc):
    ir_loc = _to_ir_loc(loc)
    return Call(
        callee=Name(ident=name, loc=ir_loc),
        args=(), loc=ir_loc,
    )


def _field_default_for_spec(spec, loc: pa.Loc, ctx: _Ctx):
    """Default value for a record field. Scalar fields get a literal
    zero; record-typed fields get a nested default-constructor call."""
    if isinstance(spec, pa.NamedTypeSpec):
        if spec.name in ctx.record_types:
            return _default_record_ctor(spec.name, loc)
        return _default_init_for(spec.name, loc)
    return None


# ---------------------------------------------------------------------------
# Subroutines

def _lower_subroutine(sub: pa.SubroutineDecl, ctx: _Ctx,
                       name_prefix: str = "") -> list | None:
    """Lower a Pascal subroutine to a list of `Function`s -- the
    routine itself plus, recursively, any nested subroutines
    (lifted to module-level with mangled names like
    `outer__inner`). `name_prefix` carries the parent chain when
    lowering a nested routine.

    Nested routines aren't closures: bodies don't capture outer
    locals, only call other in-scope nested routines via the
    `ctx.nested_renames` map. A nested call to a routine whose
    Pascal name is `inner` is rewritten to its mangled top-level
    name at every `Call` site.
    """
    mangled = f"{name_prefix}{sub.name}"
    saved_func = ctx.current_func
    saved_return = ctx.current_func_return_type
    saved_var_params = ctx.current_var_params
    # Each subroutine starts with a fresh per-routine env layered over
    # the module env. M4 routines don't see module vars (Pascal does,
    # but supporting that requires more sema-side scope work).
    saved_type_env = ctx.type_env
    saved_type_kinds = ctx.type_kinds
    saved_subrange_bounds = ctx.subrange_bounds
    saved_renames = ctx.nested_renames
    ctx.type_env = dict(ctx.type_env)
    ctx.type_kinds = dict(ctx.type_kinds)
    ctx.subrange_bounds = dict(ctx.subrange_bounds)
    ctx.nested_renames = dict(ctx.nested_renames)
    ctx.current_func = sub.name
    ctx.current_func_return_type = sub.return_type
    ctx.current_var_params = {p.name for p in sub.params if p.is_var}

    # Register nested-subroutine signatures + name-renames BEFORE
    # lowering the body, so calls inside the body resolve to the
    # mangled top-level names.
    nested_mangled_names: list[tuple[pa.SubroutineDecl, str]] = []
    for nested in sub.nested_subroutines:
        nested_mangled = f"{mangled}__{nested.name}"
        ctx.signatures[nested_mangled] = _Sig(
            name=nested_mangled,
            param_names=[p.name for p in nested.params],
            param_var_flags=[p.is_var for p in nested.params],
            return_type=nested.return_type,
        )
        ctx.nested_renames[nested.name] = nested_mangled
        nested_mangled_names.append((nested, nested_mangled))

    # Params.
    ir_params: list = []
    for p in sub.params:
        base_type = _lower_type_spec(p.type_spec, ctx)
        if base_type is None:
            ctx.current_func = saved_func
            ctx.current_func_return_type = saved_return
            ctx.current_var_params = saved_var_params
            ctx.type_env = saved_type_env
            ctx.type_kinds = saved_type_kinds
            ctx.subrange_bounds = saved_subrange_bounds
            ctx.nested_renames = saved_renames
            return None
        param_type = (PointerType(inner=base_type, loc=_to_ir_loc(p.loc))
                      if p.is_var else base_type)
        ir_params.append(Param(
            name=p.name, type=param_type, default=None,
            loc=_to_ir_loc(p.loc),
        ))
        # The type env records the Pascal type spelling (without the
        # `Ptr` wrapper) so writeln dispatch and other type-driven
        # decisions see the value type, not the pointer. Routing
        # through `_record_var_metadata` also resolves subrange-alias
        # type specs so later writes to this param get bounds-checked.
        if isinstance(p.type_spec, pa.NamedTypeSpec):
            _record_var_metadata(p.name, p.type_spec, ctx)

    # `var` params require take_ptr / deref / unsafe_store visibility
    # in the lowered module.
    if ctx.current_var_params:
        ctx.add_import("tpy", "take_ptr")
        ctx.add_import("tpy", "deref")
        ctx.add_import("tpy.unsafe", "unsafe_store")

    # Local const sections come before the var section in routine
    # bodies (matches Pascal's textual order). Each const emits an
    # ordinary VarDecl with an explicit init.
    body_stmts: list = []
    for cb in sub.const_blocks:
        for cd in cb.decls:
            lowered = _lower_const_decl(cd, ctx)
            if lowered is None:
                continue
            if isinstance(lowered, (tuple, list)):
                body_stmts.extend(lowered)
            else:
                body_stmts.append(lowered)

    # Local var-block. Locals get a zero-style default init so TPy's
    # definitely-assigned analysis admits Pascal's common
    # write-then-read flow without forcing the user to spell out a
    # value at declaration. (Turbo Pascal de facto zero-inits locals;
    # the explicit init keeps the surface program portable.)
    if sub.var_block is not None:
        for decl in sub.var_block.decls:
            for name in decl.names:
                ir_type = _lower_type_spec(decl.type_spec, ctx)
                if ir_type is None:
                    continue
                _record_var_metadata(name, decl.type_spec, ctx)
                body_stmts.append(VarDecl(
                    name=name, type=ir_type,
                    init=_default_init_for_spec(decl.type_spec,
                                                decl.loc, ctx),
                    mutable=True, loc=_to_ir_loc(decl.loc),
                ))

    # Functions get a synthetic `__pascal_result` local that holds the
    # return value across multiple `function_name := expr` assignments.
    # A zero-style default initializer keeps TPy's "no uninitialized
    # reads" rule satisfied for routines that conditionally assign the
    # result (e.g. assigning only inside an if-branch); the explicit
    # init is harmless when every path eventually writes.
    if sub.return_type is not None:
        ret_spec = pa.NamedTypeSpec(name=sub.return_type, loc=sub.loc)
        result_type = _lower_type_spec(ret_spec, ctx)
        body_stmts.append(VarDecl(
            name=_RESULT_NAME, type=result_type,
            init=_default_init_for(sub.return_type, sub.loc),
            mutable=True, loc=_to_ir_loc(sub.loc),
        ))
        ctx.type_env[_RESULT_NAME] = sub.return_type
        ctx.type_kinds[_RESULT_NAME] = _type_kind(ret_spec, ctx)

    # Body statements.
    for stmt in sub.body.statements:
        body_stmts.extend(_lower_stmt_to_tuple(stmt, ctx))

    # Trailing return for functions.
    return_ir_type = None
    if sub.return_type is not None:
        ret_spec = pa.NamedTypeSpec(name=sub.return_type, loc=sub.loc)
        return_ir_type = _lower_type_spec(ret_spec, ctx)
        body_stmts.append(Return(
            value=Name(ident=_RESULT_NAME, loc=_to_ir_loc(sub.loc)),
            loc=_to_ir_loc(sub.loc),
        ))

    parent_fn = Function(
        name=mangled,
        params=tuple(ir_params),
        return_type=return_ir_type,
        body=tuple(body_stmts),
        loc=_to_ir_loc(sub.loc),
    )
    # Lower nested routines recursively. We unwind the rename map
    # back to `saved_renames` first so nested routines don't see
    # each other's siblings unless they're declared inside the same
    # parent (in which case they DO see them, because the parent's
    # `_lower_subroutine` re-installed the renames as it ran).
    nested_fns: list = []
    for nested, _nested_mangled in nested_mangled_names:
        recurse = _lower_subroutine(
            nested, ctx, name_prefix=f"{mangled}__",
        )
        if recurse is not None:
            nested_fns.extend(recurse)

    ctx.current_func = saved_func
    ctx.current_func_return_type = saved_return
    ctx.current_var_params = saved_var_params
    ctx.type_env = saved_type_env
    ctx.type_kinds = saved_type_kinds
    ctx.subrange_bounds = saved_subrange_bounds
    ctx.nested_renames = saved_renames
    return [parent_fn] + nested_fns


# ---------------------------------------------------------------------------
# Statements

def _lower_stmt(stmt, ctx: _Ctx):
    if isinstance(stmt, pa.AssignStmt):
        return _lower_assign_stmt(stmt, ctx)
    if isinstance(stmt, pa.CallStmt):
        return _lower_call_stmt(stmt, ctx)
    if isinstance(stmt, pa.CompoundStmt):
        return _lower_compound_as_marker(stmt, ctx)
    if isinstance(stmt, pa.IfStmt):
        cond = _lower_expr(stmt.cond, ctx)
        if cond is None:
            return None
        then_body = _lower_branch(stmt.then_branch, ctx)
        else_body = (_lower_branch(stmt.else_branch, ctx)
                     if stmt.else_branch is not None else ())
        return If(cond=cond, then_body=then_body, else_body=else_body,
                  loc=_to_ir_loc(stmt.loc))
    if isinstance(stmt, pa.WhileStmt):
        cond = _lower_expr(stmt.cond, ctx)
        if cond is None:
            return None
        body = _lower_branch(stmt.body, ctx)
        return While(cond=cond, body=body, loc=_to_ir_loc(stmt.loc))
    if isinstance(stmt, pa.ForStmt):
        start = _lower_expr(stmt.start, ctx)
        end = _lower_expr(stmt.end, ctx)
        if start is None or end is None:
            return None
        ctx.type_env[stmt.var] = "integer"
        ctx.type_kinds[stmt.var] = "scalar"
        body = _lower_branch(stmt.body, ctx)
        direction = (RangeDir.ASC if stmt.direction == "to"
                     else RangeDir.DESC)
        return ForRange(
            var=stmt.var, start=start, end=end,
            direction=direction, inclusive=True, body=body,
            loc=_to_ir_loc(stmt.loc),
        )
    if isinstance(stmt, pa.RepeatStmt):
        cond = _lower_expr(stmt.cond, ctx)
        if cond is None:
            return None
        body = _lower_block_stmts(stmt.statements, ctx)
        return RepeatUntil(body=body, cond=cond, loc=_to_ir_loc(stmt.loc))
    if isinstance(stmt, pa.CaseStmt):
        return _lower_case_stmt(stmt, ctx)
    if isinstance(stmt, pa.WithStmt):
        return _lower_with_stmt(stmt, ctx)
    ctx.diagnostics.append(_diag(
        f"unsupported statement {type(stmt).__name__}",
        getattr(stmt, "loc", _zero_loc()),
    ))
    return None


def _lower_with_stmt(stmt: pa.WithStmt, ctx: _Ctx):
    """Lower `with rec do <body>` by walking `body` and rewriting
    bare-Ident references to `rec`'s fields into `FieldAccess(rec,
    name)`. M17 restricts the receiver to a bare Pascal Ident
    whose declared type is a known user record -- richer receivers
    (`with f().r do`, `with p^ do`) would need a synthetic local to
    avoid re-evaluating the receiver and are deferred."""
    if not isinstance(stmt.record, pa.Ident):
        ctx.diagnostics.append(_diag(
            "`with` receiver must be a record variable in M17",
            getattr(stmt.record, "loc", stmt.loc),
        ))
        return None
    rec_name = stmt.record.name
    record_type = ctx.type_env.get(rec_name)
    # The receiver may be a pointer to a record (`with p do ...` for
    # `p: ^Node`); resolve through the pointee in that case.
    if record_type == "pointer":
        pointee = ctx.pointer_pointee.get(rec_name)
        if (isinstance(pointee, pa.NamedTypeSpec)
                and pointee.name in ctx.record_fields):
            record_type = pointee.name
    if record_type not in ctx.record_fields:
        ctx.diagnostics.append(_diag(
            f"`with` receiver {rec_name!r} is not a record value "
            f"(type env: {ctx.type_env.get(rec_name)!r})",
            stmt.record.loc,
        ))
        return None
    field_names = set(ctx.record_fields[record_type].keys())
    rewritten = _with_rewrite_stmt(stmt.body, rec_name, field_names)
    # Lower through `_lower_branch` so a compound body becomes a
    # flat list of statements (the top-level "compound marker"
    # path would otherwise reject multi-stmt compounds).
    lowered = _lower_branch(rewritten, ctx)
    if not lowered:
        return None
    if len(lowered) == 1:
        return lowered[0]
    return lowered


def _with_rewrite_stmt(stmt, rec_name: str, fields: set[str]):
    """Walk a Pascal statement subtree, rewriting bare Ident
    references to names in `fields` into `FieldAccess(rec_name, name)`.
    Returns a fresh AST -- the original tree is left untouched so
    the same `with`-scoped name doesn't leak across siblings."""
    if isinstance(stmt, pa.CompoundStmt):
        return pa.CompoundStmt(
            statements=[
                _with_rewrite_stmt(s, rec_name, fields)
                for s in stmt.statements
            ],
            loc=stmt.loc,
        )
    if isinstance(stmt, pa.AssignStmt):
        return pa.AssignStmt(
            target=_with_rewrite_expr(stmt.target, rec_name, fields,
                                       is_target=True),
            value=_with_rewrite_expr(stmt.value, rec_name, fields),
            loc=stmt.loc,
        )
    if isinstance(stmt, pa.CallStmt):
        return pa.CallStmt(
            callee=stmt.callee,
            args=[_with_rewrite_expr(a, rec_name, fields) for a in stmt.args],
            loc=stmt.loc,
        )
    if isinstance(stmt, pa.IfStmt):
        return pa.IfStmt(
            cond=_with_rewrite_expr(stmt.cond, rec_name, fields),
            then_branch=_with_rewrite_stmt(stmt.then_branch, rec_name, fields),
            else_branch=(_with_rewrite_stmt(stmt.else_branch, rec_name, fields)
                         if stmt.else_branch is not None else None),
            loc=stmt.loc,
        )
    if isinstance(stmt, pa.WhileStmt):
        return pa.WhileStmt(
            cond=_with_rewrite_expr(stmt.cond, rec_name, fields),
            body=_with_rewrite_stmt(stmt.body, rec_name, fields),
            loc=stmt.loc,
        )
    if isinstance(stmt, pa.RepeatStmt):
        return pa.RepeatStmt(
            statements=[
                _with_rewrite_stmt(s, rec_name, fields)
                for s in stmt.statements
            ],
            cond=_with_rewrite_expr(stmt.cond, rec_name, fields),
            loc=stmt.loc,
        )
    if isinstance(stmt, pa.ForStmt):
        return pa.ForStmt(
            var=stmt.var,
            start=_with_rewrite_expr(stmt.start, rec_name, fields),
            end=_with_rewrite_expr(stmt.end, rec_name, fields),
            direction=stmt.direction,
            body=_with_rewrite_stmt(stmt.body, rec_name, fields),
            loc=stmt.loc,
        )
    if isinstance(stmt, pa.CaseStmt):
        return pa.CaseStmt(
            subject=_with_rewrite_expr(stmt.subject, rec_name, fields),
            arms=[
                pa.CaseArm(
                    values=[
                        _with_rewrite_expr(v, rec_name, fields)
                        if not isinstance(v, pa.RangeLabel) else v
                        for v in arm.values
                    ],
                    body=_with_rewrite_stmt(arm.body, rec_name, fields),
                    loc=arm.loc,
                )
                for arm in stmt.arms
            ],
            else_branch=(_with_rewrite_stmt(stmt.else_branch, rec_name, fields)
                         if stmt.else_branch is not None else None),
            loc=stmt.loc,
        )
    if isinstance(stmt, pa.WithStmt):
        # Nested `with` -- the inner receiver may shadow some of
        # the outer fields. Rewrite the inner receiver first so any
        # outer-field references in it land correctly, then walk
        # into the inner body with the inner record's fields.
        return pa.WithStmt(
            record=_with_rewrite_expr(stmt.record, rec_name, fields),
            body=stmt.body,  # inner _lower_with_stmt handles this
            loc=stmt.loc,
        )
    return stmt


def _with_rewrite_expr(expr, rec_name: str, fields: set[str],
                        is_target: bool = False):
    """Recursively rewrite an expression. Bare `Ident(name)` where
    `name` is one of `fields` becomes `FieldAccess(Ident(rec_name),
    name)`. Other AST shapes pass through structurally."""
    if expr is None:
        return None
    if isinstance(expr, pa.Ident):
        if expr.name in fields:
            return pa.FieldAccess(
                target=pa.Ident(name=rec_name, loc=expr.loc),
                ident=expr.name, loc=expr.loc,
            )
        return expr
    if isinstance(expr, (pa.IntLit, pa.FloatLit, pa.StrLit,
                          pa.BoolLit, pa.NilLit)):
        return expr
    if isinstance(expr, pa.FieldAccess):
        return pa.FieldAccess(
            target=_with_rewrite_expr(expr.target, rec_name, fields),
            ident=expr.ident, loc=expr.loc,
        )
    if isinstance(expr, pa.IndexExpr):
        return pa.IndexExpr(
            target=_with_rewrite_expr(expr.target, rec_name, fields),
            index=_with_rewrite_expr(expr.index, rec_name, fields),
            loc=expr.loc,
        )
    if isinstance(expr, pa.DerefExpr):
        return pa.DerefExpr(
            target=_with_rewrite_expr(expr.target, rec_name, fields),
            loc=expr.loc,
        )
    if isinstance(expr, pa.CallExpr):
        return pa.CallExpr(
            callee=expr.callee,
            args=[_with_rewrite_expr(a, rec_name, fields) for a in expr.args],
            loc=expr.loc,
        )
    if isinstance(expr, pa.BinOp):
        return pa.BinOp(
            op=expr.op,
            lhs=_with_rewrite_expr(expr.lhs, rec_name, fields),
            rhs=_with_rewrite_expr(expr.rhs, rec_name, fields),
            loc=expr.loc,
        )
    if isinstance(expr, pa.UnaryOp):
        return pa.UnaryOp(
            op=expr.op,
            operand=_with_rewrite_expr(expr.operand, rec_name, fields),
            loc=expr.loc,
        )
    if isinstance(expr, pa.SetLit):
        return pa.SetLit(
            elements=[
                _with_rewrite_expr(e, rec_name, fields)
                if not isinstance(e, pa.RangeLabel) else e
                for e in expr.elements
            ],
            loc=expr.loc,
        )
    return expr


def _lower_assign_stmt(stmt: pa.AssignStmt, ctx: _Ctx):
    # `p^ := v` (assign through a pointer dereference): TPy's `deref`
    # returns by value, so we can't reuse the value-write path. Route
    # through `unsafe_store(p, 0, v)` -- the only writable form for
    # `Ptr[T]` to a value type. For record-typed pointers, `p^.field
    # := v` parses as a FieldAccess whose target is a DerefExpr; the
    # field-write path below relies on TPy's implicit pointer-attr
    # deref so a separate handler isn't needed.
    if isinstance(stmt.target, pa.DerefExpr):
        ptr_ir = _lower_expr(stmt.target.target, ctx)
        value = _lower_expr(stmt.value, ctx)
        if ptr_ir is None or value is None:
            return None
        ctx.add_import("tpy.unsafe", "unsafe_store")
        ir_loc = _to_ir_loc(stmt.loc)
        return ExprStmt(value=Call(
            callee=Name(ident="unsafe_store", loc=ir_loc),
            args=(ptr_ir,
                  IntLit(value=0, loc=ir_loc),
                  value),
            loc=ir_loc,
        ), loc=ir_loc)
    # Bare-identifier target: special cases for Pascal function-return
    # (`function_name := expr`) and `var` parameter writes.
    if isinstance(stmt.target, pa.Ident):
        target_name = stmt.target.name
        if (ctx.current_func is not None
                and target_name == ctx.current_func
                and ctx.current_func_return_type is not None):
            target_name = _RESULT_NAME
        # String-variable assignment routes through PStr.assign so the
        # buffer stays in place. Without this, Pascal's `s := 'literal'`
        # would translate to `s = "literal"` (TPy `str` reassignment),
        # which TPy can't coerce into a PStr.
        if target_name in ctx.string_vars and _produces_string_value(
                stmt.value, ctx):
            return _lower_string_assign(target_name, stmt, ctx)
        # char-typed target: a 1-char string literal RHS auto-wraps
        # in `char(...)`. Pascal doesn't distinguish single-char
        # string vs char literals at the syntax level -- both spell as
        # 'A' -- so the conversion lands at the assignment site.
        if (ctx.type_env.get(target_name) == "char"
                and isinstance(stmt.value, pa.StrLit)
                and len(stmt.value.value) == 1):
            stmt = pa.AssignStmt(
                target=stmt.target,
                value=pa.CallExpr(
                    callee=pa.Ident(name="char", loc=stmt.value.loc),
                    args=[stmt.value], loc=stmt.value.loc,
                ),
                loc=stmt.loc,
            )
        value = _lower_expr(stmt.value, ctx)
        if value is None:
            return None
        bounds = ctx.subrange_bounds.get(target_name)
        if bounds is not None:
            value = _wrap_subrange_check(
                value, bounds, target_name, _to_ir_loc(stmt.loc), ctx,
            )
        if target_name in ctx.current_var_params:
            ctx.add_import("tpy.unsafe", "unsafe_store")
            ir_call = Call(
                callee=Name(ident="unsafe_store",
                            loc=_to_ir_loc(stmt.target.loc)),
                args=(
                    Name(ident=target_name, loc=_to_ir_loc(stmt.target.loc)),
                    IntLit(value=0, loc=_to_ir_loc(stmt.target.loc)),
                    value,
                ),
                loc=_to_ir_loc(stmt.loc),
            )
            return ExprStmt(value=ir_call, loc=_to_ir_loc(stmt.loc))
        target = Name(ident=target_name, loc=_to_ir_loc(stmt.target.loc))
        if ctx.type_kinds.get(target_name, "unknown") not in _VALUE_KINDS:
            value = _copy_of(value, ctx)
        return Assign(targets=(target,), value=value, loc=_to_ir_loc(stmt.loc))
    # Compound target (field access / array index). The target is
    # lowered as an expression with `Attr` / `Subscript` nodes; IR
    # `Assign.targets` accepts these directly. PStr-typed targets
    # still need to route through `.assign(...)` (the buffer-stable
    # form) -- otherwise a `s.name := 'lit'` write would attempt a
    # full-record-style reassignment, which PStr rejects.
    if _compound_target_is_string(stmt.target, ctx) and (
            _produces_string_value(stmt.value, ctx)):
        return _lower_compound_string_assign(stmt, ctx)
    target = _lower_target(stmt.target, ctx)
    if target is None:
        return None
    value = _lower_expr(stmt.value, ctx)
    if value is None:
        return None
    return Assign(targets=(target,), value=value, loc=_to_ir_loc(stmt.loc))


def _copy_of(value, ctx: _Ctx):
    """`copy(value)`, the copy Pascal's `:=` makes of a record, array or
    set, spelled so sema does not warn about it. A literal stays bare: it
    is already fresh, and `copy({1, 2})` would type the set before the
    target's element type reaches it."""
    if isinstance(value, (IntLit, BoolLit, StrLit, FloatLit, NoneLit,
                          IRSetLit, IRListLit)):
        return value
    ctx.add_import("tpy", "copy", _COPY_NAME)
    return Call(callee=Name(ident=_COPY_NAME, loc=value.loc),
                args=(value,), loc=value.loc)


def _compound_target_is_string(target, ctx: _Ctx) -> bool:
    """True when a compound assignment target (FieldAccess /
    IndexExpr) ends up writing to a PStr-typed slot. Handles two
    shapes today: `<rec>.field` (record local) and `<arr>[i].field`
    (array element of record type)."""
    if not isinstance(target, pa.FieldAccess):
        return False
    inner = target.target
    if isinstance(inner, pa.DerefExpr):
        inner = inner.target
    record_type: str | None = None
    if isinstance(inner, pa.Ident):
        record_type = ctx.type_env.get(inner.name)
        if record_type == "pointer":
            pointee = ctx.pointer_pointee.get(inner.name)
            if (isinstance(pointee, pa.NamedTypeSpec)
                    and pointee.name in ctx.record_fields):
                record_type = pointee.name
    elif isinstance(inner, pa.IndexExpr) and isinstance(
            inner.target, pa.Ident):
        record_type = ctx.array_element_type.get(inner.target.name)
    if record_type is None or record_type not in ctx.record_fields:
        return False
    field_type = ctx.record_fields[record_type].get(target.ident)
    return field_type == "string"


def _lower_compound_string_assign(stmt: pa.AssignStmt, ctx: _Ctx):
    """Lower `<record>.<field> := <str expr>` (where field is PStr-
    typed) to `<record>.<field>.assign(<str expr>)`. Mirrors the
    bare-Ident path -- PStr's `assign(str)` preserves the buffer's
    identity and matches Pascal's value-copy assignment semantics
    for strings."""
    target = _lower_target(stmt.target, ctx)
    if target is None:
        return None
    value = _lower_expr(stmt.value, ctx)
    if value is None:
        return None
    if not isinstance(stmt.value, pa.StrLit):
        # Non-literal RHS (a PStr variable, a concat result):
        # funnel through `str(...)` so PStr.assign sees a StrView.
        value = Call(
            callee=Name(ident="str", loc=_to_ir_loc(stmt.value.loc)),
            args=(value,), loc=_to_ir_loc(stmt.value.loc),
        )
    loc = _to_ir_loc(stmt.loc)
    assign_call = Call(
        callee=Attr(
            target=target, ident="assign", loc=loc,
        ),
        args=(value,), loc=loc,
    )
    return ExprStmt(value=assign_call, loc=loc)


def _coerce_string_operand(lowered, source, ctx: _Ctx):
    """Wrap a PStr-typed operand in `str(...)` so it can be passed
    where a `str` (StrView) is expected -- both PStr's `__add__` and
    `__eq__` take `str`. String literals already have str type and
    pass through unchanged.
    """
    if isinstance(source, pa.StrLit):
        return lowered
    if not _produces_string_value(source, ctx):
        return lowered
    loc = lowered.loc if lowered is not None else None
    return Call(
        callee=Name(ident="str", loc=loc),
        args=(lowered,), loc=loc,
    )


def _produces_string_value(expr, ctx: _Ctx) -> bool:
    """True when an expression produces a string-typed result that
    should be assigned into a PStr lvalue via `assign(...)` rather
    than ordinary value reassignment."""
    if isinstance(expr, pa.StrLit):
        return True
    if isinstance(expr, pa.Ident):
        return expr.name in ctx.string_vars
    if isinstance(expr, pa.BinOp) and expr.op == "+":
        return (_produces_string_value(expr.lhs, ctx)
                or _produces_string_value(expr.rhs, ctx))
    return False


def _wrap_subrange_check(value, bounds: tuple[int, int],
                         name: str, loc, ctx: _Ctx):
    """Wrap an IR expression in `check_subrange(value, lo, hi, name)`.
    The runtime helper panics with a TP-style range-check message
    when `value` falls outside `[lo, hi]`. Always-on (the M12 plan
    explicitly opts out of TP7's `{$R+}` / `{$R-}` directive)."""
    lo, hi = bounds
    ctx.add_import("pascal.runtime.builtins", "check_subrange")
    return Call(
        callee=Name(ident="check_subrange", loc=loc),
        args=(
            value,
            IntLit(value=lo, loc=loc),
            IntLit(value=hi, loc=loc),
            StrLit(value=name, loc=loc),
        ),
        loc=loc,
    )


def _lower_bool_xor(expr: pa.BinOp, ctx: _Ctx):
    """Expand `a xor b` (both booleans) to `(a or b) and not (a and
    b)`. Pascal's `xor` is logical-XOR on booleans and bitwise-XOR
    on integers; TPy's `^` only handles the integer side. Each
    operand is lowered once via shared subexpressions in the IR;
    TPy codegen + the C++ compiler fold the redundant evaluations
    away for trivial operand shapes."""
    lhs = _lower_expr(expr.lhs, ctx)
    rhs = _lower_expr(expr.rhs, ctx)
    if lhs is None or rhs is None:
        return None
    loc = _to_ir_loc(expr.loc)
    or_part = BinOp(op=BinOpKind.LOGICAL_OR, lhs=lhs, rhs=rhs, loc=loc)
    and_part = BinOp(op=BinOpKind.LOGICAL_AND, lhs=lhs, rhs=rhs, loc=loc)
    not_and = UnaryOp(op=UnaryOpKind.NOT, operand=and_part, loc=loc)
    return BinOp(op=BinOpKind.LOGICAL_AND, lhs=or_part, rhs=not_and,
                 loc=loc)


def _produces_set_value(expr, ctx: _Ctx) -> bool:
    """True when a Pascal expression yields a `set`-typed value.
    Drives the BinOp `+/-/*` remap that routes set operands through
    set ops rather than int / float arithmetic."""
    if isinstance(expr, pa.SetLit):
        return True
    if isinstance(expr, pa.Ident):
        return ctx.type_env.get(expr.name) == "set"
    if isinstance(expr, pa.BinOp) and expr.op in ("+", "-", "*"):
        return (_produces_set_value(expr.lhs, ctx)
                and _produces_set_value(expr.rhs, ctx))
    return False


def _lower_string_assign(target_name: str, stmt: pa.AssignStmt,
                         ctx: _Ctx):
    """Lower `target := <string expr>` to `target.assign(<expr>)`. The
    PStr-side `assign` method clears the buffer and copies the source
    characters, so the lvalue keeps its identity (mirrors Pascal's
    value-copy assignment semantics).

    Non-`str` source values (a PStr variable, or the `Own[PStr]`
    produced by `+`) are funneled through `str(...)` so PStr.assign's
    `str` parameter always sees a string view -- PStr's `__str__`
    returns one for us.
    """
    value = _lower_expr(stmt.value, ctx)
    if value is None:
        return None
    loc = _to_ir_loc(stmt.loc)
    target_loc = _to_ir_loc(stmt.target.loc)
    if not isinstance(stmt.value, pa.StrLit):
        value = Call(
            callee=Name(ident="str", loc=target_loc),
            args=(value,), loc=loc,
        )
    call = Call(
        callee=Attr(
            target=Name(ident=target_name, loc=target_loc),
            ident="assign", loc=target_loc,
        ),
        args=(value,), loc=loc,
    )
    return ExprStmt(value=call, loc=loc)


def _lower_target(target, ctx: _Ctx):
    """Lower a Pascal lvalue (FieldAccess / IndexExpr). Field accesses
    pass through unchanged; array indexes subtract the variable's
    declared lower bound so the lowered IR is 0-based. `p^.field` is
    a FieldAccess with a DerefExpr target; the deref is stripped
    because TPy's `Attr` on a `Ptr[Record]` already does the
    implicit pointer->field write."""
    if isinstance(target, pa.FieldAccess):
        inner = target.target
        if isinstance(inner, pa.DerefExpr):
            inner = inner.target
        obj = _lower_expr(inner, ctx)
        if obj is None:
            return None
        return Attr(target=obj, ident=target.ident,
                    loc=_to_ir_loc(target.loc))
    if isinstance(target, pa.IndexExpr):
        return _lower_index_expr(target, ctx)
    ctx.diagnostics.append(_diag(
        f"unsupported assignment target {type(target).__name__}",
        getattr(target, "loc", _zero_loc()),
    ))
    return None


def _lower_index_expr(expr: pa.IndexExpr, ctx: _Ctx):
    """Lower `arr[i]` to `IR Subscript(arr, i - lower_bound)`.

    The translator looks up the declared lower bound via the variable's
    name. Indexing into anything other than a bare identifier (e.g.
    nested arrays, future record-of-array fields) defaults to a
    lower bound of 1, matching Pascal's string-indexing convention.

    When the array's declared bounds are known, the lowered code
    also wraps the index in a `check_subrange(...)` call so an out-
    of-range read panics with a TP-style range-check message before
    the C++ subscript reaches an undefined-behaviour region.
    """
    target_node = _lower_expr(expr.target, ctx)
    index_node = _lower_expr(expr.index, ctx)
    if target_node is None or index_node is None:
        return None
    lower = 1
    upper: int | None = None
    if isinstance(expr.target, pa.Ident):
        lower = ctx.array_lower_bounds.get(expr.target.name, 1)
        upper = ctx.array_upper_bounds.get(expr.target.name)
    ir_loc = _to_ir_loc(expr.loc)
    if upper is not None:
        index_node = _wrap_subrange_check(
            index_node, (lower, upper),
            f"{expr.target.name} index"
            if isinstance(expr.target, pa.Ident) else "array index",
            ir_loc, ctx,
        )
    if lower != 0:
        index_node = BinOp(
            op=BinOpKind.SUB,
            lhs=index_node,
            rhs=IntLit(value=lower, loc=ir_loc),
            loc=ir_loc,
        )
    return Subscript(target=target_node, index=index_node,
                     loc=ir_loc)


def _lower_compound_as_marker(stmt: pa.CompoundStmt, ctx: _Ctx):
    """A bare compound statement at the program-body level becomes a
    no-op marker (the IR has no compound-stmt node). When a compound
    is used as a control-flow branch, `_lower_branch` flattens it
    directly into the surrounding body; this fallback only handles
    the degenerate top-level case."""
    if not stmt.statements:
        return None
    if len(stmt.statements) == 1:
        return _lower_stmt(stmt.statements[0], ctx)
    ctx.diagnostics.append(_diag(
        "compound statement at program-body level with multiple "
        "inner statements is not supported (use them directly in the "
        "outer `begin ... end`)",
        stmt.loc,
    ))
    return None


_SDL_PRESENT_AFTER: frozenset[str] = frozenset({
    # After these Graph/Crt calls, push the current canvas to the
    # SDL window so any animation between initgraph and closegraph
    # actually becomes visible. `delay` and `setvisualpage` are
    # TP7's natural "frame complete" boundaries -- demoscene code
    # uses one or the other to pace each frame. `setactivepage`
    # and `clearviewport` are not present-points (they typically
    # precede the new frame's drawing).
    "delay",
    "setvisualpage",
})


def _lower_stmt_to_tuple(stmt, ctx: _Ctx) -> tuple:
    """Lower one Pascal statement, flattening either single-statement
    or multi-statement lowering returns. Some Pascal statements (e.g.
    `case x of` with a range label) lower to a subject-temp VarDecl
    plus a Match, which the case-lowering returns as a tuple."""
    lowered = _lower_stmt(stmt, ctx)
    if lowered is None:
        return ()
    if isinstance(lowered, (tuple, list)):
        result = tuple(lowered)
    else:
        result = (lowered,)
    # SDL hook injection: when SDL is wired into Graph, append an
    # implicit `_tpy_pascal_sdl_*` call after specific Pascal
    # calls. This is what makes mid-program animation actually
    # visible -- without it, the SDL window only pops up at
    # closegraph, showing the final frame and nothing of what
    # happened along the way.
    if ctx.sdl_enabled and "_graph_sdl_hook" in ctx.star_imports:
        if isinstance(stmt, pa.CallStmt) and isinstance(
                stmt.callee, pa.Ident):
            cname = stmt.callee.name
            extra: object | None = None
            if cname == "initgraph":
                extra = "_tpy_pascal_sdl_open_window"
            elif cname in _SDL_PRESENT_AFTER:
                extra = "_tpy_pascal_sdl_present"
            if extra is not None:
                ir_loc = _to_ir_loc(stmt.loc)
                hook = ExprStmt(
                    value=Call(
                        callee=Name(ident=extra, loc=ir_loc),
                        args=(), loc=ir_loc,
                    ),
                    loc=ir_loc,
                )
                result = result + (hook,)
    return result


def _lower_branch(stmt, ctx: _Ctx) -> tuple:
    if isinstance(stmt, pa.CompoundStmt):
        return _lower_block_stmts(stmt.statements, ctx)
    return _lower_stmt_to_tuple(stmt, ctx)


def _lower_block_stmts(stmts, ctx: _Ctx) -> tuple:
    out: list = []
    for s in stmts:
        out.extend(_lower_stmt_to_tuple(s, ctx))
    return tuple(out)


def _lower_case_stmt(stmt: pa.CaseStmt, ctx: _Ctx):
    subject = _lower_expr(stmt.subject, ctx)
    if subject is None:
        return None
    # Detect whether any arm uses a range label. Range labels lower
    # to a `MatchCase(MatchWildcard, guard=lo <= subject_temp <= hi)`
    # arm, which needs to reference the subject by name -- so we
    # hoist arbitrary subject expressions into a synthetic local that
    # we can name in both the Match.subject and each guard. Status-quo
    # all-scalar-label cases skip the hoist so they keep emitting a
    # bare `match expr:` shape.
    # Enum range labels (`Mon..Fri:`) expand to one MatchValue arm
    # per enum member in [lo..hi] -- the enum's member list is in
    # `ctx.enum_types`, so we don't need ordering comparisons on
    # enum types (TPy doesn't expose any). Integer / char ranges
    # fall back to a guarded MatchWildcard arm.
    guard_ranges_present = any(
        isinstance(v, pa.RangeLabel) and not _enum_range_members(v, ctx)
        for arm in stmt.arms for v in arm.values
    )
    prelude: list = []
    subject_ref = subject
    subject_name: str | None = None
    if guard_ranges_present:
        if isinstance(subject, Name):
            subject_name = subject.ident
        else:
            subject_name = ctx.fresh_synth_name("case")
            ir_loc = _to_ir_loc(stmt.subject.loc)
            prelude.append(VarDecl(
                name=subject_name,
                type=None,
                init=subject,
                mutable=False,
                loc=ir_loc,
            ))
            subject_ref = Name(ident=subject_name, loc=ir_loc)
    cases: list = []
    for arm in stmt.arms:
        body = _lower_branch(arm.body, ctx)
        for v in arm.values:
            arm_ir_loc = _to_ir_loc(arm.loc)
            if isinstance(v, pa.RangeLabel):
                enum_members = _enum_range_members(v, ctx)
                if enum_members is not None:
                    for member_ident in enum_members:
                        member_ir = _lower_expr(member_ident, ctx)
                        if member_ir is None:
                            return None
                        cases.append(MatchCase(
                            pattern=MatchValue(value=member_ir,
                                               loc=arm_ir_loc),
                            body=body, loc=arm_ir_loc,
                        ))
                    continue
                lo_ir = _lower_expr(v.lo, ctx)
                hi_ir = _lower_expr(v.hi, ctx)
                if lo_ir is None or hi_ir is None:
                    return None
                guard = _build_range_guard(
                    subject_name, lo_ir, hi_ir, arm_ir_loc,
                )
                cases.append(MatchCase(
                    pattern=MatchWildcard(loc=arm_ir_loc),
                    guard=guard, body=body, loc=arm_ir_loc,
                ))
                continue
            ir_v = _lower_expr(v, ctx)
            if ir_v is None:
                return None
            cases.append(MatchCase(
                pattern=MatchValue(value=ir_v, loc=arm_ir_loc),
                body=body, loc=arm_ir_loc,
            ))
    if stmt.else_branch is not None:
        else_body = _lower_branch(stmt.else_branch, ctx)
        cases.append(MatchCase(
            pattern=MatchWildcard(loc=_to_ir_loc(stmt.loc)),
            body=else_body, loc=_to_ir_loc(stmt.loc),
        ))
    match = Match(subject=subject_ref, cases=tuple(cases),
                  loc=_to_ir_loc(stmt.loc))
    if prelude:
        return tuple(prelude) + (match,)
    return match


def _enum_range_members(label: pa.RangeLabel, ctx: _Ctx):
    """If `label.lo` and `label.hi` are both Ident references to
    members of the same enum, return the list of Ident nodes for the
    members in `[lo .. hi]` (inclusive, in declaration order). The
    case-stmt lowering uses this to expand `Mon..Fri:` into per-
    member MatchValue arms, sidestepping the need for ordering
    comparisons on enum types.

    Returns `None` when either bound isn't an enum member, when they
    belong to different enums, or when `hi` precedes `lo` in the
    enum's declaration order."""
    lo, hi = label.lo, label.hi
    if not (isinstance(lo, pa.Ident) and isinstance(hi, pa.Ident)):
        return None
    lo_enum = ctx.enum_member_to_type.get(lo.name)
    hi_enum = ctx.enum_member_to_type.get(hi.name)
    if lo_enum is None or hi_enum is None or lo_enum != hi_enum:
        return None
    members = ctx.enum_types[lo_enum]
    lo_i = members.index(lo.name)
    hi_i = members.index(hi.name)
    if hi_i < lo_i:
        return None
    return [pa.Ident(name=m, loc=label.loc) for m in members[lo_i:hi_i + 1]]


def _build_range_guard(subject_name: str, lo_ir, hi_ir, loc):
    """Build the guard expression `lo <= subject <= hi`. The frontend
    IR `Compare` is single-op only (matches Pascal); we emit two
    comparisons joined by logical-AND."""
    subj = Name(ident=subject_name, loc=loc)
    lo_cmp = Compare(
        lhs=lo_ir, ops=(CmpOpKind.LE,), comparators=(subj,), loc=loc,
    )
    hi_cmp = Compare(
        lhs=subj, ops=(CmpOpKind.LE,), comparators=(hi_ir,), loc=loc,
    )
    return BinOp(op=BinOpKind.LOGICAL_AND, lhs=lo_cmp, rhs=hi_cmp,
                 loc=loc)


# ---------------------------------------------------------------------------
# Calls

def _lower_call_stmt(stmt: pa.CallStmt, ctx: _Ctx):
    name = stmt.callee.name
    # Nested-subroutine call: route through the mangled top-level
    # name registered when the enclosing routine started lowering.
    if name in ctx.nested_renames:
        name = ctx.nested_renames[name]
        stmt = pa.CallStmt(
            callee=pa.Ident(name=name, loc=stmt.callee.loc),
            args=stmt.args, loc=stmt.loc,
        )
    if name in ("assign", "reset", "rewrite", "append", "close"):
        # File-state procedures; `assign(f, name)` takes two args,
        # the rest take just the file. The translator routes each
        # to a same-named method call on the `TextFile` runtime
        # class. `Erase`/`Rename` are deferred -- they need `os`
        # functions TPy doesn't expose yet.
        return _lower_file_op_stmt(stmt, ctx, name)
    if name in ("write", "writeln"):
        # File-form (`write(f, x)` / `writeln(f, x)`) dispatches on
        # first-arg-is-text; stdout form (`write(x)` / `writeln(x)`)
        # falls through to the existing `_lower_writeln_stmt`.
        if _is_text_first_arg(stmt.args, ctx):
            return _lower_file_write_stmt(stmt, ctx, name)
        return _lower_writeln_stmt(stmt, ctx)
    if name in ("read", "readln"):
        if _is_text_first_arg(stmt.args, ctx):
            return _lower_file_read_stmt(stmt, ctx, name)
        return _lower_readln_stmt(stmt, ctx)
    if name in ("inc", "dec"):
        return _lower_inc_dec_stmt(stmt, ctx, name)
    if name in ("new", "dispose"):
        return _lower_new_dispose_stmt(stmt, ctx, name)
    if name == "randomize":
        if stmt.args:
            ctx.diagnostics.append(_diag(
                "randomize takes no arguments", stmt.loc))
            return None
        ctx.add_import("pascal.runtime.builtins", "randomize")
        call = Call(
            callee=Name(ident="randomize",
                        loc=_to_ir_loc(stmt.callee.loc)),
            args=(), loc=_to_ir_loc(stmt.loc),
        )
        return ExprStmt(value=call, loc=_to_ir_loc(stmt.loc))
    if (name == "closegraph" and ctx.sdl_enabled
            and "_graph_sdl_hook" in ctx.star_imports):
        # SDL mode is on and the program uses Graph: wrap the
        # closegraph call with the show-blocking / close-window
        # pair so the user sees the final canvas, presses any key,
        # and the SDL window then tears down before the canvas
        # state is wiped. The hook functions' awkward names reduce
        # accidental collision with Pascal identifiers.
        ir_loc = _to_ir_loc(stmt.loc)
        callee_loc = _to_ir_loc(stmt.callee.loc)

        def _hook_call(ident: str) -> ExprStmt:
            return ExprStmt(
                value=Call(
                    callee=Name(ident=ident, loc=ir_loc),
                    args=(), loc=ir_loc,
                ),
                loc=ir_loc,
            )

        # Build the closegraph call ourselves rather than recursing
        # back into _lower_call_stmt (which would re-trigger this
        # block via the same ctx.sdl_enabled / star_imports state).
        close_call = ExprStmt(
            value=Call(
                callee=Name(ident="closegraph", loc=callee_loc),
                args=(), loc=ir_loc,
            ),
            loc=ir_loc,
        )
        return [
            _hook_call("_tpy_pascal_sdl_show_canvas"),
            close_call,
            _hook_call("_tpy_pascal_sdl_close_window"),
        ]
    sig = ctx.signatures.get(name)
    if sig is None:
        # Calling through a procedural-typed local: `f(x)` where
        # `f: TFn = procedure(x: integer)`. The variable carries
        # a callable value; emit a plain Call with the args
        # lowered. The type env tells us `name` is procedural.
        if ctx.type_env.get(name) == "procedure":
            args: list = []
            for a in stmt.args:
                la = _lower_expr(a, ctx)
                if la is None:
                    return None
                args.append(la)
            ir_call = Call(
                callee=Name(ident=name,
                            loc=_to_ir_loc(stmt.callee.loc)),
                args=tuple(args),
                loc=_to_ir_loc(stmt.loc),
            )
            return ExprStmt(value=ir_call, loc=_to_ir_loc(stmt.loc))
        # Mirror the call-expression behaviour: when at least one
        # `uses` clause is present, the name might be a star-imported
        # procedure from a sibling module -- emit a generic Call and
        # let TPy sema validate post-star-expansion. Without any
        # `uses` clauses the name is genuinely unknown; error out.
        if ctx.star_imports:
            args: list = []
            for a in stmt.args:
                la = _lower_expr(a, ctx)
                if la is None:
                    return None
                args.append(la)
            ir_call = Call(
                callee=Name(ident=name,
                            loc=_to_ir_loc(stmt.callee.loc)),
                args=tuple(args),
                loc=_to_ir_loc(stmt.loc),
            )
            return ExprStmt(value=ir_call, loc=_to_ir_loc(stmt.loc))
        # Pascal control-flow words not yet supported. TP7 spells them
        # as bare identifiers (`break;`, `continue;`, `exit;`, `goto L`),
        # so they parse as parameterless calls and only fail here. Give
        # a clearer message than "unknown procedure" so users don't go
        # hunting for a missing import.
        if name in ("break", "continue", "exit", "goto", "halt"):
            ctx.diagnostics.append(_diag(
                f"Pascal {name!r} statement is not yet supported by the "
                "TPy Pascal frontend; rewrite the control flow using "
                "boolean conditions, or call sys.exit() for halt",
                stmt.callee.loc))
            return None
        ctx.diagnostics.append(_diag(
            f"unknown procedure {name!r}", stmt.callee.loc))
        return None
    # User procedure call. Build the argument list with take_ptr
    # wrapping for `var` parameters; the lowering rule for these is
    # documented above.
    ir_args = _build_user_call_args(stmt.callee.name, stmt.args, sig, ctx)
    if ir_args is None:
        return None
    ir_call = Call(
        callee=Name(ident=name, loc=_to_ir_loc(stmt.callee.loc)),
        args=ir_args,
        loc=_to_ir_loc(stmt.loc),
    )
    return ExprStmt(value=ir_call, loc=_to_ir_loc(stmt.loc))


def _lower_new_dispose_stmt(stmt: pa.CallStmt, ctx: _Ctx, name: str):
    """Lower `New(p)` / `Dispose(p)` to TPy unsafe primitives.

    `New(p)` -> two statements: `p = unsafe_alloc[T]()` then
    `unsafe_init(p, default(T))`. `Dispose(p)` -> `unsafe_drop(p)`
    then `unsafe_free(p)`. Both return a tuple of statements so the
    enclosing `_lower_stmt_to_tuple` splices them in."""
    if len(stmt.args) != 1:
        ctx.diagnostics.append(_diag(
            f"{name}(p) takes exactly one argument", stmt.loc))
        return None
    arg = stmt.args[0]
    if not isinstance(arg, pa.Ident):
        ctx.diagnostics.append(_diag(
            f"{name}(p) target must be a pointer variable", arg.loc))
        return None
    if ctx.type_env.get(arg.name) != "pointer":
        ctx.diagnostics.append(_diag(
            f"{name}(p) target must be a pointer variable, got "
            f"{ctx.type_env.get(arg.name)!r}",
            arg.loc,
        ))
        return None
    pointee_spec = ctx.pointer_pointee.get(arg.name)
    if pointee_spec is None:
        ctx.diagnostics.append(_diag(
            f"{name}(p) target {arg.name!r} has no recorded pointee",
            arg.loc,
        ))
        return None
    ir_loc = _to_ir_loc(stmt.loc)
    target_loc = _to_ir_loc(arg.loc)
    if name == "new":
        pointee_ir = _lower_type_spec(pointee_spec, ctx)
        if pointee_ir is None:
            return None
        ctx.add_import("tpy.unsafe", "unsafe_alloc")
        ctx.add_import("tpy.unsafe", "unsafe_init")
        alloc_call = Call(
            callee=Name(ident="unsafe_alloc", loc=ir_loc),
            type_args=(TypeTypeArg(value=pointee_ir),),
            args=(), loc=ir_loc,
        )
        assign = Assign(
            targets=(Name(ident=arg.name, loc=target_loc),),
            value=alloc_call, loc=ir_loc,
        )
        default_val = _default_init_for_spec(pointee_spec, stmt.loc, ctx)
        if default_val is None:
            ctx.diagnostics.append(_diag(
                f"new({arg.name}): cannot synthesize default for pointee "
                f"type {type(pointee_spec).__name__}",
                arg.loc,
            ))
            return None
        init_call = Call(
            callee=Name(ident="unsafe_init", loc=ir_loc),
            args=(Name(ident=arg.name, loc=target_loc), default_val),
            loc=ir_loc,
        )
        return (assign, ExprStmt(value=init_call, loc=ir_loc))
    # name == "dispose"
    ctx.add_import("tpy.unsafe", "unsafe_drop")
    ctx.add_import("tpy.unsafe", "unsafe_free")
    drop_call = Call(
        callee=Name(ident="unsafe_drop", loc=ir_loc),
        args=(Name(ident=arg.name, loc=target_loc),), loc=ir_loc,
    )
    free_call = Call(
        callee=Name(ident="unsafe_free", loc=ir_loc),
        args=(Name(ident=arg.name, loc=target_loc),), loc=ir_loc,
    )
    return (
        ExprStmt(value=drop_call, loc=ir_loc),
        ExprStmt(value=free_call, loc=ir_loc),
    )


def _lower_inc_dec_stmt(stmt: pa.CallStmt, ctx: _Ctx, name: str):
    """`inc(x)` / `inc(x, n)` -- mutate `x` by 1 (or `n`). `dec` is
    the symmetric subtract. M10 accepts an Ident target; richer
    lvalue targets (record fields, array elements) follow when the
    common kid-program cases need them."""
    if len(stmt.args) not in (1, 2):
        ctx.diagnostics.append(_diag(
            f"{name}(x[, n]) takes 1 or 2 arguments", stmt.loc))
        return None
    arg = stmt.args[0]
    if not isinstance(arg, pa.Ident):
        ctx.diagnostics.append(_diag(
            f"{name}(...) target must be a variable", arg.loc))
        return None
    step_pa = stmt.args[1] if len(stmt.args) == 2 else pa.IntLit(
        value=1, loc=arg.loc,
    )
    op = BinOpKind.ADD if name == "inc" else BinOpKind.SUB
    target_loc = _to_ir_loc(arg.loc)
    target = Name(ident=arg.name, loc=target_loc)
    step = _lower_expr(step_pa, ctx)
    if step is None:
        return None
    delta = BinOp(
        op=op,
        lhs=Name(ident=arg.name, loc=target_loc),
        rhs=step, loc=_to_ir_loc(stmt.loc),
    )
    # Var-param targets route through unsafe_store, the same way
    # ordinary assignment does.
    if arg.name in ctx.current_var_params:
        ctx.add_import("tpy.unsafe", "unsafe_store")
        ctx.add_import("tpy", "deref")
        # Reading via deref(name); writing via unsafe_store(name, 0, v).
        read = Call(
            callee=Name(ident="deref", loc=target_loc),
            args=(Name(ident=arg.name, loc=target_loc),),
            loc=target_loc,
        )
        delta = BinOp(op=op, lhs=read, rhs=step,
                      loc=_to_ir_loc(stmt.loc))
        store = Call(
            callee=Name(ident="unsafe_store", loc=target_loc),
            args=(
                Name(ident=arg.name, loc=target_loc),
                IntLit(value=0, loc=target_loc),
                delta,
            ),
            loc=_to_ir_loc(stmt.loc),
        )
        return ExprStmt(value=store, loc=_to_ir_loc(stmt.loc))
    return Assign(targets=(target,), value=delta,
                  loc=_to_ir_loc(stmt.loc))


def _lower_readln_stmt(stmt: pa.CallStmt, ctx: _Ctx):
    """Lower `readln(var)` / `read(var)` to an assignment from the
    matching pascal-runtime helper. Pascal passes the argument by
    reference; here we model that by dispatching on the variable's
    declared type and emitting a value-returning call paired with an
    assign-back to the variable. Args must be plain identifiers in
    M8 -- compound targets (record fields, array elements) wait on a
    later pass.
    """
    callee_name = stmt.callee.name
    if len(stmt.args) != 1:
        ctx.diagnostics.append(_diag(
            f"{callee_name!r} takes exactly one argument in M8",
            stmt.loc,
        ))
        return None
    arg = stmt.args[0]
    if not isinstance(arg, pa.Ident):
        ctx.diagnostics.append(_diag(
            f"{callee_name!r} argument must be a variable",
            getattr(arg, "loc", stmt.loc),
        ))
        return None
    var_name = arg.name
    arg_type = ctx.type_env.get(var_name)
    target_loc = _to_ir_loc(arg.loc)
    if arg_type == "integer":
        ctx.add_import("pascal.runtime.io", "readln_int")
        rhs = Call(
            callee=Name(ident="readln_int", loc=target_loc),
            args=(), loc=target_loc,
        )
        target = Name(ident=var_name, loc=target_loc)
        # `var` parameter: route through unsafe_store so the write
        # lands in the caller's slot.
        if var_name in ctx.current_var_params:
            ctx.add_import("tpy.unsafe", "unsafe_store")
            ir_call = Call(
                callee=Name(ident="unsafe_store", loc=target_loc),
                args=(target, IntLit(value=0, loc=target_loc), rhs),
                loc=_to_ir_loc(stmt.loc),
            )
            return ExprStmt(value=ir_call, loc=_to_ir_loc(stmt.loc))
        return Assign(
            targets=(target,), value=rhs,
            loc=_to_ir_loc(stmt.loc),
        )
    if arg_type == "string":
        ctx.add_import("pascal.runtime.io", "readln_line")
        line_call = Call(
            callee=Name(ident="readln_line", loc=target_loc),
            args=(), loc=target_loc,
        )
        # Route through PStr.assign for the same reason `s := lit`
        # does -- preserves the lvalue identity and matches Pascal's
        # in-place semantics.
        assign_call = Call(
            callee=Attr(
                target=Name(ident=var_name, loc=target_loc),
                ident="assign", loc=target_loc,
            ),
            args=(line_call,), loc=_to_ir_loc(stmt.loc),
        )
        return ExprStmt(value=assign_call, loc=_to_ir_loc(stmt.loc))
    ctx.diagnostics.append(_diag(
        f"{callee_name!r} does not support type {arg_type!r}",
        arg.loc,
    ))
    return None


def _is_text_first_arg(args: list, ctx: _Ctx) -> bool:
    """True iff `args[0]` is a Pascal Ident whose static type env entry
    is `'text'`. Used by `write`/`writeln`/`read`/`readln` dispatch to
    pick the file-form lowering."""
    if not args:
        return False
    a = args[0]
    if not isinstance(a, pa.Ident):
        return False
    return ctx.type_env.get(a.name) == "text"


# Pascal->TextFile method name suffix per Pascal arg type. Used by
# `_lower_file_write_stmt` / `_lower_file_read_stmt` to pick the right
# overload on the `TextFile` runtime class.
_TEXTFILE_WRITE_SUFFIX: dict[str, str] = {
    "integer": "_int",
    "real": "_float",
    "string": "_str",
    "char": "_str",  # 1-char string treated as a string write
    "string_view": "_str",
}

_TEXTFILE_READ_SUFFIX: dict[str, str] = {
    "integer": "_int",
    "string": "_line",
    "string_view": "_line",
}


def _lower_file_op_stmt(stmt: pa.CallStmt, ctx: _Ctx, name: str):
    """Lower a file-state procedure call (`assign` / `reset` /
    `rewrite` / `close`) into a TextFile method call. Argument count
    is checked here so the diagnostic points at the source site
    rather than at the runtime method signature."""
    expected = 2 if name == "assign" else 1
    if len(stmt.args) != expected:
        ctx.diagnostics.append(_diag(
            f"{name}(...) expects {expected} argument(s), got "
            f"{len(stmt.args)}",
            stmt.loc,
        ))
        return None
    file_arg = stmt.args[0]
    if not isinstance(file_arg, pa.Ident):
        ctx.diagnostics.append(_diag(
            f"{name}(...) file argument must be a variable",
            getattr(file_arg, "loc", stmt.loc),
        ))
        return None
    if ctx.type_env.get(file_arg.name) != "text":
        ctx.diagnostics.append(_diag(
            f"{name}(...) first argument must be a `text` variable",
            file_arg.loc,
        ))
        return None
    callee_loc = _to_ir_loc(stmt.callee.loc)
    method_loc = _to_ir_loc(file_arg.loc)
    method_args: tuple = ()
    if name == "assign":
        path_arg = _lower_expr(stmt.args[1], ctx)
        if path_arg is None:
            return None
        method_args = (path_arg,)
    call = Call(
        callee=Attr(
            target=Name(ident=file_arg.name, loc=method_loc),
            ident=name, loc=callee_loc,
        ),
        args=method_args, loc=_to_ir_loc(stmt.loc),
    )
    return ExprStmt(value=call, loc=_to_ir_loc(stmt.loc))


def _lower_file_write_stmt(stmt: pa.CallStmt, ctx: _Ctx, name: str):
    """Lower `write(f, x)` / `writeln(f, x)` to a TextFile method
    call. The method name (`write_<suffix>` / `writeln_<suffix>`) is
    picked from the value's static type so the runtime can emit the
    right textual form for each value type."""
    if len(stmt.args) != 2:
        ctx.diagnostics.append(_diag(
            f"{name}(f, x) takes exactly two arguments in M13",
            stmt.loc,
        ))
        return None
    file_arg = stmt.args[0]
    value_arg = stmt.args[1]
    value_ir = _lower_expr(value_arg, ctx)
    if value_ir is None:
        return None
    value_type = _static_type_of(value_arg, ctx)
    suffix = _TEXTFILE_WRITE_SUFFIX.get(value_type or "")
    if suffix is None:
        ctx.diagnostics.append(_diag(
            f"{name}(f, x) does not support value type "
            f"{value_type!r}",
            getattr(value_arg, "loc", stmt.loc),
        ))
        return None
    if value_type == "string" and not isinstance(value_arg, pa.StrLit):
        # PStr argument: route through `str(...)` so the method sees
        # a `str` view (writeln_str / write_str take `str`).
        value_ir = Call(
            callee=Name(ident="str", loc=_to_ir_loc(value_arg.loc)),
            args=(value_ir,), loc=_to_ir_loc(value_arg.loc),
        )
    callee_loc = _to_ir_loc(stmt.callee.loc)
    method_loc = _to_ir_loc(file_arg.loc)
    method_name = name + suffix
    call = Call(
        callee=Attr(
            target=Name(ident=file_arg.name, loc=method_loc),
            ident=method_name, loc=callee_loc,
        ),
        args=(value_ir,), loc=_to_ir_loc(stmt.loc),
    )
    return ExprStmt(value=call, loc=_to_ir_loc(stmt.loc))


def _lower_file_read_stmt(stmt: pa.CallStmt, ctx: _Ctx, name: str):
    """Lower `read(f, x)` / `readln(f, x)` to either an `Assign`
    (scalar target) or a `PStr.assign(...)` call (string target).
    The target type drives both the runtime method and the lvalue
    write form (mirrors `_lower_readln_stmt` for stdin)."""
    if len(stmt.args) != 2:
        ctx.diagnostics.append(_diag(
            f"{name}(f, x) takes exactly two arguments in M13",
            stmt.loc,
        ))
        return None
    file_arg = stmt.args[0]
    target_arg = stmt.args[1]
    if not isinstance(target_arg, pa.Ident):
        ctx.diagnostics.append(_diag(
            f"{name}(f, x) target must be a variable",
            getattr(target_arg, "loc", stmt.loc),
        ))
        return None
    target_name = target_arg.name
    target_type = ctx.type_env.get(target_name)
    suffix = _TEXTFILE_READ_SUFFIX.get(target_type or "")
    if suffix is None:
        ctx.diagnostics.append(_diag(
            f"{name}(f, x) does not support target type "
            f"{target_type!r}",
            target_arg.loc,
        ))
        return None
    callee_loc = _to_ir_loc(stmt.callee.loc)
    method_loc = _to_ir_loc(file_arg.loc)
    target_loc = _to_ir_loc(target_arg.loc)
    method_name = "readln" + suffix
    rhs = Call(
        callee=Attr(
            target=Name(ident=file_arg.name, loc=method_loc),
            ident=method_name, loc=callee_loc,
        ),
        args=(), loc=_to_ir_loc(stmt.loc),
    )
    if target_type == "string":
        # PStr lvalue: keep the buffer in place via `s.assign(line)`.
        assign_call = Call(
            callee=Attr(
                target=Name(ident=target_name, loc=target_loc),
                ident="assign", loc=target_loc,
            ),
            args=(rhs,), loc=_to_ir_loc(stmt.loc),
        )
        return ExprStmt(value=assign_call, loc=_to_ir_loc(stmt.loc))
    # Scalar lvalue.
    if target_name in ctx.current_var_params:
        ctx.add_import("tpy.unsafe", "unsafe_store")
        ir_call = Call(
            callee=Name(ident="unsafe_store", loc=target_loc),
            args=(
                Name(ident=target_name, loc=target_loc),
                IntLit(value=0, loc=target_loc),
                rhs,
            ),
            loc=_to_ir_loc(stmt.loc),
        )
        return ExprStmt(value=ir_call, loc=_to_ir_loc(stmt.loc))
    return Assign(
        targets=(Name(ident=target_name, loc=target_loc),),
        value=rhs, loc=_to_ir_loc(stmt.loc),
    )


def _lower_writeln_stmt(stmt: pa.CallStmt, ctx: _Ctx):
    """Lower Pascal `writeln(x, y, z)` / `write(x, y)` to a
    sequence of single-arg TPy `print(...)` calls. TP7 lets you pass
    any number of args, with each rendered using its default
    formatting and no separator; the trailing newline (`writeln`
    only) goes on the last call. PStr operands route through
    `str(...)` so TPy's print sees a StrView.

    Returns a tuple of `ExprStmt`s when there are multiple args (the
    enclosing `_lower_stmt_to_tuple` flattens them into the body).
    """
    callee_name = stmt.callee.name
    if not stmt.args:
        if callee_name != "writeln":
            ctx.diagnostics.append(_diag(
                f"{callee_name!r} requires at least one argument",
                stmt.loc,
            ))
            return None
        # Bare `writeln;` -- print just the newline.
        callee_loc = _to_ir_loc(stmt.callee.loc)
        return ExprStmt(value=Call(
            callee=Name(ident="print", loc=callee_loc),
            args=(), loc=_to_ir_loc(stmt.loc),
        ), loc=_to_ir_loc(stmt.loc))
    stmts: list = []
    last_index = len(stmt.args) - 1
    for i, arg in enumerate(stmt.args):
        ir_arg = _lower_expr(arg, ctx)
        if ir_arg is None:
            return None
        arg_type = _static_type_of(arg, ctx)
        if arg_type == "string" and not isinstance(arg, pa.StrLit):
            ir_arg = Call(
                callee=Name(ident="str", loc=_to_ir_loc(arg.loc)),
                args=(ir_arg,), loc=_to_ir_loc(arg.loc),
            )
        elif arg_type == "boolean":
            # Pascal `writeln(b)` outputs TRUE/FALSE uppercase; TPy's
            # default str(bool) yields Title-case which is a real
            # divergence from TP7. Route through a runtime helper.
            ctx.add_import("pascal.runtime.io", "format_bool")
            ir_arg = Call(
                callee=Name(ident="format_bool",
                            loc=_to_ir_loc(arg.loc)),
                args=(ir_arg,), loc=_to_ir_loc(arg.loc),
            )
        callee_loc = _to_ir_loc(stmt.callee.loc)
        # Each arg except the trailing `writeln` arg is printed with
        # `end=""` so the values stream into one line; the last
        # `writeln` arg lets `print` emit its default trailing
        # newline. `write` always uses `end=""`.
        is_last_writeln = (
            callee_name == "writeln" and i == last_index
        )
        if is_last_writeln:
            ir_call = Call(
                callee=Name(ident="print", loc=callee_loc),
                args=(ir_arg,), loc=_to_ir_loc(stmt.loc),
            )
        else:
            ir_call = Call(
                callee=Name(ident="print", loc=callee_loc),
                args=(ir_arg,),
                kwargs=(("end", StrLit(value="", loc=callee_loc)),),
                loc=_to_ir_loc(stmt.loc),
            )
        stmts.append(ExprStmt(value=ir_call, loc=_to_ir_loc(stmt.loc)))
    if len(stmts) == 1:
        return stmts[0]
    return tuple(stmts)


def _build_user_call_args(callee_name: str, args: list, sig: _Sig,
                          ctx: _Ctx) -> tuple | None:
    if len(args) != len(sig.param_names):
        ctx.diagnostics.append(_diag(
            f"{callee_name!r} expects {len(sig.param_names)} arguments, "
            f"got {len(args)}",
            getattr(args[0], "loc", _zero_loc()) if args else _zero_loc(),
        ))
        return None
    out: list = []
    for a, is_var in zip(args, sig.param_var_flags):
        if is_var:
            # Pascal requires var-arguments to be variable references
            # (identifiers in the M4 subset). take_ptr's lvalue rule
            # rejects anything else; surface a clear translator error
            # rather than letting the C++ compiler complain.
            if not isinstance(a, pa.Ident):
                ctx.diagnostics.append(_diag(
                    "argument to a `var` parameter must be a variable",
                    getattr(a, "loc", _zero_loc()),
                ))
                return None
            ctx.add_import("tpy", "take_ptr")
            inner = Name(ident=a.name, loc=_to_ir_loc(a.loc))
            out.append(Call(
                callee=Name(ident="take_ptr", loc=_to_ir_loc(a.loc)),
                args=(inner,),
                loc=_to_ir_loc(a.loc),
            ))
        else:
            ir_a = _lower_expr(a, ctx)
            if ir_a is None:
                return None
            out.append(ir_a)
    return tuple(out)


# ---------------------------------------------------------------------------
# Expressions

def _lower_expr(expr, ctx: _Ctx):
    if isinstance(expr, pa.IntLit):
        return IntLit(value=expr.value, loc=_to_ir_loc(expr.loc))
    if isinstance(expr, pa.FloatLit):
        return FloatLit(value=expr.value, loc=_to_ir_loc(expr.loc))
    if isinstance(expr, pa.StrLit):
        return StrLit(value=expr.value, loc=_to_ir_loc(expr.loc))
    if isinstance(expr, pa.BoolLit):
        return BoolLit(value=expr.value, loc=_to_ir_loc(expr.loc))
    if isinstance(expr, pa.NilLit):
        # Pascal `nil` lowers to TPy's `None` sentinel: `Ptr[T]`
        # supports `p = None` as the nullptr assign form and `is
        # None` / `is not None` as the null-check form (see TPy's
        # `tests/cases/pointers/ptr_none_checks`). No type
        # inference dance required.
        return NoneLit(loc=_to_ir_loc(expr.loc))
    if isinstance(expr, pa.DerefExpr):
        # `imag^` where `imag: pointer` aliases the Graph unit's
        # BgiImage record is a no-op: the TPy class reference IS
        # the value. Skip the deref so the call site gets the
        # record reference directly. Real TPy `Ptr[T]` derefs
        # still route through `deref(p)`.
        if isinstance(expr.target, pa.Ident):
            tname = ctx.type_env.get(expr.target.name)
            if tname == "BgiImage" or tname == "pointer":
                return _lower_expr(expr.target, ctx)
        target = _lower_expr(expr.target, ctx)
        if target is None:
            return None
        ctx.add_import("tpy", "deref")
        return Call(
            callee=Name(ident="deref", loc=_to_ir_loc(expr.loc)),
            args=(target,), loc=_to_ir_loc(expr.loc),
        )
    if isinstance(expr, pa.Ident):
        # Reads of a `var` parameter route through `deref(p)`.
        if expr.name in ctx.current_var_params:
            ctx.add_import("tpy", "deref")
            return Call(
                callee=Name(ident="deref", loc=_to_ir_loc(expr.loc)),
                args=(Name(ident=expr.name, loc=_to_ir_loc(expr.loc)),),
                loc=_to_ir_loc(expr.loc),
            )
        # Unqualified enum member reference: Pascal puts every enum
        # member in scope, so `Red` reads as `Color.Red`. A local
        # variable / parameter / function name with the same spelling
        # wins (matches Pascal's scoping rule).
        if (expr.name in ctx.enum_member_to_type
                and expr.name not in ctx.type_env
                and expr.name not in ctx.signatures):
            enum_name = ctx.enum_member_to_type[expr.name]
            ir_loc = _to_ir_loc(expr.loc)
            return Attr(
                target=Name(ident=enum_name, loc=ir_loc),
                ident=expr.name, loc=ir_loc,
            )
        # Bare-name parameterless function call: when the name is a
        # known function (signature with no params and a return
        # type) and isn't shadowed by a local variable, synthesize a
        # call. Pascal allows the parens-free form for functions:
        # `ch := ReadKey;`. Functions/procedures with required
        # parameters keep the existing "must use parens" rule -- a
        # bare reference to them stays a plain Name.
        sig = ctx.signatures.get(expr.name)
        if (sig is not None
                and sig.return_type is not None
                and not sig.param_names
                and expr.name not in ctx.type_env):
            ir_loc = _to_ir_loc(expr.loc)
            return Call(
                callee=Name(ident=expr.name, loc=ir_loc),
                args=(), loc=ir_loc,
            )
        return Name(ident=expr.name, loc=_to_ir_loc(expr.loc))
    if isinstance(expr, pa.FieldAccess):
        # Pascal `p^.field` parses as FieldAccess(DerefExpr(p),
        # field). Strip the redundant deref here -- TPy's
        # `Attr` on a `Ptr[Record]` already does the implicit
        # pointer->field load (and writes through the pointer if
        # this is on the LHS of an assignment). Avoiding the
        # explicit `deref(p)` call keeps the C++ shape as
        # `p->field` rather than `(*p).field` -- both work, but
        # the former is what TPy normally emits for pointer
        # fields.
        inner_target = expr.target
        if isinstance(inner_target, pa.DerefExpr):
            inner_target = inner_target.target
        obj = _lower_expr(inner_target, ctx)
        if obj is None:
            return None
        return Attr(target=obj, ident=expr.ident,
                    loc=_to_ir_loc(expr.loc))
    if isinstance(expr, pa.IndexExpr):
        return _lower_index_expr(expr, ctx)
    if isinstance(expr, pa.CallExpr):
        return _lower_call_expr(expr, ctx)
    if isinstance(expr, pa.SetLit):
        return _lower_set_literal(expr, ctx)
    if isinstance(expr, pa.BinOp):
        # `x in <rhs>`: for a literal scalar-only set, keep the
        # OR-of-equality form (cheap on tiny static sets and works for
        # mixed-type case-membership over enum / int literals). For
        # set literals with ranges, or non-literal set-typed RHS, use
        # TPy's native `x in set_value` form.
        if expr.op == "in":
            if (isinstance(expr.rhs, pa.SetLit)
                    and all(not isinstance(e, pa.RangeLabel)
                            for e in expr.rhs.elements)):
                return _lower_in_membership(expr, ctx)
            lhs = _lower_expr(expr.lhs, ctx)
            rhs = _lower_expr(expr.rhs, ctx)
            if lhs is None or rhs is None:
                return None
            return Compare(
                lhs=lhs, ops=(CmpOpKind.IN,), comparators=(rhs,),
                loc=_to_ir_loc(expr.loc),
            )
        cmp_op = _CMP_OP.get(expr.op)
        if cmp_op is not None:
            # Pascal `p = nil` / `p <> nil` lowers to TPy `p is None`
            # / `p is not None`. The `=` / `<>` value-comparison
            # form doesn't work on `Ptr[T]` (no `__eq__` defined for
            # raw pointers); the identity form is what TPy expects
            # for null checks.
            if expr.op in ("=", "<>") and (
                isinstance(expr.lhs, pa.NilLit)
                or isinstance(expr.rhs, pa.NilLit)
            ):
                cmp_op = (CmpOpKind.IS if expr.op == "="
                          else CmpOpKind.IS_NOT)
            lhs = _lower_expr(expr.lhs, ctx)
            rhs = _lower_expr(expr.rhs, ctx)
            if lhs is None or rhs is None:
                return None
            # String comparison: route both operands through `str(...)`
            # so the comparison reaches PStr's `__eq__(other: str)`.
            lhs = _coerce_string_operand(lhs, expr.lhs, ctx)
            rhs = _coerce_string_operand(rhs, expr.rhs, ctx)
            return Compare(
                lhs=lhs, ops=(cmp_op,), comparators=(rhs,),
                loc=_to_ir_loc(expr.loc),
            )
        op = _BIN_OP.get(expr.op)
        if op is None:
            ctx.diagnostics.append(_diag(
                f"unsupported binary operator {expr.op!r}", expr.loc))
            return None
        # Set arithmetic: `+`/`-`/`*` between two set-typed operands
        # remaps to `|`/`-`/`&` so it reaches TPy's set ops instead of
        # the int / float arithmetic ops with the same Pascal spelling.
        if op in (BinOpKind.ADD, BinOpKind.SUB, BinOpKind.MUL):
            if (_produces_set_value(expr.lhs, ctx)
                    and _produces_set_value(expr.rhs, ctx)):
                op = _SET_OP[op]
        # Pascal `xor` on booleans is logical XOR; on integers it's
        # bitwise. TPy's `^` rejects bool^bool. When both operands are
        # statically boolean, expand `a xor b` to `(a or b) and not
        # (a and b)` -- a single fresh expression rather than introducing
        # a helper, since TPy's short-circuit eval makes this cheap.
        if op == BinOpKind.BIT_XOR and expr.op == "xor":
            if (_static_type_of(expr.lhs, ctx) == "boolean"
                    and _static_type_of(expr.rhs, ctx) == "boolean"):
                return _lower_bool_xor(expr, ctx)
        lhs = _lower_expr(expr.lhs, ctx)
        rhs = _lower_expr(expr.rhs, ctx)
        if lhs is None or rhs is None:
            return None
        # String concatenation (`+`): wrap each PStr operand in
        # `str(...)` so each call site hits PStr.__add__(other: str)
        # regardless of which side carries the PStr value.
        if op == BinOpKind.ADD and _produces_string_value(expr, ctx):
            lhs = _coerce_string_operand(lhs, expr.lhs, ctx)
            rhs = _coerce_string_operand(rhs, expr.rhs, ctx)
        return BinOp(op=op, lhs=lhs, rhs=rhs, loc=_to_ir_loc(expr.loc))
    if isinstance(expr, pa.UnaryOp):
        op = _UNARY_OP.get(expr.op)
        if op is None:
            ctx.diagnostics.append(_diag(
                f"unsupported unary operator {expr.op!r}", expr.loc))
            return None
        operand = _lower_expr(expr.operand, ctx)
        if operand is None:
            return None
        return UnaryOp(op=op, operand=operand, loc=_to_ir_loc(expr.loc))
    ctx.diagnostics.append(_diag(
        f"unsupported expression {type(expr).__name__}",
        getattr(expr, "loc", _zero_loc()),
    ))
    return None


def _lower_in_membership(expr: pa.BinOp, ctx: _Ctx):
    """Lower `x in [a, b, c]` to `(x = a) or (x = b) or (x = c)`. An
    empty literal set folds to a plain `False`. Each element is
    compared with the LHS via the existing equality / comparison
    machinery -- enum members route through their unqualified-scope
    rewrite, so `c in [Red, Green]` works without naming the enum
    type."""
    if not isinstance(expr.rhs, pa.SetLit):
        ctx.diagnostics.append(_diag(
            "`in` rhs must be a set literal in M10", expr.rhs.loc
            if hasattr(expr.rhs, "loc") else expr.loc,
        ))
        return None
    elements = expr.rhs.elements
    ir_loc = _to_ir_loc(expr.loc)
    if not elements:
        return BoolLit(value=False, loc=ir_loc)
    lhs_ir = _lower_expr(expr.lhs, ctx)
    if lhs_ir is None:
        return None
    # Build `(lhs = e1) or (lhs = e2) or ...`. Lowering each element
    # via the standard expression path picks up the enum-member
    # rewrite + literal-vs-Ident handling for free.
    or_chain = None
    for elem in elements:
        elem_ir = _lower_expr(elem, ctx)
        if elem_ir is None:
            return None
        cmp = Compare(
            lhs=lhs_ir, ops=(CmpOpKind.EQ,), comparators=(elem_ir,),
            loc=ir_loc,
        )
        or_chain = cmp if or_chain is None else BinOp(
            op=BinOpKind.LOGICAL_OR, lhs=or_chain, rhs=cmp, loc=ir_loc,
        )
    return or_chain


def _lower_set_literal(expr: pa.SetLit, ctx: _Ctx):
    """Lower a Pascal set literal `[ ... ]` in expression position. An
    all-scalar literal `[a, b, c]` lowers directly to an IR `SetLit`
    (-> TPy `{a, b, c}`). When any element is a `RangeLabel`, the
    literal lowers to a composite `set(...).union(set(range(lo, hi+1)),
    ...)` so the range is expanded materially. Range expansion uses
    the builtin `set` / `range` constructors, which TPy already
    supports for any ordinal element type."""
    ir_loc = _to_ir_loc(expr.loc)
    if all(not isinstance(e, pa.RangeLabel) for e in expr.elements):
        elems_ir: list = []
        for elem in expr.elements:
            le = _lower_expr(elem, ctx)
            if le is None:
                return None
            elems_ir.append(le)
        return IRSetLit(elements=tuple(elems_ir), loc=ir_loc)
    # Mixed (scalar + range) literal: build chunks of scalars and
    # ranges, then union them. `set()` of a tuple wraps scalars,
    # `set(range(lo, hi+1))` wraps an inclusive range.
    chunks: list = []
    scalar_buf: list = []

    def flush_scalars():
        if not scalar_buf:
            return
        chunks.append(IRSetLit(
            elements=tuple(scalar_buf), loc=ir_loc,
        ))
        scalar_buf.clear()

    for elem in expr.elements:
        if isinstance(elem, pa.RangeLabel):
            flush_scalars()
            lo_ir = _lower_expr(elem.lo, ctx)
            hi_ir = _lower_expr(elem.hi, ctx)
            if lo_ir is None or hi_ir is None:
                return None
            range_call = Call(
                callee=Name(ident="range", loc=ir_loc),
                args=(
                    lo_ir,
                    BinOp(op=BinOpKind.ADD, lhs=hi_ir,
                          rhs=IntLit(value=1, loc=ir_loc), loc=ir_loc),
                ), loc=ir_loc,
            )
            chunks.append(Call(
                callee=Name(ident="set", loc=ir_loc),
                args=(range_call,), loc=ir_loc,
            ))
        else:
            le = _lower_expr(elem, ctx)
            if le is None:
                return None
            scalar_buf.append(le)
    flush_scalars()
    if not chunks:
        return IRSetLit(elements=(), loc=ir_loc)
    out = chunks[0]
    for c in chunks[1:]:
        out = BinOp(op=BinOpKind.BIT_OR, lhs=out, rhs=c, loc=ir_loc)
    return out


def _builtin_passthrough(tpy_name: str, expr: pa.CallExpr, ctx: _Ctx):
    """Wrap an arg list in a Call to a TPy / Python builtin of the
    matching name. Used for `abs`, `chr`, `ord`, `length`->`len` --
    one Pascal call site -> one TPy call."""
    if len(expr.args) != 1:
        ctx.diagnostics.append(_diag(
            f"{expr.callee.name}(x) takes exactly one argument",
            expr.callee.loc,
        ))
        return None
    arg = _lower_expr(expr.args[0], ctx)
    if arg is None:
        return None
    return Call(
        callee=Name(ident=tpy_name, loc=_to_ir_loc(expr.callee.loc)),
        args=(arg,), loc=_to_ir_loc(expr.loc),
    )


def _builtin_sqr(expr: pa.CallExpr, ctx: _Ctx):
    """`sqr(x)` -> `x * x`. Pascal's classic shorthand."""
    if len(expr.args) != 1:
        ctx.diagnostics.append(_diag(
            "sqr(x) takes exactly one argument", expr.callee.loc))
        return None
    arg = _lower_expr(expr.args[0], ctx)
    if arg is None:
        return None
    return BinOp(op=BinOpKind.MUL, lhs=arg, rhs=arg,
                 loc=_to_ir_loc(expr.loc))


def _builtin_succ_pred(name: str, expr: pa.CallExpr, ctx: _Ctx):
    """`succ(x)` / `pred(x)` -- step an ordinal by one. M10 supports
    integer args (routes to `pascal.runtime.builtins.succ_int` /
    `pred_int`); char args are desugared to `chr(ord(c) +/- 1)`;
    enum args produce a clear translator-side error for now."""
    if len(expr.args) != 1:
        ctx.diagnostics.append(_diag(
            f"{name}(x) takes exactly one argument", expr.callee.loc))
        return None
    arg = expr.args[0]
    arg_type = _static_type_of(arg, ctx)
    if arg_type == "integer":
        helper = f"{name}_int"
        ctx.add_import("pascal.runtime.builtins", helper)
        ir_arg = _lower_expr(arg, ctx)
        if ir_arg is None:
            return None
        return Call(
            callee=Name(ident=helper, loc=_to_ir_loc(expr.callee.loc)),
            args=(ir_arg,), loc=_to_ir_loc(expr.loc),
        )
    if arg_type == "char":
        # `succ(c)` -> `chr(ord(c) + 1)`; `pred(c)` -> `chr(ord(c) - 1)`.
        ir_arg = _lower_expr(arg, ctx)
        if ir_arg is None:
            return None
        ir_loc = _to_ir_loc(expr.loc)
        op = BinOpKind.ADD if name == "succ" else BinOpKind.SUB
        ord_call = Call(
            callee=Name(ident="ord", loc=ir_loc),
            args=(ir_arg,), loc=ir_loc,
        )
        stepped = BinOp(
            op=op, lhs=ord_call,
            rhs=IntLit(value=1, loc=ir_loc), loc=ir_loc,
        )
        return Call(
            callee=Name(ident="chr", loc=ir_loc),
            args=(stepped,), loc=ir_loc,
        )
    ctx.diagnostics.append(_diag(
        f"{name}() on type {arg_type!r} is not supported in M10 "
        "(integer and char only)",
        arg.loc,
    ))
    return None


def _builtin_random(expr: pa.CallExpr, ctx: _Ctx):
    """`random` (no arg) returns a real in [0, 1); `random(n)`
    returns an integer in [0, n). Both route to
    `pascal.runtime.builtins`."""
    if len(expr.args) == 0:
        ctx.add_import("pascal.runtime.builtins", "random_real")
        return Call(
            callee=Name(ident="random_real",
                        loc=_to_ir_loc(expr.callee.loc)),
            args=(), loc=_to_ir_loc(expr.loc),
        )
    if len(expr.args) == 1:
        ctx.add_import("pascal.runtime.builtins", "random_int")
        ir_arg = _lower_expr(expr.args[0], ctx)
        if ir_arg is None:
            return None
        return Call(
            callee=Name(ident="random_int",
                        loc=_to_ir_loc(expr.callee.loc)),
            args=(ir_arg,), loc=_to_ir_loc(expr.loc),
        )
    ctx.diagnostics.append(_diag(
        "random takes 0 or 1 argument", expr.callee.loc))
    return None


def _builtin_odd(expr: pa.CallExpr, ctx: _Ctx):
    """`odd(x)` -> `(x mod 2) <> 0`. Equivalent to `x & 1 == 1` for
    non-negative integers and matches Pascal's definition (true when
    the low bit is set) for negative integers as well."""
    if len(expr.args) != 1:
        ctx.diagnostics.append(_diag(
            "odd(x) takes exactly one argument", expr.callee.loc))
        return None
    arg = _lower_expr(expr.args[0], ctx)
    if arg is None:
        return None
    ir_loc = _to_ir_loc(expr.loc)
    mod = BinOp(
        op=BinOpKind.MOD,
        lhs=arg, rhs=IntLit(value=2, loc=ir_loc),
        loc=ir_loc,
    )
    return Compare(
        lhs=mod, ops=(CmpOpKind.NE,),
        comparators=(IntLit(value=0, loc=ir_loc),),
        loc=ir_loc,
    )


_BUILTIN_EXPR: dict[str, "Callable"] = {
    # length(x) -> TPy len(x); works for strings and arrays.
    "length": lambda e, c: _builtin_passthrough("len", e, c),
    # Pascal pass-through builtins. TPy provides matching functions
    # in builtins; no import needed.
    "abs": lambda e, c: _builtin_passthrough("abs", e, c),
    "chr": lambda e, c: _builtin_passthrough("chr", e, c),
    "ord": lambda e, c: _builtin_passthrough("ord", e, c),
    # Pascal-internal char wrapping: `char('X')` -> TPy char('X').
    # Emitted by the assignment-coercion path when a 1-char string
    # literal lands in a char-typed lvalue.
    "char": lambda e, c: _builtin_passthrough("char", e, c),
    # Desugar-only builtins.
    "sqr": _builtin_sqr,
    "odd": _builtin_odd,
    # Pascal-runtime backed builtins.
    "succ": lambda e, c: _builtin_succ_pred("succ", e, c),
    "pred": lambda e, c: _builtin_succ_pred("pred", e, c),
    "random": _builtin_random,
    "eof": lambda e, c: _builtin_eof(e, c),
}


def _builtin_eof(expr: pa.CallExpr, ctx: _Ctx):
    """`eof(f)` returns `bool`. The single argument must be a text
    variable; the call routes to `f.eof()` on the TextFile runtime
    class."""
    if len(expr.args) != 1:
        ctx.diagnostics.append(_diag(
            "eof(f) takes exactly one argument", expr.loc))
        return None
    arg = expr.args[0]
    if not isinstance(arg, pa.Ident):
        ctx.diagnostics.append(_diag(
            "eof(f) argument must be a variable",
            getattr(arg, "loc", expr.loc)))
        return None
    if ctx.type_env.get(arg.name) != "text":
        ctx.diagnostics.append(_diag(
            "eof(f) argument must be a `text` variable", arg.loc))
        return None
    arg_loc = _to_ir_loc(arg.loc)
    return Call(
        callee=Attr(
            target=Name(ident=arg.name, loc=arg_loc),
            ident="eof", loc=_to_ir_loc(expr.callee.loc),
        ),
        args=(), loc=_to_ir_loc(expr.loc),
    )


def _lower_call_expr(expr: pa.CallExpr, ctx: _Ctx):
    name = expr.callee.name
    # Pascal builtins routed inline (no Pascal-runtime trip).
    if name in _BUILTIN_EXPR:
        return _BUILTIN_EXPR[name](expr, ctx)
    # Nested-subroutine call: route through the mangled top-level
    # name (parallel to the call-stmt path).
    if name in ctx.nested_renames:
        name = ctx.nested_renames[name]
        expr = pa.CallExpr(
            callee=pa.Ident(name=name, loc=expr.callee.loc),
            args=expr.args, loc=expr.loc,
        )
    sig = ctx.signatures.get(name)
    if sig is None:
        # The name isn't a known same-module subroutine. If the unit
        # `uses` some other module(s), the function might be star-
        # imported from there -- emit a generic Call and let TPy's
        # sema validate after star-expansion has run. With no
        # `uses` clauses the name is genuinely unknown; error out.
        if ctx.star_imports:
            args: list = []
            for a in expr.args:
                la = _lower_expr(a, ctx)
                if la is None:
                    return None
                args.append(la)
            return Call(
                callee=Name(ident=name,
                            loc=_to_ir_loc(expr.callee.loc)),
                args=tuple(args),
                loc=_to_ir_loc(expr.loc),
            )
        ctx.diagnostics.append(_diag(
            f"unknown function {name!r} in expression position",
            expr.callee.loc,
        ))
        return None
    if sig.return_type is None:
        ctx.diagnostics.append(_diag(
            f"procedure {name!r} has no return value; cannot be used "
            f"in an expression",
            expr.callee.loc,
        ))
        return None
    ir_args = _build_user_call_args(name, expr.args, sig, ctx)
    if ir_args is None:
        return None
    return Call(
        callee=Name(ident=name, loc=_to_ir_loc(expr.callee.loc)),
        args=ir_args,
        loc=_to_ir_loc(expr.loc),
    )


def _static_type_of(expr, ctx: _Ctx) -> str | None:
    """Best-effort static type for writeln-overload dispatch."""
    if isinstance(expr, pa.IntLit):
        return "integer"
    if isinstance(expr, pa.FloatLit):
        return "real"
    if isinstance(expr, pa.StrLit):
        return "string"
    if isinstance(expr, pa.BoolLit):
        return "boolean"
    if isinstance(expr, pa.Ident):
        if expr.name in ctx.type_env:
            t = ctx.type_env[expr.name]
            # A const declared as a string literal is `string_view` in
            # the type env; writeln dispatch and string-arg paths both
            # treat it the same as the `string` (PStr) type.
            return "string" if t == "string_view" else t
        # Bare reference to an enum member: its static type is the
        # enclosing enum type name.
        if expr.name in ctx.enum_member_to_type:
            return ctx.enum_member_to_type[expr.name]
        return None
    if isinstance(expr, pa.FieldAccess):
        # M5 supports one level of field access on a known record
        # variable (`p.x`); M15 also resolves `p^.x` where `p` is a
        # pointer to a record (via `ctx.pointer_pointee`).
        inner = expr.target
        if isinstance(inner, pa.DerefExpr):
            inner = inner.target
        if isinstance(inner, pa.Ident):
            record_name: str | None = None
            t = ctx.type_env.get(inner.name)
            if t in ctx.record_fields:
                record_name = t
            elif t == "pointer":
                pointee = ctx.pointer_pointee.get(inner.name)
                if (isinstance(pointee, pa.NamedTypeSpec)
                        and pointee.name in ctx.record_fields):
                    record_name = pointee.name
            if record_name is not None:
                return ctx.record_fields[record_name].get(expr.ident)
        return None
    if isinstance(expr, pa.IndexExpr):
        # M5 only supports arrays of scalar `integer` elements; tracking
        # the element type for nested arrays is future work.
        if isinstance(expr.target, pa.Ident):
            if expr.target.name in ctx.array_lower_bounds:
                return "integer"
        return None
    if isinstance(expr, pa.CallExpr):
        name = expr.callee.name
        # Pascal builtins: routing here mirrors the
        # `_BUILTIN_EXPR` table. Adding a new builtin? add a return
        # type here too so writeln-dispatch and assignment-target
        # type-check both see the right result type.
        if name in ("length", "ord"):
            return "integer"
        if name == "chr":
            return "char"
        if name == "abs":
            # abs propagates the operand type (int32 / real / etc.).
            return _static_type_of(expr.args[0], ctx) if expr.args else None
        if name == "sqr":
            return _static_type_of(expr.args[0], ctx) if expr.args else None
        if name == "odd":
            return "boolean"
        if name in ("succ", "pred"):
            return _static_type_of(expr.args[0], ctx) if expr.args else None
        if name == "random":
            return "integer" if expr.args else "real"
        sig = ctx.signatures.get(name)
        return sig.return_type if sig is not None else None
    if isinstance(expr, pa.BinOp):
        # String operations stay string-typed; numeric arithmetic
        # widens to `real` whenever either operand is real (Pascal's
        # promotion rule). `/` (true division) always yields a real,
        # matching Pascal semantics.
        if expr.op in ("=", "<>", "<", "<=", ">", ">=", "in"):
            return "boolean"
        if expr.op == "+" and _produces_string_value(expr, ctx):
            return "string"
        if expr.op == "/":
            return "real"
        lhs_t = _static_type_of(expr.lhs, ctx)
        rhs_t = _static_type_of(expr.rhs, ctx)
        # `and`/`or`/`xor` on booleans stay boolean; on integers they
        # are bitwise and stay integer (Pascal overloads the same
        # keyword across both domains).
        if expr.op in ("and", "or", "xor") and (
                lhs_t == "boolean" or rhs_t == "boolean"):
            return "boolean"
        if lhs_t == "real" or rhs_t == "real":
            return "real"
        return "integer"
    if isinstance(expr, pa.UnaryOp):
        if expr.op == "not":
            return "boolean"
        operand_t = _static_type_of(expr.operand, ctx)
        if operand_t == "real":
            return "real"
        return "integer"
    return None


# ---------------------------------------------------------------------------
# Type lowering

def _default_init_for(type_name: str, loc: pa.Loc):
    """Zero-style default value for a Pascal type spelling. Used for
    the synthetic `__pascal_result` local so TPy's flow-sensitive
    init analysis accepts conditional assignments."""
    ir_loc = _to_ir_loc(loc)
    if type_name == "integer":
        return IntLit(value=0, loc=ir_loc)
    if type_name == "boolean":
        return BoolLit(value=False, loc=ir_loc)
    if type_name in ("real", "double"):
        return FloatLit(value=0.0, loc=ir_loc)
    # Fallback: no init. The compiler will raise a clear error if a
    # path reads the synthetic var before writing it, which is the
    # right behavior for unsupported return types.
    return None


# ---------------------------------------------------------------------------
# Loc / diag plumbing

def _to_ir_loc(loc: pa.Loc) -> IRLoc:
    return IRLoc(
        file=loc.file,
        line=loc.line, col=loc.col,
        end_line=loc.end_line, end_col=loc.end_col,
        source_language="pascal",
    )


def read_pascal_source(path: Path) -> str:
    """Read a Pascal source file with encoding fallback.

    TP7 source from the DOS / early-Windows era is typically in a
    code-page-437 (US-DOS), CP852 (DOS Eastern European), or
    CP1250 (Windows Eastern European) encoding rather than UTF-8.
    A naive `Path.read_text()` chokes on the high bytes used for
    accented characters in string literals and comments.

    Strategy: try UTF-8 first (the modern default). On a decode
    failure, fall back through the common DOS / Windows
    Eastern-European code pages, then Latin-1 (one-to-one, never
    fails) as the last resort. Used by both the entry-point parse
    path and the `uses`-clause unit ingestion.
    """
    raw = path.read_bytes()
    for enc in ("utf-8", "cp852", "cp1250", "cp437", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    # latin-1 above can't actually fail (every byte maps), so we
    # only get here when path.read_bytes itself failed -- but be
    # defensive and surface SOMETHING rather than swallow.
    return raw.decode("latin-1", errors="replace")


def _zero_loc() -> pa.Loc:
    return pa.Loc(file=Path("<unknown>"),
                  line=0, col=0, end_line=0, end_col=0)


def _diag(message: str, loc: pa.Loc) -> Diagnostic:
    from tpyc.parse import SourceLocation
    return Diagnostic(
        level=DiagnosticLevel.ERROR,
        message=message,
        loc=SourceLocation(line=loc.line, column=max(0, loc.col - 1),
                           file=str(loc.file)),
    )


def _warn(message: str, loc: pa.Loc) -> Diagnostic:
    from tpyc.parse import SourceLocation
    return Diagnostic(
        level=DiagnosticLevel.WARNING,
        message=message,
        loc=SourceLocation(line=loc.line, column=max(0, loc.col - 1),
                           file=str(loc.file)),
    )
