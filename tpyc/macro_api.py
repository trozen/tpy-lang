"""
TurboPython Macro API

Public API for macro modules. Macro modules import from this package to inspect
and modify class definitions during compilation.

Macro modules are normal .py files declaring ``__tpy__ = {"mod": "macro"}``.
They are executed via CPython during compilation (not compiled to C++).
"""

from __future__ import annotations

import functools
import importlib
import sys
import textwrap
from contextlib import contextmanager
from dataclasses import dataclass, field, fields
from typing import Any, Callable, Iterable, Iterator, Literal, NoReturn, Sequence, TYPE_CHECKING

from .parse.nodes import ParseError as _ParseError, unshare as _unshare, assignment as _assignment, is_parse_node as _is_parse_node
from .typesys import BYTES as _BYTES
from .typesys import (
    TpyType, NominalType, OwnType,
    OptionalType,
    TupleType, UnionType, make_set, make_dict, make_list, make_span, make_varargs,
    param_as_declared,
    FieldInfo as InternalFieldInfo,
    INT8, INT16, INT32, INT64, UINT8, UINT16, UINT32, UINT64,
    DefaultDecl,
    is_float_type,
    unwrap_final,
    ReadonlyType, SELF,
)
from .type_def_registry import is_str_type, is_str_view_type
from .symbol_binding import SymbolKind, lookup_imported
from .typesys import (
    VOID as _VOID, STR as _STR, STRVIEW as _STRVIEW, BOOL as _BOOL,
    FLOAT as _FLOAT, FLOAT32 as _FLOAT32, BIGINT as _BIGINT,
)
from .parse.parser import (FragmentParser as _FragmentParser,
                           check_fragment_walrus as _check_fragment_walrus,
                           split_source_lines as _split_source_lines)
from .parse import (
    TpyRecord, TpyFunction, TpyExpr, TpyStmt,
    TpyAssign, TpyFieldAccess, TpyName, TpyBinOp, TpyReturn,
    TpyMethodCall, TpyCall, TpyExprStmt,
    TpyIntLiteral, TpyFloatLiteral, TpyBoolLiteral, TpyStrLiteral,
    TpyNoneLiteral, TpyUnaryOp, TpyBytesLiteral,
    TpyVarDecl, TpyTupleUnpack, TpyIf, TpyWhile, TpyForEach,
    TpyRaise, TpyAssert, TpyExceptHandler, TpyTry,
    TpyMatch, TpyMatchCase, TpyLiteralPattern, TpyWildcardPattern,
    TpySubscript, TpyTupleLiteral, TpyArrayLiteral, TpyDictLiteral,
    TpyListComprehension, TpyComprehensionGenerator, TpyDictComprehension,
    TpySetComprehension, TpyIfExpr,
    TpyFString, TpyFStringValue,
    TpyPattern, TpyNamedExpr, TpyLambda,
)
from .diagnostics import linked_def_refusal as _linked_def_refusal
from .compilation_context import compiled_module as _compiled_module
from .module_names import declared_qname as _declared_qname
from .macro_state import (BUILDER_TMP as _BUILDER_TMP,
                          CURRENT as _ALLOC_CURRENT, MACRO_NAME as _MACRO_NAME,
                          MacroError, MacroMisuseError as _MacroMisuseError,
                          MacroNotSupportedYet,
                          NOW as _ALLOC_NOW)
from .parse.nodes import MacroBlock as _MacroBlock, lexical_fields as _lexical_fields, SynthName as _SynthName, LinkedDefHandedOver as _LinkedDefHandedOver, copy_referring as _copy_referring, fresh_copy as _fresh_copy, mark_given as _mark_given, locate_default as _locate_default, same_default as _same_default, set_homes as _set_homes, take_over as _take_over

# Public type aliases for macro module type annotations
Expr = TpyExpr
Stmt = TpyStmt
Function = TpyFunction
Type = TpyType
MatchCase = TpyMatchCase
ExceptHandler = TpyExceptHandler
Pattern = TpyPattern
ComprehensionGenerator = TpyComprehensionGenerator
# Statement / expression node aliases for body-walking @function_macro authors
# (macro modules may only import from tpyc.macro_api, so the node kinds they
# need to recognize while walking a function body are surfaced here).
Assign = TpyAssign
VarDecl = TpyVarDecl
TupleUnpack = TpyTupleUnpack
TupleLiteral = TpyTupleLiteral
Name = TpyName
StrLiteral = TpyStrLiteral
NoneLiteral = TpyNoneLiteral
BoolLiteral = TpyBoolLiteral

# Re-exports from the tpyc package so macro modules only need to import
# from tpyc.macro_api.
from . import __version__, VERSION_INFO

if TYPE_CHECKING:
    from collections.abc import Iterator
    from .sema.context import SemanticContext
    from .typesys import FunctionInfo, RecordInfo




# ---------------------------------------------------------------------------
# Handles: generated names and emitted helpers
# ---------------------------------------------------------------------------

class Binder:
    """A generated name (`ast.fresh_tmp`): put it in any name position (a
    binder, `ast.name(b)`, `names=` of a quote) and the compiler spells it
    so no binding of the module captures it or is captured by it. It is
    never text: a string operation on it is an error. A class macro's
    name is spelled at once (`final`), so it can also name a member."""
    __slots__ = ("hint", "_id", "final", "minter")
    _next = 0

    def __init__(self, hint: str, final: str | None = None,
                 minter: Any = None) -> None:
        Binder._next += 1
        self.hint = hint
        self._id = Binder._next
        # The class-macro spelling and the module allocator that made it
        # (unique in that module only).
        self.final = final
        self.minter = minter

    def __repr__(self) -> str:
        return f"Binder({self.hint!r}#{self._id})"

    def __str__(self) -> str:
        raise MacroError("a generated name (ast.fresh_tmp) used as text; put "
                         "it in a name position (ast.name, a binder, names= "
                         "of a quote)")

    __format__ = __add__ = __radd__ = __mod__ = \
        lambda self, *_a: Binder.__str__(self)

    def __deepcopy__(self, memo: dict) -> "Binder":
        return self


class Helper:
    """A helper function a call macro emitted (`emit_function`): call it
    with `ast.call(h, args)` or read it as a value with `ast.name(h)`."""
    __slots__ = ("name", "token", "inv", "labels")

    def __init__(self, name: str, token: str) -> None:
        self.name = name
        self.token = token
        # The emitting invocation, and each parameter handle's spelling in
        # the shared function (set by the expander).
        self.inv: object = None
        self.labels: dict = {}

    def __repr__(self) -> str:
        return f"Helper({self.name!r})"

    def __str__(self) -> str:
        raise MacroError("a helper handle used as text; call it with "
                         "ast.call(h, ...) or read it with ast.name(h)")

    __format__ = __add__ = __radd__ = __mod__ = \
        lambda self, *_a: Helper.__str__(self)

    def __deepcopy__(self, memo: dict) -> "Helper":
        return self


@dataclass(frozen=True)
class Origin:
    """Where a node of macro output came from, one record per node: the
    invocation `inv` (an object, unique across modules) whose argument
    syntax it was or which handed it out, and the binder occurrence that
    binds it (`bound`: for a read, the argument-internal lambda /
    comprehension node binding its name; for a walrus target, the lambda
    enclosing it; None: outside).
    `form` is "" (pasted), "caller" / "param" (a reference to the caller's
    module name / enclosing parameter, `target` its name, `captured` a
    rebinding found at the call), or "module" / "builtin" (`target` the
    module or builtin, `owner` the macro module that made it)."""
    inv: object
    bound: object = None
    form: str = ""
    target: str = ""
    owner: str = ""
    captured: str = ""

    def __deepcopy__(self, memo: dict) -> "Origin":
        # A clone of a binder and its reads keeps them paired: the read's
        # binder is the copied one when the same clone copied it.
        bound = memo.get(id(self.bound), self.bound)
        if bound is self.bound:
            return self
        return Origin(self.inv, bound, self.form, self.target, self.owner,
                      self.captured)


_HANDLES = (Binder, Helper)


def _member(name: "str | Binder") -> "str | Binder":
    """A member name: a class macro's generated name is spelled already
    (any other handle stays and is refused where it is installed)."""
    if isinstance(name, Binder) and name.final is not None:
        return name.final
    return name


def hand_over(loc: Any, output: Any,
              fields: Sequence[DefaultDecl | None] = ()) -> Any:
    """The program's own copy of `output`, handed over by the running macro
    (`take_over`). A def in it with a link only declarations make is refused
    at `loc`: a macro error, which a macro still running may catch and
    recover from."""
    try:
        return _take_over(output, loc, fields)
    except _LinkedDefHandedOver as e:
        raise MacroError(_linked_def_refusal(
            _MACRO_NAME.get(), e.written_name, e.link), loc) from None


class _Closed:
    """What a context becomes when its callback has returned: any use, a
    method kept from before included, is an error."""

    def _refuse(self, *_args: Any) -> NoReturn:
        kind, subject = object.__getattribute__(self, "__dict__")["_was"]
        raise _MacroMisuseError(
            f"macro '{_MACRO_NAME.get()}' uses the {kind} context of "
            f"'{subject}' after its callback returned; use the context "
            f"passed to this callback")

    def __getattribute__(self, name: str) -> Any:
        if name.startswith("__"):
            return object.__getattribute__(self, name)
        object.__getattribute__(self, "_refuse")()

    __setattr__ = __delattr__ = _refuse


@contextmanager
def handed(ctx: Any, macro: str, kind: str, subject: str) -> Iterator[None]:
    """`macro`'s callback is handed `ctx` meanwhile; after it, `ctx` is
    closed."""
    token = _MACRO_NAME.set(macro)
    try:
        yield
    finally:
        _MACRO_NAME.reset(token)
        ctx._was = (kind, subject)
        ctx.__class__ = _Closed


# ---------------------------------------------------------------------------
# Decorator for marking macro functions
# ---------------------------------------------------------------------------

def class_macro(fn: Callable) -> Callable:
    """Mark a function as a class macro.

    Class macros receive a ClassInfo and modify it (add methods, set flags).
    """
    fn._is_class_macro = True
    return fn


def call_macro(fn: Callable) -> Callable:
    """Mark a function as a call-site macro.

    Call macros receive a CallMacroContext + MacroArg per argument.
    They return a replacement TpyExpr that sema analyzes, or an `ast.block`
    whose statements run where the call stands.
    """
    fn._is_call_macro = True
    return fn


def resolver_macro(fn: Callable | None = None, *,
                  metadata: tuple[str, ...] = ()) -> Any:
    """Mark a function as a resolver macro:
    `def f(ctx: ResolverContext, *operands: ResolverArg, **kwargs: ResolverArg)`.

    At a call site the compiler strips the leading `metadata` positionals
    (literals) into `ctx.metadata`, types every other operand without a
    target (`ResolverArg.type`, None for an operand its slot types), and
    calls the resolver once; it answers `ctx.function(name)` (the calling
    module's binding of `name`, an import followed) or
    `ctx.method(name, receiver=i)` (operand `i`, counted after the
    metadata), and the call becomes that plain call over the written
    operands. A function that takes an argument by address is refused.
    Selection must be deterministic and free of side effects over the
    written operands and metadata: the compiler may run it again (a pending
    number or container operand is shown at the type it has so far, and the
    selection is re-run once it settles; a changed answer is an error).
    Under CPython the decorated name runs the same selection over
    stand-in types (the value's class name) and makes the call itself."""
    def decorate(f: Callable) -> Callable:
        @functools.wraps(f)
        def runtime(*ops: Any, **kw: Any) -> Any:
            meta = dict(zip(metadata, ops[:len(metadata)]))
            ops = ops[len(metadata):]
            rctx = _RuntimeResolverContext(meta)
            target = f(rctx, *[ResolverArg(o, _RuntimeType(o)) for o in ops],
                       **{k: ResolverArg(v, _RuntimeType(v)) for k, v in kw.items()})
            if isinstance(target, MethodTarget):
                recv = ops[target.receiver]
                rest = [o for j, o in enumerate(ops) if j != target.receiver]
                return getattr(recv, target.name)(*rest, **kw)
            g = sys._getframe(1).f_globals
            return g[target.name](*ops, **kw)

        runtime._is_resolver_macro = True
        runtime._resolver_fn = f
        runtime._resolver_metadata = tuple(metadata)
        return runtime
    return decorate(fn) if fn is not None else decorate


@dataclass(frozen=True)
class ResolverArg:
    """One operand of a resolver call: its node, after expansion and before
    analysis, and its target-independent type (None for a contextual operand
    -- a lambda, an empty literal, a call that infers its type from its
    slot)."""
    expr: Any
    type: Any


@dataclass(frozen=True)
class MethodTarget:
    name: str
    receiver: int


@dataclass(frozen=True)
class FunctionTarget:
    name: str


class _RuntimeType:
    """The CPython-run stand-in for TypeInfo: the value's class name."""

    def __init__(self, v: Any) -> None:
        self.name = type(v).__name__


class _ResolverAnswers:
    # Each reads its context, so a method kept from a closed one is refused.
    def function(self, name: str) -> FunctionTarget:
        self.metadata
        return FunctionTarget(name)

    def method(self, name: str, *, receiver: int) -> MethodTarget:
        self.metadata
        return MethodTarget(name, receiver)


class _RuntimeResolverContext(_ResolverAnswers):
    def __init__(self, metadata: dict) -> None:
        self.metadata = metadata
        self.module_data = None

    def error(self, msg: str, loc: Any = None) -> NoReturn:
        raise TypeError(msg)


class ResolverContext(_ResolverAnswers):
    """Context passed to a resolver macro at compile time."""

    def __init__(self, ctx: 'SemanticContext', loc: Any,
                 metadata: dict) -> None:
        self._ctx = ctx
        self._loc = loc
        self.metadata = metadata

    @property
    def module_data(self) -> Any:
        return self._ctx.macro_data

    def error(self, msg: str, loc: Any = None) -> NoReturn:
        from .diagnostics import SemanticError
        raise SemanticError(msg, loc or self._loc)


