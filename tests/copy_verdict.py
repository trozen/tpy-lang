"""Holds what sema recorded about copies (`TpyModule.takings`) against the
copies the C++ makes, for every module a case generates.

The lowering names the place a value goes to only while it runs
(`Slot.boundary`), so `recording` keeps, for the time of the emission, the
plan each `convert` returned and the parse node each lowered expression came
from, on the THIR nodes themselves. `check_module` then walks the lowered
module for the copies it builds (`_Copies`), adds the ones the callee makes of
an argument (`callee_copies`), and at every place and element path expects

- one copy of a part recorded COPIED, plus one where the program writes
  `copy()`, and none of any other;
- printed words for a part recorded COPIED.

A closure's captures (`_Captures`) are read off its C++ capture list and the
binding each entry names: a capture recorded as a copy the types leave open
(`PartAnswer.hedged`) may be either.

A `Finding` says which way the two differ. It names a filed bug, at its line
(`# tpyc: copy_gap(slug, direction, place)`) or in `copy_verdict_known.txt`,
else the case fails; each of those covers one finding.

It tells copied from not copied. It does not tell apart a part recorded new,
moved or shared, nor whether a moved one is moved in C++ or only not copied.

What it does not see:

- a diagnostic printed for a part that is not copied. A copied part's words are
  looked up by line and text, so two parts of one line that print the same
  words answer for each other;
- a missing entry where no copy shows at the place: the value is moved, shared
  or new, or the callee alone copies it. Only the presence check
  (`tpyc/sema/taking_presence.py`) sees those;
- the copy a callee makes of a select lent to it (`D(f=p if c else q)`): a part
  recorded COPIED there is found missing;
- the same for an object lent to it through a pointer (`D(p=x)` of an `x` out
  of a `list[Ptr[P]]`);
- copies no place takes: the elements of `xs + ys` and of `xs.copy()`, a key
  stored by `d[k] = v`, `d.setdefault`, `d.update` or `|=`
  (BUGS.md#dict-key-store-copy-unwarned), one `Any` stored in another
  (BUGS.md#any-to-any-store-copies-silently), one `Callable` in another
  (BUGS.md#stateful-callable-store-copy-silent);
- the copy a braced C++ list makes out of each element of a list, dict or set
  literal: it shows as part of the literal
  (BUGS.md#list-literal-record-copy-hook-runs,
  BUGS.md#list-literal-owned-elem-initializer-copy);
- how many slots a list repeat fills: it copies its element once, for all;
- whether an iterator of tuples, or one a runtime function returns, builds its
  step or lends a stored one: the type is the same, so the callee's copies are
  listed as unknown;
- a local bound to one of two owned tuples, and a `match` capture in a
  generator: no place takes either;
- the copies the class and frame skeletons print;
- the state a captured callable copies with it where its signature names no
  reference type (BUGS.md#stateful-callable-store-copy-silent);
- `tests/interop` cases, `error_` cases, and a run that updates snapshots.
"""

from __future__ import annotations

import contextlib
import dataclasses
import enum
import re
import sys
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import NamedTuple

import tpyc.codegen_cpp.generator  # noqa: F401 -- binds the hooked names
import tpyc.thir.lower  # noqa: F401
from tpyc.modules.type_resolution import (get_iterable_element_type,
                                          owning_element_slot)
from tpyc.parse import nodes as P
from tpyc.parse.parser import split_source_lines
from tpyc.sema import capture_copies, taking_presence
from tpyc.sema.context import SemanticContext
from tpyc.sema.own_copy import reference_source_params
from tpyc.sema.pending_num import at_path
from tpyc.sema.takings import Answer, PartAnswer, Taking
from tpyc.thir import nodes as T
from tpyc.thir.frame import AwaitKind, THIRAwaitSuspension
from tpyc.thir.lower import convert as _convert
from tpyc.thir.lower import expressions as _expressions
from tpyc.thir.lower import statements as _statements
from tpyc.thir.lower.predicates import copy_call_arg
from tpyc.thir.lower.storage import copy_runs_hook
from tpyc.thir.nodes import Form
from tpyc.thir.source import BindingForm, Held, Source
from tpyc.type_def_registry import (ParamPassing, has_view_param_form,
                                    is_dict, is_list, is_set)
from tpyc.typesys import (CallableType, NominalType, OptionalType, OwnType,
                          RecursiveAliasInstanceType, TpyType,
                          TypeParamRef, UnionType, contains_reference_type,
                          is_protocol_type, is_value_type_bound,
                          pointer_repr_optional, union_borrow_form,
                          unwrap_own, unwrap_qualifiers, unwrap_readonly,
                          unwrap_ref_type)
from tpyc.value_category import (bare_tuple, consuming_iter_of,
                                 is_reference_leaf, peel_value_wrappers,
                                 reference_paths, select_arms)

KNOWN_FILE = Path(__file__).resolve().parent / "copy_verdict_known.txt"


# --- what the lowering says while it runs ------------------------------------

# Attributes `recording` leaves on the THIR nodes (which carry no such field).
_EXPR = "_copy_verdict_expr"
_PLANS = "_copy_verdict_plans"
# On a closure: its parse node, and per captured name the C++ name and the
# binding the capture list spelled it from, with the type of the value where a
# lambda captures the alias of one narrowed around it.
_CAPTURES = "_copy_verdict_captures"


def _bindings(original: object) -> list[tuple[object, str]]:
    """Every module attribute of the compiler bound to `original`: the hooked
    functions are imported by name."""
    return [(mod, name) for key, mod in list(sys.modules.items())
            if key.startswith("tpyc.") and mod is not None
            for name, value in list(vars(mod).items()) if value is original]


_LOWER, _CONVERT, _REPLACE = (_expressions._lower_expr, _convert.convert,
                              dataclasses.replace)
_LAMBDA, _NESTED_DEF = (_expressions._lower_lambda_impl,
                        _statements._lower_nested_def)
_SITES = [(fn, _bindings(fn)) for fn in (_LOWER, _CONVERT, _REPLACE, _LAMBDA,
                                         _NESTED_DEF)]


def _lower_expr(expr, *args, **kw):
    lowered = _LOWER(expr, *args, **kw)
    if _EXPR not in vars(lowered):
        object.__setattr__(lowered, _EXPR, expr)
    return lowered


def _converted(expr, slot, types, **kw):
    plan = _CONVERT(expr, slot, types, **kw)
    if not isinstance(plan, _convert.Refuse):
        seen = vars(plan.expr).get(_PLANS, ())
        object.__setattr__(plan.expr, _PLANS, (*seen, (slot, plan, expr)))
    return plan


def _lambda(e, lc, declared, **kw):
    lowered = _LAMBDA(e, lc, declared, **kw)
    _note_captures(lowered, e, lc, {
        name: (alias, declared.get(name))
        for name, alias in lc.narrow.narrowed.items()})
    return lowered


