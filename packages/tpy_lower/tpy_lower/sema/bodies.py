"""What the compiler decided about the statements of a function or a module."""

from __future__ import annotations

import operator
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, TypeAlias

from tpyc.compilation_context import require_current_compiler
from tpyc.identity_map import IdentityMap
from tpyc.parse.nodes import bound_names_in
from tpyc.prescan import literal_constant
from tpyc.sema.analyzer import SemanticAnalyzer
from tpyc.sema.arg_binding import SlotKind
from tpyc.sema.decl_types import declared_bound_type, settled_decl_type
from tpyc.sema.settled import (
    SettledDisagree, SettledMissing, expr_type, operand_types, peel_source,
)
from tpyc.typesys import (
    BIGINT, CompareHow, FunctionInfo, NominalType, NoneType, ResolvedBinop, TpyType, VoidType,
    unwrap_ref_type,
)

from tpy_thir import Bool, FixedInt, Float, Type, Unit

from ..errors import MissingFact, NotSupported
from .registered import Func, Modules, line
from .syntax import (
    TpyAugAssign, TpyBinOp, TpyBoolLiteral, TpyCall, TpyCoerce, TpyExpr, TpyFloatLiteral,
    TpyForEach, TpyFunction, TpyImport, TpyIntLiteral, TpyMethodCall, TpyStmt, TpyUnaryOp,
    TpyVarDecl, line_of, only,
)
from .types import type_of

if TYPE_CHECKING:
    # It imports the backend, which imports this package.
    from tpyc.compiler import CompiledModule

# A compiled file.
File: TypeAlias = "CompiledModule"

# The types a body may use so far.
_BUILT = (FixedInt, Float, Bool)

_LARGE = "a whole number outside int32"

# What arithmetic on constants that has a float in it or gives one comes to: Python's own, on
# the same 64 bits as at run time.
_ON_FLOATS: dict[str, Callable[[float, float], float]] = {
    "+": operator.add, "-": operator.sub, "*": operator.mul, "div": operator.truediv,
    "//": operator.floordiv, "%": operator.mod,
}


@dataclass(frozen=True, eq=False)
class Code:
    """The statements of a function, or with `function` None those a module runs
    itself.

      `outside`: of a function, the code of its module.
      `constants`: what `constant` has found out about each expression, so that a long sum
          is not gone through again from every sum inside it.
    """
    file: CompiledModule
    function: TpyFunction | None
    outside: Code | None = None
    constants: IdentityMap[TpyExpr, int | float | None] = field(default_factory=IdentityMap)

    @property
    def at(self) -> SemanticAnalyzer:
        assert self.file.analyzer is not None
        return self.file.analyzer

    @property
    def module(self) -> str:
        return module_name(self.file)

    @cached_property
    def statements(self) -> list[TpyStmt]:
        """Without the name that the compiler gives every module."""
        if self.function is not None:
            return self.function.body or []
        return [s for s in self.file.ast.top_level_stmts
                if not (isinstance(s, TpyVarDecl) and s.name == "__name__" and s.loc is None)]

    @cached_property
    def names(self) -> frozenset[str]:
        """The variables it binds itself, its parameters included."""
        params = [n for n, _ in self.function.params] if self.function is not None else []
        return frozenset(bound_names_in(self.statements, params))


def module_name(m: CompiledModule) -> str:
    """As functions and classes name the module they belong to."""
    assert m.analyzer is not None
    name: str = m.analyzer.ctx.module_name
    return name


def entry(modules: Modules) -> CompiledModule:
    return next(m for m in modules if m.is_entry_point)


def module_code(m: CompiledModule) -> Code:
    return Code(m, None)


def body(f: Func, outside: Code) -> Code:
    """The body of a function that has one, in the module with this code."""
    assert isinstance(f.info, FunctionInfo)
    found = f.info.body
    if found is None:
        raise MissingFact(line(f), f"body of {f.info.name}", "registration")
    if found.pending_macros:
        raise NotSupported(line(f), "a function changed by a macro")
    only(found, "name", "params", "return_type", "body", "defaults", "keyword_only_start",
         "num_posonly_params", "is_pure", "is_noalloc", "decorated_linkage")
    return Code(outside.file, found, outside)


def is_variable(c: Code, name: str) -> bool:
    """Whether the code of its module binds a name."""
    return name in (c.outside or c).names


