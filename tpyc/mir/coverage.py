"""Fail-closed checks shared by body and definition coverage."""

from collections.abc import Mapping

from ..thir import nodes as th
from ..thir.metadata import unsupported_metadata
# `view_compatible` is the one predicate between a view holder and what it
# borrows: a TypeDef family pairing, a leaf fact rather than a MIR rule.
from ..thir.scalar_leaves import (  # noqa: F401
    MIRClass, owned_leaf, primitive_leaf, primitive_owned_leaf, storage_leaf, view_compatible,
)
from ..typesys import (
    ConcreteFrameType, unwrap_own, unwrap_readonly, unwrap_ref_type,
    FLOAT, INT32, FloatLiteralType, IntLiteralType, OptionalType, Representation, TpyType, UnionType,
    passing_representation, through_view,
)
from .call_contract import MIRCallSummary, MIRParameterBinding
from .nodes import MIRCall, MIRPlace, MIRSlot, MIRSlotId, call_place
from .value import holding_representation


def literal_type(expr: th.THIRExpr, expected: TpyType | None = None) -> TpyType:
    """The type of the leaf an expression holds: its result type, except for
    a literal. A number literal sema left unresolved converts to its
    context's leaf type when the context names one and alone is the C++
    literal it spells (`int` / `double`); whether the value fits is
    `scalar_leaves.leaf_constant`'s question. A literal sema typed at the
    sum its context builds (`h.o = 3` on an `int32 | None` field) is a
    constant of the member it engages."""
    typ = expr.result_type
    if not isinstance(expr, th.THIRLiteral):
        return typ
    if isinstance(typ, (IntLiteralType, FloatLiteralType)):
        if expected is not None and (storage_leaf(expected) or owned_leaf(expected)):
            return expected
        return INT32 if isinstance(typ, IntLiteralType) else FLOAT
    if expected is not None and expected != typ and (
            isinstance(typ, OptionalType) and expected == typ.inner
            or isinstance(typ, UnionType) and expected in typ.members):
        return expected
    return typ


def scalar_param(binding: MIRParameterBinding) -> bool:
    """A parameter bound as the callee's own scalar value
    (`MIRParameterBinding.scalar_value`)."""
    return binding.scalar_value


def slot_representation(slot: MIRSlot, bindings: Mapping[MIRSlotId, MIRParameterBinding]) -> Representation:
    """The representation a slot's value has: a parameter's binding's
    passing convention (`MIRFunction.slot_bindings`), else its holding's
    (a value and owned storage are their own storage, a holder points
    elsewhere)."""
    if slot.id in bindings:
        return passing_representation(bindings[slot.id].passing)
    return holding_representation(slot.shape.holding)


def _path_key(path: tuple[object, ...]) -> tuple[str, ...]:
    return tuple(item.name if isinstance(item, th.THIRFieldIdentity) else type(item).__name__ for item in path)


def call_write_places(call: MIRCall, effects: MIRCallSummary, slots: Mapping[MIRSlotId, MIRSlot]
                      ) -> tuple[MIRPlace, ...]:
    """The caller's places a call may write: each write of its present
    effects, at its parameter path (`call_place`)."""
    return tuple(call_place(call, write.parameter, write.path, slots)
                 for write in sorted(effects.writes, key=lambda w: (w.parameter, _path_key(w.path))))


def read_leaf(slot: MIRSlot) -> TpyType:
    """The leaf type an operation reading `slot` sees: a view holder reads
    its family's owned leaf."""
    return through_view(slot.type)


def primitive_operand(slot: MIRSlot) -> bool:
    """An operand a certified primitive operation reads: an inert leaf by
    value, or an owned leaf through a borrowed holder or a view, whose
    TypeDef carries the primitive-operation contract."""
    if slot.shape.leaf_borrow:
        return primitive_owned_leaf(read_leaf(slot))
    return slot.shape.is_scalar and primitive_leaf(slot.type)


class MIRUnsupported(Exception):
    def __init__(self, node: object, reason: str) -> None:
        self.node = node
        self.reason = reason


def require(node: object, condition: bool, reason: str) -> None:
    if not condition:
        raise MIRUnsupported(node, reason)


def plain(node: object, allowed: set[str]) -> None:
    # New non-default metadata must not silently acquire scalar semantics.
    if _landing_fill(node):
        allowed = allowed | {"fill"}
    member = unsupported_metadata(node, allowed)
    require(node, member is None, f"unsupported metadata: {member}")
    # A generator / coroutine object is rebuilt in its slot, not assigned:
    # a replacement MIR does not model.
    require(node, not _frame_fill(node), "unsupported metadata: rebuild")


def _landing_fill(node: object) -> bool:
    """A write's fill that lands the value in the binding's own storage --
    assigned, or through `slot_write` -- the same value either way; a
    reseat's fill (`THIRAssign.rebind_storage`) is its consumer's to
    admit."""
    if getattr(node, "fill", None) not in (th.WriteFill.WRITE,
                                           th.WriteFill.ASSIGN):
        return False
    return not (isinstance(node, th.THIRAssign)
                and node.rebind_storage is not None)


def _frame_fill(node: object) -> bool:
    if getattr(node, "fill", None) is None:
        return False
    t = getattr(node, "resolved_type", None)
    if t is None:
        t = getattr(getattr(node, "target", None), "result_type", None)
    if t is None:
        t = getattr(getattr(node, "value", None), "result_type", None)
    if t is None:
        t = getattr(node, "elem_type", None)
    return t is not None and isinstance(
        unwrap_own(unwrap_readonly(unwrap_ref_type(t))), ConcreteFrameType)