def _nested_def(stmt, scope):
    lowered = _NESTED_DEF(stmt, scope)
    _note_captures(lowered, stmt, scope.lc, {})
    return lowered


def _note_captures(lowered, closure, lc, narrowed: dict[str, tuple]) -> None:
    held = {}
    for name in closure.captured_names:
        cpp, t = narrowed.get(name) or (
            T.THIRName.spell(name, lc.name_cpp(name)), None)
        held[name] = cpp, lc.binding(name), t
    object.__setattr__(lowered, _CAPTURES, (closure, held))


def _replaced(obj, /, **changes):
    new = _REPLACE(obj, **changes)
    if isinstance(obj, T.THIRExpr):
        for attr in (_EXPR, _PLANS, _CAPTURES):
            if attr in vars(obj) and attr not in vars(new):
                object.__setattr__(new, attr, vars(obj)[attr])
    return new


@contextlib.contextmanager
def recording() -> Iterator[None]:
    """Keeps what the lowering decides per value for `check_module`."""
    hooks = (_lower_expr, _converted, _replaced, _lambda, _nested_def)
    try:
        for (_, sites), hook in zip(_SITES, hooks):
            for mod, name in sites:
                setattr(mod, name, hook)
        yield
    finally:
        for original, sites in _SITES:
            for mod, name in sites:
                setattr(mod, name, original)


# The attribute that keeps, on a context, the words settlement printed, each
# with its diagnostic. Hooked for good: a compile server analyzes library
# modules before any case runs.
_WORDS = "_copy_verdict_words"
_COPY_DIAGNOSTIC = SemanticContext.copy_diagnostic


def _copy_diagnostic(self, entry, note):
    diag = _COPY_DIAGNOSTIC(self, entry, note)
    vars(self).setdefault(_WORDS, []).append((entry, diag))
    return diag


SemanticContext.copy_diagnostic = _copy_diagnostic


# On a closure's parse node: the text of the copy warning per captured name.
_CAPTURE_WORDS = "_copy_verdict_capture_words"


def _noting_words(message):
    def noted(closure, name, *args):
        text = message(closure, name, *args)
        vars(closure).setdefault(_CAPTURE_WORDS, {})[name] = text
        return text
    return noted


for _words in ("copy_message", "sibling_copy_message"):
    setattr(capture_copies, _words,
            _noting_words(getattr(capture_copies, _words)))


# --- places ------------------------------------------------------------------

class Place(NamedTuple):
    holder: object
    role: tuple
    path: tuple = ()

    def at(self, path: tuple) -> 'Place':
        return self._replace(path=self.path + path)

    def __str__(self) -> str:
        at = f" at {'.'.join(map(str, self.path))}" if self.path else ""
        name = self.role[0]
        # A parameter's index says which argument, a capture's name which
        # variable; a literal's is noise.
        index = f" {self.role[1]}" if name in ("param", "capture") else ""
        return f"{type(self.holder).__name__}.{name}{index}{at}"


class _Places:
    """Which place of a module took each expression."""

    def __init__(self, module) -> None:
        self.takings = module.ast.takings
        self.analyzer = module.analyzer
        self.tree = taking_presence.reached(module.analyzer.ctx, module.ast)
        self.copied = {id(arg) for n in self.tree
                       if (arg := copy_call_arg(n, self.analyzer)) is not None}
        self._of: dict[int, Place] = {}
        # A walrus's value goes to its binding, the walrus to the place
        # around it.
        entries = [(Place(holder, role), taking) for holder, roles in
                   self.takings.items() for role, taking in roles.items()]
        entries.sort(key=lambda e: not isinstance(e[0].holder, P.TpyNamedExpr))
        for place, taking in entries:
            for e in (taking.source, self._written(place)):
                self._note(e, place)

    @staticmethod
    def _written(place: Place) -> object:
        """The expression the program writes at `place`, whose wrappers the
        entry's source may lack."""
        name, i = place.role
        value = getattr(place.holder, "args" if name == "param" else name,
                        None)
        if isinstance(value, (list, tuple)):
            return value[i] if i is not None and i < len(value) else None
        return value

    def _note(self, e: object, place: Place) -> None:
        if not isinstance(e, P.TpyExpr):
            return
        read = peel_value_wrappers(e)
        for x in (e, read):
            self._of.setdefault(id(x), place)
        for i, m in enumerate(read.elements if isinstance(
                read, P.TpyTupleLiteral) else ()):
            self._note(m, place.at((i,)))
        for arm in select_arms(read) or ():
            self._note(arm, place)
        self._note(copy_call_arg(read, self.analyzer), place)

    def taking(self, place: Place | None) -> Taking | None:
        return place and self.takings.get(place.holder, {}).get(place.role)

    def of(self, exprs: Iterable[object]) -> Place | None:
        """The place that took one of `exprs`, the outermost first."""
        return next((self._of[id(e)] for e in exprs if id(e) in self._of),
                    None)

    def spelled(self, exprs: Iterable[object]) -> bool:
        """Whether the program writes the copy of `exprs` (`copy()`)."""
        return any(id(e) in self.copied or isinstance(e, P.TpyExpr) and
                   copy_call_arg(e, self.analyzer) is not None for e in exprs)


# --- copies ------------------------------------------------------------------

class CopyOp(NamedTuple):
    """One object C++ builds as a copy of one the program can reach."""
    place: Place | None
    # The lowered node that makes it: a conversion's plan, the node it became
    # and the slot constructed from that node describe one copy. Inverted for
    # the copy a repeat makes of what that node builds.
    node: int
    line: int | None
    type: TpyType | None
    # The program writes it (`copy()`).
    spelled: bool
    # An existing object handed to a call as it is: the callee copies it or
    # not (`callee_copies`).
    lent: bool


def _unwrapped(t: TpyType | None) -> TpyType | None:
    return None if t is None else unwrap_qualifiers(t)


# A read of storage that is not the value's own to give, by the node that
# builds the value around it.
_BUILT = (T.THIRMove, T.THIRCopy, T.THIRFormConvert, T.THIRUnionConvert,
          T.THIRTempRead, T.THIRDecayCopy, T.THIRRecordCopy, T.THIRCoerce,
          T.THIRIfExpr, T.THIRHold)
_COPIERS = (T.THIRCopy, T.THIRRecordCopy, T.THIRFormConvert, T.THIRDecayCopy)
_CALLS = (T.THIRCall, T.THIRMethodCall)
# Wraps the pointer to an argument its parameter takes an Optional of.
_LENDERS = (T.THIROptionalPtrArg,)
# The fields through which a node's value is its child's.
_SAME_VALUE = frozenset((
    "value", "expr", "init", "then", "orelse", "lhs", "rhs", "read", "write",
    "body", "capture", "materialize", "deferred"))
_TABLES = ("thir_functions", "thir_constructors", "thir_resumables",
           "_thir_top_level", "thir_inherited_constructors", "final_inits",
           "defaults")