def function_macro(fn: Callable) -> Callable:
    """Mark a function as a function-level (body-rewriting) macro.

    A function macro decorates a TPy function/section. It runs at compile
    time with a FunctionMacroContext that exposes the decorated function's
    params, declared return type, and body, plus diagnostics, and mutates
    the body in place (annotate_local / replace_expr) before sema
    type-checks it.
    """
    fn._is_function_macro = True
    return fn


# ---------------------------------------------------------------------------
# Builder-trace macros (Phase 7)
# ---------------------------------------------------------------------------
# A @builder_macro class describes a state machine that the compiler walks
# while analyzing a function body. The compiler tracks the symbol bound by
# the constructor and dispatches subsequent method calls on it to the
# class's @builder_method / @builder_returns / @builder_terminal handlers.
# A terminal closes the trace by emitting synthesized declarations and
# rewriting the original call site.

def builder_macro(cls: type) -> type:
    """Mark a class as a builder-trace macro.

    The class's ``__init__(self, ctx: BuilderContext, args: MacroArgs)`` is
    invoked when the compiler sees a constructor call to it. Methods marked
    ``@builder_method`` / ``@builder_returns(child)`` / ``@builder_terminal``
    are dispatched on subsequent method calls of the bound symbol.
    """
    cls._is_builder_macro = True
    return cls


def builder_method(fn: Callable) -> Callable:
    """Mark a method as a void builder step that mutates state."""
    fn._is_builder_method = True
    return fn


def builder_returns(child_class: type) -> Callable[[Callable], Callable]:
    """Mark a method as returning a sub-builder.

    The decorated method's return value (a fresh ``child_class`` instance)
    becomes a new tracked symbol in the trace, allowing chained builder
    calls.

    The expander dispatches sub-builder method calls using the handlers
    declared on the *declared* ``child_class`` -- subclass dispatch is
    not supported. If a handler returns an instance of a subclass of
    ``child_class``, methods declared only on the subclass will not be
    found by the expander. Always declare the exact return type.

    The LHS name receiving the sub-builder must not already be a
    tracked builder symbol; reassignment is rejected.
    """
    def decorate(fn: Callable) -> Callable:
        fn._is_builder_returns = True
        fn._builder_child_class = child_class
        return fn
    return decorate


def builder_terminal(fn: Callable) -> Callable:
    """Mark a method as the trace terminator.

    A terminal handler:

    * Emits synthesized declarations through ``ctx.emit_record`` /
      ``ctx.emit_function``,
    * Rewrites the original call site via ``ctx.replace_call``,
    * Returns the ``TypeInfo`` for the call's result type (so the LHS in
      ``x = builder.terminal(...)`` is statically typed).
    """
    fn._is_builder_terminal = True
    return fn


# ---------------------------------------------------------------------------
# Macro module dependency declaration
# ---------------------------------------------------------------------------

# Set by macro_deps(), read by MacroRegistry.load_module().
_pending_macro_deps: dict[str, list[str] | None] | None = None
# True while the compiler executes a macro module (MacroRegistry.load_module).
_loading_for_compiler = False


def macro_deps(*args: str | tuple[str, ...]) -> None:
    """Declare modules that macro-generated code depends on.

    Called at module level in a macro module. The module name is bound
    in the macro namespace so macro expansions can use qualified calls
    (e.g. ``ast.method_call(ast.name("mod"), "func", args)``).
    Individual function names are NOT injected into user scope.

    Each argument is a module name string: ``"tplib.json.parser"``.
    The tuple form ``("module", "name1", ...)`` is accepted for backward
    compatibility but the name filter is ignored -- use qualified calls.

    Example::

        macro_deps("log_infra", "tpy.unsafe")

    Outside the compiler (a CPython run) it imports each module, so the
    modules initialize at the macro module's import there as they do in
    the compiled program.
    """
    global _pending_macro_deps
    if not _loading_for_compiler:
        for arg in args:
            importlib.import_module(arg if isinstance(arg, str) else arg[0])
        return
    if _pending_macro_deps is not None:
        raise MacroError("macro_deps() called twice in the same module")
    deps: dict[str, list[str] | None] = {}
    for arg in args:
        if isinstance(arg, str):
            deps[arg] = None
        else:
            module = arg[0]
            names = list(arg[1:])
            if module in deps and deps[module] is None:
                pass  # None (all exports) already set
            elif module in deps and deps[module] is not None:
                deps[module] = list(set(deps[module]) | set(names))
            else:
                deps[module] = names
    _pending_macro_deps = deps


# ---------------------------------------------------------------------------
# MacroFStringPart -- typed expression from a decomposed f-string
# ---------------------------------------------------------------------------

@dataclass
class MacroFStringPart:
    """One expression part of a decomposed f-string: the written AST
    expression, its format spec and conversion (if any), and whether it is
    static string storage. A call macro sees syntax only, so a part carries
    no type; a choice by type belongs in a `@resolver_macro`.
    """
    expr: TpyExpr
    format_spec: str | None = None
    conversion: int = -1  # FSTRING_CONV_NONE
    is_static_str: bool = False

    @property
    def is_string_literal(self) -> bool:
        """True if the expression is a string literal (static storage in C++)."""
        return isinstance(self.expr, TpyStrLiteral)


def _is_static_str(expr: TpyExpr, ctx: 'SemanticContext | None' = None) -> bool:
    """Check if an expression resolves to static string storage at compile time.

    Detects:
    * direct string literals,
    * ternary expressions whose branches are both static strings,
    * name references to module-level ``Final[str]`` constants, including
      those imported transitively from other modules (``from m import X``).
    """
    if isinstance(expr, TpyStrLiteral):
        return True
    if isinstance(expr, TpyIfExpr):
        return _is_static_str(expr.then_expr, ctx) and _is_static_str(expr.else_expr, ctx)
    if isinstance(expr, TpyName) and ctx is not None:
        return _name_is_final_str(expr.name, ctx)
    return False


def _name_is_final_str(name: str, ctx: 'SemanticContext') -> bool:
    """True when ``name`` refers to a module-level Final[str] constant."""
    # Local module declaration -- locally-declared bindings have
    # `defining_module is None`, so `lookup_imported` returns None and
    # we fall through to the import path below.
    if name in ctx.final_globals:
        local_type = ctx.global_scope.lookup(name)
        return local_type is not None and _is_str_like(local_type)
    # Imported from another module
    source = lookup_imported(ctx.module_attributes, name, SymbolKind.VARIABLE)
    if source is None:
        return False
    source_module, original_name = source
    module_info = ctx.registry.get_module(source_module)
    if module_info is None:
        return False
    var_info = module_info.variables.get(original_name)
    if var_info is None:
        return False
    return var_info.is_final and _is_str_like(var_info.type)


def _is_str_like(typ: TpyType) -> bool:
    """True for `str` / `StrView` / Final wrappers thereof."""
    inner = unwrap_final(typ)
    return is_str_type(inner) or is_str_view_type(inner)


# ---------------------------------------------------------------------------
# MacroArg -- argument wrapper for call-site macros
# ---------------------------------------------------------------------------

@dataclass
class MacroArg:
    """An argument as written: its AST expression, and for a builder macro
    the type of a literal or a type reference (`type=int`). A call macro's
    argument is a `SyntaxMacroArg`, which has no type."""
    expr: TpyExpr
    type: TypeInfo | None
    _fstring_parts: list[MacroFStringPart] | None = field(default=None, repr=False)
    _macro: str = field(default="", repr=False)
    # Where the argument stands in the call as written (positional ones
    # first, then keywords in the order written): the order CPython
    # evaluates them in.
    position: int = field(default=-1, repr=False)

    @property
    def is_fstring(self) -> bool:
        """True if this argument is an f-string literal (not a plain string).

        Note: as_fstring() also accepts plain string literals -- use it
        directly when plain strings should be treated as static f-strings.
        """
        return isinstance(self.expr, TpyFString)

    def as_fstring(self) -> tuple[str, list[MacroFStringPart]] | None:
        """Decompose an f-string argument into format template + typed parts.

        Returns (format_template, parts) where format_template has ``{}``
        placeholders (with optional format specs like ``{:.2f}``) and parts
        is a list of MacroFStringPart for each expression.

        Also accepts plain string literals (treated as a static format
        template with no expression parts) and a name of a module
        `Final[str]` (one static part).

        Returns None if this argument is not an f-string or string literal.
        """
        if isinstance(self.expr, TpyStrLiteral):
            fmt = self.expr.value.replace("{", "{{").replace("}", "}}")
            return fmt, []
        if isinstance(self.expr, TpyName) and self._fstring_parts:
            # A module `Final[str]` passed whole: one static part.
            return "{}", list(self._fstring_parts)
        if not isinstance(self.expr, TpyFString):
            return None
        assert self._fstring_parts is not None, \
            "f-string parts not pre-computed (internal error)"
        fmt_pieces: list[str] = []
        for part in self.expr.parts:
            if isinstance(part, str):
                fmt_pieces.append(part.replace("{", "{{").replace("}", "}}"))
            elif isinstance(part, TpyFStringValue):
                spec = part.format_spec
                if spec is not None:
                    fmt_pieces.append("{:" + spec + "}")
                else:
                    fmt_pieces.append("{}")
        return "".join(fmt_pieces), list(self._fstring_parts)


class SyntaxMacroArg(MacroArg):
    """A call macro's argument: the written syntax only. Reading its type
    is a located error; a choice by type belongs in a `@resolver_macro`,
    which sees the operands' types."""

    @property  # type: ignore[override]
    def type(self) -> TypeInfo | None:
        from .diagnostics import SemanticError
        raise SemanticError(
            f"macro '{self._macro}' reads an argument's type: call macros "
            f"see syntax only; choose by type in a @resolver_macro",
            self.expr.loc)

    @type.setter
    def type(self, _value: TypeInfo | None) -> None:
        # The dataclass initializer stores the field; a call macro's
        # argument keeps none.
        pass

    def __repr__(self) -> str:
        return f"SyntaxMacroArg(expr={self.expr!r})"


# ---------------------------------------------------------------------------
# _MacroContextBase -- shared diagnostics + type introspection
# ---------------------------------------------------------------------------

def _resolve_record_name(ctx: SemanticContext, name: str) -> "TypeInfo | None":
    """The NominalType must carry the record's stable qname so is_user_record
    / TypeDef lookups resolve and an emitted record's field identity matches
    sema-resolved references in a synthesized body.
    """
    rec = ctx.registry.get_record(name)
    if rec is None:
        return None
    return TypeInfo.from_tpy_type(
        NominalType(name, _module_qname=rec.qualified_name()))


