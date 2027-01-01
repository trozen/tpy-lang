"""What the compiler decided about the statements of a function or a module."""

from __future__ import annotations

import operator
from collections.abc import Callable, Container, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING, TypeAlias, TypeGuard

from tpyc.compilation_context import require_current_compiler
from tpyc.identity_map import IdentityMap
from tpyc.modules.defs import BINOP_TO_METHOD
from tpyc.parse.nodes import bound_names_in, op_spelling
from tpyc.prescan import literal_constant
from tpyc.sema.analyzer import SemanticAnalyzer
from tpyc.sema.arg_binding import SlotKind
from tpyc.sema.decl_types import declared_bound_type, settled_decl_type
from tpyc.sema.settled import (
    SettledDisagree, SettledMissing, expr_type, operand_types, peel_source,
)
from tpyc.sema.takings import Answer
from tpyc.symbol_binding import SymbolKind, lookup_imported, resolve_definer
from tpyc.typesys import (
    CompareHow, FunctionInfo, NominalType, NoneType, ReadonlyType, RecordInfo, ResolvedBinop,
    TpyType, TypeParamRef, VoidType, default_read, judged_of, readonly_access, unwrap_qualifiers,
    unwrap_ref_type,
)

from tpy_thir import NUMBERS, Bool, Bytes, ClassType, Global, Ref, Str, Type, Unit

from ..errors import Invalid, MissingFact, NotSupported, Unlowered
from .classes import Verdicts, refused, why_not
from .functions import is_native, params
from .registered import Cls, Func, Modules, class_id, line, methods
from .syntax import (
    TpyAugAssign, TpyBinOp, TpyBlock, TpyCall, TpyCoerce, TpyExpr, TpyFieldAccess, TpyFloatLiteral,
    TpyForEach, TpyFunction, TpyImport, TpyIntLiteral, TpyMethodCall, TpyName, TpyStmt,
    TpySubscript, TpyTruthResult, TpyUnaryOp, TpyVarDecl, line_of, only,
)
from .types import BUILT, as_owned, own_type, text_of, type_of

if TYPE_CHECKING:
    # It imports the backend, which imports this package.
    from tpyc.compiler import CompiledModule

# A compiled file.
File: TypeAlias = "CompiledModule"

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

      `classes`: what `why_not` has found out, for the whole program.
      `outside`: of a function, the code of its module.
      `owner`: of what a class starts with, the class.
      `constants`: what `constant` has found out about each expression, so that a long sum
          is not gone through again from every sum inside it.
    """
    file: CompiledModule
    function: TpyFunction | None
    classes: Verdicts
    outside: Code | None = None
    owner: RecordInfo | None = None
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
        """The variables it binds itself, its parameters and `self` included."""
        f = self.function
        params = [n for n, _ in f.params] if f is not None else []
        if f is not None and f.is_method and not f.is_staticmethod:
            params.append("self")
        return frozenset(bound_names_in(self.statements, params))

    @cached_property
    def locals(self) -> frozenset[str]:
        """Those of `names` that are variables of this code alone: in a function all, in the code
        of a module the names that end with a block of a macro. The others are the module's."""
        return self.names if self.function is not None else frozenset(_block_names(self.statements))

    @cached_property
    def variables(self) -> frozenset[str]:
        """Those of `names` that are variables of the module, in its own code."""
        return self.names - self.locals


def _block_names(body: Iterable[TpyStmt]) -> Iterator[str]:
    """The names that the blocks of macros bind. A block has those of the blocks in it, too."""
    for s in body:
        if isinstance(s, TpyBlock):
            yield from s.names
        else:
            for inside in s.sub_bodies():
                yield from _block_names(inside)


def module_name(m: CompiledModule) -> str:
    """As functions and classes name the module they belong to."""
    assert m.analyzer is not None
    name: str = m.analyzer.ctx.module_name
    return name


def entry(modules: Modules) -> CompiledModule:
    return next(m for m in modules if m.is_entry_point)


def module_code(m: CompiledModule, classes: Verdicts) -> Code:
    return Code(m, None, classes)