def imported_names(m: CompiledModule) -> Iterator[tuple[str, int]]:
    """The names that the imports of a file write out, each with its line: 0 for an
    import that a frontend plugin adds, which no source has."""
    for r in m.ast.import_records:
        line = r.loc.line if r.loc is not None else 0
        for _, name in r.names:
            yield name, line
        for module, alias in r.modules:
            yield alias or module.partition(".")[0], line


def refuse_declarations(m: CompiledModule) -> Iterator[NotSupported]:
    """What a file declares beside functions and variables."""
    for things, what in ((m.ast.all_records(), "a class"), (m.ast.protocols, "a protocol"),
                         (m.ast.enums, "an enum")):
        for thing in things:
            yield NotSupported(thing.loc.line if thing.loc is not None else None, what)
    for _, loc, *_ in m.ast.type_aliases.values():
        yield NotSupported(loc.line if loc is not None else None, "a type alias")


def functions_of(m: CompiledModule, functions: Iterable[Func]
                 ) -> Iterator[tuple[TpyFunction, Func | None]]:
    """The functions that a file defines; None: the compiler has not registered it."""
    known = {id(f.info.body): f for f in functions
             if f.owner is None and isinstance(f.info, FunctionInfo)}
    for d in m.ast.functions:
        yield d, known.get(id(d))


def runs_modules(m: CompiledModule, s: TpyImport) -> tuple[str, ...]:
    """The modules with code of their own that an import runs."""
    info = require_current_compiler().module_info(m.name)
    if info is None:
        raise MissingFact(line_of(s), f"what the imports of {m.name} run", "the compiler")
    return next((run for i, run in info.init_calls if i is s), ())


# ---------------------------------------------------------------------- types

def number_type(c: Code, t: TpyType | None, at: int | None) -> Type:
    """The type of a value in a body."""
    if t is None:
        raise MissingFact(at, "type of a value", "the analysis")
    if isinstance(t, (VoidType, NoneType)):
        return Unit()
    try:
        found = type_of(t, None)
    except NotSupported as e:
        bare = unwrap_ref_type(t)
        raise NotSupported(at, e.what if bare is t else f"the type {bare}") from e
    # Sema knows the numbers even where the library does not declare them.
    if isinstance(t, NominalType) and not t.is_protocol \
            and c.at.ctx.registry.get_record_for_type(t) is None:
        raise MissingFact(at, f"declaration of {t.qualified_name()}", "the library")
    if not isinstance(found, _BUILT):
        raise NotSupported(at, f"the type {unwrap_ref_type(t)}")
    return found


def refuse_signature(c: Code, f: Func, at: int | None) -> None:
    """A function that takes or gives something a body cannot use yet."""
    assert isinstance(f.info, FunctionInfo)
    if f.info.type_params:
        raise NotSupported(at, "a generic function")
    for p in f.info.params:
        number_type(c, p.type, at)
    number_type(c, f.info.return_type or VoidType(), at)


def refuse_large(c: Code, *expressions: TpyExpr) -> None:
    """Whole numbers written out that are an `int` only because of their size."""
    for e in expressions:
        if -2**31 <= (constant(c, e) or 0) < 2**31 or expression_type(c, e) != BIGINT:
            continue
        raise NotSupported(line_of(e), _LARGE)


def expression_type(c: Code, e: TpyExpr) -> TpyType:
    """What an expression settles to. A constant that is written as a sum (`constant`)
    has a type as a whole; its parts are never asked for theirs."""
    with _settled(e):
        # Without the parents of a node a part of a constant is a missing record.
        return expr_type(c.file.ast, e, None, c.at.ctx.expr_types.get)


@contextmanager
def _settled(e: TpyExpr) -> Iterator[None]:
    try:
        yield
    except SettledMissing as why:
        raise MissingFact(line_of(e), "settled type of a value", "the analysis") from why
    except SettledDisagree as why:
        raise MissingFact(line_of(e), "single settled type of a value", "the analysis") from why


def operands(c: Code, e: TpyBinOp) -> tuple[TpyType, TpyType]:
    """The types of the two operands. A literal in the middle of a chained
    comparison may have another one on each side."""
    with _settled(e):
        left, right = operand_types(c.file.ast, e)
    found = (left if left is not None else expression_type(c, e.left),
             right if right is not None else expression_type(c, e.right))
    for x, t in zip((e.left, e.right), found):
        if t == BIGINT and constant(c, x) is not None:
            raise NotSupported(line_of(x), _LARGE)
    return found