class _MacroContextBase:
    """Shared surface for macro contexts: diagnostics anchored at the
    context's location, and registry-backed type introspection. Every
    macro kind that exposes these gets identical behavior."""

    def __init__(self, ctx: SemanticContext, loc: Any = None) -> None:
        self._ctx = ctx
        self._loc = loc

    def _receiver(self, type_info: TypeInfo) -> 'tuple[TpyType | None, Any]':
        """The type a query asks about and its RecordInfo, each or None. A
        generic named bare (`self_type`) is asked at its own parameters, the
        type `self` has inside it."""
        receiver = type_info._tpy_type
        if receiver is None:
            return None, None
        record_info = self._ctx.registry.get_record_for_type(receiver)
        if (record_info is not None and record_info.type_params
                and isinstance(receiver, NominalType)
                and not receiver.type_args):
            from .sema.registration import build_record_self_type
            receiver = build_record_self_type(
                record_info, record_info.qualified_name())
        return receiver, record_info

    def get_field_type(self, type_info: TypeInfo, name: str) -> TypeInfo | None:
        """The type of field `name` read on a class or built-in receiver, at
        the receiver's type arguments, or None. An inherited field counts;
        the nearest declaration answers."""
        receiver, record_info = self._receiver(type_info)
        if record_info is None:
            return None
        field = self._ctx.protocols.lookup_record_field(record_info, name)
        if field is None:
            return None
        ops = self._ctx.protocols.type_ops
        return TypeInfo.from_tpy_type(ops.field_type_at(
            field.type, ops.build_type_substitution(receiver)))

    def _method_versions(
        self, type_info: TypeInfo, name: str,
    ) -> 'tuple[Any, list[FunctionInfo], Callable[[FunctionInfo], FunctionInfo]]':
        """The queried type's RecordInfo, the versions of its method `name`
        as declared (an inherited method's too) and the binding of one at the
        receiver's type arguments."""
        receiver, record_info = self._receiver(type_info)
        versions = ([] if record_info is None else
                    self._ctx.registry.get_method_overloads_with_parents(
                        record_info, name))
        bind = self._ctx.protocols.type_ops.bind_inherited_method
        return record_info, versions, lambda version: bind(version, receiver)[1]

    def get_method_return_type(self, type_info: TypeInfo, name: str) -> TypeInfo | None:
        """The return type of method `name` (an inherited one counts) called
        on a class or built-in receiver, at the receiver's type arguments, or
        None. A method with several versions answers when every one a mutable
        receiver can run returns that type, else None: the name alone does
        not say which is called. The method's own type parameters stay
        parameters, possibly renamed (`U_1`)."""
        _, overloads, bind = self._method_versions(type_info, name)
        if not overloads:
            return None
        from .sema.list_elem import without_readonly_twins
        from .sema.overloads import filter_receiver_overloads
        first, *others = [
            TypeInfo.from_tpy_type(bind(version).return_type)
            for version in without_readonly_twins(
                filter_receiver_overloads(overloads, False))]
        if any(other.raw_type != first.raw_type for other in others):
            return None
        return first

    def lookup_method_signatures(
        self, type_info: TypeInfo, name: str,
    ) -> list[Signature] | None:
        """Every version of method `name` (an inherited one counts) on a class
        or built-in receiver, at the receiver's type arguments, or None when
        it has no such method or the receiver has no answer.

        Nothing is merged or left out: a readonly pair is two entries, the
        mutable one first when the compiler generated it, and `__init__` is
        listed like any method where one is declared or inherited. A property,
        field, class constant or nested class is not a method: None, also
        where it hides an inherited one. A version's own type parameters stay
        parameters, possibly renamed (`U_1`)."""
        record_info, versions, bind = self._method_versions(type_info, name)
        if not versions or any(v.is_property_getter or v.is_property_setter
                               for v in versions):
            return None
        registry = self._ctx.registry
        mro = (record_info, *registry.iter_ancestor_records(record_info))
        nearest = next(
            r for r in mro if name in registry.own_member_names(r)
            or registry.declares_nested_type(r, name))
        if nearest is not registry.method_owner(record_info, name):
            return None
        return [_signature(bind(version)) for version in versions]

    def get_iterable_element_type(self, type_info: TypeInfo) -> TypeInfo | None:
        """Get the element type of an iterable type, or None if not iterable.

        Handles built-in containers, user types with __iter__, and protocols.
        """
        receiver, _ = self._receiver(type_info)
        if receiver is None:
            return None
        from .sema.list_literals import IterableHelper
        helper = IterableHelper(self._ctx)
        elem = helper.get_iterable_element_type_or_none(receiver)
        if elem is not None:
            return TypeInfo.from_tpy_type(elem)
        return None

    def lookup_imported_name(self, name: str) -> TypeInfo | None:
        """Resolve a name visible in the current module (record or enum,
        module-local or imported under that local name/alias) to a
        TypeInfo, or None if the registry doesn't know it.

        Visibility matches what the module's own annotations see at this
        point of sema. Generic records resolve to the unparameterized
        nominal, so field lookups on them see unsubstituted type params.
        """
        enum_t = self._ctx.registry.get_enum(name)
        if enum_t is not None:
            return TypeInfo.from_tpy_type(enum_t)
        return _resolve_record_name(self._ctx, name)

    def lookup_function_signatures(self, name: str) -> list[Signature] | None:
        """Signatures -- one per overload -- of a free function visible in
        the current module (module-local or imported under that local
        name/alias), or None if `name` is not a known function.

        Each Signature carries the overload's ordered parameters
        (`SignatureParam`) and its return type, so a macro can type a value
        by the slot it flows into (params) or by the function it is returned
        from (return_type). The caller chooses the overload policy: a slot-typing
        macro takes the single-overload case (`len(sigs) == 1`); an
        overload-aware resolver (e.g. query matching) inspects them all.
        Visibility matches what the module's own call sites see at this
        point of sema.
        """
        overloads = self._ctx.registry.get_function(name)
        if overloads is None:
            # special_handling functions skip register_function_group, so the
            # registry won't see them by name; fall back to the imported-name
            # map the way this module's own call sites resolve them.
            src = self._ctx.imported_names.get(name)
            if src is not None:
                mod_info = self._ctx.registry.get_module(src[0])
                if mod_info is not None:
                    overloads = mod_info.functions.get(src[1])
        if not overloads:
            return None
        return [_signature(fi) for fi in overloads]

    def qualified_name(self, type_info: TypeInfo) -> str:
        """Module-qualified type name (e.g. 'log_infra.LogHandle').

        For builtin/module types, uses the type's own qualified name.
        For user records, searches the registry modules.
        Falls back to the short name if the module is unknown.
        """
        tpy_type = type_info._tpy_type
        if isinstance(tpy_type, NominalType):
            qn = tpy_type.qualified_name()
            if qn is not None:
                return qn
            # Search registry modules for user-defined records
            for mod_name, mod_info in self._ctx.registry.modules.items():
                if type_info.name in mod_info.records:
                    return f"{mod_name}.{type_info.name}"
        return type_info.name

    def warning(self, msg: str, loc: Any = None) -> None:
        """Emit a compiler warning."""
        self._ctx.warning_from_loc(msg, loc or self._loc)

    def error(self, msg: str, loc: Any = None) -> NoReturn:
        """Raise a compile error."""
        from .diagnostics import SemanticError
        raise SemanticError(msg, loc or self._loc)


# ---------------------------------------------------------------------------
# CallMacroContext -- context for call-site macros
# ---------------------------------------------------------------------------

class CallMacroContext(_MacroContextBase):
    """Context passed to call-site macros for type introspection and diagnostics."""

    def __init__(self, ctx: SemanticContext, loc: Any = None,
                 func: TpyFunction | None = None,
                 record: TpyRecord | None = None,
                 caller_scopes: Any = None) -> None:
        super().__init__(ctx, loc)
        self._func = func
        self._record = record
        self._caller_scopes = caller_scopes or []
        self._views: list[FieldInfo] = []
        # Set by the expander: the invocation this context serves (the
        # anchor of every caller / parameter reference it hands out), its
        # module / builtin forms, its helper emitter, and whether it
        # expands in a constant initializer or inside another macro's
        # expansion.
        self._inv: object = None
        self._forms: Any = None
        self._emitter: Callable | None = None
        self._constant = False
        self._composed = False
        # Set by the expander: the call's arguments in the order written,
        # and the macro's parameter each goes to.
        self._args: list[MacroArg] = []
        self._arg_names: list[str] = []
        # What `bind` gave, by the argument's position in `_args`, with the
        # type it was asked at.
        self._bound: dict[int, tuple[Binder, TpyType | None]] = {}
        # Those of them `in_place` was asked for.
        self._in_place: set[int] = set()

    def emit_function(self, name: str, params: list[tuple[Any, TpyType]],
                      return_type: TpyType, body: list[TpyStmt]) -> Helper:
        """Emit a module-private helper function once per module and
        definition; returns its handle (`ast.call(h, args)`)."""
        if self._emitter is None:
            self.error("a call macro cannot emit a function here")
        # A TypeInfo (`TypeInfo.from_tpy_type`, a builder's argument type)
        # stands for its type.
        params = [(p, t.raw_type if isinstance(t, TypeInfo) else t)
                  for p, t in params]
        if isinstance(return_type, TypeInfo):
            return_type = return_type.raw_type
        return self._emitter(name, params, return_type, body, self._loc)

    def module(self, name: str | None = None) -> TpyExpr:
        """The macro's own module (None), or a module its `macro_deps`
        declares: a root for `ast.method_call` / `ast.field_access`."""
        return self._forms.module_form(name, self._loc)

    def bind(self, arg: MacroArg, type: TpyType | None = None) -> TpyExpr:
        """The value of an argument of this call, as a function's parameter
        has it. The argument runs once, before the statements of the
        `ast.block` the macro returns, and the bound arguments run in the
        order the caller wrote them, whatever the order of the `bind` calls;
        one bound and not used runs too. The expression this gives may be put
        in any number of places. It cannot be assigned to: copy it to a
        generated name (`ast.fresh_tmp`) first. With `type` the argument has
        to fit it, as at a parameter of that type, and gets a variable even
        where it is a constant, but for a string literal at `str`. `arg.expr` is the argument
        as written instead, which runs where, and as often as, the macro puts
        it."""
        at = next((i for i, a in enumerate(self._args) if a is arg), None)
        if at is None:
            raise MacroError(f"macro '{_MACRO_NAME.get()}': ctx.bind takes an "
                             f"argument of the call")
        if at not in self._bound:
            self._bound[at] = Binder(self._arg_names[at]), type
        binder, asked = self._bound[at]
        if asked != type:
            raise MacroError(f"macro '{_MACRO_NAME.get()}': ctx.bind takes an "
                             f"argument at two types")
        return TpyName(binder)

    def in_place(self, arg: MacroArg, type: TpyType | None = None) -> TpyExpr:
        """`bind`, for an argument the block reads exactly once on every path
        through it: written there, with no variable, where that reading gives
        the same value (a local that nothing assigns in between; any argument
        where the block starts with the read, as the first operand of a call
        of a function that is no macro, and the others only hold a value, none
        bound with a type). A read that is an argument of another macro has a
        variable.
        With `type` only a string literal at `str` is; anything else is
        converted, or checked, in a variable."""
        value = self.bind(arg, type)
        self._in_place.add(next(i for i, a in enumerate(self._args) if a is arg))
        return value

    def builtin(self, name: str) -> TpyExpr:
        """The builtin `name`, whatever the caller binds."""
        return self._forms.builtin_form(name, self._loc)

    def caller_ref(self, name: str) -> TpyExpr:
        """A reference to `name` as the caller's MODULE binds it (a caller
        global or import, or a builtin). A binding between the call's module
        scope and the place the expansion puts it that rebinds the name, or
        a name the caller's module does not bind, is a located error."""
        if self._composed:
            # Called from another macro's expansion: that macro's fallback
            # calls this one from its own module, where the frame fallback
            # reads the macro module's globals, not the caller's.
            raise MacroError(
                f"macro '{_MACRO_NAME.get()}': ctx.caller_ref({name!r}) in a "
                f"macro another macro's expansion calls is not supported; "
                f"the outer macro passes the value as an argument")
        if self._constant:
            # A constant initializer (module `Final`, class body) is
            # resolved where neither the call's scopes nor CPython's frame
            # fallback say the same thing (a class attribute shadows there).
            raise MacroError(
                f"macro '{_MACRO_NAME.get()}': ctx.caller_ref({name!r}) in a "
                f"constant initializer or class body is not supported; pass "
                f"the value as an argument")
        ref = TpyName(name, loc=self._loc)
        ref._tpyc_origin = Origin(self._inv, None, "caller", name)
        _mark_given(ref)
        return ref

    def _caller_ref_param(self, name: str) -> TpyExpr:
        """A reference to parameter `name` of the innermost enclosing
        definition. A binder between that definition and the place the
        expansion puts it rebinding the name makes the reference an error."""
        ref = TpyName(name, loc=self._loc)
        scopes = list(self._caller_scopes)
        inner = max((i for i, s in enumerate(scopes) if s.kind == "def"),
                    default=-1)
        captured = ""
        if self._composed:
            captured = (f"macro '{_MACRO_NAME.get()}' refers to parameter "
                        f"'{name}' from a macro another macro's expansion "
                        f"calls; the outer macro passes it as an argument")
        elif any(s.kind in ("lambda", "comp") for s in scopes[inner + 1:]):
            # CPython's frame there is the lambda's / comprehension's, so no
            # fallback reads the def's parameter the way the expansion does
            # (and only those scopes lie between a def and its call).
            captured = (f"macro '{_MACRO_NAME.get()}' refers to parameter "
                        f"'{name}' of the enclosing definition from inside "
                        f"a lambda, comprehension or generator expression")
        ref._tpyc_origin = Origin(self._inv, None, "param", name,
                                  captured=captured)
        _mark_given(ref)
        return ref

    @property
    def module_data(self) -> Any:
        """Opaque module-scoped payload the frontend plugin attached via
        `FrontendModule.macro_data` (None for parser-produced modules).
        Lets a macro-hosting plugin hand per-module data (lookup tables,
        resolver state) to its own `@call_macro` -- e.g. a catalog the macro
        ranks call candidates against -- without smuggling non-`Expr` objects
        through the call. Mirrors `FunctionMacroContext.module_data`."""
        return self._ctx.macro_data

    @property
    def expected_type(self) -> NoReturn:
        """Not available: a call macro expands before analysis."""
        self._no_expected("expected_type")

    @property
    def expected_slot(self) -> NoReturn:
        """Not available: a call macro expands before analysis."""
        self._no_expected("expected_slot")

    def _no_expected(self, what: str) -> NoReturn:
        self.error(
            f"macro '{_MACRO_NAME.get()}' reads ctx.{what}: call macros "
            f"expand before analysis and cannot see types; choose by type "
            f"in a @resolver_macro")

    def get_record_fields(self, name: str) -> list[FieldInfo] | None:
        """Get all fields (parent + own) for a macro record, or None.

        Only returns fields for records that called set_match_args().
        """
        record_info = self._ctx.registry.get_record(name)
        if record_info is None or record_info.match_args is None:
            return None
        return FieldInfo.all_of(record_info, self._views, (name, False),
                                self._ctx)

    @property
    def in_method(self) -> bool:
        """True if the call site is inside a method body (self is available)."""
        return (self._record is not None and isinstance(self._func, TpyFunction)
                and self._func.is_method)

    @property
    def self_type(self) -> TypeInfo | None:
        """The current class as TypeInfo, or None if not in a method."""
        if not self.in_method:
            return None
        resolved = _resolve_record_name(self._ctx, self._record.name)
        return resolved or TypeInfo.from_tpy_type(NominalType(self._record.name))

    @property
    def first_param(self) -> tuple[TpyExpr, TypeInfo | None] | None:
        """First parameter of the enclosing definition (self for methods),
        or None: a caller reference to it and its declared type."""
        func = self._func
        if not isinstance(func, TpyFunction):
            return None
        if func.is_classmethod:
            return (self._caller_ref_param("cls"), None)
        if func.is_method and not func.is_staticmethod:
            if self.self_type is None:
                return None
            return (self._caller_ref_param("self"), self.self_type)
        kw_start = func.keyword_only_start
        if func.vararg_name and isinstance(func.vararg_type, TpyType) and (
                kw_start == 0 or (kw_start is None and not func.params)):
            # A leading `*args` is the first declared parameter.
            pack = param_as_declared(make_varargs(func.vararg_type),
                                     func.declares_whole_readonly)
            return (self._caller_ref_param(func.vararg_name),
                    TypeInfo.from_tpy_type(pack))
        if not func.params:
            return None
        name, tpy_type = func.params[0]
        return (self._caller_ref_param(name),
                TypeInfo.from_tpy_type(param_as_declared(
                    tpy_type, func.declares_whole_readonly))
                if isinstance(tpy_type, TpyType) else None)

    def self_field(self, name: str) -> TpyExpr:
        """Return AST for ``self.<name>``. Only valid when in_method is True."""
        if not self.in_method:
            self.error("self_field() called outside a method context")
        return TpyFieldAccess(obj=self._caller_ref_param("self"), field=name)


