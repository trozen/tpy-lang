"""The provider of the derived record traits: nocopy (with its cause), Send,
Sync, storage movability -- one group solve per module at its `types` seal (and per builder
group), so a record's answer does not depend on definition order. The rules
are the existing per-type ones; during the solve they read the provisional
values."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..facts import provides, solving
from ..typesys import (MoveVerdict, NominalType, RecordInfo,
                       contains_type_kind_param, record_parts_move)
from .context import PHASE_BIND_IMPORTS

if TYPE_CHECKING:
    from .context import SemanticContext

_SOLVED = (RecordInfo.is_nocopy, RecordInfo.nocopy_cause, RecordInfo.is_send,
           RecordInfo.is_sync, RecordInfo.is_storage_movable)


def _seed(record: RecordInfo) -> dict[str, Any]:
    # Each trait is monotone upward from here: nocopy from the declaration,
    # Send / Sync from no, so a record cycle with no other evidence stays
    # non-Send / non-Sync.
    # Movability is monotone downward from the declaration: a record cycle
    # with no `@nomove` on it moves.
    return {"is_nocopy": record.declared_nocopy, "nocopy_cause": None,
            "is_send": False, "is_sync": False,
            "is_storage_movable": record.move_override is not False}


def _rule(record: RecordInfo, ctx: 'SemanticContext') -> dict[str, Any]:
    cause = None
    if record.declared_nocopy:
        nocopy = True
    elif record.has_copy:
        nocopy = False      # __copy__ opts out of propagation
    else:
        # One walk gives the verdict and the cause the C++ comment names.
        first = ctx.nocopy_first_cause(
            NominalType(record.name, _module_qname=record.qualified_name()))
        nocopy = first is not None
        if first is not None and first[0][0] == "field":
            cause = first[0][1]
    members = [f.type for f in record.fields] + list(record.parents)
    send = all(t.is_send() or contains_type_kind_param(t) for t in members)
    sync = all(t.is_sync() or contains_type_kind_param(t) for t in members)
    if record.send_override is not None:
        send = record.send_override
    if record.sync_override is not None:
        sync = record.sync_override
    if record.move_override is False:
        movable = False
    elif record.has_move:
        movable = True
    else:
        movable = record_parts_move(record, ()) is not MoveVerdict.NOT_MOVABLE
    return {"is_nocopy": nocopy, "nocopy_cause": cause, "is_send": send,
            "is_sync": sync, "is_storage_movable": movable}


@provides(*_SOLVED)
def derive_record_traits(records: list[RecordInfo], ctx: 'SemanticContext',
                         where: str, *, late: bool = False) -> None:
    """Solve and publish nocopy (with its cause) / Send / Sync for `records`
    (one module's, or one builder expansion's) at the seal instance
    `where`."""
    # Input seal: the module solve runs once the module's imports are bound
    # (its field and base types are resolved in the same phase, before the
    # solve) and before its `types` seal; a late group only after it.
    expected = ctx.types_sealed if late else ctx.completed_phase == PHASE_BIND_IMPORTS
    assert expected, (where, late, ctx.completed_phase)
    with solving(_SOLVED, records, _seed, where) as work:
        work.solve(lambda r: _rule(r, ctx))
        work.publish_all()