def body(f: Func, outside: Code) -> Code:
    """The body of a function that has one, in the module with this code."""
    assert isinstance(f.info, FunctionInfo)
    found = f.info.body
    if found is None:
        raise MissingFact(line(f), f"body of {f.info.name}", "registration")
    if found.pending_macros:
        raise NotSupported(line(f), "a function changed by a macro")
    only(found, "name", "params", "return_type", "body", "defaults", "keyword_only_start",
         "num_posonly_params", "is_pure", "is_noalloc", "decorated_linkage", "names_global",
         "is_method", "declared_readonly", "emits_const",
         # How the program says of a method whether it changes its object, and who wrote it.
         "readonly_opt_out", "readonly_self", "is_macro_generated", "macro_origin",
         # Of the two methods that one stands for, how the other one differs.
         "is_auto_readonly_mutable_clone", "clone_of", "marked_return_type",
         "following_components", "auto_readonly_polarity", "auto_readonly_params_resolved")
    return Code(outside.file, found, outside.classes, outside)


def is_variable(c: Code, name: str) -> bool:
    """Whether a name is a variable of its module."""
    return name in (c.outside or c).variables


def is_named(c: Code, name: str) -> bool:
    """Whether the program has a name for a variable: not for one that holds an
    argument."""
    return c.at.name_allocator.source_name(name) is not None


def constants_of(c: Code) -> Iterator[tuple[Global, Type, TpyVarDecl]]:
    """Each `Final` of a module that is a constant, with its type and its declaration."""
    for s in c.statements:
        if isinstance(s, TpyVarDecl) and s.is_final and s.native_name is None \
                and s.init is not None:
            try:
                declared = variable_type(c, s)
                # A text that never changes is looked at where it stands, however it is declared.
                t = body_type(c, text_of(declared) or declared, line_of(s))
            except Unlowered:
                continue
            if isinstance(t, (*NUMBERS, Bool, Str)):
                yield Global(c.module, None, s.name), t, s


def global_of(c: Code, e: TpyExpr, constants: Container[Global]) -> Global | None:
    """The variable of a class that `C.n` names, or `a.n` by an object of the class, and of a
    module the one that `N` or `m.N` does, if that is one of the `constants`. None: it names
    something else."""
    found: tuple[str, str] | None = None
    if isinstance(e, TpyName):
        meant = e.default_referent
        if meant is not None:
            # It is read where its function or class is used, where its name may mean
            # something else.
            if meant.class_owner is not None:
                return _of_class(c, meant.class_owner, e, e.name)
            found = meant.module_var
        elif c.owner is not None and e.name in c.owner.class_constants:
            # Of no method: it stands in the class itself.
            return _of_class(c, c.owner, e, e.name)
        elif e.name not in c.locals:
            found = lookup_imported(c.at.ctx.module_attributes, e.name, SymbolKind.VARIABLE)
            if found is None and Global(c.module, None, e.name) in constants:
                return Global(c.module, None, e.name)
    elif isinstance(e, TpyFieldAccess):
        if e.class_constant_owner is not None:
            return _of_class(c, e.class_constant_owner, e, e.field)
        found = e.module_var_access
        if found is None and isinstance(e.obj, TpyName) and e.obj.name not in c.names:
            module = c.at.ctx.module_named_by(e.obj)
            found = (module, e.field) if module is not None else None
    if found is None:
        return None
    module, name = resolve_definer(c.at.ctx.registry, *found, SymbolKind.VARIABLE)
    of = require_current_compiler().compiled_module(module)
    place = Global(module_name(of), None, name) if of is not None else None
    if place is None or place not in constants:
        return None
    _only_named(e)
    return place


def _of_class(c: Code, owner: RecordInfo, e: TpyExpr, name: str) -> Global:
    _only_named(e)
    if owner.is_native:
        raise NotSupported(line_of(e), "a variable of a class with @native")
    of = Cls(owner, c.at)
    body_type(c, own_type(of), line_of(e))
    id = class_id(of)
    return Global(id.module, id.name, name)


def _only_named(e: TpyExpr) -> None:
    only(e, "name", "obj", "field", "is_write_target", "class_constant_owner",
         "module_var_access", "default_referent", "default_fill", "default_reads_final")


def imported_names(m: CompiledModule) -> Iterator[tuple[str, int]]:
    """The names that the imports of a file write out, each with its line: 0 for an
    import that a frontend plugin adds, which no source has."""
    for r in m.ast.import_records:
        line = r.loc.line if r.loc is not None else 0
        for _, name in r.names:
            yield name, line
        for module, alias in r.modules:
            yield alias or module.partition(".")[0], line