# ---------------------------------------------------------------------------
# FunctionMacroContext -- context for function-level (body) macros
# ---------------------------------------------------------------------------

def _replace_node_in(node: Any, old: TpyExpr, new: TpyExpr) -> bool:
    """Replace `old` with `new` by object identity anywhere under `node`.

    Reflection over dataclass fields: recurses into TpyExpr / TpyStmt children
    and into list / dict / tuple containers thereof (the AST is a tree
    pre-sema, so no cycles). Mutates in place; returns True if any replacement
    happened. Dict coverage matters for call ``kwargs`` (`dict[str, TpyExpr]`);
    tuples are immutable, so a tuple field holding `old` is rebuilt + reset.
    """
    replaced = False
    for f in fields(node):
        val = getattr(node, f.name)
        if val is old:
            setattr(node, f.name, new)
            replaced = True
        elif isinstance(val, (TpyExpr, TpyStmt)):
            replaced |= _replace_node_in(val, old, new)
        elif isinstance(val, list):
            for i, elem in enumerate(val):
                if elem is old:
                    val[i] = new
                    replaced = True
                elif isinstance(elem, (TpyExpr, TpyStmt)):
                    replaced |= _replace_node_in(elem, old, new)
        elif isinstance(val, dict):
            for k, elem in val.items():
                if elem is old:
                    val[k] = new
                    replaced = True
                elif isinstance(elem, (TpyExpr, TpyStmt)):
                    replaced |= _replace_node_in(elem, old, new)
        elif isinstance(val, tuple) and val:
            new_elems = list(val)
            rebuilt = False
            for i, elem in enumerate(val):
                if elem is old:
                    new_elems[i] = new
                    rebuilt = True
                elif isinstance(elem, (TpyExpr, TpyStmt)):
                    replaced |= _replace_node_in(elem, old, new)
            if rebuilt:
                setattr(node, f.name, tuple(new_elems))
                replaced = True
    return replaced


def _replace_in_body(stmts: list, old: TpyExpr, new: TpyExpr) -> bool:
    """Replace `old` with `new` across a statement list (and nested nodes)."""
    replaced = False
    for i, stmt in enumerate(stmts):
        if stmt is old:
            stmts[i] = new
            replaced = True
        elif _replace_node_in(stmt, old, new):
            replaced = True
    return replaced


class FunctionMacroContext(_MacroContextBase):
    """Context passed to a @function_macro for the decorated function.

    Read-only introspection of the function's signature and body (including
    registry-backed type introspection from _MacroContextBase, e.g.
    get_field_type for record params), plus in-place mutation
    (annotate_local, replace_expr) and diagnostics.

    The decorated function may be a record method; `record` is then the
    enclosing TpyRecord (passed by the expansion step, `expand_bodies` --
    there is no live record context at that point, unlike call macros).
    """

    def __init__(self, ctx: SemanticContext, func: TpyFunction,
                 module_qname: str, loc: Any = None,
                 module_data: Any = None,
                 record: TpyRecord | None = None) -> None:
        super().__init__(
            ctx, loc if loc is not None else getattr(func, "loc", None))
        self._func = func
        self._module_qname = module_qname
        self._module_data = module_data
        self._record = record

    @property
    def function_name(self) -> str:
        """Name of the decorated function."""
        return self._func.name

    @property
    def is_method(self) -> bool:
        """True when the decorated function is a record method, including a
        `@staticmethod` -- `self` is available only for non-static methods
        (`self_type` returns None for a staticmethod). Mirrors
        `CallMacroContext.in_method`."""
        return self._record is not None and self._func.is_method

    @property
    def self_type(self) -> TypeInfo | None:
        """The enclosing record as TypeInfo when the decorated function is a
        non-static method, else None. Mirrors `CallMacroContext.self_type`."""
        if not self.is_method or self._func.is_staticmethod:
            return None
        # Prefer the registry-resolved form (qname-carrying NominalType);
        # fall back to a bare NominalType when the record is not (yet)
        # registered -- also the no-SemanticContext unit-test path.
        resolved = (_resolve_record_name(self._ctx, self._record.name)
                    if self._ctx is not None else None)
        if resolved is not None:
            return resolved
        return TypeInfo.from_tpy_type(NominalType(self._record.name))

    @property
    def module_qname(self) -> str:
        """Qualified name of the enclosing module."""
        return self._module_qname

    @property
    def module_data(self) -> Any:
        """Opaque module-scoped payload the frontend plugin attached via
        `FrontendModule.macro_data` (None for parser-produced modules).
        How a macro-hosting plugin hands per-module data (lookup tables,
        resolver state) to its own `@function_macro` without smuggling
        non-`Expr` objects through decorator kwargs."""
        return self._module_data

    @property
    def params(self) -> list[tuple[str, TypeInfo | None]]:
        """Ordered (name, type) for each parameter; type is None if absent."""
        out: list[tuple[str, TypeInfo | None]] = []
        for name, tpy_type in self._func.params:
            ti = TypeInfo.from_tpy_type(tpy_type) if tpy_type is not None else None
            out.append((name, ti))
        return out

    @property
    def return_type(self) -> TypeInfo | None:
        """Declared return type, or None."""
        rt = self._func.return_type
        return TypeInfo.from_tpy_type(rt) if rt is not None else None

    @property
    def body(self) -> list[TpyStmt]:
        """The function body statements (walkable in source order)."""
        return self._func.body

    def resolve_type(self, name: str) -> TypeInfo | None:
        """Resolve a primitive/builtin type name (e.g. "bool", "int32",
        "float64") to a TypeInfo, or None if `name` is not a known builtin.

        Lets a macro mint a type to hand to annotate_local without borrowing
        one off a param/return. For user types (enums/records), use
        lookup_imported_name instead.
        """
        from .modules.type_resolution import _resolve_concrete_type_name
        self._func  # a method kept from a closed context is refused
        if name == "None":  # void is not a mintable local type
            return None
        # float64 is TPy `float`; the shared resolver doesn't list the alias.
        if name == "float64":
            return TypeInfo.from_tpy_type(_FLOAT)
        t = _resolve_concrete_type_name(name)
        return TypeInfo.from_tpy_type(t) if t is not None else None

    def annotate_local(self, name: str, type_info: TypeInfo | None) -> None:
        """Give a local a declared type at its introducing statement so sema
        type-checks the body with that type.

        TPy models ``name = <rhs>`` as an (untyped) ``TpyVarDecl``; this sets
        its declared type, and the typed declaration declares the local even
        when ``ast.assign`` built it. An ``Assign(Name, v)`` the macro built
        itself is rewritten to a ``TpyVarDecl``. Errors if `name` has no introducing
        statement, or already carries a declared type.
        """
        tpy_type = type_info._tpy_type if type_info is not None else None
        if tpy_type is None:
            self.error(f"annotate_local({name!r}): type has no underlying type")
        if not self._annotate_in(self._func.body or [], name, tpy_type):
            self.error(
                f"annotate_local: no introducing statement for local {name!r}")

    def _annotate_in(self, stmts: list, name: str, tpy_type: TpyType) -> bool:
        for i, stmt in enumerate(stmts):
            if isinstance(stmt, TpyVarDecl) and stmt.name == name:
                if stmt.type is not None:
                    self.error(
                        f"annotate_local: local {name!r} already has a "
                        f"declared type")
                stmt.type = tpy_type
                # A typed declaration declares the local.
                stmt.rebinds_existing = False
                return True
            if (isinstance(stmt, TpyAssign)
                    and isinstance(stmt.target, TpyName)
                    and stmt.target.name == name):
                stmts[i] = TpyVarDecl(
                    name=name, type=tpy_type, init=stmt.value, loc=stmt.loc)
                return True
            if (isinstance(stmt, TpyTupleUnpack)
                    and stmt.literal_elements() is not None
                    and name in stmt.targets):
                # Lowered after the macros run: the type lands on the
                # target's own binding then.
                if name in stmt.declared_types:
                    self.error(
                        f"annotate_local: local {name!r} already has a "
                        f"declared type")
                stmt.declared_types[name] = tpy_type
                return True
            for body in stmt.sub_bodies():
                if self._annotate_in(body, name, tpy_type):
                    return True
        return False

    def replace_expr(self, old: TpyExpr, new: TpyExpr) -> None:
        """Replace expression node `old` (matched by identity) with `new`
        anywhere in the function body. Errors if `old` is not present."""
        if not _replace_in_body(self._func.body or [], old, new):
            self.error("replace_expr: node not found in function body")


# ---------------------------------------------------------------------------
# MacroArgs -- positional + keyword args delivered to builder handlers
# ---------------------------------------------------------------------------

@dataclass
class MacroArgs:
    """Positional and keyword arguments passed to a builder handler.

    Each value is a ``MacroArg`` (raw expression + resolved type).
    Use the ``BuilderContext`` extractors (``positional_str``,
    ``kwarg_int``, ...) to pull macro-time values out of these.
    """
    positional: list[MacroArg] = field(default_factory=list)
    kwargs: dict[str, MacroArg] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# BuilderContext -- API surface for @builder_macro handlers
# ---------------------------------------------------------------------------

# Sentinel: distinguishes "kwarg absent, use default" from "kwarg
# explicitly set to None". Macro authors never see this -- it stays
# inside the BuilderContext extractors.
_UNSET = object()