def _constructs_copy(node: object) -> bool:
    """`P(x)`, the copy construction a `copy()` or a tuple's element is
    lowered to: a call in the tree, no argument in the program."""
    return isinstance(node, T.THIRCall) and node.callee == "copy" and (
        node.cpp_template is not None)


def _borrow_spelled(cpp: str | None) -> bool:
    return cpp is not None and any(
        s in cpp for s in ("&", "*", "_or_ptr_t", "_or_ref", "RefAdapter"))


def _element_place(node: T.THIRContainerLiteral, field: str, i: int
                   ) -> Place | None:
    """The place of element `i` in the literal `node` was lowered from."""
    match vars(node).get(_EXPR):
        case P.TpyArrayLiteral() | P.TpySetLiteral() as literal:
            return Place(literal, ("elements", i))
        case P.TpyDictLiteral() as literal:
            return Place(literal, ("keys" if field == "elements"
                                   else "values", i))
    return None


def at_slot(slot, own: Place | None) -> Place | None:
    return own if slot.boundary is None else Place(
        slot.boundary.holder, slot.boundary.role, slot.path)


class _Copies:
    """The copies of one lowered module."""

    def __init__(self, places: _Places, ctx) -> None:
        self.places, self.ctx = places, ctx
        self.found: list[CopyOp] = []
        self.seen: set[int] = set()
        self.line: int | None = None
        self.spelled = False
        self.captures = _Captures(self, ctx)
        self.scopes = sorted(
            (n for n in places.tree
             if isinstance(n, (P.TpyFunction, P.TpyRecord)) and n.loc),
            key=lambda n: n.loc.line)

    def of(self, lowered) -> list[CopyOp]:
        for name in _TABLES:
            self._walk(getattr(lowered, name, None))
        return self.found

    def _observable(self, t: TpyType | None) -> bool:
        """Whether a copy of a `t` copies an object, as the parameters in
        scope bound it."""
        t = _unwrapped(t)
        if isinstance(t, OptionalType):
            # `Own[P] | None` reads as a value of its own.
            return self._observable(t.inner)
        if t is None or not (reference_paths(t) if bare_tuple(t)
                             else is_reference_leaf(t)):
            return False
        params = reference_source_params(t)
        return not params or not all(map(self._value_bound, params))

    def _value_bound(self, name: str) -> bool:
        """Whether the type parameter `name` at the current line is bounded by
        `ValueType`; the context answers it only during analysis."""
        bounds = [node.type_param_bounds for node in self.scopes
                  if node.loc.line <= (self.line or 0) <= node.loc.end_line
                  and name in node.type_params]
        return bool(bounds) and is_value_type_bound(bounds[-1].get(name))

    @staticmethod
    def _points(source: Source | None, path: tuple) -> bool:
        """Whether the tuple element at `path` is stored as a pointer."""
        for i in path:
            if not isinstance(source, Source) or not source.elems:
                return False
            source = source.elems[i]
        return source.pointer_held

    @staticmethod
    def _owned(t: TpyType) -> bool:
        return isinstance(t.inner if isinstance(t, OptionalType) else t,
                          OwnType)

    @staticmethod
    def _exprs(node: T.THIRExpr) -> tuple:
        """The parse nodes `node`'s value was lowered from, outermost first."""
        out: list = []
        while isinstance(node, T.THIRExpr):
            expr = vars(node).get(_EXPR)
            if expr is not None and all(expr is not e for e in out):
                out.append(expr)
            if isinstance(expr, P.TpyNamedExpr):
                # Reads its name; the value under it went to the binding.
                break
            if _constructs_copy(node):
                node = node.args[0]
                continue
            if expr is None and isinstance(node, T.THIRTupleLiteral):
                # Built out of a whole tuple, read element by element.
                node = node.elements[0] if node.elements else None
                continue
            node = next((v for f in ("value", "expr")
                         if isinstance(v := getattr(node, f, None),
                                       T.THIRExpr)),
                        node.receiver if expr is None and isinstance(
                            node, T.THIRSubscript) else None)
        return tuple(out)

    @staticmethod
    def _maker(node: T.THIRExpr, path: tuple) -> T.THIRExpr:
        """The node that builds the part at `path` of the object `node`
        renders."""
        while True:
            if path and isinstance(node, (T.THIRTupleLiteral,
                                          T.THIRBorrowTupleLiteral)):
                node, path = node.elements[path[0]], path[1:]
            elif isinstance(node, (T.THIRInlineTemp, T.THIRCoerce,
                                   T.THIRArgTemp, T.THIRHold)):
                node = next(v for f in ("body", "init", "expr", "value")
                            if (v := getattr(node, f, None)) is not None)
            elif (isinstance(node, _COPIERS + (T.THIRUnionConvert,))
                  and not isinstance(node.value, _COPIERS)
                  and not _constructs_copy(node.value)):
                # The plan stands at the read, the copy it asks for around it.
                node = node.value
            else:
                return node

    def _emit(self, node: T.THIRExpr, own: Place | None, line,
              t: TpyType | None, path: tuple = (), *, lent: bool = False
              ) -> None:
        """`node` holds a copy at `path`, for the place `own` stands for."""
        read = getattr(node, "value", node) if isinstance(
            node, _COPIERS) else node
        if isinstance(read, T.THIRFieldAccess) and read.source.temporary:
            # An xvalue: whatever is built from it moves.
            return
        exprs = self._exprs(node)
        place = own and own.at(path)
        if place is None or not self.places.takings.get(place.holder):
            place = self.places.of(exprs) or place
        self.found.append(CopyOp(
            place, id(self._maker(node, path)), line, t,
            self.spelled or self.places.spelled(exprs), lent))

    def _lend(self, value: T.THIRExpr, own: Place | None, line,
              passing: ParamPassing | None) -> None:
        """The argument `value` reaches its callee as the object it is."""
        place = own or self.places.of(self._exprs(value))
        taking = self.places.taking(place)
        if (taking is not None and not self._unrecorded(place)
                and not isinstance(value, T.THIRCoerce)
                and passing in (ParamPassing.CONST_REF, ParamPassing.MUT_REF)
                and not owning_element_slot(unwrap_own(taking.slot),
                                            self.ctx.registry)):
            # A member lent at a parameter of its recursive alias refers to the
            # caller's; a conversion copies it into a temporary of the alias.
            return
        self._emit(value, own, line, value.result_type, lent=True)

    def _unrecorded(self, place: Place | None) -> bool:
        """Whether sema gives the lowering no record of what `place` takes:
        the C++ type or call it goes to builds an object of its own."""
        taking = self.places.taking(place)
        # What a raised walrus binds has a record, the binding's.
        return taking is not None and self._owned_at(place) and (
            place.role[0] == "raise_expr" or peel_value_wrappers(
                taking.source) not in self.ctx.source_records)

    def _keep(self, value: T.THIRExpr, line) -> None:
        """`value` goes to a place without a record (`_unrecorded`): a thrown
        exception, a `std::function`."""
        arms = [value]
        while any(isinstance(x, T.THIRIfExpr) for x in arms):
            arms = [y for x in arms for y in (
                (x.then, x.orelse) if isinstance(x, T.THIRIfExpr) else (x,))]
        if any(map(self._existing_value, arms)):
            self._emit(value, None, line, value.result_type)

    def _existing(self, node: T.THIRExpr) -> bool:
        """Whether `node` reads an object that lives on."""
        source = node.source if isinstance(node.source, Source) else (
            node.uncoerced.source)
        if not isinstance(source, Source):
            return False
        if isinstance(node, _CALLS):
            return not source.prvalue or (
                source.held is Held.BORROWED
                and bare_tuple(node.result_type) is None)
        return not source.prvalue and _convert._existing_object(source)

    def _owned_at(self, place: Place | None) -> bool:
        taking = self.places.taking(place)
        return bool(taking) and isinstance(taking.slot, OwnType)

    @staticmethod
    def _open_optional(t: TpyType | None) -> bool:
        t = _unwrapped(t)
        return (isinstance(t, OptionalType)
                and isinstance(_unwrapped(t.inner), TypeParamRef))

    @staticmethod
    def _pointer(node: T.THIRExpr) -> bool:
        """Whether `node` renders the pointer form of a borrowed Optional or
        union, whose copy still refers to the object."""
        return (isinstance(_unwrapped(node.result_type),
                           (OptionalType, UnionType))
                and node.form is Form.BORROW)

    @staticmethod
    def _read(value: object) -> object:
        """`value` past the member construction of a union and past the
        binding a walrus makes."""
        while True:
            if (isinstance(value, T.THIRCoerce)
                    and value.coercion_name == "union_member"):
                value = value.expr
            elif isinstance(value, T.THIRWalrus) and value.read is not None:
                value = value.read
            else:
                return value

    def _existing_value(self, value: object) -> bool:
        value = self._read(value)
        return (isinstance(value, T.THIRExpr)
                and not isinstance(value, _BUILT)
                and self._observable(value.result_type)
                and self._existing(value))

    def _stores(self, node) -> Iterator[tuple[str, T.THIRExpr, tuple]]:
        """The children `node` constructs an object of its own from, each
        with its element path, or its place."""
        match node:
            case T.THIRContainerLiteral():
                for f in ("elements", "values"):
                    for i, x in enumerate(getattr(node, f) or ()):
                        yield "element", x, _element_place(node, f, i) or ()
            case T.THIRTupleLiteral():
                # Reads the conversion of a whole tuple built are in its plan;
                # `copy((1, p))` is the literal itself.
                if (not vars(node).get(_PLANS)
                        or self.places.spelled((vars(node).get(_EXPR),))):
                    whole = bare_tuple(node.result_type)
                    for i, x in enumerate(node.elements):
                        # A view of an object at a `Span` element copies none,
                        # a `Callable` element holds the object it is given.
                        if whole is None or self._observable(
                                et := whole.element_types[i]) or isinstance(
                                _unwrapped(et), CallableType):
                            yield "element", x, (i,)
            case T.THIRBorrowTupleLiteral() if node.form is not Form.BORROW:
                for i, x in enumerate(node.elements):
                    if not (node.addr_of[i] or isinstance(x.source, Source)
                            and x.source.pointer_held):
                        yield "element", x, (i,)
            case T.THIRCompInsert():
                for x in (node.element, node.key, node.value):
                    yield "element", x, ()
            case T.THIRArrayComprehension():
                yield "element", node.element, ()
            case T.THIRListRepeat():
                for x in node.elements:
                    yield "element", x, ()
            case T.THIRVarargArray():
                for x in () if node.is_ref else node.elements:
                    yield "element", x, ()
            case T.THIRSliceAssign():
                if any(self._observable(a) for a in getattr(
                        _unwrapped(node.value.result_type), "type_args", ())
                       if isinstance(a, TpyType)):
                    yield "slot", node.value, ()
            case T.THIRFrameSlotWrite() if self._holds_result(node):
                pass
            case T.THIRSlotEmplace() | T.THIRFrameSlotWrite() | T.THIRSetItem():
                yield "slot", node.value, ()
            case T.THIRMilInit():
                if not node.move:
                    yield "slot", node.value, ()
            case T.THIRErrorReturnBind():
                if (node.binding is not None and node.binding.owns
                        or not isinstance(node.target, (T.THIRName,
                                                        type(None)))):
                    yield "slot", node.call, ()
            case T.THIRArgTemp():
                if not (node.addr_of or node.held
                        or _borrow_spelled(node.cpp_type)):
                    yield "temporary", node.init, ()
            case T.THIRInlineTemp():
                if not (node.addr_of or node.cpp_type is None
                        or _borrow_spelled(node.cpp_type)):
                    yield "temporary", node.value, ()
            case T.THIRWalrus():
                if (node.binding is not None and node.binding.owns
                        and not _borrow_spelled(node.cpp_type)):
                    yield "local", node.value, ()
            case T.THIRVarDecl() | T.THIRPtrLocalDecl():
                # A borrowed local's type is spelled without its `&` or `*`.
                if (node.init is not None and node.cpp_type is not None
                        and not _borrow_spelled(node.cpp_type)
                        and (node.form is not Form.BORROW
                             if isinstance(node, T.THIRVarDecl) else
                             node.binding is not None and node.binding.owns)):
                    yield "local", node.init, ()
                elif (isinstance(node.init, _CALLS) and node.cpp_type is None
                        and node.binding is not None and node.binding.owns):
                    yield "local", node.init, ()
            case T.THIRAssign():
                if (not isinstance(node.target, T.THIRName)
                        or node.binding is not None and node.binding.owns
                        # `opt_val_or_ptr_t<T>`: a pointer at a class.
                        and not self._open_optional(node.target.result_type)):
                    yield "slot", node.value, ()
                elif (node.binding is not None
                        and node.binding.form is BindingForm.BORROW_TUPLE):
                    yield "mixed", node.value, ()
            case T.THIRCoerce():
                if (node.coercion_name in ("into_any", "into_dyn_adapter")
                        and not _borrow_spelled(node.wrap)
                        and not (node.coercion_name == "into_any"
                                 and self._pointer(node.expr))):
                    yield node.coercion_name, node.expr, ()

    def _repeat_copies(self, node: T.THIRListRepeat, own: Place | None,
                       line) -> None:
        """The copies a repeat built as a container makes of its elements,
        one into every slot. An existing object is copied into the element
        list before that, and shows there as a store: how many slots there
        are is no part of the record."""
        if node.lazy or node.array_size_cpp == "0":
            return
        repeat = vars(node).get(_EXPR)
        for i, x in enumerate(node.elements):
            at = (Place(repeat, ("elements", i))
                  if isinstance(repeat, P.TpyListRepeat) else own)
            whole = bare_tuple(x.result_type)
            for path in reference_paths(whole) if whole else ((),):
                t = at_path(whole, path) if whole else x.result_type
                part, below = x, path
                while below and isinstance(part, T.THIRTupleLiteral):
                    part, below = part.elements[below[0]], below[1:]
                made = self._maker(part, below)
                stored = (self._existing_value(made)
                          and not self.places.spelled(self._exprs(part)))
                # A literal of an observable type is `None`.
                if self._observable(t) and not stored and not isinstance(
                        made, T.THIRLiteral):
                    self.found.append(CopyOp(
                        at and at.at(path), ~id(made), line, t, False,
                        False))

    def _holds_result(self, node: T.THIRFrameSlotWrite) -> bool:
        """`y = f(x)` of an open `T`: the frame's field is `val_or_ref_t<T>`,
        a reference at a class."""
        return any(node.name in names and func.loc.line <= (self.line or 0)
                   <= func.loc.end_line for func, names in
                   self.ctx.val_or_ref_frame_locals.items())

    def _awaited(self, node: THIRAwaitSuspension, line) -> None:
        """`return await f()`: the frame builds the result it owns out of
        what a borrowing coroutine lends."""
        fi = getattr(node.operand_expr, "resolved_function_info", None)
        result = fi and fi.async_inner_return
        if (result is not None and not isinstance(result, OwnType)
                and self._observable(result)):
            place = Place(node.return_stmt, ("value", None))
            if self._owned_at(place):
                self.found.append(CopyOp(place, id(node), line, result,
                                         False, False))

    def _node_copies(self, node, own: Place | None, line) -> None:
        """The copy `node` itself is."""
        if any(slot.holds.name == "TRAIT" and slot.construct.name in
               ("RETURN", "PASS") for slot, _p, _x in
               getattr(node, "__dict__", {}).get(_PLANS, ())):
            # `val_or_ref_t<T>`: a reference at a class.
            return
        t = getattr(node, "result_type", None)
        if t is None or not self._observable(t):
            return
        match node:
            case T.THIRCopy() | T.THIRRecordCopy():
                pass
            case T.THIRDecayCopy():
                if (not self._existing(node.value)
                        or self._pointer(node.value)):
                    return
            case T.THIRUnionConvert():
                if not node.copies:
                    return
            case T.THIRFormConvert():
                if (node.move or not (node.base_copy
                                      or (node.form is Form.STORAGE
                                          and node.value.form
                                          is not Form.STORAGE))
                        or not self._existing(node.value) and not (
                            # A moved pointer or reference at a class.
                            isinstance(_unwrapped(t), TypeParamRef)
                            and isinstance(node.value, T.THIRMove)
                            and node.value.value.source.held is Held.BORROWED)
                        or self._open_optional(t)
                        or (isinstance(_unwrapped(t), TypeParamRef)
                            and node.open_t_sink in (T.OpenTSink.RETURN,
                                                     T.OpenTSink.PASS))):
                    return
            case T.THIRCall() if _constructs_copy(node):
                pass
            case _:
                return
        whole = bare_tuple(t)
        if isinstance(node, T.THIRDecayCopy) and whole is not None and (
                own := own or self.places.of(self._exprs(node))):
            # The copy of a mixed tuple copies the pointers of the elements
            # it borrows.
            for path in reference_paths(whole):
                if self._owned(at_path(whole, path)):
                    self._emit(node, own, line, t, path)
            return
        self._emit(node, own, line, t)

    def _walk(self, root) -> None:
        stack: list[tuple] = [(root, None, None, False)]
        while stack:
            node, own, line, spelled = stack.pop()
            if isinstance(node, (list, tuple, frozenset, set)):
                stack.extend((x, own, line, spelled) for x in node)
                continue
            if hasattr(node, "items") and hasattr(node, "values"):
                stack.extend((x, own, line, spelled) for x in node.values())
                continue
            if (not dataclasses.is_dataclass(node)
                    or isinstance(node, (type, TpyType, Source, enum.Enum))
                    or not type(node).__module__.startswith("tpyc.thir")
                    or id(node) in self.seen):
                continue
            self.seen.add(id(node))
            line = getattr(getattr(node, "loc", None), "line", None) or line
            self.line = line
            self.captures.note(node)
            noted = getattr(node, "__dict__", {})
            plans = noted.get(_PLANS, ())
            if plans or _EXPR in noted:
                own = self._owner(node, plans, own)
            if any(slot.holds.name == "TRAIT" and slot.construct.name ==
                   "ASSIGN" and plan.effect.name == "MATERIALIZE"
                   and not (isinstance(node.source, Source)
                            and node.source.prvalue)
                   for slot, plan, *_ in plans):
                # A lent result or a field, which the local keeps.
                self._emit(node, own, line, node.result_type)
            self.spelled = spelled = (
                spelled or self.places.spelled((noted.get(_EXPR),)))
            for slot, plan, _expr in plans:
                if (slot.holds.name == "BORROWS"
                        and slot.construct.name == "PASS"
                        and self._existing_value(node)):
                    # An awaited call's arguments stand apart from the call.
                    self._lend(node, at_slot(slot, own), line, None)
                if slot.holds.name == "BORROWS" and isinstance(
                        _unwrapped(slot.type), RecursiveAliasInstanceType) and (
                        not isinstance(_unwrapped(node.result_type),
                                       RecursiveAliasInstanceType)):
                    # A reference to a recursive alias bound to one of its
                    # members refers to a temporary wrapper.
                    self._emit(node, at_slot(slot, own), line, slot.type)
                if slot.holds.name not in ("OWNS", "VALUE") and (
                        plan.effect.name not in ("COPY", "MATERIALIZE")):
                    continue
                at = at_slot(slot, own)
                for path, t in plan.copied:
                    # An open `T` a slot holds as a value is a reference at a
                    # class.
                    if self._observable(t) and not (
                            slot.holds.name == "VALUE"
                            and isinstance(_unwrapped(t), TypeParamRef)
                            and not self._owned_at(at)):
                        self._emit(node, at, line, slot.type, path)
                if (slot.holds.name == "OWNS" and not plan.copied
                        and bare_tuple(slot.type) is None
                        and self._existing_value(node)
                        and not (slot.construct.name == "RETURN"
                                 and self._read(node).source.movable)):
                    self._emit(node, at, line, slot.type)
            self._node_copies(node, own, line)
            if (isinstance(node, THIRAwaitSuspension)
                    and node.kind is AwaitKind.RETURN):
                self._awaited(node, line)
            held = (node.raise_expr if isinstance(node, T.THIRRaise) else
                    node.init if isinstance(node, T.THIRVarDecl) else
                    node.value if isinstance(node, T.THIRAssign) else None)
            if held is not None and self._unrecorded(
                    self.places.of(self._exprs(held))):
                self._keep(held, line)
            if isinstance(node, T.THIRListRepeat):
                self._repeat_copies(node, own, line)
            for how, value, path in self._stores(node):
                if not self._existing_value(value):
                    continue
                at = (path if isinstance(path, Place) else
                      self._element_owner(value, own, path))
                # A mixed tuple copies what it owns and shares the rest.
                whole = bare_tuple(value.result_type)
                mixed = [p for p in (reference_paths(whole) if whole else ())
                         if self._owned(at_path(whole, p))
                         and not self._points(value.source, p)]
                for p in mixed or ([()] if how != "mixed" else ()):
                    self._emit(value, at, line, value.result_type, p)
            if (isinstance(node, _CALLS + (T.THIRCtorCall,))
                    and not _constructs_copy(node)):
                callee = getattr(node, "resolved_callee", None)
                params = callee.signature.params if callee else ()
                for i, value in enumerate(node.args):
                    if isinstance(value, _LENDERS):
                        value = value.value
                    if self._existing_value(value):
                        self._lend(value, self._element_owner(value, None, ()),
                                   line, params[i].passing if i < len(params)
                                   else None)
            passes = not isinstance(node, (T.THIRFieldAccess, T.THIRSubscript))
            for f in dataclasses.fields(node):
                value = getattr(node, f.name, None)
                if value is None or f.name in ("loc", "result_type"):
                    continue
                if (isinstance(node, T.THIRContainerLiteral)
                        and f.name in ("elements", "values")):
                    stack.extend((x, _element_place(node, f.name, i), line,
                                  False) for i, x in enumerate(value))
                elif f.name == "elements" and isinstance(
                        node, (T.THIRTupleLiteral, T.THIRBorrowTupleLiteral)):
                    stack.extend((x, own and own.at((i,)), line, spelled)
                                 for i, x in enumerate(value))
                else:
                    same = passes and f.name in _SAME_VALUE
                    stack.append((value, own if same else None, line,
                                  same and spelled))

    def _owner(self, node, plans, own: Place | None) -> Place | None:
        placed = [s.boundary and Place(s.boundary.holder, s.boundary.role,
                                       s.path) for s, _p, _x in plans]
        placed = [p for p in placed if p is not None]
        if placed:
            return placed[-1]
        exprs = self._exprs(node) + tuple(
            e for _s, _p, x in plans for e in self._exprs(x))
        return self.places.of(exprs) or own

    def _element_owner(self, value, own: Place | None, path: tuple
                       ) -> Place | None:
        noted = vars(value)
        if noted.get(_PLANS) or _EXPR in noted:
            found = self._owner(value, noted.get(_PLANS, ()), None)
            if found is not None:
                return found
        return own and own.at(path)