def imported_variables(c: Code) -> Iterator[str]:
    """The names that an import of the file brings a variable by, a star import too, whatever else
    the file binds them to."""
    modules = c.at.ctx.registry
    for r in c.file.ast.import_records:
        brought = [(name, r.from_module, of) for of, name in r.names]
        brought += [(name, of.module, of.name) for name, of in r.star_names.items()]
        for name, module, of in brought:
            found = modules.get_module(module) if module is not None and of is not None else None
            cell = found.module_attributes.get(of) if found is not None \
                and found.module_attributes is not None else None
            if cell is not None and cell.binding.kind is SymbolKind.VARIABLE:
                yield name


def refuse_declarations(of: Code) -> Iterator[NotSupported]:
    """What the file with this code declares beside functions, variables and plain classes."""
    m = of.file
    for c, at in classes_of(m):
        if why_not(c, of.classes) is not None:
            for e in refused(c, of.classes):
                yield NotSupported(e.line or at, e.what)
    for things, what in ((m.ast.protocols, "a protocol"), (m.ast.all_enums(), "an enum")):
        for thing in things:
            yield NotSupported(thing.loc.line if thing.loc is not None else None, what)
    for _, loc, *_ in m.ast.type_aliases.values():
        yield NotSupported(loc.line if loc is not None else None, "a type alias")


def classes_of(m: CompiledModule) -> Iterator[tuple[Cls, int | None]]:
    """The classes that a file defines, each with its line."""
    assert m.analyzer is not None
    for d in m.ast.all_records():
        if d.enum_companion_of is not None:
            continue  # It holds the methods of an enum, which is no class.
        info, at = m.exports.records.get(d.name), d.loc.line if d.loc is not None else None
        if info is None:
            raise MissingFact(at, f"declaration of {d.name}", "registration")
        yield Cls(info, m.analyzer), at


def usable_classes(of: Code) -> Iterator[Cls]:
    """Those that the file with this code defines and a body can have objects of."""
    return (c for c, _ in classes_of(of.file) if why_not(c, of.classes) is None)


def methods_of(of: Code) -> Iterator[Func]:
    """Those of the classes that `usable_classes` gives."""
    for c in usable_classes(of):
        yield from methods(c)


def by_definition(functions: Iterable[Func]) -> dict[int, Func]:
    """Those outside classes by the `id` of the node that defines each."""
    return {id(f.info.body): f for f in functions
            if f.owner is None and isinstance(f.info, FunctionInfo)}


def functions_of(m: CompiledModule, known: Mapping[int, Func]
                 ) -> Iterator[tuple[TpyFunction, Func | None]]:
    """The functions that a file defines; None: the compiler has not registered it. `known`:
    those of the program, `by_definition`."""
    for d in m.ast.functions:
        yield d, known.get(id(d))


def runs_modules(m: CompiledModule, s: TpyImport) -> tuple[str, ...]:
    """The modules with code of their own that an import runs."""
    info = require_current_compiler().module_info(m.name)
    if info is None:
        raise MissingFact(line_of(s), f"what the imports of {m.name} run", "the compiler")
    return next((run for i, run in info.init_calls if i is s), ())


# ---------------------------------------------------------------------- types

def body_type(c: Code, t: TpyType | None, at: int | None) -> Type:
    """The type of a value in a body. An object is a reference here: what holds one itself is
    for the lowering to say."""
    if t is None:
        raise MissingFact(at, "type of a value", "the analysis")
    if isinstance(t, (VoidType, NoneType)):
        return Unit()
    t = as_owned(t)
    bare = unwrap_qualifiers(t)
    is_object = (isinstance(bare, NominalType) and not bare.is_protocol
                 and not bare.is_value_type())
    try:
        found = type_of(bare if is_object else t, None)
    except NotSupported as e:
        plain = unwrap_ref_type(t)
        raise NotSupported(at, e.what if plain is t else f"the type {plain}") from e
    # Sema knows the numbers even where the library does not declare them.
    if isinstance(t, NominalType) and not t.is_protocol \
            and c.at.ctx.registry.get_record_for_type(t) is None:
        raise MissingFact(at, f"declaration of {t.qualified_name()}", "the library")
    if isinstance(found, BUILT):
        return found
    why = _refused_class(c, bare) if isinstance(found, ClassType) else ""
    if why is not None:
        raise NotSupported(at, f"the type {bare}{f' ({why})' if why else ''}")
    return Ref(found, readonly_access(t))


def _refused_class(c: Code, t: TpyType) -> str | None:
    """Why a body can have no objects of a class; nothing to say of one that the output
    provides. None: it can."""
    info = c.at.ctx.registry.get_record_for_type(t)
    if not isinstance(info, RecordInfo) or info.is_native:
        return ""
    return why_not(Cls(info, c.at), c.classes)