class BuilderContext:
    """Context passed to @builder_macro handlers.

    Provides:

    * **Diagnostics**: ``warning(msg, loc=None)`` / ``error(msg, loc=None)``.
    * **Macro-time literal evaluators**: ``eval_literal_or_final(expr)`` and
      ``eval_sequence_of_literal_or_final(expr)`` -- the primitives over
      which all kwarg extractors are built.
    * **Typed extractors**: ``positional_str(args, i)``, ``kwarg_str``,
      ``kwarg_int``, ``kwarg_bool``, ``kwarg_str_or_int``, ``kwarg_type``,
      ``kwarg_list_literal``, ``kwarg_macroarg``.
    * **Code emission**: ``fresh_module_name(hint)``, ``emit_record``,
      ``emit_function``, ``replace_call``.

    Construction is internal -- the BuilderTraceExpander wires up
    ``_expander``, ``_ctx``, ``_call_loc``, and ``_function_being_traced``.

    The code-emission methods are intentionally macro-kind-agnostic --
    they only depend on the module, the registrar, and the per-module
    fresh-name counter on SemanticContext. When a class-macro or
    call-macro consumer needs to emit sibling records or top-level
    helper functions, lift these methods into a shared ``ModuleEmitter``
    helper that ``ClassInfo`` and ``CallMacroContext`` can hold a
    reference to. Tracked as "Top-level companion records / functions"
    in docs/MACRO_DESIGN.md's Macro System Future Work table.
    """

    def __init__(
        self, expander: Any, ctx: 'SemanticContext',
        call_loc: Any, function_being_traced: str,
    ) -> None:
        self._expander = expander
        self._ctx = ctx
        self._call_loc = call_loc
        self._function_being_traced = function_being_traced

    # -- Diagnostics --

    @property
    def call_loc(self) -> Any:
        """Source location of the call currently being expanded."""
        return self._call_loc

    @property
    def function_being_traced(self) -> str:
        """Name of the enclosing function whose body is being traced."""
        return self._function_being_traced

    def warning(self, msg: str, loc: Any = None) -> None:
        """Emit a compiler warning at the current call site (or `loc`)."""
        self._ctx.warning_from_loc(msg, loc or self._call_loc)

    def error(self, msg: str, loc: Any = None) -> NoReturn:
        """Raise a compile error at the current call site (or `loc`)."""
        from .diagnostics import SemanticError
        raise SemanticError(msg, loc or self._call_loc)

    # -- Macro-time literal evaluators (the primitives) --

    def eval_literal_or_final(self, expr: TpyExpr) -> object:
        """Evaluate an expression to a Python value at macro time.

        Accepts int/str/float/bool/None literals, unary minus on
        numeric literals, and tuple/list literals whose elements are
        themselves ``eval_literal_or_final``-compatible (returns a
        Python ``list`` in that case -- nested lists work the same
        way). The name is forward-looking: ``Final[...]`` constant
        references will resolve here once the lookup-by-name path is
        wired (today the resolver returns _UNSET for any name, so
        only literals work). Raises ``MacroError`` if the expression
        is not statically knowable.
        """
        return _eval_literal_or_final(expr, self._ctx, self._call_loc)

    def eval_sequence_of_literal_or_final(self, expr: TpyExpr) -> list[object]:
        """Evaluate a tuple/list literal whose elements are all
        ``eval_literal_or_final``-compatible.
        """
        if isinstance(expr, (TpyTupleLiteral, TpyArrayLiteral)):
            return [self.eval_literal_or_final(e) for e in expr.elements]
        raise MacroError(
            f"expected a tuple or list literal, got {type(expr).__name__}",
            loc=self._call_loc,
        )

    # -- Typed positional extractors --

    def positional_strs(self, args: MacroArgs) -> list[str]:
        """Extract every positional arg as a string literal value.

        Errors if any positional is not a string literal.
        """
        out: list[str] = []
        for i, ma in enumerate(args.positional):
            v = self.eval_literal_or_final(ma.expr)
            if not isinstance(v, str):
                raise MacroError(
                    f"positional argument #{i} must be a string, got {type(v).__name__}",
                    loc=getattr(ma.expr, "loc", None) or self._call_loc,
                )
            out.append(v)
        return out

    def positional_str(self, args: MacroArgs, i: int) -> str:
        if i >= len(args.positional):
            raise MacroError(
                f"missing positional argument #{i}", loc=self._call_loc)
        ma = args.positional[i]
        v = self.eval_literal_or_final(ma.expr)
        if not isinstance(v, str):
            raise MacroError(
                f"positional argument #{i} must be a string, got {type(v).__name__}",
                loc=getattr(ma.expr, "loc", None) or self._call_loc,
            )
        return v

    # -- Typed kwarg extractors --

    def _get_kwarg(self, args: MacroArgs, name: str) -> MacroArg | None:
        return args.kwargs.get(name)

    def kwarg_str(
        self, args: MacroArgs, name: str, default: Any = _UNSET,
    ) -> str | None:
        ma = self._get_kwarg(args, name)
        if ma is None:
            return None if default is _UNSET else default
        v = self.eval_literal_or_final(ma.expr)
        if v is None:
            return None
        if not isinstance(v, str):
            raise MacroError(
                f"keyword argument '{name}' must be a string, got {type(v).__name__}",
                loc=getattr(ma.expr, "loc", None) or self._call_loc,
            )
        return v

    def kwarg_int(
        self, args: MacroArgs, name: str, default: Any = _UNSET,
    ) -> int | None:
        ma = self._get_kwarg(args, name)
        if ma is None:
            return None if default is _UNSET else default
        v = self.eval_literal_or_final(ma.expr)
        if v is None:
            return None
        if not isinstance(v, int) or isinstance(v, bool):
            raise MacroError(
                f"keyword argument '{name}' must be an int, got {type(v).__name__}",
                loc=getattr(ma.expr, "loc", None) or self._call_loc,
            )
        return v

    def kwarg_bool(
        self, args: MacroArgs, name: str, default: bool = False,
    ) -> bool:
        ma = self._get_kwarg(args, name)
        if ma is None:
            return default
        v = self.eval_literal_or_final(ma.expr)
        if not isinstance(v, bool):
            raise MacroError(
                f"keyword argument '{name}' must be a bool, got {type(v).__name__}",
                loc=getattr(ma.expr, "loc", None) or self._call_loc,
            )
        return v

    def kwarg_str_or_int(
        self, args: MacroArgs, name: str, default: Any = _UNSET,
    ) -> Any:
        ma = self._get_kwarg(args, name)
        if ma is None:
            return None if default is _UNSET else default
        v = self.eval_literal_or_final(ma.expr)
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, (str, int)):
            raise MacroError(
                f"keyword argument '{name}' must be a string or int, got {type(v).__name__}",
                loc=getattr(ma.expr, "loc", None) or self._call_loc,
            )
        return v

    def kwarg_type(
        self, args: MacroArgs, name: str, default: Any = _UNSET,
    ) -> TypeInfo | None:
        """Extract a kwarg whose value is a type reference (e.g. ``type=int``)."""
        ma = self._get_kwarg(args, name)
        if ma is None:
            return None if default is _UNSET else default
        return ma.type

    def kwarg_list_literal(
        self, args: MacroArgs, name: str, default: Any = _UNSET,
    ) -> list[MacroArg] | None:
        """Extract a kwarg that must be a tuple or list literal.

        Returns the element ``MacroArg``s wrapped in MacroArg form so the
        caller can inspect each element's type and expression.
        """
        ma = self._get_kwarg(args, name)
        if ma is None:
            return None if default is _UNSET else default
        if not isinstance(ma.expr, (TpyTupleLiteral, TpyArrayLiteral)):
            raise MacroError(
                f"keyword argument '{name}' must be a tuple or list literal",
                loc=getattr(ma.expr, "loc", None) or self._call_loc,
            )
        # Wrap each element with an unknown type -- callers that need
        # concrete element types should use eval_sequence_of_literal_or_final
        # or apply their own per-element extractors.
        return [MacroArg(expr=e, type=TypeInfo("?", _tpy_type=None))
                for e in ma.expr.elements]

    def kwarg_macroarg(
        self, args: MacroArgs, name: str, default: Any = _UNSET,
    ) -> MacroArg | None:
        """Return the raw MacroArg for a kwarg, or ``default`` if absent."""
        ma = self._get_kwarg(args, name)
        if ma is None:
            return None if default is _UNSET else default
        return ma

    # -- Type introspection --

    def get_static_method_return_type(
        self, type_info: TypeInfo, name: str,
    ) -> "TypeInfo | None":
        """Return type of a ``@staticmethod`` named ``name`` on ``type_info``,
        or ``None`` when the method is absent or non-static.

        One call answers "is this type usable as a structurally-typed
        factory" -- macros use it to detect protocol-like hooks (e.g.
        argparse's ``ArgType`` ``from_arg`` factory) without needing
        the type to inherit from a formal Protocol.

        Looked up by name -- builder-trace passes user-defined types
        with ``_tpy_type=None`` (full type-name resolution in builder
        contexts is still pending), so ``type_info.name`` is the only
        reliable handle.
        """
        record_info = self._ctx.registry.get_record(type_info.name)
        if record_info is None:
            return None
        overloads = self._ctx.registry.get_method_overloads_with_parents(
            record_info, name)
        if not overloads or not overloads[0].is_staticmethod:
            return None
        return TypeInfo.from_tpy_type(overloads[0].return_type)

    def resolve_type_info(self, type_info: TypeInfo) -> TypeInfo:
        """Materialize a builder-trace user-type placeholder into a
        qname-bearing ``TypeInfo``, or return the input unchanged.

        Builder-trace receives user-defined ``type=`` references with
        ``_tpy_type=None`` (full type-name resolution at the builder
        layer is still pending). Macros that emit field types or
        record fields backed by such a placeholder need the resolved,
        qname-bearing ``NominalType`` so identity matches between the
        emitted-record's field and sema-resolved references in the
        synthesized function body. Built-in types that already carry a
        ``_tpy_type`` are returned unchanged.
        """
        if type_info._tpy_type is not None:
            return type_info
        resolved = _resolve_record_name(self._ctx, type_info.name)
        return resolved if resolved is not None else type_info

    # -- Code emission --

    def fresh_module_name(self, hint: str) -> str:
        """Synthesize a unique module-private name for a generated record
        or function. Names start with an underscore so they aren't exported.
        """
        return self._expander.fresh_module_name(hint)

    def emit_record(
        self, name: str, fields: list[tuple[str, TpyType]],
        methods: list[Function] | None = None,
    ) -> TypeInfo:
        """Synthesize and register a record type.

        ``fields`` is a list of ``(name, type)`` pairs. Returns the
        ``TypeInfo`` for the new type so handlers can use it as the return
        type of an emitted function.
        """
        return self._expander.emit_record(name, fields, methods or [],
                                          loc=self._call_loc)

    def emit_function(
        self, name: str, params: list[tuple[str, TpyType]],
        return_type: TpyType, body: list[Stmt],
    ) -> str:
        """Synthesize and register a free function. Returns its module-
        private name (which is also what ``replace_call`` expects).
        """
        return self._expander.emit_function(name, params, return_type, body,
                                            loc=self._call_loc)

    def replace_call(self, fn_name: str, args: MacroArgs) -> None:
        """Rewrite the trace's terminal call site to ``fn_name(<args>)``.

        Positional and keyword args from ``args`` are passed through
        unchanged.
        """
        self._expander.replace_call(fn_name, args, loc=self._call_loc)


def _eval_literal_or_final(
    expr: TpyExpr, ctx: 'SemanticContext', loc: Any,
) -> object:
    """Implementation of BuilderContext.eval_literal_or_final."""
    if isinstance(expr, TpyBoolLiteral):
        return expr.value
    if isinstance(expr, TpyIntLiteral):
        return expr.value
    if isinstance(expr, TpyFloatLiteral):
        return expr.value
    if isinstance(expr, TpyStrLiteral):
        return expr.value
    if isinstance(expr, TpyNoneLiteral):
        return None
    if isinstance(expr, TpyUnaryOp) and expr.op == "-":
        inner = _eval_literal_or_final(expr.operand, ctx, loc)
        if isinstance(inner, bool) or not isinstance(inner, (int, float)):
            raise MacroError(
                f"unary minus requires a numeric literal, got {type(inner).__name__}",
                loc=getattr(expr, "loc", None) or loc,
            )
        return -inner
    if isinstance(expr, (TpyTupleLiteral, TpyArrayLiteral)):
        return [_eval_literal_or_final(e, ctx, loc) for e in expr.elements]
    if isinstance(expr, TpyName):
        # Final[...] global with a literal initializer -- look it up.
        v = _resolve_final_literal(expr.name, ctx)
        if v is not _UNSET:
            return v
    raise MacroError(
        f"expected a literal or Final constant, got {type(expr).__name__}",
        loc=getattr(expr, "loc", None) or loc,
    )


def _resolve_final_literal(name: str, ctx: 'SemanticContext') -> object:
    """Resolve a name to the Python value of a Final[...] literal global,
    or return _UNSET if not resolvable.

    Final-literal evaluation requires walking the module's top-level
    decls to find the initializer expression. v1 doesn't yet thread
    that through to BuilderContext, so this always returns _UNSET --
    builder kwargs must currently be literal expressions, not Final
    references. Add init-expr lookup here when the use case appears.
    """
    return _UNSET


# ---------------------------------------------------------------------------
# TypeInfo -- read-only wrapper around TpyType
# ---------------------------------------------------------------------------

@dataclass
class TypeInfo:
    """Read-only type metadata exposed to macros.

    `type_args` mirrors the compiler-wide type-arg convention (`TpyType | int`):
    a generic's `N: int` parameter is bound to a plain `int`, which passes
    through as-is -- consumers pattern-match on `isinstance(ta, int)`.
    """
    name: str
    type_args: list[TypeInfo | int] = field(default_factory=list)
    is_optional: bool = False
    is_value_type: bool = True
    is_record: bool = False
    _tpy_type: TpyType | None = None


    @property
    def raw_type(self) -> TpyType:
        """Access the underlying compiler type object (escape hatch)."""
        assert self._tpy_type is not None, "raw_type on TypeInfo with no underlying type"
        return self._tpy_type

    @property
    def is_str(self) -> bool:
        """True if this is any string type (str, String, StrView)."""
        from .typesys import is_any_str_type
        return self._tpy_type is not None and is_any_str_type(self._tpy_type)

    @property
    def is_int(self) -> bool:
        from .type_def_registry import is_fixed_int_type
        return is_fixed_int_type(self._tpy_type)

    @property
    def is_int32(self) -> bool:
        from .type_def_registry import int_traits_of
        tr = int_traits_of(self._tpy_type)
        return tr is not None and tr.bits == 32 and tr.signed

    @property
    def is_float(self) -> bool:
        return is_float_type(self._tpy_type)

    @property
    def is_float32(self) -> bool:
        from .type_def_registry import is_float32_type
        return is_float32_type(self._tpy_type)

    @property
    def is_bool(self) -> bool:
        from .type_def_registry import is_bool_type
        return is_bool_type(self._tpy_type)

    @property
    def is_bigint(self) -> bool:
        from .type_def_registry import is_big_int_type
        return is_big_int_type(self._tpy_type)

    @property
    def is_enum(self) -> bool:
        from .type_def_registry import is_enum_type
        return is_enum_type(self._tpy_type)

    @property
    def is_list(self) -> bool:
        from .type_def_registry import is_list as _is_list
        return _is_list(self._tpy_type)

    @property
    def is_dict(self) -> bool:
        from .type_def_registry import is_dict as _is_dict
        return _is_dict(self._tpy_type)

    @property
    def is_set(self) -> bool:
        from .type_def_registry import is_set as _is_set
        return _is_set(self._tpy_type)

    @property
    def is_tuple(self) -> bool:
        return isinstance(self._tpy_type, TupleType)

    @property
    def enum_name(self) -> str:
        """Get the enum class name (only valid when is_enum is True)."""
        from .type_def_registry import is_enum_type
        assert is_enum_type(self._tpy_type)
        return self._tpy_type.name

    @property
    def enum_members(self) -> tuple[str, ...]:
        """Member names in declaration order (only valid when is_enum)."""
        from .type_def_registry import enum_info_of
        info = enum_info_of(self._tpy_type)
        assert info is not None, "enum_members on a non-enum TypeInfo"
        return info.members

    @property
    def int_type_name(self) -> str:
        """Get the fixed-int type name e.g. 'int32' (only valid when is_int)."""
        from .type_def_registry import is_fixed_int_type
        assert is_fixed_int_type(self._tpy_type)
        return str(self._tpy_type)

    def unwrap_optional(self) -> TypeInfo | None:
        """If this is Optional[T], return TypeInfo for T. Otherwise None."""
        if self.is_optional and isinstance(self._tpy_type, OptionalType):
            return TypeInfo.from_tpy_type(self._tpy_type.inner)
        return None

    @property
    def tuple_element_types(self) -> list[TypeInfo]:
        """Get element types of a tuple (only valid when is_tuple)."""
        assert isinstance(self._tpy_type, TupleType)
        return [TypeInfo.from_tpy_type(et) for et in self._tpy_type.element_types]

    @staticmethod
    def from_tpy_type(typ: TpyType) -> TypeInfo:
        from .typesys import RefType
        # Strip sema-internal wrappers -- macros see user-facing types
        if isinstance(typ, OwnType):
            typ = typ.wrapped
        if isinstance(typ, RefType):
            typ = typ.wrapped
        type_args: list[TypeInfo | int] = []
        if isinstance(typ, TupleType):
            type_args = [TypeInfo.from_tpy_type(et) for et in typ.element_types]
        elif isinstance(typ, NominalType) and typ.type_args:
            # An `N: int` param's binding is a plain int (the compiler-wide
            # `TpyType | int` type-arg convention) -- pass it through.
            type_args = [ta if isinstance(ta, int) else TypeInfo.from_tpy_type(ta)
                         for ta in typ.type_args]
        return TypeInfo(
            name=str(typ),
            type_args=type_args,
            is_optional=isinstance(typ, OptionalType),
            is_value_type=typ.is_value_type(),
            is_record=isinstance(typ, NominalType) and typ.is_user_record,
            _tpy_type=typ,
        )


# ---------------------------------------------------------------------------
# FieldInfo -- read-only wrapper around typesys.FieldInfo
# ---------------------------------------------------------------------------