# --- copies the callee makes -------------------------------------------------

def _is_native(holder: object) -> bool:
    fi = getattr(holder, "resolved_function_info", None)
    # `a |= b` is `a.update(b)`.
    return isinstance(holder, P.TpyAugAssign) or (
        fi is not None and fi.is_native)


def callee_copies(ctx, protocols, holder: object, taking: Taking,
                  lent: bool) -> int | None:
    """How often the callee copies an object it is given at the parameter of
    `taking`, from the parameter and the form passed alone: an existing
    object as it is (`lent`), or a value of its own. None where the types do
    not say."""
    if getattr(holder, "cast_source_is_any", False):
        # `any_cast` hands out an object of its own.
        return 1
    registry = ctx.registry
    whole = unwrap_readonly(taking.slot)
    held = unwrap_own(whole)
    if not is_protocol_type(held) or not owning_element_slot(held, registry):
        owned = ([t for t in held.type_args if isinstance(t, OwnType)]
                 if is_list(held) or is_dict(held) or is_set(held) else ())
        if owned:
            # `ys: list[Own[E]]`: passed by reference whatever its form. The
            # runtime inserts copies; what a TPy body copies is recorded at
            # the body's own places.
            return int(_is_native(holder) and any(
                contains_reference_type(t, held_only=True) for t in owned))
        return int(lent)
    element = get_iterable_element_type(held, registry)
    if not contains_reference_type(element, held_only=True):
        return 0
    source = _unwrapped(ctx.get_expr_type(peel_value_wrappers(taking.source)))
    if not lent and consuming_iter_of(source, registry) is not None:
        return 0
    if isinstance(source, NominalType) and source.name == "Iterator":
        # `Iterator[tuple[int32, P]]` is what `zip` over a temporary and
        # `iter` of a list of tuples both give; the first builds its step and
        # moves into it. `map` hands the step on, moved, when it is advanced.
        fi = getattr(holder, "resolved_function_info", None)
        result = _unwrapped(fi.return_type) if fi and fi.is_native else None
        if bare_tuple(element) is not None or (
                isinstance(result, NominalType)
                and result.name == "Iterator"):
            return None
    steps = protocols.declared_steps(source)
    return None if not steps else int(not all(
        isinstance(unwrap_readonly(t), OwnType) for t in steps))


