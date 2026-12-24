"""
What a module's C++ header defines of its records' members, read from
signatures alone: which member bodies stand in the header, which dunders get
an operator defined in the class, and what a return holds. The import-cycle
gate (`Compiler._reject_completeness_cycle_in_scc`) asks this before any body
is analyzed: a header sees an import-cycle peer only as a forward declaration.
"""

from __future__ import annotations

from enum import Enum

from .emitted_members import EmittedMember, MemberKind, MemberSignature
from .identity_map import IdentitySet
from .modules.defs import BINOP_TO_METHOD, BINOP_TO_RMETHOD, UNARYOP_TO_METHOD
from .parse import TpyFunction, TpyRecord
from .typesys import TpyType, error_return_uses_borrow_slot, protocol_return


def body_in_cycle_member_header(sig: MemberSignature, *, variant: bool) -> bool:
    """Whether a record of an import cycle's member module defines this
    member's body in its header. A template body must be visible wherever it
    is instantiated, and an overload set ``variant``'s deduced return before
    any caller. Every other body goes to the .cpp, which sees the complete
    peers."""
    return sig.template or (sig.deduced and variant)


# C++ has no floor division: `/` would collide with `__truediv__`'s. `**` is
# a call.
_FRIEND_BINARY_DUNDERS = frozenset(
    method for table in (BINOP_TO_METHOD, BINOP_TO_RMETHOD)
    for op, method in table.items() if op not in ("//", "**"))
_FRIEND_UNARY_DUNDERS = frozenset(UNARYOP_TO_METHOD.values())


def friend_operator_methods(record: TpyRecord,
                            members: list[EmittedMember]) -> list[TpyFunction]:
    """The dunders among ``record``'s emitted ``members`` that C++ reaches
    through a friend operator defined in the class, the binary ones first. A
    dunder no member emits (a bodyless binding) has none."""
    emitted = IdentitySet(entry.func for entry in members
                          if entry.kind not in (MemberKind.CTOR, MemberKind.DESTRUCTOR))
    methods = [m for m in record.methods if m in emitted]
    return ([m for m in methods if m.params and m.name in _FRIEND_BINARY_DUNDERS]
            + [m for m in methods if not m.params and m.name in _FRIEND_UNARY_DUNDERS])


class ReturnSlot(Enum):
    """What a function's C++ return holds."""
    PROTOCOL = "protocol"   # the @dynamic base by reference, or deduced `auto`
    PLAIN = "plain"         # `to_cpp_return`'s form
    EXPECTED = "expected"   # `std::expected<storage form, E>`
    EXPECTED_BORROW = "expected_borrow"  # `std::expected<val_or_ref<T>, E>`


def return_slot_kind(return_type: TpyType, *, error_return: bool) -> ReturnSlot:
    """The slot a return of `return_type` takes, `@error_return` or not."""
    if protocol_return(return_type) is not None:
        return ReturnSlot.PROTOCOL
    if not error_return:
        return ReturnSlot.PLAIN
    if error_return_uses_borrow_slot(return_type):
        return ReturnSlot.EXPECTED_BORROW
    return ReturnSlot.EXPECTED