def variable_type(c: Code, s: TpyVarDecl | TpyForEach) -> TpyType | None:
    """The type that a declaration or a loop gives its variable."""
    if isinstance(s, TpyForEach):
        counted(c, s)  # Of no other loop anything is known.
        return s.elem_type
    init = expression_type(c, s.init) if s.init is not None else None
    if s.init is not None and s.type is None:
        refuse_large(c, s.init)
    # An IdentityMap has what is asked of it, but is no Mapping.
    return declared_bound_type(s, c.at.ctx.var_types, init)  # type: ignore[arg-type]


def says_type(c: Code, s: TpyVarDecl | TpyForEach) -> bool:
    """Whether a statement gives its variable a type, by an annotation or as the analysis
    found out. Any other only stores to it, as a loop does whose variable has one."""
    return (isinstance(s, TpyVarDecl)
            and settled_decl_type(s, c.at.ctx.var_types) is not None)  # type: ignore[arg-type]


def never_zero(e: TpyBinOp | TpyAugAssign) -> bool:
    """Whether the analysis knows that the right operand is not 0. Of `x //= n` it does not
    say it."""
    return isinstance(e, TpyBinOp) and e.divisor_non_zero


def constant(c: Code, e: TpyExpr) -> int | float | None:
    """The value of a number written out, with a sign or as a sum of such."""
    return _constant(c, peel_source(e))


def _constant(c: Code, e: TpyExpr) -> int | float | None:
    if e in c.constants:
        return c.constants[e]
    value = _worked_out(c, e)
    c.constants[e] = value
    return value


def _worked_out(c: Code, e: TpyExpr) -> int | float | None:
    if isinstance(e, TpyFloatLiteral):
        return e.value
    # With its operands as plain numbers there is one step left for the compiler's rule.
    step: TpyExpr | None = e
    if isinstance(e, TpyUnaryOp):
        a = _constant(c, e.operand)
        if isinstance(a, float):
            return {"-": -a, "+": a}.get(e.op)
        step = TpyUnaryOp(e.op, TpyIntLiteral(a)) if a is not None else None
    elif isinstance(e, TpyBinOp):
        a, b = _constant(c, e.left), _constant(c, e.right)
        if (a is not None and b is not None and e.op in _ON_FLOATS
                and (e.op == "div" or isinstance(a, float) or isinstance(b, float))):
            try:
                return _ON_FLOATS[e.op](a, b)
            except ArithmeticError:
                # It fails when it runs, if it does.
                return None
        if isinstance(a, float) or isinstance(b, float):
            return None
        step = (TpyBinOp(TpyIntLiteral(a), e.op, TpyIntLiteral(b))
                if a is not None and b is not None else None)
    found = literal_constant(step)
    return found.value if found is not None and not found.is_float else None


def default(c: Code, e: TpyExpr) -> int | float | bool | None:
    """The value of the default of a parameter, which the analysis does not look at."""
    e = peel_source(e)
    if isinstance(e, TpyBoolLiteral):
        return e.value
    return constant(c, e)


# ----------------------------------------------------------------- operations

def picked(e: TpyBinOp | TpyAugAssign) -> tuple[TpyType | None, TpyType | None]:
    """The types that the method picked for an operator takes its left and its
    right operand as."""
    if e.resolved_binop is None:
        raise MissingFact(line_of(e), f"method of the operator {e.op}", "the analysis")
    return _taken(e.resolved_binop)


def picked_unary(e: TpyUnaryOp) -> TpyType | None:
    if e.resolved_unaryop is None:
        raise MissingFact(line_of(e), f"method of the operator {e.op}", "the analysis")
    return e.resolved_unaryop.receiver_type


def result_type(c: Code, e: TpyBinOp | TpyUnaryOp | TpyAugAssign) -> TpyType | None:
    """What an operator gives. `x += v` is no expression: there the method says it."""
    if isinstance(e, TpyAugAssign):
        return e.resolved_binop.method.return_type if e.resolved_binop is not None else None
    return expression_type(c, e)