class SignatureParam(tuple):
    """A parameter of a `Signature`: the pair (name, type), what kind of
    parameter it is as attributes beside it. It unpacks, matches and compares
    as the pair, so two parameters differing in kind alone are equal."""
    has_default: bool
    keyword_only: bool
    positional_only: bool
    is_variadic: bool    # *args
    is_kwargs: bool      # **kwargs

    def __new__(cls, name: str, type: TypeInfo, *, has_default: bool = False,
                keyword_only: bool = False, positional_only: bool = False,
                is_variadic: bool = False, is_kwargs: bool = False,
                ) -> SignatureParam:
        self = super().__new__(cls, (name, type))
        self.has_default = has_default
        self.keyword_only = keyword_only
        self.positional_only = positional_only
        self.is_variadic = is_variadic
        self.is_kwargs = is_kwargs
        return self

    @property
    def name(self) -> str:
        return self[0]

    @property
    def type(self) -> TypeInfo:
        return self[1]

    # A copy or an unpickled parameter is built from the pair; its attributes
    # follow as the instance's state.
    def __getnewargs__(self) -> tuple[str, TypeInfo]:
        return self.name, self.type

    def __repr__(self) -> str:
        kinds = ("has_default", "keyword_only", "positional_only",
                 "is_variadic", "is_kwargs")
        flags = "".join(f", {k}=True" for k in kinds if getattr(self, k))
        return f"SignatureParam({self.name!r}, {self.type!r}{flags})"


@dataclass(frozen=True)
class Signature:
    """One version of a function or method as a macro sees it. The marks count
    when two are compared, a parameter's kind does not (`SignatureParam`).

    A parameter's type is the one the body reads: an object parameter is
    `readonly[...]` in a `@readonly` or `@pure` callable, a frozen class's
    method and a dunder readonly by default. `is_readonly`: by declaration,
    the version runs on a readonly receiver. `is_consuming`: a method that
    takes its receiver over (`self: Own[Self]`).
    """
    params: tuple[SignatureParam, ...]
    return_type: TypeInfo | None
    is_readonly: bool = False
    is_staticmethod: bool = False
    is_classmethod: bool = False
    is_consuming: bool = False


def _signature(fi: FunctionInfo) -> Signature:
    return Signature(
        params=tuple(
            SignatureParam(
                p.name, TypeInfo.from_tpy_type(fi.param_type_as_declared(i)),
                has_default=p.has_default,
                keyword_only=p.keyword_only,
                positional_only=p.positional_only,
                is_variadic=p.is_variadic,
                is_kwargs=p.is_kwargs)
            for i, p in enumerate(fi.params)),
        return_type=(TypeInfo.from_tpy_type(fi.return_type)
                     if fi.return_type is not None else None),
        is_readonly=fi.declared_readonly,
        is_staticmethod=fi.is_staticmethod,
        is_classmethod=fi.is_classmethod,
        is_consuming=fi.is_consuming,
    )


@dataclass
class FieldInfo:
    """Field metadata exposed to macros."""
    name: str
    type: TypeInfo
    has_default: bool
    default_expr: TpyExpr | None = None
    is_factory_default: bool = False
    loc: Any = None
    default_obj: Any = None
    _internal: InternalFieldInfo | None = None
    # The default as handed out; and the one the callback leaves (the last
    # one set), with whether it is a factory's.
    _handed: TpyExpr | None = None
    _left: tuple[TpyExpr | None, bool] = (None, False)
    # On a view of a field the macro may not change: the class it names, and
    # whether that class inherits the field (a class macro's view of a
    # parent's) or not (a call macro's view).
    _fixed_on: tuple[str, bool] | None = None

    @staticmethod
    def from_internal(fld: InternalFieldInfo, views: list[FieldInfo],
                      fixed_on: tuple[str, bool] | None = None, *,
                      home: tuple[SemanticContext, str]) -> FieldInfo:
        """A view of `fld`, kept in its context's `views`; its default and
        its location are the macro's own copies. `home`: the context of the
        module and the class that declare it."""
        if fld.default_expr is not None:
            _set_homes(fld.default_expr, *home)
        default, loc = _fresh_copy([fld.default_expr, fld.loc])
        if default is not None:
            _mark_given(default)
        views.append(FieldInfo(
            name=fld.name,
            type=TypeInfo.from_tpy_type(fld.type),
            has_default=default is not None,
            default_expr=default,
            is_factory_default=fld.is_factory_default,
            loc=loc,
            _internal=fld,
            _handed=default,
            _left=(default, fld.is_factory_default),
            _fixed_on=fixed_on,
        ))
        return views[-1]

    @staticmethod
    def all_of(record: RecordInfo, views: list[FieldInfo],
               fixed_on: tuple[str, bool], ctx: SemanticContext
               ) -> list[FieldInfo]:
        """Views of `record`'s fields, inherited ones included."""
        registry = ctx.registry
        declared = {}
        for r in (*registry.ancestors_before_mro(record), record):
            # None until a module's declarations are done: `ctx`'s own.
            analyzer = getattr(_compiled_module(r.defining_module),
                               "analyzer", None)
            at = analyzer.ctx if analyzer is not None else ctx
            declared.update((id(f), (at, r.name)) for f in r.fields)
        return [FieldInfo.from_internal(f, views, fixed_on,
                                        home=declared[id(f)])
                for f in registry.get_all_fields(record)]

    def _commit(self) -> None:
        """Write the default the callback left to the field, whose location
        and factory flag it takes wherever the expression came from."""
        fld = self._internal
        expr, is_factory = self._left
        old = fld.default_expr
        fld.default_expr = taken = hand_over(None, expr)
        if taken is not None and (
                old is None or taken.default_decl is not old.default_decl
                or is_factory != fld.is_factory_default):
            _locate_default(taken, old, fld.loc)
            taken.default_decl = DefaultDecl(fld.loc, is_factory)
        fld.default_value = None
        fld.is_factory_default = is_factory

    @staticmethod
    def commit_all(views: list[FieldInfo]) -> None:
        """Check the views a context handed out of fields its macro may not
        change, and write the others' defaults back."""
        for view in views:
            if view._fixed_on is not None:
                view._check_unchanged(*view._fixed_on)
            else:
                view._commit()

    def _check_unchanged(self, cls: str, inherited: bool) -> None:
        """Refuse a default set or cleared on a field the macro may not
        change (`_fixed_on`)."""
        fld = self._internal
        expr, is_factory = self._left
        ours = expr is self._handed
        # A call macro may edit its copy of a default to place it.
        if is_factory == fld.is_factory_default and (
                ours and not inherited
                or _same_default(expr, fld.default_expr)):
            return
        verb, how = (("clear", "without a default") if expr is None
                     else ("set", "with that default"))
        what = (f"inherited field '{self.name}' of '{cls}'; redeclare "
                f"'{self.name}' on '{cls}' {how}" if inherited else
                f"field '{self.name}' of '{cls}': a call macro reads fields "
                f"and cannot change the class")
        raise MacroError(f"macro '{_MACRO_NAME.get()}' cannot {verb} the "
                         f"default of {what}")

    def set_default(self, expr: TpyExpr | int | float | str | bool | None,
                    is_factory: bool | None = None) -> None:
        """Replace this field's default expression (updates the underlying record).

        `is_factory` left out: a factory when `expr` is one already, such as
        another field's default.

        Accepts plain Python values (from unwrapped macro kwargs) and wraps
        them in TpyExpr nodes automatically.
        """
        expr = _wrap_literal(expr)
        if is_factory is None:
            decl = getattr(expr, "default_decl", None)
            is_factory = decl is not None and decl.factory
        if expr is not None:
            if expr.loc is None:
                expr.loc = self.loc
            if is_factory:
                # A generated `__init__` it is placed in takes a factory too.
                expr.default_decl = DefaultDecl(self.loc, True)
        self.default_expr = expr
        self.has_default = expr is not None
        self.is_factory_default = is_factory
        self._left = (expr, is_factory)

    def clear_default(self) -> None:
        """Remove the field's default (e.g. after unwrapping a descriptor)."""
        self.default_expr = None
        self.has_default = False
        self.is_factory_default = False
        self._left = (None, False)


# ---------------------------------------------------------------------------
# ClassConstantView -- read-only view of a class constant
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ClassConstantView:
    """A class-body `Final` / `ClassVar` declaration as a macro sees it:
    TPy makes it a class constant, not an instance field. `type` is the
    declared type, or None when the constant takes it from its value
    (not known while class macros run). `in_class_var` says the source
    wrapped it in `ClassVar` (`ClassVar[Final[T]]` is read-only too)."""
    name: str
    type: TpyType | None
    is_final: bool
    in_class_var: bool
    loc: Any = None


# ---------------------------------------------------------------------------
# MethodInfo -- read-only view of a method
# ---------------------------------------------------------------------------

@dataclass
class MethodInfo:
    """Method metadata exposed to macros (read-only)."""
    name: str
    is_readonly: bool = False
    is_staticmethod: bool = False
    is_classmethod: bool = False


# ---------------------------------------------------------------------------
# ClassInfo -- mutable wrapper for macro class transformation
# ---------------------------------------------------------------------------

class ClassInfo:
    """Class metadata passed to class macros.

    Macros inspect fields/methods and can add methods, set flags, and
    set match_args. Mutations are applied back to the TpyRecord
    via ``apply_to_record()``.
    """

    def __init__(
        self,
        record: TpyRecord,
        ctx: SemanticContext,
        macro_origin: str | None = None,
        class_constants: Sequence[ClassConstantView] = (),
    ) -> None:
        self._record = record
        self._ctx = ctx
        self._added_methods: list[TpyFunction] = []
        self._views: list[FieldInfo] = []
        self._parent_views: list[FieldInfo] | None = None
        # Name of the macro currently expanding through this ClassInfo
        # (e.g. "dataclass", "model"). Stamped on every TpyFunction passed
        # to `add_method` so diagnostics can attribute the synthesis to a
        # specific decorator without each call site repeating the name.
        self._macro_origin: str | None = macro_origin

        # Populate read-only views
        self.name: str = record.name
        self.type_params: list[str] = list(record.type_params)
        self.fields: list[FieldInfo] = [
            FieldInfo.from_internal(f, self._views, home=(ctx, record.name))
            for f in record.fields
        ]
        # The class body's `Final` / `ClassVar` declarations, which are
        # not in `fields`.
        self.class_constants: tuple[ClassConstantView, ...] = tuple(
            class_constants)
        self.parent: TypeInfo | None = (
            TypeInfo.from_tpy_type(record.bases[0])
            if record.bases else None
        )

    # -- Flags (settable by macro, propagated to TpyRecord) --

    @property
    def is_frozen(self) -> bool:
        return self._record.is_frozen

    @is_frozen.setter
    def is_frozen(self, value: bool) -> None:
        self._record.is_frozen = value

    # -- Read methods --

    @property
    def methods(self) -> list[MethodInfo]:
        """Current methods on the class (including macro-added ones)."""
        result = [
            MethodInfo(
                name=m.name,
                is_readonly=m.declared_readonly,
                is_staticmethod=m.is_staticmethod,
                is_classmethod=m.is_classmethod,
            )
            for m in self._record.methods
        ]
        result.extend(
            MethodInfo(
                name=m.name,
                is_readonly=m.declared_readonly,
                is_staticmethod=m.is_staticmethod,
                is_classmethod=m.is_classmethod,
            )
            for m in self._added_methods
        )
        return result

    def has_method(self, name: str) -> bool:
        """Check if the class declares (or has had a macro add) a
        method with the given name. Self-only; inherited methods do
        not count -- mirrors CPython's `name in cls.__dict__` check
        that decorators like `@dataclass` use to decide whether to
        synthesize a method (overriding a parent's is intentional).
        Macros that want CPython's MRO semantics use
        `has_method_or_inherited` instead.
        """
        for m in self._record.methods:
            if m.name == name:
                return True
        for m in self._added_methods:
            if m.name == name:
                return True
        return False

    @property
    def qualified_name(self) -> str:
        """The class's identity, `module.Name` or the key its
        `@builtin_type` states: a registry a macro keeps across classes is
        keyed by it, as two modules may each have a class of one name."""
        return self._record.builtin_type_key or _declared_qname(
            self._ctx.module_name, self._record.name,
            self._ctx.module_cpp_namespace)

    @property
    def parent_qualified_name(self) -> str | None:
        """`qualified_name` of the first base that is a class, or None."""
        parent = next(self._iter_parent_records(), None)
        return parent.qualified_name() if parent is not None else None

    def _iter_parent_records(self) -> Iterator[RecordInfo]:
        """Yield each base RecordInfo registered in the registry, in
        declaration order. Skips non-NominalType bases and NominalType
        bases that resolve to protocols or non-record types (builtin
        markers, primitives) -- those don't appear in `registry.records`.
        Walks self._record.bases directly because at macro-application
        time the self RecordInfo's `mro_ancestors` is still empty
        (populated post-macro-phase).
        """
        registry = self._ctx.registry
        for base in self._record.bases:
            if not isinstance(base, NominalType):
                continue
            parent_info = registry.get_record_for_type(base)
            if parent_info is not None:
                yield parent_info

    def has_method_or_inherited(self, name: str) -> bool:
        """Like `has_method`, but also walks parent records via the
        registry. Use when CPython's MRO-based `hasattr` semantics
        are the right model -- e.g. `@total_ordering` accepting
        `__lt__` defined on a base class as the anchor.
        """
        if self.has_method(name):
            return True
        registry = self._ctx.registry
        for parent_info in self._iter_parent_records():
            if registry.get_method_overloads_with_parents(parent_info, name):
                return True
        return False

    def get_parent_fields(self) -> list[FieldInfo]:
        """Get all fields from parent record (including inherited).

        Returns fields for the first base that is a registered record,
        or empty list if no record parent. The caller decides whether
        to use these based on its own eligibility checks.
        """
        if self._parent_views is None:
            # One view a field, as of the class's own: a second, untouched
            # one would undo the attributes set through the first.
            parent = next(self._iter_parent_records(), None)
            self._parent_views = [] if parent is None else FieldInfo.all_of(
                parent, self._views, (self.name, True), self._ctx)
        return list(self._parent_views)

    # -- Mutation methods --

    def add_method(self, func: TpyFunction) -> None:
        """Add a method from a TpyFunction AST node (power user API).

        ``is_macro_generated`` is always set True -- any method added
        via this API is by definition macro-generated. ``macro_origin``
        is inherited from the currently-expanding macro (set by the
        dispatcher when invoking the macro function), so individual
        synthesis sites don't need to repeat the macro name.

        The class gets a copy of its own (`hand_over`), taken before
        anything edits it: a macro may hand one def to several classes.
        """
        func = hand_over(self._record.loc, func, fields=[
            getattr(v._internal.default_expr, "default_decl", None)
            for v in self._views])
        func.is_macro_generated = True
        if self._macro_origin is not None and func.macro_origin is None:
            func.macro_origin = self._macro_origin
        if func.quoted_source is not None:
            with _fragment_errors(func.quoted_source):
                _check_fragment_walrus(func.quoted_source,
                                       in_class=self._record.name.rsplit(".", 1)[-1])
        self._added_methods.append(func)

    def add_method_from_source(self, source: str) -> None:
        """Parse a method definition from TPy source and add it.

        Equivalent to ``self.add_method(ast.quote_fun(source))``: the walrus
        checks see this class's name for a private name (`__x`); the method
        body itself is not mangled.
        """
        self.add_method(ast.quote_fun(source))

    def defer_until_macros_complete(
        self, callback: Callable[['ClassInfo'], None],
    ) -> None:
        """Register a callback to run after all eager class macros on
        this record have applied. Use when the macro's behavior depends
        on the final method set produced by composition -- e.g.
        ``@total_ordering`` picks an ordering anchor among the four
        rich-comparison dunders, some of which a peer macro
        (``@dataclass(order=True)``) may add. The callback receives a
        fresh ClassInfo bound to the same record; mutations are written
        back via the deferred-pass runner.
        """
        # Snapshot the origin so the deferred pass attributes the
        # callback's mutations to the macro that registered it.
        self._record.pending_deferred_macros.append((self._macro_origin, callback))

    # TODO: property getter+setter emission from macros.
    # FragmentParser parses fragments one at a time, so the setter's
    # `@getter_name.setter` decorator has no `property_names` context
    # and falls through as "Unknown decorator".  To support macro-
    # generated properties, add something like
    #   add_property_pair(getter_source: str, setter_source: str) -> None
    # that parses both fragments together, threading the getter name
    # into FragmentParser so the setter resolves correctly.  The method
    # expansion pipeline already handles property-setter `Own[T]`
    # wrapping, so the fix is purely at the FragmentParser routing
    # layer.  Wait for a real use case before committing to an API shape.

    def set_match_args(self, names: list[str]) -> None:
        """Set positional match arg names (mirrors Python's __match_args__)."""
        self._record.macro_match_args = tuple(names)

    def get_match_args(self) -> tuple[str, ...] | None:
        """Return the match args set by the macro, or None."""
        return self._record.macro_match_args

    def is_parent_frozen(self) -> tuple[bool, str] | None:
        """Check if the first parent record is frozen.

        Returns (is_frozen, parent_name) or None if no record parent.
        """
        for parent_info in self._iter_parent_records():
            return (parent_info.is_frozen, parent_info.name)
        return None

    def get_method_loc(self, name: str) -> Any:
        """Get the source location of a method by name."""
        for m in self._record.methods:
            if m.name == name:
                return m.loc or self._record.loc
        return self._record.loc

    # -- Diagnostics --

    def warning(self, msg: str, loc: Any = None) -> None:
        """Emit a compiler warning."""
        self._ctx.warning_from_loc(msg, loc or self._record.loc)

    def error(self, msg: str, loc: Any = None) -> NoReturn:
        """Raise a compile error."""
        from .diagnostics import SemanticError
        raise SemanticError(msg, loc or self._record.loc)

    # -- Apply mutations back to TpyRecord --

    def apply_to_record(self) -> None:
        """Write macro mutations back to the TpyRecord."""
        FieldInfo.commit_all(self._views)
        # One node per evaluation across the whole output; a field's default
        # and a method the record already has (a deferred macro reruns on
        # the composed record) come first, so a generated method spelling
        # one again (an `__init__` parameter's default) gets the copy.
        defaults = [f.default_expr for f in self._record.fields]
        _unshare([defaults, self._record.methods, self._added_methods])
        for f, d in zip(self._record.fields, defaults):
            f.default_expr = d
        for func in self._added_methods:
            if func.name == "__init__":
                self._record.methods.insert(0, func)
            else:
                self._record.methods.append(func)


