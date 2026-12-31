"""Test-harness checks that no place taking ownership goes without its
verdict (`takings`).

`POSITIONS` classifies every expression field of the parse nodes: whether
the place it is takes what it receives. `check_presence` walks a module's
settled tree with it: every TAKES position was asked for its taking, every
taking sits at a node the tree still reaches, so a reader standing at the
node finds it, each has its place's settled slot and a source of its own
(`misplaced`), and every variable a closure captures has its entry
(`uncaptured`).
"""

from __future__ import annotations

from dataclasses import fields
from enum import Enum, auto
from functools import cache
from typing import TYPE_CHECKING, Any, Callable, Iterable, Iterator

from ..identity_map import IdentityMap, IdentitySet
from ..parse import TpyExpr, TpyModule, TpyNamedExpr, nodes
from ..typesys import (AnyType, CallableType, FloatLiteralType, IntLiteralType,
                       NoneType, OptionalType, OwnType, PendingViewType,
                       ReadonlyType, RefType, SendType, SlotKind, SyncType,
                       TpyType, VoidType, contains_pending_leaf,
                       contains_reference_type, contains_type_param,
                       param_takes_ownership, store_takes_elements,
                       unwrap_own, unwrap_qualifiers)
from ..value_category import peel_value_wrappers
from .elem_paths import owned_slot_paths
from .takings import takes_values_alone

if TYPE_CHECKING:
    from .context import SemanticContext


class Position(Enum):
    """What the place an expression field is does with its value."""
    # Hands the value to a slot that may own it.
    TAKES = auto()
    # Reads the value; nothing keeps it.
    READS = auto()
    # Its value is, or is a part of, the holding node's own: the place
    # receiving that node takes it.
    DELEGATES = auto()
    # No evaluation of its own: a node written elsewhere in the tree, or
    # one sema builds beside it.
    LINK = auto()


T, R, D, L = Position

# (declaring class, field) -> position, closed over the fields declared to
# hold expressions (`test_takings.py` checks it).
POSITIONS: dict[tuple[str, str], Position] = {
    ("TpyFStringValue", "expr"): R,
    ("TpyName", "factory_expansion"): L,
    ("TpyBinOp", "left"): R,
    ("TpyBinOp", "right"): R,
    ("TpyBinOp", "contains_call"): L,
    ("TpyChainedCompare", "left"): R,
    ("TpyChainedCompare", "comparators"): R,
    ("TpyChainedCompare", "pairs"): L,
    ("TpyUnaryOp", "operand"): R,
    ("TpyVarargPack", "args"): T,
    ("TpyStarUnpack", "expr"): R,
    ("TpyCallLike", "copying_operand"): L,
    ("TpyCall", "func"): R,
    ("TpyCall", "args"): T,
    ("TpyCall", "kwargs"): T,
    ("TpyCall", "double_star_unpack"): R,
    ("TpyCall", "subscript_callee"): L,
    ("TpyCall", "macro_expansion"): L,
    ("TpyCall", "dunder_call"): L,
    ("TpyCall", "dyn_hasattr_call"): L,
    ("TpyCall", "dyn_getattr_default_call"): L,
    ("TpyCall", "dyn_setattr_call"): L,
    ("TpyMethodCall", "obj"): T,
    ("TpyMethodCall", "args"): T,
    ("TpyMethodCall", "kwargs"): T,
    ("TpyMethodCall", "double_star_unpack"): R,
    ("TpyMethodCall", "subscript_callee"): L,
    ("TpyMethodCall", "explicit_receiver"): L,
    ("TpyMethodCall", "macro_expansion"): L,
    ("TpyFieldAccess", "obj"): R,
    ("TpyFieldAccess", "property_setter_call"): L,
    ("TpyFieldAccess", "dyn_getattr_call"): L,
    ("TpyFieldAccess", "dyn_setattr_call"): L,
    ("TpyFieldAccess", "dyn_delattr_call"): L,
    ("TpyFieldAccess", "factory_expansion"): L,
    ("TpyArrayLiteral", "elements"): T,
    ("TpyTupleLiteral", "elements"): D,
    ("TpyListRepeat", "elements"): T,
    ("TpyListRepeat", "count"): R,
    ("TpyComprehensionGenerator", "iterable"): R,
    ("TpyComprehensionGenerator", "conditions"): R,
    ("TpyListComprehension", "element_expr"): T,
    ("TpyDictComprehension", "key_expr"): T,
    ("TpyDictComprehension", "value_expr"): T,
    ("TpyDictLiteral", "keys"): T,
    ("TpyDictLiteral", "values"): T,
    ("TpySetComprehension", "element_expr"): T,
    ("TpyGeneratorExpression", "element_expr"): T,
    ("TpyGeneratorExpression", "frame_captures"): L,
    ("TpyGeneratorExpression", "frame_range_args"): L,
    ("TpyGeneratorExpression", "frame_creation"): L,
    ("TpyGeneratorExpression", "walrus_used_outside"): L,
    ("TpyLambda", "body"): T,
    ("TpyTruthRaise", "evaluated"): R,
    ("TpyTruthRaise", "raise_call"): R,
    ("TpyTruthResult", "call"): R,
    ("TpyTruthResult", "checked"): L,
    ("TpyUnionTruth", "subject"): R,
    ("TpySetLiteral", "elements"): T,
    ("TpySlice", "lower"): R,
    ("TpySlice", "upper"): R,
    ("TpySlice", "step"): R,
    ("TpySubscript", "obj"): R,
    ("TpySubscript", "index"): R,
    ("TpySubscript", "written_index"): L,
    ("TpySubscript", "setitem_index"): L,
    ("TpyCoerce", "expr"): D,
    ("TpyIfExpr", "condition"): R,
    ("TpyIfExpr", "then_expr"): D,
    ("TpyIfExpr", "else_expr"): D,
    ("TpyNamedExpr", "value"): T,
    ("TpyNamedExpr", "read"): L,
    ("TpyAwait", "value"): R,
    ("TpyVarDecl", "init"): T,
    ("TpyVarDecl", "walrus"): L,
    ("TpyTupleUnpack", "value"): T,
    ("TpyAssign", "target"): R,
    ("TpyAssign", "value"): T,
    ("TpyAugAssign", "target"): R,
    ("TpyAugAssign", "value"): T,
    ("TpyAugAssign", "stored_value"): T,
    ("TpyDelItem", "targets"): R,
    ("TpyDelAttr", "targets"): R,
    ("TpyExprStmt", "expr"): R,
    ("TpyReturn", "value"): T,
    ("TpyReturn", "finally_deferred_name"): L,
    ("TpyYield", "value"): T,
    ("TpyAssert", "condition"): R,
    ("TpyAssert", "message"): R,
    ("TpyIf", "condition"): R,
    ("TpyWhile", "condition"): R,
    ("TpyForEach", "iterable"): R,
    ("TpyRaise", "raise_expr"): T,
    ("TpyRaise", "cause"): R,
    ("TpyRaise", "operand"): L,
    ("TpyWithItem", "context_expr"): R,
    ("TpyWithItem", "exit_call"): L,
    ("TpyWithItem", "enter_call"): L,
    ("TpyClassPattern", "cls"): R,
    ("TpyValuePattern", "expr"): R,
    ("TpyMatchCase", "guard"): R,
    ("TpyMatch", "subject"): R,
    ("TpyFunction", "defaults"): T,
}