def refuse_signature(c: Code, f: Func, at: int | None) -> None:
    """A function that takes or gives something a body cannot use yet."""
    assert isinstance(f.info, FunctionInfo)
    if f.info.type_params and (not is_native(f) or _is_open(f.info.return_type)):
        raise NotSupported(at, "a generic function")
    types = [p.type for p in f.info.params]
    if is_native(f):
        # What asks for a protocol, as `len` does, takes any type that has it, and what is
        # declared with a type parameter any type at all.
        types = [t for t, (_, slot) in zip(types, params(f), strict=True)
                 if not _is_open(t) and (slot.protocol is None or not slot.readonly)]
    found = [body_type(c, t, at) for t in (*types, f.info.return_type or VoidType())]
    if is_native(f) and any(isinstance(t, Ref) for t in found):
        raise NotSupported(at, "a function with @native that takes or gives an object")


def _is_open(t: TpyType | None) -> bool:
    return t is not None and isinstance(unwrap_qualifiers(t), TypeParamRef)


def refuse_owner(c: Code, f: Func, at: int | None) -> None:
    """A method of a class that a body can have no objects of."""
    assert f.owner is not None and isinstance(f.owner.info, RecordInfo)
    body_type(c, own_type(f.owner), at)


def refuse_unmovable(c: Code, e: TpyExpr) -> None:
    """`P(1)` of a class whose objects have to stay where they are made. Where an object lives
    is decided after the lowering, and that may be a place it has to be moved to."""
    t = expression_type(c, e)
    if not t.is_movable():
        raise NotSupported(line_of(e), f"an object of {t}, which cannot be moved,")


def expression_type(c: Code, e: TpyExpr) -> TpyType:
    """What an expression settles to. A constant that is written as a sum (`constant`)
    has a type as a whole; its parts are never asked for theirs."""
    with _settled(e):
        # Without the parents of a node a part of a constant is a missing record.
        return expr_type(c.file.ast, e, None, c.at.ctx.expr_types.get)


def type_name(c: Code, e: TpyExpr) -> str:
    """The type of an expression as a message names it."""
    t = expression_type(c, e)
    return str(text_of(t) or unwrap_qualifiers(t))


@contextmanager
def _settled(e: TpyExpr) -> Iterator[None]:
    try:
        yield
    except SettledMissing as why:
        raise MissingFact(line_of(e), "settled type of a value", "the analysis") from why
    except SettledDisagree as why:
        raise MissingFact(line_of(e), "single settled type of a value", "the analysis") from why


def operands(c: Code, e: TpyBinOp) -> list[TpyType]:
    """The types of the two operands. A literal in the middle of a chained
    comparison may have another one on each side."""
    return [text_of(t) or t for t in _operands(c, e)]


def _operands(c: Code, e: TpyBinOp) -> tuple[TpyType, TpyType]:
    with _settled(e):
        left, right = operand_types(c.file.ast, e)
    return (left if left is not None else expression_type(c, e.left),
            right if right is not None else expression_type(c, e.right))


def variable_type(c: Code, s: TpyVarDecl | TpyForEach) -> TpyType | None:
    """The type that a declaration or a loop gives its variable."""
    if isinstance(s, TpyForEach):
        counted(c, s)  # Of no other loop anything is known.
        return s.step_conversion.expected if s.step_conversion else s.elem_type
    init = expression_type(c, s.init) if s.init is not None else None
    if init is not None:
        init = text_of(init) or init
    # An IdentityMap has what is asked of it, but is no Mapping.
    found = declared_bound_type(s, c.at.ctx.var_types, init)  # type: ignore[arg-type]
    said = settled_decl_type(s, c.at.ctx.var_types)  # type: ignore[arg-type]
    if found is not None and not found.is_value_type() \
            and any(isinstance(t, TpyType) and readonly_access(t) for t in (said, init)):
        # What a name refers to is told without it.
        return ReadonlyType(found)
    if s.type is None and found is not None:
        # The view is the analysis' own choice. One that the program asks for is refused where
        # it comes from.
        return text_of(found) or found
    return found


def step_type(s: TpyForEach) -> TpyType | None:
    """The type of the numbers that a loop goes over. Its variable can have a wider one."""
    return s.step_conversion.actual if s.step_conversion else s.elem_type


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


# ----------------------------------------------------------------- operations

@dataclass(frozen=True)
class Picked:
    """The method that the analysis picked for an operator.

      `left`, `right`: the types it takes the two operands as.
      `on_left`: it belongs to the left operand, not to the right one.
      `negated`: the operator is true where the method says false.
    """
    method: FunctionInfo
    left: TpyType | None
    right: TpyType | None
    on_left: bool
    negated: bool = False