# ---------------------------------------------------------------------------
# AstBuilder -- AST node construction for macro modules
# ---------------------------------------------------------------------------

class AstBuilder:
    """Builder for AST nodes. Macro modules use this instead of importing
    compiler-internal node types directly.

    Usage: ``from tpyc.macro_api import ast`` then ``ast.name("x")``.
    """

    def fresh_tmp(self, hint: str = "v") -> "Binder | str":
        """A generated name: in a call, function or class macro a handle,
        never text (see `Binder`); in a builder macro a spelled string, as
        the builder's other names are."""
        alloc = _ALLOC_CURRENT.get()
        if alloc is None:
            raise MacroError("ast.fresh_tmp() outside a macro expansion")
        if _BUILDER_TMP.get():
            return alloc.take(hint)
        if _ALLOC_NOW.get():
            # A class macro names members the class registers at once.
            return Binder(hint, alloc.take(hint), alloc)
        return Binder(hint)

    # -- Expressions --

    def name(self, n: "str | Binder | Helper") -> Expr:
        """Create a name reference. Dotted names (e.g. 'mylog.infra') are
        decomposed into a field-access chain so module resolution works."""
        if isinstance(n, _HANDLES):
            return TpyName(n)
        if not n or ".." in n or n.startswith(".") or n.endswith("."):
            raise MacroError(f"ast.name(): invalid name {n!r}")
        if "." not in n:
            return TpyName(n)
        parts = n.split(".")
        result: Expr = TpyName(parts[0])
        for part in parts[1:]:
            result = TpyFieldAccess(obj=result, field=part)
        return result

    def call(self, func: "str | Expr | Binder | Helper",
             args: list[Expr] | None = None,
             call_type: TpyType | None = None, *,
             kwargs: "dict[str | Binder, Expr] | None" = None,
             type_args: list[TpyType] | None = None) -> Expr:
        """A call. `func` is a name, an expression (a form, a lambda) or a
        handle; a keyword of an emitted helper's parameter is that
        parameter's handle. `call_type` is the class a construction builds;
        a function takes `type_args`."""
        callee = func if isinstance(func, TpyExpr) else self.name(func)
        call = TpyCall(func=callee, args=args or [], call_type=call_type,
                       kwargs=dict(kwargs or {}))
        if type_args:
            call.type_args = tuple(type_args)
        return call

    def method_call(self, obj: Expr, method: "str | Binder",
                    args: list[Expr] | None = None, *,
                    kwargs: dict[str, Expr] | None = None,
                    type_args: list[TpyType] | None = None) -> Expr:
        call = TpyMethodCall(obj=obj, method=_member(method), args=args or [],
                             kwargs=dict(kwargs or {}))
        if type_args:
            call.type_args = tuple(type_args)
        return call

    def walrus(self, target: Binder, value: Expr) -> Expr:
        return TpyNamedExpr(target=target, value=value)

    def lambda_(self, params: list[Binder], body: Expr) -> Expr:
        return TpyLambda(param_names=list(params), body=body)

    def field_access(self, obj: Expr, field: "str | Binder") -> Expr:
        return TpyFieldAccess(obj=obj, field=_member(field))

    def binop(self, left: Expr, op: str, right: Expr) -> Expr:
        return TpyBinOp(left=left, op=op, right=right)

    def subscript(self, obj: Expr, index: Expr) -> Expr:
        return TpySubscript(obj=obj, index=index)

    def unary(self, op: str, operand: Expr) -> Expr:
        return TpyUnaryOp(op=op, operand=operand)

    def str_lit(self, s: str) -> Expr:
        return TpyStrLiteral(value=s)

    def int_lit(self, n: int) -> Expr:
        return TpyIntLiteral(value=n)

    def float_lit(self, f: float) -> Expr:
        return TpyFloatLiteral(value=f)

    def bool_lit(self, b: bool) -> Expr:
        return TpyBoolLiteral(value=b)

    def none_lit(self) -> Expr:
        return TpyNoneLiteral()

    def list_lit(self, elements: list[Expr] | None = None) -> Expr:
        return TpyArrayLiteral(elements=elements or [])

    def dict_lit(self, keys: list[Expr] | None = None, values: list[Expr] | None = None) -> Expr:
        return TpyDictLiteral(keys=keys or [], values=values or [])

    def tuple_lit(self, elements: list[Expr]) -> Expr:
        return TpyTupleLiteral(elements=elements)

    def list_comprehension(self, element_expr: Expr,
                           generator: TpyComprehensionGenerator) -> Expr:
        return TpyListComprehension(element_expr=element_expr, generators=[generator])

    def dict_comprehension(self, key_expr: Expr, value_expr: Expr,
                           generator: TpyComprehensionGenerator) -> Expr:
        return TpyDictComprehension(key_expr=key_expr, value_expr=value_expr,
                                    generators=[generator])

    def set_comprehension(self, element_expr: Expr,
                          generator: TpyComprehensionGenerator) -> Expr:
        return TpySetComprehension(element_expr=element_expr, generators=[generator])

    def if_expr(self, condition: Expr, then_expr: Expr, else_expr: Expr) -> Expr:
        return TpyIfExpr(condition=condition, then_expr=then_expr, else_expr=else_expr)

    def comprehension_generator(self, var: "str | Binder", iterable: Expr,
                                conditions: list[Expr] | None = None,
                                unpack_vars: list[str | None] | None = None) -> TpyComprehensionGenerator:
        return TpyComprehensionGenerator(var=var, iterable=iterable,
                                         conditions=conditions or [],
                                         unpack_vars=unpack_vars)

    # -- Statements --

    def var_decl(self, name: "str | Binder", type: TpyType | None = None,
                 init: Expr | None = None) -> Stmt:
        return TpyVarDecl(name=name, type=type, init=init)

    def assign(self, target: Expr, value: Expr) -> Stmt:
        return _assignment(target, value)

    def block(self, stmts: list[Stmt], result: Expr | None = None
              ) -> _MacroBlock:
        """What a call macro returns to run `stmts` (from `ast.quote` or the
        builders) where its call stands, `result` being the call's value; a
        macro without one gives no value, as a function that returns nothing.
        The call must stand alone on a line or be the whole operand of a
        `return`. As in a function, the generated names end with the block
        and nothing in it returns from, or jumps in, the calling code."""
        def refuse(what: str) -> NoReturn:
            raise MacroError(
                f"macro '{_MACRO_NAME.get()}': ast.block takes {what}")

        held = list(stmts) if isinstance(stmts, Iterable) else [None]
        if not all(isinstance(s, TpyStmt) for s in held):
            refuse("a list of statements")
        if result is not None and not isinstance(result, TpyExpr):
            refuse("an expression as its result")
        return _MacroBlock(held, result)

    def expr_stmt(self, expr: Expr) -> Stmt:
        return TpyExprStmt(expr=expr)

    def return_(self, value: Expr | None = None) -> Stmt:
        # A bare return carries the canonical None operand, as the parser's
        # does.
        return TpyReturn(value=value if value is not None
                         else TpyNoneLiteral())

    def if_(self, condition: Expr, then_body: list[Stmt],
            else_body: list[Stmt] | None = None) -> Stmt:
        return TpyIf(condition=condition, then_body=then_body,
                      else_body=else_body or [])

    def while_(self, condition: Expr, body: list[Stmt]) -> Stmt:
        return TpyWhile(condition=condition, body=body)

    def for_each(self, var: "str | Binder", iterable: Expr, body: list[Stmt],
                 is_tuple_unpack: bool = False) -> Stmt:
        return TpyForEach(var=var, iterable=iterable, body=body,
                          is_tuple_unpack=is_tuple_unpack)

    def raise_(self, exception_type: "str | Expr",
               args: list[Expr] | None = None) -> Stmt:
        """`raise E` / `raise E(args)`: `exception_type` is a written name
        (dotted: an attribute chain) or a form (`ctx.builtin("ValueError")`,
        a member of `ctx.module(..)`, `ctx.caller_ref(..)`). The statement
        is the one the parser makes for the same text."""
        callee = (exception_type if isinstance(exception_type, TpyExpr)
                  else self.name(exception_type))
        if not args:
            if (isinstance(callee, TpyName)
                    and getattr(callee, "_tpyc_origin", None) is not None):
                # A form (`ctx.builtin(..)`) stays a form until a call
                # macro's installation spells it.
                return TpyRaise(exception_type=callee)
            return TpyRaise.of(callee)
        if isinstance(callee, TpyFieldAccess):
            return TpyRaise(raise_expr=TpyMethodCall(
                obj=callee.obj, method=callee.field, args=args))
        return TpyRaise(raise_expr=TpyCall(func=callee, args=args))

    def assert_(self, condition: Expr, message: Expr | None = None) -> Stmt:
        return TpyAssert(condition=condition, message=message)

    def try_(self, try_body: list[Stmt], handlers: list | None = None,
             else_body: list[Stmt] | None = None,
             finally_body: list[Stmt] | None = None) -> Stmt:
        return TpyTry(try_body=try_body, handlers=handlers or [],
                       else_body=else_body or [], finally_body=finally_body or [])

    def except_handler(self, exception_type: "str | Expr | None" = None,
                       binding: "str | Binder | None" = None,
                       body: list[Stmt] | None = None) -> TpyExceptHandler:
        """`except E as b:`; `exception_type` is a written (dotted) name or
        a form, as for `raise_`; None is a bare `except:`."""
        if exception_type is None:
            return TpyExceptHandler(exception_type=None, binding=binding,
                                    body=body or [])
        if isinstance(exception_type, TpyExpr):
            # The parser's fields for the same text: the name and its path,
            # each holding the form until installation spells it.
            return TpyExceptHandler(
                exception_type=exception_type, binding=binding,
                body=body or [], exception_path=exception_type)
        return TpyExceptHandler(exception_type=exception_type,
                                binding=binding, body=body or [],
                                exception_path=tuple(
                                    exception_type.split(".")))

    def match(self, subject: Expr, cases: list) -> Stmt:
        return TpyMatch(subject=subject, cases=cases)

    def match_case(self, pattern: Any, body: list[Stmt],
                   guard: Expr | None = None) -> TpyMatchCase:
        return TpyMatchCase(pattern=pattern, guard=guard, body=body)

    def literal_pattern(self, value: int | float | str | bool | None) -> TpyLiteralPattern:
        return TpyLiteralPattern(value=value)

    def wildcard_pattern(self) -> TpyWildcardPattern:
        return TpyWildcardPattern()

    def tuple_unpack(self, targets: "list[str | Binder | None]",
                     value: Expr) -> Stmt:
        return TpyTupleUnpack(targets=targets, value=value)

    # -- Cloning --

    def clone(self, expr: Expr) -> Expr:
        """Deep-copy an expression tree. Use when the same logical expression
        must appear in multiple places (e.g. condition and body of a ternary)
        to avoid sema overwriting resolved types on shared nodes."""
        return _copy_referring(expr)

    # -- Introspection --

    def get_field_name(self, expr: Expr) -> str | None:
        """If expr is a field access node, return the field name. Otherwise None."""
        if isinstance(expr, TpyFieldAccess):
            return expr.field
        return None

    def get_name(self, expr: Expr) -> str | None:
        """If expr is a simple name node, return the name. Otherwise None."""
        if isinstance(expr, TpyName):
            return expr.name
        return None

    # -- Functions --

    def function(self, name: "str | Binder",
                 params: "list[tuple[str | Binder, TpyType]]",
                 return_type: TpyType, body: list[Stmt], *,
                 is_method: bool = False, is_staticmethod: bool = False,
                 is_readonly: bool = False, readonly_opt_out: bool = False,
                 readonly_receiver: bool = False,
                 error_return: str | None = None,
                 defaults: list[Expr | None] | None = None,
                 hides_parent: bool = False) -> Function:
        """A function or method. `is_readonly` is `@readonly` (every
        parameter readonly); `readonly_receiver` is `self: readonly[Self]`
        (the receiver alone)."""
        return TpyFunction(
            name=name, params=params, return_type=return_type, body=body,
            is_method=is_method, is_staticmethod=is_staticmethod,
            declared_readonly=is_readonly, readonly_opt_out=readonly_opt_out,
            self_annotation=ReadonlyType(SELF) if readonly_receiver else None,
            error_return=error_return,
            defaults=list(defaults or []),
            hides_parent=hides_parent,
        )

    # -- Source-based quoting --

    def _quote(
        self, source: str, kind: Literal["function", "statements", "expression"],
        names: dict[str, Any] | None = None,
    ) -> list[Stmt] | Expr | Function:
        with _fragment_errors(source):
            out = _FragmentParser.parse_fragment(source, kind=kind)
        if not _BUILDER_TMP.get():
            # A builder deals in strings: its quotes keep the parser's
            # spellings, as its other names are strings.
            _own_synth_names(out)
        if names:
            out = _fill_names(out, names)
        return out

    def quote(self, source: str, *, names: dict[str, Any] | None = None) -> list[Stmt]:
        """Parse TPy statements from a source string. `names` fills the
        listed placeholder identifiers: a Binder / Helper replaces the name
        at binders and reads, an expression replaces the reads."""
        return self._quote(source, "statements", names)

    def quote_expr(self, source: str, *, names: dict[str, Any] | None = None) -> Expr:
        """Parse a single TPy expression from a source string."""
        return self._quote(source, "expression", names)

    def quote_fun(self, source: str, *, names: dict[str, Any] | None = None) -> Function:
        """Parse a complete function definition from a source string.

        Its declaration decorators are read as on a written def:
        `@overload` / `@dispatch` (an overload set, the links between
        whose members the compiler derives when the record's methods are
        expanded), `@auto_readonly`, `@readonly` and `@property`.
        `@staticmethod` is applied only when the first parameter is named
        `self` (with its type annotated); over any other first parameter it
        is left as a decorator the compiler reports as an unknown function
        macro ('builtins.staticmethod') when the def is installed. For such
        a method, quote it without the decorator and set
        func.is_staticmethod = True on the returned function.
        """
        return self._quote(source, "function", names)