# --- captures ----------------------------------------------------------------

class _Entry(enum.Enum):
    """How a capture list holds a variable."""
    REFERS = "refers"
    MOVES = "moves"
    COPIES = "copies"


def _entry(capture_cpp: str, cpp: str) -> _Entry:
    """How `capture_cpp` holds the variable `cpp`. `this`, a member's
    reference (`&x = x`) and a `capture_slot`, which keeps a class's
    reference, refer to it; so does a list that names it not."""
    cpp = re.escape(cpp)
    if re.search(rf"(?:\[|, ){cpp} = std::move\(", capture_cpp):
        return _Entry.MOVES
    if re.search(rf"(?:\[|, ){cpp}(?: = {cpp})?[,\]]", capture_cpp):
        return _Entry.COPIES
    return _Entry.REFERS


class _Captures:
    """The parts each closure of a lowered module copies of what it
    captures."""

    def __init__(self, copies: _Copies, ctx) -> None:
        self.copies, self.ctx = copies, ctx
        # id of the closure's parse node: (capture list, name -> (C++ name,
        # binding, narrowed type)); one lowered twice has one list.
        self.lists: dict[int, tuple[str, dict]] = {}
        # id of a lambda: the closures around it.
        self.around: dict[int, list] = defaultdict(list)
        for node in copies.places.tree:
            if isinstance(node, P.TpyLambda):
                def visit(e, node=node):
                    if isinstance(e, P.TpyLambda):
                        self.around[id(e)].append(node)
                        P.walk_expr_tree(e.body, visit)
                    return True
                P.walk_expr_tree(node.body, visit)

    def note(self, node: object) -> None:
        if (noted := getattr(node, _CAPTURES, None)) is not None:
            closure, bindings = noted
            self.lists[id(closure)] = (node.capture_cpp, bindings)

    def copied(self, closure: object, name: str, slot: TpyType
               ) -> 'frozenset[tuple]':
        """The parts of capture `name`, of type `slot`, C++ copies. A def
        in a generator or coroutine is a member of its frame: it has no
        capture list, and reads the frame's own fields."""
        if id(closure) not in self.lists:
            return frozenset()
        capture_cpp, bindings = self.lists[id(closure)]
        cpp, binding, narrowed = bindings[name]
        if _entry(capture_cpp, cpp) is not _Entry.COPIES:
            return frozenset()
        # Which type parameters are in scope.
        self.copies.line = getattr(closure.loc, "line", None)
        if binding.nested_def:
            return frozenset({()} if self._holds(binding.site) else ())
        return self._parts(binding, slot, narrowed)

    def _holds(self, closure: object) -> bool:
        """Whether a copy of the nested def `closure` copies something it
        holds."""
        capture_cpp, bindings = self.lists.get(id(closure), ("", {}))
        return any(
            _entry(capture_cpp, cpp) is not _Entry.REFERS and (
                self._holds(b.site) if b.nested_def else bool(self._parts(
                    b, self.ctx.module_takings[closure][
                        "capture", name].slot, narrowed)))
            for name, (cpp, b, narrowed) in bindings.items())

    def _parts(self, binding, slot: TpyType, narrowed: 'TpyType | None'
               ) -> 'frozenset[tuple]':
        """The parts a copy of `binding`'s C++ variable copies: none of the
        ones it holds a pointer or a view to, and of a value `narrowed` around
        the closure that member alone."""
        bare = _unwrapped(unwrap_ref_type(slot))
        if (binding.reads_as_pointer or binding.ref_proxy_step
                or binding.form in _POINTER_FORMS
                or binding.form is BindingForm.NONE and (
                    binding.is_param and has_view_param_form(bare)
                    and not self._rebound(binding)
                    or pointer_repr_optional(bare) is not None
                    or union_borrow_form(bare) is not None)):
            return frozenset()
        if narrowed is not None:
            bare = _unwrapped(unwrap_ref_type(narrowed))
        whole = bare_tuple(bare)
        if whole is None:
            called = _unwrapped(bare.inner) if isinstance(
                bare, OptionalType) else bare
            return frozenset({()} if self.copies._observable(bare) or (
                isinstance(called, CallableType)
                and contains_reference_type(called, held_only=True))
                or capture_copies._copies_expensive(bare) else ())
        objects = reference_paths(whole)
        if not objects:
            return frozenset(
                {()} if capture_copies._copies_expensive(bare) else ())
        if binding.form in (BindingForm.NONE, BindingForm.BORROW_TUPLE):
            return frozenset(p for p in objects
                             if _Copies._owned(at_path(whole, p)))
        return objects

    def _rebound(self, binding) -> bool:
        """Whether `binding` is a parameter its body binds again, which then
        holds a value of its own."""
        analyzer, line = self.copies.places.analyzer, self.copies.line or 0
        return any(
            binding.name in analyzer.function_scan_results[f].reassigned
            for f in self.copies.scopes if isinstance(f, P.TpyFunction)
            and f.loc.line <= line <= f.loc.end_line
            and f in analyzer.function_scan_results
            and any(binding.name == p for p, _ in f.params))

    def said(self, closure: object, name: str) -> bool:
        """Whether a printed warning speaks for the copy `closure` makes of
        `name`: its own, or that of a lambda around it, whose copy it
        copies."""
        for at in (closure, *self.around[id(closure)]):
            text = vars(at).get(_CAPTURE_WORDS, {}).get(name)
            if text is not None and any(
                    d.message == text and d.loc and at.loc
                    and d.loc.line == at.loc.line
                    for d in self.ctx.diagnostics):
                return True
        return False