@cache
def _taking_fields(cls: type) -> tuple[str, ...]:
    """The TAKES fields of node class `cls`, inherited ones included."""
    return tuple(fname for base in cls.__mro__
                 for (cname, fname), pos in POSITIONS.items()
                 if cname == base.__name__ and pos is Position.TAKES)


# Links back up the tree, or to a declaration whose own body is analyzed
# under another node: what only these reach, no reader finds.
_BACK_LINKS = frozenset(("clone_of", "overload_stub", "walrus", "stands_for",
                         "copying_operand"))


def reached(ctx: 'SemanticContext', module: TpyModule) -> IdentitySet:
    """Every node a walk of `module` reaches: the written tree, the calls,
    callables and bindings sema builds beside a node of it, and each default
    analyzed at its slot, which the slot's declaration keeps."""
    seen = IdentitySet()
    stack: list[Any] = [module]
    for role in SlotKind:
        for _owner, _key, landing in ctx.default_landings.of_role(role):
            stack += (landing.node, landing.source)
    while stack:
        x = stack.pop()
        if isinstance(x, (list, tuple)):
            stack.extend(x)
        elif isinstance(x, dict):
            stack.extend(x.values())
        elif nodes.is_parse_node(x) and x not in seen:
            seen.add(x)
            stack.extend(getattr(x, f.name) for f in fields(x)
                         if f.name not in _BACK_LINKS)
    return seen


def holds_object(ctx: 'SemanticContext', value: TpyExpr) -> bool:
    """Whether analyzed `value` holds an object two holders could share; a
    number has nothing to take."""
    t = ctx.get_expr_type(value)
    return (t is not None and not isinstance(t, (NoneType, VoidType))
            and contains_reference_type(t, held_only=True))


# Builtins resolved to no function; a program's own of the name is.
_ATTRIBUTE_BUILTINS = frozenset(("getattr", "hasattr", "setattr", "delattr"))