def stored_as(s: TpyAugAssign) -> TpyType | None:
    """The type that the result of `x += v` is converted to before it is stored; None: it is
    stored as it is."""
    if s.stored_value is None:
        return None
    if not isinstance(s.stored_value, TpyCoerce):
        raise NotSupported(line_of(s), f"what {s.op}= stores")
    return s.stored_value.expected_type


def _taken(method: ResolvedBinop) -> tuple[TpyType | None, TpyType | None]:
    receiver_is_left = method.receiver_of(True, False)
    return method.operand_slot(receiver_is_left), method.operand_slot(not receiver_is_left)


def compared(c: Code, e: TpyBinOp) -> tuple[TpyType | None, TpyType | None]:
    """The types that a comparison takes its operands as: those of the method that the
    analysis picked, the same one for two numbers. Where it picked none, nothing here
    makes up for that."""
    found = c.at.ctx.operations.get(e)
    if found is None:
        raise MissingFact(line_of(e), f"record of the comparison {e.op}", "the analysis")
    if found.how is CompareHow.NUMBERS:
        raise NotSupported(line_of(e), "a comparison of {} and {}".format(*operands(c, e)))
    if found.how is not CompareHow.METHOD or found.call is None or found.left_first is not None:
        raise NotSupported(line_of(e), "a comparison of anything but numbers")
    return _taken(found.call)


# ---------------------------------------------------------------------- loops

def counted(c: Code, s: TpyForEach) -> tuple[TpyExpr | None, TpyExpr, TpyExpr | None]:
    """What a loop over numbers starts with, stops before and goes by; None: not written.

    The one place after sema that knows a function of the library by its name. Whether the
    loop calls that function is what the analysis found out, however it is written."""
    e = s.iterable
    if not c.at.ctx.calls_builtin(e, "range"):
        raise NotSupported(line_of(s), "a `for` loop over anything but `range(..)`")
    assert isinstance(e, (TpyCall, TpyMethodCall))
    only(e, "func", "obj", "method", "args", "binding", "resolved_function_info",
         "resolved_import", "builtin_module_call", "inferred_type_args")
    if len(e.args) == 1:
        return None, e.args[0], None
    return e.args[0], e.args[1], e.args[2] if len(e.args) > 2 else None


# ---------------------------------------------------------------------- calls

@dataclass(frozen=True)
class Argument:
    """What a call gives for a parameter: an argument as written, or with `turn`
    None the default of the parameter, which belongs to the function."""
    value: TpyExpr
    turn: int | None


def callee(e: TpyCall) -> FunctionInfo:
    only(e, "func", "args", "binding", "resolved_function_info", "resolved_import")
    found = e.resolved_function_info
    if found is None:
        raise MissingFact(line_of(e), "function that is called", "the analysis")
    if found.root is not found:
        raise NotSupported(line_of(e), "a call of a generic function or a class")
    return found


def converted(e: TpyCall) -> TpyExpr | None:
    """The `x` of `int64(x)`: what the constructor of a class is given, where that is one
    value. Whether the class is a number type its own type says."""
    found = e.resolved_function_info
    # A function outside a class may be called `__init__`, too.
    if (found is None or found.name != "__init__" or found.owning_type_qname is None
            or len(e.args) != 1):
        return None
    only(e, "func", "args", "binding", "resolved_function_info", "resolved_import",
         "inferred_type_args")
    return e.args[0]


def arguments(e: TpyCall) -> list[Argument]:
    """One for every parameter, in their order. `turn`: when Python runs it:
    first those by position, then those by name as they are written."""
    fi, binding = callee(e), e.binding
    if binding is None or binding.at is None:
        raise MissingFact(line_of(e), "arguments of a call by parameter", "the analysis")
    out = []
    named = {name: k for k, name in enumerate(binding.keywords, len(binding.slots))}
    for slot, at, param in zip(binding.slots, binding.at, fi.params, strict=True):
        if slot.kind is SlotKind.DEFAULT:
            if param.default_expr is None:
                raise MissingFact(line_of(e), f"default of {param.name}", "registration")
            out.append(Argument(param.default_expr, None))
        elif slot.kind in (SlotKind.POSITIONAL, SlotKind.KEYWORD) and at is not None:
            turn = (slot.index if slot.kind is SlotKind.POSITIONAL else
                    named[slot.name])
            out.append(Argument(e.args[at], turn))
        else:
            raise NotSupported(line_of(e), "a call with any number of arguments")
    return out