# The forms of a C++ variable that points at its object.
_POINTER_FORMS = frozenset((
    BindingForm.POINTER, BindingForm.POINTER_UNION, BindingForm.DYN))


# --- the comparison ----------------------------------------------------------

class Direction(enum.Enum):
    """How the C++ disagrees with the record."""
    # More copies than the answer allows, or of a part without an answer.
    EXTRA = "extra"
    MISSING = "missing"
    # A copy nothing printed speaks for.
    SILENT = "silent"
    # A copy where no place takes ownership.
    UNPLACED = "unplaced"
    # Nothing says whether the callee copies.
    UNKNOWN = "unknown"


class Finding(NamedTuple):
    """One disagreement."""
    line: int | None
    direction: Direction
    # The place and path, or what is copied where there is no place.
    what: str
    message: str


def _overlap(a: tuple, b: tuple) -> bool:
    n = min(len(a), len(b))
    return a[:n] == b[:n]


def _printed(ctx) -> dict[int, list[tuple]]:
    """The parts whose words settlement printed, by the value they name; a
    second diagnostic of one text on a line is not printed again."""
    shown = {(d.loc and d.loc.line, d.message) for d in ctx.diagnostics}
    out: dict[int, list[tuple]] = defaultdict(list)
    for words, diag in vars(ctx).get(_WORDS, ()):
        if (diag.loc and diag.loc.line, diag.message) not in shown:
            continue
        if words.source is None:
            # The check that wrote them made the copy (the steps an iterator
            # hands out), and names only where.
            if diag.loc is not None:
                out[diag.loc.line, diag.loc.column].append(())
        else:
            out[id(peel_value_wrappers(words.source))].append(words.path)
    return out