def _hands_over(node: Any, field: str, value: TpyExpr) -> bool:
    """Whether the TAKES position `field` of `node` hands `value` to a slot
    that may own it, as the callee declares: a receiver only where the method
    consumes it (`self: Own[Self]`), an argument where its parameter owns a
    part of it. A generator expression's element is handed over at its
    frame's `yield`, and a loop's step by the loop."""
    if isinstance(node, nodes.TpyGeneratorExpression):
        return node.frame_func is None
    if isinstance(node, nodes.TpyTupleUnpack):
        return not node.is_loop_head
    if (field not in ("obj", "args", "kwargs")
            or isinstance(node, nodes.TpyVarargPack)):
        return True
    fi = node.resolved_function_info
    if field == "obj":
        return fi is not None and fi.is_consuming
    if fi is None:
        return not (isinstance(node, nodes.TpyCall)
                    and node.maybe_func_name in _ATTRIBUTE_BUILTINS)
    if not fi.params:
        # A builtin declaring none (`isinstance`), analyzed by a rule of its own.
        return False
    if (made := fi.root.declaration) is not None and made.is_genexpr:
        # Its frame refers to what it is created with.
        return False
    # A committed call's arguments are laid out in parameter order.
    slot = next((p.type for a, p in zip(node.args, fi.params) if a is value),
                None)
    return slot is None or _owns_part(slot)


def _run_as(node: Any) -> list[Any]:
    """What sema built that `node` runs as: the call of an expansion or a
    dunder, its target's for a store through a property or `__setattr__`, and
    the statement of a walrus binding a name again."""
    target = getattr(node, "target", None)
    return [run for at, links in (
                (node, ("macro_expansion", "dunder_call", "dyn_hasattr_call",
                        "dyn_getattr_default_call", "dyn_setattr_call",
                        "binding")),
                (target, ("dyn_setattr_call", "property_setter_call")))
            for link in links
            if (run := getattr(at, link, None)) is not None]


def _values(v: Any) -> 'Iterable[TpyExpr]':
    if isinstance(v, TpyExpr):
        return (v,)
    if isinstance(v, (list, tuple)):
        return [x for x in v if x is not None]
    return list(v.values()) if isinstance(v, dict) else ()


def missing(ctx: 'SemanticContext', tree: IdentitySet
            ) -> 'Iterator[tuple[Any, str, TpyExpr]]':
    """Every TAKES position of `tree` whose value holds an object and no
    taking was asked for, but the known holes (`EXEMPT`): node, field,
    value."""
    asked = ctx.asked_takings
    assert asked is not None
    # A call and the call it runs as are one place, whichever of the two the
    # arguments are converted at.
    written = IdentityMap()
    for node in tree:
        for run in _run_as(node):
            written[run] = node
    for node in tree:
        for fname in _taking_fields(type(node)):
            values = [v for v in _values(getattr(node, fname))
                      if holds_object(ctx, v) and _hands_over(node, fname, v)]
            if not values:
                continue
            seen = IdentitySet(
                peel_value_wrappers(source)
                for at in (node, written.get(node), *_run_as(node))
                if at is not None
                for source in asked.get(at, {}).values())
            for v in values:
                if (peel_value_wrappers(v) not in seen
                        and not any(hole(ctx, node, fname, v)
                                    for hole in EXEMPT)):
                    yield node, fname, v


def uncaptured(ctx: 'SemanticContext', tree: IdentitySet
               ) -> 'Iterator[tuple[Any, str]]':
    """Every variable a closure of `tree` captures without an entry, and
    every entry for one it does not: the closure and the name."""
    for node in tree:
        if isinstance(node, (nodes.TpyLambda, nodes.TpyNestedDef)):
            entered = {name for kind, name in ctx.module_takings.get(node, ())
                       if kind == "capture"}
            for name in sorted(entered ^ set(node.captured_names)):
                yield node, name


def orphans(ctx: 'SemanticContext', tree: IdentitySet) -> list[Any]:
    """The holders of takings `tree` does not reach."""
    return [holder for holder in ctx.module_takings.keys()
            if holder not in tree]


def _boundary_slot(holder: Any, role: Any) -> 'TpyType | None':
    """The owning slot the parameter at `role` of the call `holder` declares.
    None for another place, for a `Callable`, which takes an object of any
    class with the call, and where no fact of the settled tree answers it: a
    builtin constructor's parameter, whose view keeps the class's type
    parameters, a method of a container still open at the call."""
    kind, index = role
    fi = getattr(holder, "resolved_function_info", None)
    if kind != "param" or fi is None or index >= len(fi.params):
        return None
    slot = fi.params[index].type
    if _is_callable(slot):
        return None
    return (slot if _owns_part(slot) and not contains_type_param(slot)
            and not _unresolved(slot) else None)