@contextmanager
def _fragment_errors(source: str) -> Iterator[None]:
    """Report a quoted fragment's syntax or parse error as a MacroError."""
    try:
        yield
    except SyntaxError as e:
        raise MacroError(
            f"{_of_macro()}syntax error in quoted source: "
            f"`{_fragment_line(source, e.lineno)}`") from None
    except _ParseError as e:
        preview = _fragment_line(source, e.lineno)
        if len(preview) > 60:
            preview = preview[:57] + "..."
        raise MacroError(
            f"{_of_macro()}{e} (source: `{preview}`)") from None


def _of_macro() -> str:
    """How an error about the running macro's quote starts: the quoted text
    is not in the source the error's line shows."""
    name = _MACRO_NAME.get()
    return f"macro '{name}': " if name else ""


def _fragment_line(source: str, lineno: int | None) -> str:
    """Line `lineno` of a quoted fragment as parsed (dedented, stripped),
    or its first line when the location is unknown ("" for an empty one)."""
    lines = _split_source_lines(textwrap.dedent(source).strip()) or [""]
    index = (lineno or 1) - 1
    return lines[index].strip() if 0 <= index < len(lines) else lines[0]


def _walk_nodes(v: Any) -> list[Any]:
    out: list[Any] = []
    stack = [v]
    seen: set[int] = set()
    while stack:
        x = stack.pop()
        if isinstance(x, (list, tuple)):
            stack.extend(x)
        elif isinstance(x, dict):
            stack.extend(x.values())
        elif _is_parse_node(x) and id(x) not in seen:
            seen.add(id(x))
            out.append(x)
            stack.extend(getattr(x, f.name) for f in fields(x))
    return out


def _own_synth_names(tree: Any) -> None:
    """Names the parser made up for a fragment (`__for_tup_0` for an
    unpacking loop) become the fragment's own generated names, replaced by
    identity, so a written `__ma_0` stays a written (refused) name."""
    synth: dict[str, Binder] = {}

    def own(x: Any) -> Any:
        if isinstance(x, _SynthName):
            return synth.setdefault(str.__str__(x), Binder(str.__str__(x)))
        if isinstance(x, tuple) and x and isinstance(x[0], _SynthName):
            return (own(x[0]), *x[1:])
        return x
    for node in _walk_nodes(tree):
        for f in _lexical_fields(node):
            v = getattr(node, f)
            if isinstance(v, list):
                setattr(node, f, [own(x) for x in v])
            elif isinstance(v, tuple):
                setattr(node, f, tuple(own(x) for x in v))
            else:
                setattr(node, f, own(v))


def _fill_names(tree: Any, names: dict[str, Any]) -> Any:
    """`tree` with each listed placeholder identifier filled: at a binder or
    a read, a handle goes into the field; a read whose fill is an
    expression is replaced by a copy of it."""
    def fill(v: Any) -> Any:
        if isinstance(v, list):
            return [fill(x) for x in v]
        if isinstance(v, tuple):
            return tuple(fill(x) for x in v)
        if isinstance(v, dict):
            return {k: fill(x) for k, x in v.items()}
        params = getattr(type(v), "__dataclass_params__", None)
        if not _is_parse_node(v) or (params is not None and params.frozen):
            return v
        if isinstance(v, TpyName) and v.name in names:
            f = names[v.name]
            return _copy_referring(f) if isinstance(f, TpyExpr) else TpyName(f, loc=v.loc)
        lex = _lexical_fields(v)
        # A label names a parameter: only a helper's (the callee filled
        # with its Helper handle) takes a Binder for it. Decided before the
        # callee field is filled.
        helper_call = (isinstance(v, TpyCall) and isinstance(v.func, TpyName)
                       and isinstance(v.func.name, str)
                       and isinstance(names.get(v.func.name), Helper))
        for f in fields(v):
            x = getattr(v, f.name)
            kind = lex.get(f.name)
            if kind == "labels":
                setattr(v, f.name, {(names[k] if helper_call and isinstance(
                    names.get(k), Binder) else k): fill(e)
                                    for k, e in x.items()})
                continue
            if kind is not None:
                dotted = (x.split(".") if isinstance(x, str) else
                          list(x) if isinstance(x, tuple) and x
                          and all(isinstance(e, str) for e in x) else None)
                if dotted and (len(dotted) > 1 or isinstance(x, tuple)) \
                        and dotted[0] in names \
                        and isinstance(names[dotted[0]], TpyExpr):
                    # `except d.E` with `d` a filled module root.
                    chain = _copy_referring(names[dotted[0]])
                    for seg in dotted[1:]:
                        chain = TpyFieldAccess(obj=chain, field=seg)
                    setattr(v, f.name, chain)
                elif isinstance(x, str) and x in names:
                    setattr(v, f.name, names[x])
                elif isinstance(x, tuple) and kind != "params":
                    setattr(v, f.name, tuple(
                        names[e] if isinstance(e, str) and e in names else e
                        for e in x))
                elif isinstance(x, list):
                    setattr(v, f.name, [
                        (names[e] if isinstance(e, str) and e in names else
                         (names[e[0]], *e[1:]) if isinstance(e, tuple) and e
                         and isinstance(e[0], str) and e[0] in names else e)
                        for e in x])
                continue
            if f.name in ("loc", "type"):
                continue
            setattr(v, f.name, fill(x))
        return v
    return fill(tree)


# Module-level singleton
ast = AstBuilder()


# ---------------------------------------------------------------------------
# TypeBuilder -- type construction for macro modules
# ---------------------------------------------------------------------------

class TypeBuilder:
    """Builder for TpyType objects. Macro modules use this instead of importing
    compiler-internal type classes directly.

    Usage: ``from tpyc.macro_api import types`` then ``types.named("Foo")``.
    """

    # -- Constructors --

    def named(self, name: str) -> TpyType:
        return NominalType(name)

    def own(self, inner: TpyType) -> TpyType:
        return OwnType(inner)

    # -- Queries --

    def owns_reference(self, typ: TpyType) -> bool:
        """Whether a slot of `typ` owns a reference type: `typ` is one, or
        is a tuple with a reference leaf (an open type parameter counts).

        The per-leaf question, not `contains_reference_type`'s copy question:
        a `Ptr` / `Span` / `Callable` is a value handle the slot holds as is,
        while the copy question looks through it to what it reaches."""
        # Deferred: tpyc.sema imports this module at load time.
        from .sema.elem_paths import reference_paths
        return not typ.is_value_type() or bool(reference_paths(typ))

    def optional(self, inner: TpyType) -> TpyType:
        return OptionalType(inner)

    def list(self, element_type: TpyType) -> TpyType:
        return make_list(element_type)

    def span(self, element_type: TpyType) -> TpyType:
        return make_span(element_type)

    def dict(self, key_type: TpyType, value_type: TpyType) -> TpyType:
        return make_dict(key_type, value_type)

    def set(self, element_type: TpyType) -> TpyType:
        return make_set(element_type)

    def tuple(self, element_types: tuple[TpyType, ...] | list[TpyType]) -> TpyType:
        if isinstance(element_types, list):
            element_types = tuple(element_types)
        return TupleType(element_types)

    def union(self, member_types: tuple[TpyType, ...] | list[TpyType]) -> TpyType:
        if isinstance(member_types, list):
            member_types = tuple(member_types)
        return UnionType(member_types)

    # -- Singleton types --

    @property
    def void(self) -> TpyType:
        return _VOID

    @property
    def bytes(self) -> TpyType:
        return _BYTES

    @property
    def str(self) -> TpyType:
        return _STR

    @property
    def str_view(self) -> TpyType:
        return _STRVIEW

    @property
    def bool(self) -> TpyType:
        return _BOOL

    # -- Fixed-width integers --

    @property
    def int8(self) -> TpyType:
        return INT8

    @property
    def int16(self) -> TpyType:
        return INT16

    @property
    def int32(self) -> TpyType:
        return INT32

    @property
    def int64(self) -> TpyType:
        return INT64

    @property
    def uint8(self) -> TpyType:
        return UINT8

    @property
    def uint16(self) -> TpyType:
        return UINT16

    @property
    def uint32(self) -> TpyType:
        return UINT32

    @property
    def uint64(self) -> TpyType:
        return UINT64

    # -- Floating point --

    @property
    def float(self) -> TpyType:
        return _FLOAT

    @property
    def float64(self) -> TpyType:
        return _FLOAT

    @property
    def float32(self) -> TpyType:
        return _FLOAT32

    # -- Arbitrary precision --

    @property
    def bigint(self) -> TpyType:
        return _BIGINT


# Module-level singleton
types = TypeBuilder()


# ---------------------------------------------------------------------------
# AST builder helpers for common macro patterns
# ---------------------------------------------------------------------------

def _wrap_literal(value: object) -> TpyExpr | None:
    """Wrap a plain Python value in a TpyExpr node. Pass through TpyExpr unchanged."""
    if isinstance(value, TpyExpr):
        return value
    if value is None:
        return TpyNoneLiteral()
    if isinstance(value, bool):
        return TpyBoolLiteral(value=value)
    if isinstance(value, int):
        return TpyIntLiteral(value=value)
    if isinstance(value, float):
        return TpyFloatLiteral(value=value)
    if isinstance(value, str):
        return TpyStrLiteral(value=value)
    if isinstance(value, bytes):
        return TpyBytesLiteral(value=value)
    return value  # non-literal (e.g. factory callable)