def _speaks(printed: dict, members: dict, holder: object,
            source: object, path: tuple) -> bool:
    key = peel_value_wrappers(source)
    names = [(id(key), path)]
    names += [(id(peel_value_wrappers(arm)), path)
              for arm in select_arms(key, leaves=True) or ()]
    names += [(member, path[len(at):]) for member, at in members.get(
        id(key), ()) if _overlap(path, at)]
    names += [((loc.line, loc.column), ()) for loc in (
        getattr(key, "loc", None), getattr(holder, "loc", None))
        if loc is not None]
    return any(_overlap(shown, part) for name, part in names
               for shown in printed.get(name, ()))


def _built(ops: list[CopyOp], path: tuple) -> int:
    """How often the lowered code copies the object at `path`: a copy of the
    whole and the copies of parts below it are of different objects."""
    return max(len({op.node for op in ops
                    if at[:len(op.place.path)] == op.place.path})
               for at in {path, *(op.place.path for op in ops
                                  if op.place.path[:len(path)] == path)})


def check_module(module, lowered) -> list[Finding]:
    """The disagreements of one module, compiled under `recording`. Runs
    inside `activate_compiler`."""
    ctx = module.analyzer.ctx
    places = _Places(module)
    findings: list[Finding] = []
    at_place: dict[tuple, list[CopyOp]] = defaultdict(list)
    loose: dict[int, CopyOp] = {}
    copies = _Copies(places, ctx)
    for op in copies.of(lowered):
        if places.taking(op.place) is not None:
            at_place[id(op.place.holder), op.place.role].append(op)
        elif not op.lent:
            loose[op.node] = op
    findings += [Finding(op.line, Direction.UNPLACED,
                         f"{op.type} for {op.place or 'no place'}",
                         "C++ copies where no place takes ownership")
                 for op in loose.values() if not op.spelled]
    printed = _printed(ctx)
    members: dict[int, list] = defaultdict(list)
    for member, (literal, at) in ctx.member_sources.items():
        members[id(literal)].append((id(member), at))
    for holder, roles in module.ast.takings.items():
        for role, taking in roles.items():
            place = Place(holder, role)
            if taking.source is None:
                findings += _capture_findings(copies.captures, place, taking)
                continue
            ops = at_place[id(holder), role]
            source = peel_value_wrappers(taking.source)
            line = getattr(source.loc, "line", None)
            answers = taking.answers or ()
            for path, part in answers:
                said = _speaks(printed, members, holder, source, path)
                findings += [
                    Finding(line, direction, str(place.at(path)), message)
                    for direction, message in _disagreements(
                        module.analyzer, holder, taking, path, part,
                        [op for op in ops if _overlap(op.place.path, path)],
                        said)]
            findings += [
                Finding(line, Direction.EXTRA, str(place.at(path)),
                        "C++ copies a part no answer covers")
                for path in {op.place.path for op in ops if not op.lent}
                if not any(_overlap(path, at) for at, _part in answers)]
    return findings