def _is_callable(slot: TpyType) -> bool:
    slot = unwrap_own(slot)
    if isinstance(slot, OptionalType):
        slot = unwrap_own(slot.inner)
    return isinstance(slot, CallableType)


def _owns_part(slot: TpyType) -> bool:
    return param_takes_ownership(slot) or bool(owned_slot_paths(slot))


def _payload(t: TpyType) -> TpyType:
    """`t` without who owns it, who may write it and which threads may."""
    while isinstance(t, (OwnType, ReadonlyType, RefType, SendType, SyncType)):
        t = t.wrapped
    return t.map_inner_types(_payload)


def _unresolved(t: TpyType) -> bool:
    return (isinstance(t, (IntLiteralType, FloatLiteralType, PendingViewType))
            or contains_pending_leaf(t)
            or any(_unresolved(x) for x in t.inner_types()))


def misplaced(ctx: 'SemanticContext') -> 'Iterator[str]':
    """Every entry with an unresolved slot, with a slot that is not its
    place's, without an answer for the object it owns, or for a source
    another entry has: a walrus binds the value the sink around it takes, any
    other source has one place."""
    placed = IdentityMap()
    for holder, roles in ctx.module_takings.items():
        for role, entry in roles.items():
            at = f"the entry at {role[0]} of {_place(holder)}"
            if _unresolved(entry.slot):
                yield f"{at} has the unresolved slot {entry.slot}"
            declared = _boundary_slot(holder, role)
            due, given = (
                None if t is None
                else _payload(ctx.registry.resolve_recursive_refs(t))
                for t in (declared, entry.slot))
            # The box of an `Any` keeps an object of the type it is given.
            if due is not None and not isinstance(due, AnyType) \
                    and due != given:
                yield (f"{at} has slot {entry.slot} where {declared} is "
                       f"declared")
            if entry.source is None:
                if not entry.answers and contains_reference_type(
                        unwrap_qualifiers(entry.slot), held_only=True):
                    yield f"{at} holds an object and has no answer"
                continue
            source = peel_value_wrappers(entry.source)
            if (not entry.answers and _owns_part(entry.slot)
                    and not takes_values_alone(ctx, entry.slot)
                    and holds_object(ctx, source)):
                yield f"{at} owns an object and has no answer"
            if isinstance(holder, TpyNamedExpr):
                continue
            # A committed call's arguments are laid out in parameter order.
            args = getattr(holder, "args", ()) if role[0] == "param" else ()
            if isinstance(role[1], int) and role[1] < len(args) and (
                    peel_value_wrappers(args[role[1]]) is not source):
                yield f"{at} takes another argument than its own"
            if source in placed:
                yield f"{at} takes what {_place(placed[source])} takes"
            placed[source] = holder


def _place(node: Any) -> str:
    line = getattr(getattr(node, "loc", None), "line", "?")
    callee = getattr(node, "method", None) or getattr(
        getattr(node, "func", None), "name", "")
    return f"{type(node).__name__} {callee}".strip() + f" at line {line}"


def check_presence(ctx: 'SemanticContext', module: TpyModule) -> None:
    """Every failure of the module at once: a place nobody asked, an entry
    no reader finds or that is not its place's."""
    tree = reached(ctx, module)
    wrong = [f"{fname} of {_place(node)}: a {type(value).__name__} of type "
             f"{ctx.get_expr_type(value)} is taken without being asked for"
             for node, fname, value in missing(ctx, tree)]
    wrong += [f"the entry of {_place(holder)} is not in the tree"
              for holder in orphans(ctx, tree)]
    wrong += [f"the capture '{name}' of {_place(closure)} and its entry do "
              f"not match" for closure, name in uncaptured(ctx, tree)]
    wrong += misplaced(ctx)
    if wrong:
        raise AssertionError(f"Internal error: {ctx.module_name}: "
                             + "; ".join(wrong))


Hole = Callable[['SemanticContext', Any, str, TpyExpr], bool]


def _slice_store(_ctx: 'SemanticContext', node: Any, _field: str,
                   _value: TpyExpr) -> bool:
    """A slice store, which copies the elements it is given."""
    if not isinstance(node, nodes.TpyAssign):
        return False
    target = node.target
    setter = (target.dunder(nodes.SubscriptDunder.SET)
              if isinstance(target, nodes.TpySubscript) else None)
    return setter is not None and store_takes_elements(setter)


def _operator(_ctx: 'SemanticContext', node: Any, _field: str,
              _value: TpyExpr) -> bool:
    """The operand of an augmented assignment or a containment test, passed
    to the operator's method."""
    return (isinstance(node, nodes.TpyAugAssign)
            or (isinstance(node, nodes.TpyMethodCall)
                and node.method == "__contains__"))


# The places nobody asks, one by one.
EXEMPT: tuple[Hole, ...] = (_slice_store, _operator)