def picked(c: Code, e: TpyBinOp | TpyAugAssign) -> Picked:
    if e.resolved_binop is None and isinstance(e, TpyAugAssign):
        _refuse_operands(c, e)
    if e.resolved_binop is None:
        raise MissingFact(line_of(e), f"method of the operator {e.op}", "the analysis")
    found = _taken(e.resolved_binop)
    return _text_beside_view(c, e, (found.left, found.right)) or found


def _refuse_operands(c: Code, e: TpyAugAssign) -> None:
    """Of `s += n` with a text the analysis says nothing where it refuses `s + n`
    (BUGS.md#text-aug-assign-operands-unchecked): the same error here."""
    line = line_of(e)
    if isinstance(body_type(c, expression_type(c, e.target), line), (Str, Bytes)):
        types = (c.at.ctx.expr_types.get(x) or expression_type(c, x) for x in (e.target, e.value))
        left, right = (c.at.compat.call_type_text(t) for t in types)
        raise Invalid(line, f"Invalid operand types for '{op_spelling(e.op)}': {left} and {right}")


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
    if s.stored_value is None or isinstance(s.stored_value, TpyBinOp):
        return None
    if not isinstance(s.stored_value, TpyCoerce):
        raise NotSupported(line_of(s), f"what {s.op}= stores")
    return s.stored_value.expected_type


def _taken(found: ResolvedBinop) -> Picked:
    on_left = found.receiver_of(True, False)
    return Picked(found.method.root, found.operand_slot(on_left),
                  found.operand_slot(not on_left), on_left)


def compared(c: Code, e: TpyBinOp) -> Picked:
    """The method behind a comparison, which takes two numbers as the same type. Where the
    analysis picked none, nothing here makes up for that."""
    text = _text_beside_view(c, e, _operands(c, e))
    if text is not None:
        return text
    found = c.at.ctx.operations.get(e)
    if found is None:
        raise MissingFact(line_of(e), f"record of the comparison {e.op}", "the analysis")
    if (found.how is not CompareHow.METHOD or found.call is None
            or found.left_first is not None):
        raise NotSupported(line_of(e), "a comparison of {} and {}".format(
            *map(unwrap_qualifiers, operands(c, e))))
    return replace(_taken(found.call), negated=found.negated)


def _text_beside_view(c: Code, e: TpyBinOp | TpyAugAssign, operands: Iterable[TpyType | None]
                      ) -> Picked | None:
    """What compares or joins two texts, or two bytes, of which the analysis holds one as a view:
    the method of `str` or `bytes`, not the one of the view that it looked for."""
    found = [t for t in operands if t is not None]
    views = [t for t in map(text_of, found) if t is not None]
    if not views or any((text_of(t) or unwrap_qualifiers(t)) != views[0] for t in found):
        return None
    record = c.at.ctx.registry.get_record_for_type(views[0])
    for f in record.methods.get(BINOP_TO_METHOD[e.op], ()) if record is not None else ():
        if [unwrap_qualifiers(p.type) for p in f.params] == views[:1]:
            return Picked(f.root, views[0], views[0], True)
    raise MissingFact(line_of(e), f"method of the operator {e.op}", "the library")


# ---------------------------------------------------------------------- truth

@dataclass(frozen=True)
class Truth:
    """How the truth of an object is found out.

      `method`: its `__bool__` or `__len__`; None: it has neither, and is true.
      `check`: the function that makes a bool of what the method gives; None: that is one.
    """
    method: FunctionInfo | None
    check: FunctionInfo | None = None


def truth(e: TpyExpr, by: TpyExpr) -> Truth:
    """That of the object which `e` gives. The analysis notes it there, or at what tests it."""
    line = line_of(e)
    found = next((t for t in (e.truth_test, by.truth_test) if t is not None and t.operand is e),
                 None)
    if found is None:
        raise MissingFact(line, "truth test of an object", "the analysis")
    if found.always_true:
        return Truth(None)
    test = found.test
    if isinstance(test, TpyTruthResult) and isinstance(test.call, TpyMethodCall):
        method, check = test.call.resolved_function_info, test.checked
        if method is not None and check is test.call:
            return Truth(method.root)
        if method is not None and isinstance(check, TpyCall) and check.args == [test.call] \
                and check.resolved_function_info is not None:
            return Truth(method.root, check.resolved_function_info.root)
    raise NotSupported(line, "the truth of anything but a bool")