def _capture_findings(captures: _Captures, place: Place, taking: Taking
                      ) -> Iterator[Finding]:
    closure, name = place.holder, place.role[1]
    made = captures.copied(closure, name, taking.slot)
    line = getattr(closure.loc, "line", None)
    answers = dict(taking.answers or ())
    for path in sorted(made | set(answers)):
        part = answers.get(path)
        recorded = ("has no answer" if part is None else
                    f"recorded as {part.answer.value}")
        copied = part is not None and part.answer is Answer.COPIED
        found = (
            (Direction.EXTRA, f"{recorded}, the closure copies it")
            if path in made and not copied else
            (Direction.MISSING, f"{recorded}, the closure does not copy it")
            if copied and path not in made and not part.hedged else
            (Direction.SILENT, "copied, and nothing printed says so")
            if copied and not captures.said(closure, name) else None)
        if found is not None:
            yield Finding(line, found[0], str(place.at(path)), found[1])


def _new_without_hook(analyzer, source: object, path: tuple) -> bool:
    """Whether the program copies a new value whose copy runs no `__copy__`:
    no one can tell whether C++ made it."""
    copied = copy_call_arg(peel_value_wrappers(source), analyzer)
    return (copied is not None and analyzer.compat.new_value(copied, path)
            and not copy_runs_hook(at_path(
                analyzer.ctx.get_expr_type(copied), path), analyzer))


def _disagreements(analyzer, holder: object, taking: Taking,
                   path: tuple, part: PartAnswer, ops: list[CopyOp], said: bool
                   ) -> Iterator[tuple[Direction, str]]:
    lent = {op.node for op in ops if op.lent}
    by_callee = callee_copies(analyzer.ctx, analyzer.protocols, holder,
                              taking, bool(lent))
    if by_callee is None:
        yield Direction.UNKNOWN, "the types do not say who copies"
        return
    ops = [op for op in ops if op.node not in lent]
    made = by_callee + _built(ops, path)
    copied = part.answer is Answer.COPIED
    # A `copy()` stands in the program whatever is recorded of its result.
    written = part.explicit or any(op.spelled for op in ops)
    allowed = copied + written
    recorded = f"recorded as {part.answer.value}" + (
        ", copy() is written" if written else "")
    if made > allowed:
        yield Direction.EXTRA, f"{recorded}, C++ copies {made} times"
    elif made < allowed and not part.hedged and not (
            part.explicit and _new_without_hook(analyzer, taking.source, path)):
        yield Direction.MISSING, f"{recorded}, C++ copies {made} times"
    elif copied and not said:
        yield Direction.SILENT, "copied, and nothing printed says so"


# --- what is known -----------------------------------------------------------

_GAP_RE = re.compile(r"\bcopy_gap\(([^)]*)\)")
_TPYC_RE = re.compile(r"#\s*tpyc:\s")


class Known(NamedTuple):
    """One filed disagreement: a line of `copy_verdict_known.txt`, which names
    its place by the source text that survives an edit elsewhere in the
    file."""
    slug: str
    direction: str
    what: str
    case: str
    module: str
    source: str

    def __str__(self) -> str:
        return " || ".join(self)


def read_known(text: str) -> list[Known]:
    return [Known(*(part.strip() for part in line.split(" || ", 5)))
            for line in text.splitlines()
            if line.strip() and not line.startswith("#")]


def parse_gaps(source: str) -> list[tuple[int, str, str, str]]:
    """The `# tpyc: copy_gap(slug, direction, place)` items of `source`:
    (line, slug, direction, place)."""
    out = []
    for number, text in enumerate(split_source_lines(source), start=1):
        if (m := _TPYC_RE.search(text)) is None:
            continue
        after = 1 if text.lstrip().startswith("#") else 0
        for gap in _GAP_RE.finditer(text[m.end():]):
            slug, direction, what = (*map(str.strip, gap[1].split(",", 2)),
                                     "", "")[:3]
            out.append((number + after, slug, direction, what))
    return out


def _code(lines: list[str], line: int | None) -> str:
    if line is None or line > len(lines):
        return ""
    return lines[line - 1].split("  #")[0].strip()


def judge(findings: list[Finding], case: str, module: str, source: str,
          known: list[Known]) -> list[str]:
    """What fails one module: a finding neither its line nor the file names,
    and an item of either that no finding answers. Each names one finding."""
    lines = split_source_lines(source)
    gaps = parse_gaps(source)
    mine = [k for k in known if (k.case, k.module) == (case, module)]
    errors = []
    for f in findings:
        at = (f.direction.value, f.what)
        gap = next((g for g in gaps if (g[0], *g[2:]) == (f.line, *at)), None)
        if gap is not None:
            gaps.remove(gap)
            continue
        row = Known("<slug>", *at, case, module, _code(lines, f.line))
        entry = next((k for k in mine if k[1:] == row[1:]), None)
        if entry is not None:
            mine.remove(entry)
            continue
        errors.append(f"Line {f.line}: {f.what}: {f.message} [{row}]")
    errors += [f"Line {number}: copy_gap({slug}, {direction}, {what}): "
               f"nothing answers it; drop the annotation"
               for number, slug, direction, what in gaps]
    return errors + [_stale(k) for k in mine]


def _stale(known: Known) -> str:
    return (f"copy_verdict_known.txt: nothing answers '{known}' any more; "
            f"drop the line")


def check_emission(modules, case: str) -> list[str]:
    """`judge` over the lowered modules of one compiled case."""
    known = read_known(KNOWN_FILE.read_text(encoding="utf-8"))
    errors = []
    checked = set()
    for emitted in modules:
        compiled = emitted.compiled
        checked.add(compiled.name)
        source = Path(compiled.path).read_text(encoding="utf-8")
        errors += [f"{compiled.name}: {e}" for e in judge(
            check_module(compiled, emitted.lowered), case, compiled.name,
            source, known)]
    # A module the case no longer compiles.
    return errors + [_stale(k) for k in known
                     if k.case == case and k.module not in checked]