# -------------------------------------------------------------------- objects

@dataclass(frozen=True)
class Element:
    """The methods that read and store the element `a[k]`, each None where it is not called, and
    the types that they take the key as."""
    get: FunctionInfo | None
    set: FunctionInfo | None
    get_key: TpyType | None
    set_key: TpyType | None


def element(e: TpySubscript) -> Element:
    only(e, "obj", "index", "dunders", "written_index", "setitem_index", "const_dunders",
         "is_write_target", "is_aug_target")
    def key(method: FunctionInfo | None) -> TpyType | None:
        return method.params[0].type if method is not None else None
    get, set = e.dunders.get, e.dunders.set
    return Element(get.root if get is not None else None, set.root if set is not None else None,
                   key(get), key(set))


def for_readonly(c: Code, method: FunctionInfo) -> FunctionInfo:
    """Of the two methods that one stands for the one for a readonly object, else the method."""
    if not method.is_auto_readonly_mutable_clone:
        return method
    assert method.owning_type_qname is not None
    of = c.at.ctx.registry.find_record_by_qname(method.owning_type_qname)
    assert of is not None
    return next(m.root for m in of.methods[method.name] if not m.is_auto_readonly_mutable_clone)


def taken(c: Code, holder: TpyStmt | TpyCall | TpyMethodCall, *role: str | int | None) -> Answer:
    """How the place at `holder` that is to have an object of its own, or that names one, gets
    what it is given: as a new object, one that is moved there, a copy, or only shared."""
    found = c.file.ast.takings.get(holder, {}).get(role)
    answers = found.answers if found is not None else None
    if answers is None or [path for path, _ in answers] != [()]:
        raise MissingFact(line_of(holder), "answer whether an object is new, moved, copied or "
                                           "shared", "the analysis")
    return answers[0][1].answer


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


# A call as `f(x)`, or as `m.f(x)` through a module: there `obj` names the module.
Call: TypeAlias = TpyCall | TpyMethodCall
_CALLED = ("func", "obj", "method", "user_module_call", "builtin_module_call", "args", "binding",
           "resolved_function_info", "resolved_import")


def is_call(e: TpyExpr) -> TypeGuard[Call]:
    """Whether it calls what a name means, not a method of an object."""
    return isinstance(e, TpyCall) or isinstance(e, TpyMethodCall) and (
        e.user_module_call is not None or e.builtin_module_call is not None)


def callee(e: Call) -> FunctionInfo | None:
    """The function or method that is called, of `P(1)` the `__init__`. None: the class
    declares none, and takes nothing."""
    if is_call(e):
        only(e, *_CALLED)
    else:
        only(e, "obj", "method", "args", "binding", "resolved_function_info", "const_receiver")
    found = e.resolved_function_info
    if found is None:
        raise MissingFact(line_of(e), "function that is called", "the analysis")
    if found.is_constructor and found.root.name != "__init__":
        return None
    if found.root is not found and not found.is_constructor:
        raise NotSupported(line_of(e), "a call of a generic function")
    return found.root


def judged(e: TpyExpr) -> tuple[TpyExpr | None, object] | None:
    """Of the default of a field or a parameter the constant that it names, as it is written, and
    its value. Of anything else None, as of what a `Final` starts with."""
    found = judged_of(e)
    if found is None:
        return None
    named = default_read(e) if found.ref is not None else None
    if isinstance(named, TpyName) and named.default_referent is None:
        raise MissingFact(line_of(e), f"what {named.name} means in a default", "sema")
    return named, found.value if found.has_value else None


def default_of(f: FunctionInfo, k: int) -> TpyExpr | None:
    """That of the parameter with the number `k`, `self` not counted. None: it has none."""
    return f.params[k].default_expr


def converted(e: Call) -> TpyExpr | None:
    """The `x` of `int64(x)`: what the constructor of a class is given, where that is one
    value. Whether the class is a number type its own type says."""
    found = e.resolved_function_info
    # A function outside a class may be called `__init__`, too.
    if (found is None or found.name != "__init__" or found.owning_type_qname is None
            or len(e.args) != 1):
        return None
    only(e, *_CALLED, "inferred_type_args")
    return e.args[0]


def arguments(e: Call) -> list[Argument]:
    """One for every parameter but `self`, in their order. `turn`: when Python runs it:
    first those by position, then those by name as they are written."""
    fi, binding = callee(e), e.binding
    if fi is None:
        return []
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
