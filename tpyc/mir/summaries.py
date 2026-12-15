"""Local effect/exit evidence from validated MIR, without callee scheduling."""

from collections.abc import Iterator
from dataclasses import replace
from types import MappingProxyType

from ..thir import nodes as th
from ..thir.scalar_leaves import MIRClass, value_class
from ..type_def_registry import ParamPassing
from ..typesys import TpyType, receiver_neutral_return
from .call_contract import (
    BORROWING_PASSINGS, MIR_RESULT, MIR_STATIC, OWNING_PASSINGS, MIRAliasObligation, MIRCallSummary, MIRGlobalId,
    MIRLoanTransfer, MIRParameterWrite, MIRPathWalks, MIRResultHolder, MIRReturnOrigin, MIRSummaryResult,
    MIRStoredAlternatives, MIRSummaryState, body_result, bound_params, call_result, parameter_binding,
    return_origin_problem, summary_problem, write_problem, summary_path,
)
from .call_effects import resolve_call_writes
from .shapes import (
    REGION_STEPS, SELECTORS, MIRDeref, MIRContainerElements, MIRTupleIndex, MIRUnionPayload, construct_members,
    object_prefix,
)
from .coverage import MIRUnsupported
from .definitions import MIRDefinitions
from .dependencies import (
    MIRDependencies, MIRReferent, feasible_returns, resolve_referents, seeded_loan,
)
from .presence import MIRPresence
from .prepare import MIRPrepared, validated_presence
from .retention import alias_obligation, analyze_retention, parameter_indices
from .reach import MIRStored, never_written, parameter_objects, union_covered
from .nodes import (
    MIRAlias, MIRAssign, MIRBodyKind, MIRBorrow, MIRCall, MIRCallStmt, MIRCompare, MIRConstant, MIRConstruct, MIRCopy,
    MIRFunction, MIRIteratorAdvance, MIRIteratorHasNext, MIRIteratorInit, MIRIteratorRead, MIRMove, MIRNot,
    MIRNotCovered, MIROp, MIRPoint, MIRPrint, MIRSuspend, MIRRangeAdvance, MIRRead, MIRStorageInit, MIRPlace, MIRReturn,
    MIRStatement,
    MIRSlot, MIRSlotKind, MIRSlotId, statement_call, place_walk, under_object, view_member, MIRWrap,
    MIRIsAlternative, place_shape, MIRUnionExtract,
)
from .value import (
    AGGREGATE_CLASSES, CONTAINER_CLASSES, SUM_CLASSES, MIRField, MIRHolding, MIRRecords, MIRShape,
    MIRValidationError, WRAPPER_CLASSES, inline_members,
)
from .validate import owned_leaf_place_type, statement_reads

# The passings that lend storage to the callee without a copy; a template
# trait form may copy or bind, so it is no loan.
_LENDING_PASSINGS = BORROWING_PASSINGS | {ParamPassing.MUT_REF, ParamPassing.POINTER}


def _private_records(body: MIRFunction, presence: MIRPresence, dependencies: MIRDependencies
                     ) -> frozenset[MIRSlotId]:
    """The owned record and container slots whose storage is private to the body.

    HANDED OVER: storage that leaves the body by a transfer -- a return
    (the caller then owns it), a move out, an argument at an owning
    passing, or a temporary a construct moves into the record or element
    it builds -- is private when it is read otherwise only by the borrow
    its holder takes and no borrow of it is live at a transfer. Borrows
    that complete before the transfer are harmless.

    KEPT: storage that never leaves the body is private when every use of
    it is the body's own -- the holder's borrow of the whole storage, a
    read, copy or borrow of one of its fields, a field write into it, a
    whole copy out of it, or a loan at a borrowing passing; a copy into a
    sum or tuple is not one yet, so it makes the storage foreign (a known
    callee keeps nothing but the loans its transfers publish; those and
    its writes reach this storage through the dependency pass). Escapes
    through a holder are the summary's own checks: a returned borrow has
    no parameter origin and a write's origin outside the parameters is
    refused. Its destruction is outside the summary -- by the body at
    scope end, or by the caller for a parameter handed over at OWN -- so
    its definition must still be hook-free. Only what runs counts: a use
    at a point no feasible path reaches is none."""
    slots = {s.id: s for s in body.slots}
    records = {s.id for s in body.slots if _aggregate_storage(s.shape)}
    excluded: set[MIRSlotId] = set()
    foreign: set[MIRSlotId] = set()
    transfers: list[tuple[MIRSlotId, MIRPoint]] = [
        (term.value, point) for point, term, _ in feasible_returns(presence, dependencies) if term.value in records]
    for point, stmt in presence.feasible_statements():
        reads = statement_reads(stmt)
        if isinstance(stmt, MIRAssign) and _lends_private(stmt, slots, body.record_layouts):
            # The holder's borrow of the whole storage, or of a record a
            # tuple or a sum stores inline: tracked by the dependency pass.
            continue
        # A slot can occur in one statement in several roles, so a use outside
        # the kept rule is recorded at the role that makes it one.
        own_uses: set[MIRSlotId] = set()
        if isinstance(stmt, MIRAssign):
            if stmt.target.projections:
                if isinstance(stmt.target.projections[0], MIRField):
                    own_uses.add(stmt.target.root)
                elif stmt.target.root in records:
                    foreign.add(stmt.target.root)
            # A sum's or a tuple's copy is no use of its own (the summary
            # admits a whole wrapper's, under `_wrapper_place`).
            wrapper_copy = (isinstance(stmt.value, MIRCopy)
                            and place_shape(stmt.target, slots, body.record_layouts).cls in WRAPPER_CLASSES)
            match stmt.value:
                case MIRCopy() if wrapper_copy:
                    pass
                case MIRRead(source=source) | MIRCopy(source=source) | MIRBorrow(source=source) if (
                        source.projections[:1] and isinstance(source.projections[0], MIRField)):
                    own_uses.add(source.root)
                case MIRCopy(source=source) if not source.projections:
                    own_uses.add(source.root)
        if isinstance(stmt, MIRAssign) and isinstance(stmt.value, MIRMove) and stmt.value.source in records:
            transfers.append((stmt.value.source, point))
            reads = tuple(r for r in reads if r != stmt.value.source)
        if (isinstance(stmt, MIRAssign) and isinstance(stmt.value, MIRWrap)
                and stmt.value.source is not None and stmt.value.source.root in records):
            # A temporary moved into an Optional field's payload: a transfer.
            transfers.append((stmt.value.source.root, point))
            reads = tuple(r for r in reads if r != stmt.value.source.root)
        if isinstance(stmt, MIRAssign) and isinstance(stmt.value, MIRConstruct):
            # Owned temporary storage a construct names as an operand is
            # moved into the built tuple member or container element: a
            # transfer, which leaves the destination's own slot to classify.
            moved = {f for f in stmt.value.fields if f in records and slots[f].kind is MIRSlotKind.TEMPORARY}
            transfers.extend((f, point) for f in moved)
            reads = tuple(r for r in reads if r not in moved)
        if (call := statement_call(stmt)) is not None:
            handed = {arg for arg, binding in zip(call.arguments, call.summary.parameters)
                      if binding.passing in OWNING_PASSINGS}
            lent = {arg for arg, binding in zip(call.arguments, call.summary.parameters)
                    if binding.passing not in OWNING_PASSINGS}
            for arg in handed & records:
                transfers.append((arg, point))
            excluded.update(lent & records)
            foreign.update(arg for arg, binding in zip(call.arguments, call.summary.parameters)
                           if arg in records and binding.passing not in OWNING_PASSINGS
                           and binding.passing not in _LENDING_PASSINGS)
            own_uses.update(lent)
            reads = tuple(r for r in reads if r not in handed)
        excluded.update(r for r in reads if r in records)
        foreign.update(r for r in reads if r in records and r not in own_uses)
    handed_over = {slot for slot, _ in transfers}
    for slot, point in transfers:
        held = dependencies.holders[point]
        if any(not ref.external and ref.place.root == slot and owners for ref, owners in held.items()):
            excluded.add(slot)
    return frozenset((handed_over - excluded) | (records - handed_over - foreign))


def _lends_private(stmt: MIRAssign, slots: dict[MIRSlotId, MIRSlot], layouts: MIRRecords) -> bool:
    """A borrow of a slot's whole storage or of an object an owned slot
    stores inline (`_object_root`), or a copy of an owned sum into a holder
    of its payload (`optional_to_ptr`: every member of the target holds)."""
    match stmt.value:
        case MIRBorrow(source=source):
            return not source.projections or _object_root(source, slots)
        case MIRCopy(source=source):
            target = place_shape(stmt.target, slots, layouts)
            return (not source.projections and slots[source.root].shape.owned_sum
                    and target.cls in SUM_CLASSES and all(m is None or m.is_holder for m in target.members))
    return False


def _object_root(place: MIRPlace, slots: dict[MIRSlotId, MIRSlot]) -> bool:
    """An object an owned slot stores inline, named by its one selector
    (`slot.alternative[k]`, `t[i]`, no step after it)."""
    return (len(place.projections) == 1 and slots[place.root].shape.owns_storage
            and isinstance(place.projections[0], (MIRUnionPayload, MIRTupleIndex)))


def _aggregate_storage(shape: MIRShape) -> bool:
    """Record or container storage held here: whole, or inline in a tuple
    or a sum (`owns_storage`)."""
    return shape.owns_storage and (shape.cls in AGGREGATE_CLASSES or shape.cls in WRAPPER_CLASSES)


def _member_records(shape: MIRShape) -> tuple[TpyType, ...] | None:
    """The records whose definitions a summary of a body holding a value
    of `shape` (a slot's, or a wrapper's member) needs verified; None for
    a value no summary admits. A scalar, a view of owned-leaf storage and
    an owned leaf's storage (private to the body) hold none; a holder of a
    record its record; whatever holds a container (a pointer at it, a view,
    a cursor) its record elements, destroyed and copied by the container
    itself, as it stores them (`inline_members`: through its wrapper
    members; a nested container's are its own). Inline aggregate storage
    is admitted by its slot
    (`_private_records`), not here. A cursor over a leaf walks scalars."""
    if shape.is_scalar or shape.cls is MIRClass.LEAF and shape.holding is MIRHolding.ALIAS:
        return ()
    if shape.cls in CONTAINER_CLASSES:
        return tuple(m.type for m in inline_members(shape.members) if m.cls is MIRClass.RECORD)
    if shape.view_holder or shape.leaf_storage or shape.leaf_cursor:
        return ()
    if shape.is_pointer:
        return (shape.type,)
    return None


def _member_chain(source: MIRPlace, slots: dict[MIRSlotId, MIRSlot], private: frozenset[MIRSlotId],
                  records: MIRRecords) -> MIRShape | None:
    """What `source` reaches under storage the summary accounts for -- past
    the object a holder points at (an Optional holder's payload record
    included) or under the body's private storage -- by any walk
    `shapes.step` takes (a payload selection is the presence proof's), or
    None when it lies under neither or ends at a container's structure.
    The end is the caller's to classify."""
    steps = under_object(source, slots)
    if steps is None and source.root in private:
        steps = source.projections
    if not steps:
        return None
    return place_walk(source, slots, records).end


def _transfers(body: MIRFunction, dependencies: MIRDependencies,
               parameters: dict[MIRSlotId, int]) -> frozenset[MIRLoanTransfer] | str:
    """The loans the body may store in objects the caller reaches
    (`MIRDependencies.caller_stores`), each mapped to its source: a
    parameter's seeded loan to that parameter's member, a lent view or
    owned leaf to the parameter, a literal to static storage. A loan of the
    body's own storage escapes (a conflict of the body), and one of a
    member or element of the caller's storage has no transfer form: either
    leaves the summary unpublished."""
    slots = {s.id: s for s in body.slots}
    if any(store.escaping for store in dependencies.caller_stores):
        return "summary stores a loan of the body's storage"
    found: set[MIRLoanTransfer] = set()
    for store in dependencies.caller_stores:
        holder: int | MIRResultHolder
        if store.result:
            holder = MIR_RESULT
        elif parameter_objects(slots[store.key.root]):
            # An object a parameter lends: a borrowed record's, or a
            # wrapper member's (`object_keys`).
            holder = parameters[store.key.root]
        elif not slots[store.key.root].shape.is_storage:
            return "summary store under an unmodeled holder"
        else:
            # What a body stores in an `Own[R]` parameter's object, no holder
            # of the caller's reads after the call: the argument is fresh
            # storage of the full expression, or a name the call moves, whose
            # MOVE storage event makes a holder of it live after the call a
            # retention conflict at the caller.
            continue
        path = summary_path(store.key.projections)
        for ref in store.loans:
            if not store.result and ref == seeded_loan(store.key):
                # The lent object's own loan, where the body has not replaced it yet (an exit
                # before the store, a store on some paths): the caller's join keeps it.
                continue
            if never_written(ref):
                found.add(MIRLoanTransfer(holder, path, MIR_STATIC))
                continue
            index = parameters.get(ref.place.root)
            if index is None:
                return "summary transfer source outside the parameters"
            if ref.held:
                found.add(MIRLoanTransfer(holder, path, index, summary_path(ref.place.projections)))
            elif not ref.place.projections:
                found.add(MIRLoanTransfer(holder, path, index))
            else:
                # A loan of a member's or an element's storage would need that
                # storage's own path, which no transfer source publishes.
                return "summary transfer source is a member or element"
    return frozenset(found)


def _aggregate_member(place: MIRPlace, slots: dict[MIRSlotId, MIRSlot], private: frozenset[MIRSlotId],
                   records: MIRRecords) -> bool:
    """Whether `place` is an inline record or container member of storage the summary
    accounts for (`_member_chain`): a whole member a write replaces in
    place or a copy reads, or an Optional record field's payload a holder
    borrows."""
    end = _member_chain(place, slots, private, records)
    return end is not None and end.cls in AGGREGATE_CLASSES


def _wrapper_place(place: MIRPlace, slots: dict[MIRSlotId, MIRSlot], private: frozenset[MIRSlotId],
                   records: MIRRecords, classes: frozenset[MIRClass] = WRAPPER_CLASSES) -> bool:
    """Whether `place` is a whole wrapper of one of `classes`: a slot, or
    a wrapper field of storage the summary accounts for (`_member_chain`):
    replaced, tested or copied."""
    if not place.projections:
        return slots[place.root].shape.cls in classes
    end = _member_chain(place, slots, private, records)
    return end is not None and end.cls in classes


def _container_access(source: MIRPlace, target: MIRSlot, slots: dict[MIRSlotId, MIRSlot],
                      private: frozenset[MIRSlotId], records: MIRRecords) -> bool:
    """A read the dependency pass tracks: a place under accounted storage
    (`_member_chain`), a region of a container slot, or a whole slot a
    borrowed aggregate holder takes."""
    return (_member_chain(source, slots, private, records) is not None
            or any(isinstance(p, REGION_STEPS) for p in source.projections)
            or target.shape.borrowed_aggregate)


def summarize_function(declaration: th.THIRFunction, body: MIRFunction, prepared: MIRPrepared | MIRNotCovered,
                       definitions: MIRDefinitions) -> MIRSummaryResult:
    """Unsupported evidence is opaque; malformed MIR remains a validation error.

    The summary covers every exit of the body. Possible writes are collected
    at every statement, so a write before a throw is in them, and every
    nested call's writes are promised over its own exits too; nothing the
    body holds survives an exit but its storage, which the body owns. Loops
    are summarized by the dependency and liveness fixpoints.

    An `@auto_readonly` access twin (`THIRFunction.access_twin`) summarizes
    as if its receiver were bound at its definition's passing (`CONST_REF`,
    so readonly: `parameter_binding`), so the two summaries compare equal exactly when the twin's
    effects and origins are its definition's.

    `prepared` is the body's preparation; its first dependency run's
    refusal leaves the body opaque by that reason where the summary first
    needs dependency facts."""
    if isinstance(prepared, MIRPrepared):
        if prepared.function is not body:
            raise MIRValidationError("preparation belongs to a different MIR function")
        presence: MIRPresence | None = validated_presence(prepared)
        present = presence.calls
        found = prepared.dependencies
    else:
        # Read only past the dependency facts, which this refusal stops at.
        presence = None
        present = MappingProxyType({})
        found = prepared
    callee = declaration.resolved_callee
    # A method body binds its receiver as parameter 0, and only a method's
    # callee names an owner; a constructor is function-shaped.
    method = declaration.receiver is not None
    twin = declaration.access_twin
    if (callee is None or body.kind not in ((MIRBodyKind.METHOD,) if method
                                            else (MIRBodyKind.FREE_FUNCTION, MIRBodyKind.CONSTRUCTOR))
            or (callee.identity.owner is not None) is not method
            or twin and not (method and callee.signature.result_follows_receiver and callee.signature.passings)
            or body.borrowed_result != call_result(callee, method and declaration.receiver.readonly)
            or body.return_type != body_result(declaration)
            # THIR's declared and published types, compared as THIR spells both.
            or callee.signature.return_type not in (
                declaration.return_type, receiver_neutral_return(
                    declaration.return_type, callee.signature.result_follows_receiver))):
        return MIRSummaryResult.opaque("summary definition or result contract mismatch")
    effective = bound_params(declaration)
    # The body bound each parameter as its callers bind it (`bound_params`),
    # checked against its slot by the validator.
    if effective is None or len(effective) != len(body.slot_bindings):
        return MIRSummaryResult.opaque("summary definition signature mismatch")
    slots = {s.id: s for s in body.slots}
    for (sid, binding), param in zip(body.slot_bindings.items(), effective):
        if param.passing is None:
            return MIRSummaryResult.opaque("summary parameter passing unpublished")
        # The body is the declaration's: each binding the one THIR's facts derive.
        if slots[sid].name != param.name or parameter_binding(param) != binding:
            return MIRSummaryResult.opaque("summary parameter binding mismatch")
    bindings = list(body.parameter_bindings)
    if twin:
        twin_receiver = parameter_binding(replace(effective[0], passing=callee.signature.passings[0]))
        if isinstance(twin_receiver, str):
            return MIRSummaryResult.opaque("summary parameter binding mismatch")
        bindings[0] = twin_receiver
    record_layouts = body.record_layouts
    private: list[frozenset[MIRSlotId]] = []

    def private_records() -> frozenset[MIRSlotId]:
        if not private:
            # Without dependency facts the body is opaque below, by their reason.
            private.append(frozenset(s.id for s in body.slots) if isinstance(found, MIRNotCovered)
                           else _private_records(body, presence, found))
        return private[0]

    global_reads: set[MIRGlobalId] = set()
    # The records whose definitions must verify (checked once, below): each
    # a slot holds, then each a published path reads a field of.
    verified: dict[TpyType, None] = {}
    # A slot only code no feasible path reaches names holds nothing on any
    # run; without a preparation every slot counts.
    for slot in (body.slots if presence is None else (s for s in body.slots if s.id in presence.feasible_slots)):
        shape = slot.shape
        if _aggregate_storage(shape):
            if slot.id not in private_records():
                return MIRSummaryResult.opaque("summary storage or value shape")
            # Storage private to the body (`_private_records`): whoever
            # destroys it -- the body, a callee or container it is handed
            # to, or the caller it is returned to -- runs no hook, so its
            # definition (a container's: its record elements'; a wrapper's:
            # its inline records') must be hook-free.
            records: tuple[TpyType, ...] | None = (
                (slot.type,) if shape.cls in AGGREGATE_CLASSES
                else tuple(m.type for m in shape.members if m is not None and m.is_storage))
            for m in shape.members if shape.cls in WRAPPER_CLASSES else ():
                held = () if m is None or m.is_storage else _member_records(m)
                if held is None:
                    return MIRSummaryResult.opaque("summary storage or value shape")
                records += held
        elif shape.cls in WRAPPER_CLASSES:
            # A wrapper holds what its members hold, each admitted alike.
            members = [_member_records(m) for m in shape.members if m is not None]
            records = None if None in members else tuple(r for m in members for r in m)
        else:
            records = _member_records(shape)
        if records is None:
            return MIRSummaryResult.opaque("summary storage or value shape")
        verified.update(dict.fromkeys(records))
    dependencies = found
    if isinstance(dependencies, MIRNotCovered):
        return MIRSummaryResult.opaque(f"summary dependencies: {dependencies.reason}")
    parameters = parameter_indices(body)
    writes: set[MIRParameterWrite] = set()
    returns: set[MIRReturnOrigin] = set()
    # What the body's replacements store in each parameter-rooted sum, by
    # storage: each replaced parameter storage covers the sums under the
    # storage standing at its anchor, by what its statement states
    # (`MIRReplacement.stored`), the caller's rule for a call write.
    stored: MIRStored = {}
    assert isinstance(prepared, MIRPrepared)
    kills = prepared.kills

    def include_stored(point: MIRPoint) -> None:
        for replacement in kills.replacements.get(point, ()):
            outcomes = {ref.place: outcome for ref, outcome in replacement.stored
                        if ref.external and ref.place.root in parameters}
            for origin, at in replacement.anchored:
                if origin.external and origin.place.root in parameters:
                    # No anchor storage to state the sums below: it states none.
                    union_covered(stored, origin.place if at is None else at.place,
                                  {} if at is None else outcomes, slots, record_layouts, referent=True)

    def include_writes(origins: frozenset[MIRReferent] | None) -> str | None:
        if origins is None:
            return "summary missing write origin"
        for origin in origins:
            if not origin.external and slots[origin.place.root].shape.owns_storage:
                # A write into the body's own storage: nothing the caller can observe.
                continue
            if not origin.external or origin.place.root not in parameters:
                return "summary unsupported write origin"
            # Published as the full path, under the one grammar and endpoint
            # rule a caller checks it by; each field must be a member of the
            # layout of the storage its hop reads.
            index = parameters[origin.place.root]
            write = MIRParameterWrite(index, summary_path(origin.place.projections))
            problem = write_problem(write, tuple(bindings), definitions.layouts)
            if problem is not None:
                return f"summary unsupported write origin: {problem}"
            writes.add(write)
        return None

    # The borrowed result the summary publishes, as a caller binds it.
    result = call_result(callee, bool(bindings) and bindings[0].readonly)
    assert presence is not None
    # Only code a feasible path reaches touches a global: a global slot a
    # statement there uses (a handle the body only reads; a write refuses
    # at its statement), and what a call there reads.
    handles = {slot.id: slot.global_id for slot in body.slots if slot.kind is MIRSlotKind.GLOBAL}
    result_returns = ({point.block: term for point, term, _ in feasible_returns(presence, dependencies)}
                      if body.borrowed_result is not None else {})

    def body_order() -> Iterator[tuple[MIRPoint, MIRStatement | MIRReturn]]:
        """Each feasible statement at its point, then its block's return, in
        body order: the first refusal is the first the body runs into."""
        for block in presence.feasible_blocks():
            for index, stmt in enumerate(block.statements):
                yield MIRPoint(block.id, index), stmt
            if block.id in result_returns:
                yield MIRPoint(block.id, len(block.statements)), result_returns[block.id]

    for point, stmt in body_order():
        state = dependencies.referents[point]
        if isinstance(stmt, MIRReturn):
            origins = resolve_referents(MIRPlace(stmt.value), state, slots, record_layouts)
            if not origins:
                return MIRSummaryResult.opaque("summary missing return origin")
            view = value_class(body.borrowed_result.type) is MIRClass.VIEW
            for origin in origins:
                path = origin.place.projections
                if not origin.external or origin.place.root not in parameters:
                    # A global, a static literal or the body's own storage has no parameter.
                    return MIRSummaryResult.opaque("view result origin outside the parameters" if view
                                                   else "summary unsupported return origin")
                index = parameters[origin.place.root]
                # The exact place under the parameter, under the one grammar
                # and endpoint rule a caller checks the origin by; each field
                # must be a member of the layout of the storage its hop reads.
                returned = MIRReturnOrigin(index, summary_path(path))
                problem = return_origin_problem(returned, result, tuple(bindings), definitions.layouts)
                if problem is not None:
                    return MIRSummaryResult.opaque(f"summary unsupported return origin: {problem}")
                returns.add(returned)
            continue
        # A projected target's root is among the statement's reads.
        global_reads.update(handles[sid] for sid in statement_reads(stmt) if sid in handles)
        include_stored(point)
        if (call := present.get(point)) is not None:
            global_reads.update(call.call.summary.global_reads)
            problem = include_writes(resolve_call_writes(call, state, slots, record_layouts))
            if problem is not None:
                return MIRSummaryResult.opaque(problem)
        if isinstance(stmt, MIRCallStmt):
            continue
        if (isinstance(stmt, MIRStorageInit) and not stmt.target.projections
                and stmt.target.root in private_records()):
            # Private storage built empty: it holds no record yet.
            continue
        if isinstance(stmt, MIRPrint):
            # Its argument reads and its raise are already the summary's, and it
            # writes no TPy storage; a signal handler run at its check point is
            # BUGS.md#signal-handler-writes-unchecked-at-check-points.
            continue
        if isinstance(stmt, MIRSuspend):
            # What a suspension hands its caller is the caller's handle's to summarize.
            return MIRSummaryResult.opaque("summary suspension")
        if not isinstance(stmt, MIRAssign):
            return MIRSummaryResult.opaque("summary storage operation")
        target = slots[stmt.target.root]
        if target.kind is MIRSlotKind.GLOBAL:
            return MIRSummaryResult.opaque("summary global access")
        if view_member(stmt.target) is not None:
            # A view member rebound replaces no storage; what it stores in
            # an object the caller reaches is a transfer (`_transfers`).
            continue
        leaf_place = owned_leaf_place_type(stmt.target, slots, record_layouts) is not None
        own_storage = not stmt.target.projections and target.shape.owns_storage
        elements = stmt.target.projections[-1:] == (MIRContainerElements(),)
        origins = (resolve_referents(stmt.target, state, slots, record_layouts) if stmt.target.projections
                   else frozenset())
        # A whole record replaced through a holder of the body's private storage (a reseat).
        private_target = (stmt.target.projections == object_prefix(target.shape) and bool(origins)
                          and all(not o.external and (not o.place.projections or _object_root(o.place, slots))
                                  and o.place.root in private_records() for o in origins))
        # An inline record member replaced whole: published as a write of
        # the member under a parameter, nothing under private storage.
        member = _aggregate_member(stmt.target, slots, private_records(), record_layouts)
        # An Optional record field replaced whole: published like a member.
        wrapper = _wrapper_place(stmt.target, slots, private_records(), record_layouts)
        # A write event's target is admitted where its origin is: the
        # body's own storage, or a caller place the write endpoint rule
        # admits (`include_writes`). A whole caller object replaced
        # through its holder has no summary path.
        through_holder = isinstance(stmt.target.projections[-1] if stmt.target.projections else None, MIRDeref)
        if stmt.storage_write is not None and through_holder and not (private_target or leaf_place):
            return MIRSummaryResult.opaque("summary storage operation")
        if stmt.target.projections:
            problem = include_writes(origins or None)
            if problem is not None:
                return MIRSummaryResult.opaque(problem)
        match stmt.value:
            case MIRCall():
                pass
            case MIRConstant() | MIRCompare() | MIRNot() | MIROp() | MIRRangeAdvance():
                pass
            case MIRBorrow(source=source) if ((not source.projections or _object_root(source, slots))
                                              and source.root in private_records() and target.shape.is_pointer):
                # A record holder of the body's private storage, or of an object it stores inline.
                pass
            case MIRBorrow(source=source) if (target.shape.is_pointer
                                              and slots[source.root].shape.cls in WRAPPER_CLASSES
                                              and under_object(source, slots) == ()):
                # A record holder of what a wrapper's pointer member points at.
                pass
            case MIRUnionExtract(source=source) if (
                    len(source.projections) == 1 and slots[source.root].shape.cls in SUM_CLASSES
                    and (target.shape.is_pointer or target.shape.holding is MIRHolding.ALIAS)):
                # A holder of a sum's selected record, or an alias of its
                # scalar payload: the dependency pass tracks either.
                pass
            case MIRConstruct() if not stmt.target.projections and all(
                    m.is_holder or m.is_scalar for _, m in construct_members(target.shape, record_layouts)):
                # A value built from the body's own slots, holding no
                # storage member (a tuple of holders and scalars): what
                # it holds the dependency pass tracks.
                pass
            case MIRBorrow(source=source) if (target.shape.is_pointer
                                              and _aggregate_member(source, slots, private_records(),
                                                                 record_layouts)):
                # A record holder of an inline member: the dependency pass
                # tracks it to the member's place, so a write through it is
                # published (or kept private) by its origin, and a returned
                # one meets the return rule.
                pass
            case MIRCopy(source=source) if place_shape(stmt.target, slots, record_layouts).cls in WRAPPER_CLASSES:
                # Another wrapper's members copied in (`validate_wrapper_copy`),
                # or a holder rebound.
                if not (wrapper and _wrapper_place(source, slots, private_records(), record_layouts)):
                    return MIRSummaryResult.opaque("summary unsupported operation")
            case MIRCopy() if (own_storage and stmt.target.root in private_records()) or private_target:
                # A record copied into the body's private storage.
                pass
            case MIRCopy(source=source) if member and (
                    source.projections in ((), object_prefix(slots[source.root].shape))
                    or _aggregate_member(source, slots, private_records(), record_layouts)
                    or _container_access(source, target, slots, private_records(), record_layouts)):
                # A record copied into a member: a read of the body's own
                # storage, of what a holder points at, of another member or
                # of an element.
                pass
            case MIRCopy() | MIRBorrow() if (leaf_place or elements or target.shape.leaf_storage
                                             or target.shape.leaf_borrow):
                # Reads of an owned leaf into the body's own storage, a
                # field's buffer, or holders (view holders included).
                pass
            case MIRCopy(source=source) | MIRBorrow(source=source) | MIRRead(source=source) if (
                    _container_access(source, target, slots, private_records(), record_layouts)):
                # Element reads and borrows, container views, and borrows
                # of a container field: reads the dependency pass tracks.
                pass
            case MIRRead(source=source):
                # Scalar field reads, through inline record members too, are
                # safe on a live borrowed record and on the body's private
                # record storage; wrapper extraction and other projections
                # need more proof.
                path = source.projections
                if len(path) == 1 and isinstance(path[0], SELECTORS) and place_shape(
                        source, slots, record_layouts).scalar_by_value:
                    # A wrapper's scalar member (a sum's under its presence proof).
                    pass
                elif path:
                    end = _member_chain(source, slots, private_records(), record_layouts)
                    if end is None or end.cls is not MIRClass.LEAF:
                        return MIRSummaryResult.opaque("summary unsupported read projection")
            case MIRAlias():
                if not target.shape.borrow_holder:
                    return MIRSummaryResult.opaque("summary unsupported alias")
            case MIRMove() if leaf_place:
                # A by-value owned leaf moved into a field's buffer, as a copy is.
                pass
            case MIRConstruct() | MIRMove() if own_storage or elements or private_target or member:
                # Building the body's own storage, or handing it to an
                # element or a member (which takes the moved value; the
                # moved storage is a transfer of `_private_records`).
                pass
            case MIRConstruct() if wrapper and stmt.target.projections:
                # A tuple field rebuilt in place from its members (`construct_ok`).
                pass
            case MIRIteratorInit() | MIRIteratorHasNext() | MIRIteratorRead() | MIRIteratorAdvance():
                pass
            case MIRWrap(source=source) if wrapper and (
                    not stmt.target.projections
                    or source is None or slots[source.root].kind is MIRSlotKind.TEMPORARY):
                # A holder rebound, or a field emptied or engaged with a
                # temporary moved into the payload.
                pass
            case MIRIsAlternative(source=source) if _wrapper_place(source, slots, private_records(),
                                                               record_layouts, SUM_CLASSES):
                pass
            case _:
                return MIRSummaryResult.opaque("summary unsupported operation")
    transfers = _transfers(body, dependencies, parameters)
    if isinstance(transfers, str):
        return MIRSummaryResult.opaque(transfers)
    normal_return_only = not presence.may_raise
    summary = MIRCallSummary(callee, tuple(bindings),
                             frozenset(range(len(bindings))), frozenset(writes), frozenset(),
                             frozenset(returns), transfers, normal_return_only,
                             frozenset(global_reads))
    assert isinstance(prepared, MIRPrepared)
    obligations = _obligations(prepared)
    if isinstance(obligations, str):
        return MIRSummaryResult.opaque(obligations)
    summary = replace(summary, obligations=obligations, stored=frozenset(
        MIRStoredAlternatives(parameters[place.root], summary_path(place.projections), outcome)
        for place, outcome in stored.items()))
    walks: MIRPathWalks = {}
    problem = summary_problem(summary, definitions.layouts, walks)
    if problem is not None:
        return MIRSummaryResult.opaque(problem)
    # A layout alone, which a refused definition keeps, publishes no path
    # through the record.
    verified.update(dict.fromkeys(hop.holder.type for walked in walks.values() for hop in walked.hops
                                  if isinstance(hop.projection, MIRField)))
    for typ in verified:
        try:
            definitions.get(declaration, typ)
        except MIRUnsupported as failure:
            return MIRSummaryResult.opaque(f"summary record: {failure.reason}")
    return MIRSummaryResult(MIRSummaryState.KNOWN, summary=summary)


def _obligations(prepared: MIRPrepared) -> frozenset[MIRAliasObligation] | str:
    """The no-alias obligations the body's retention conflicts between two
    parameters are (`alias_obligation`). A body with a conflict its
    caller's arguments can create but no obligation states has no summary,
    nor does one whose conflicts are unknown: a caller could not tell which
    arguments it must keep apart. One the summary cannot state is refused
    with the rest of it (`summary_problem`)."""
    body = prepared.function
    retention = analyze_retention(prepared)
    if isinstance(retention, MIRNotCovered):
        return f"summary retention: {retention.reason}"
    parameters = parameter_indices(body)
    slots = {slot.id: slot for slot in body.slots}
    found: set[MIRAliasObligation] = set()
    for conflict in retention.conflicts:
        obligation = alias_obligation(conflict, parameters, slots, body.record_layouts)
        if isinstance(obligation, str):
            return f"summary retention: {obligation}"
        if obligation is not None:
            found.add(obligation)
    return frozenset(found)
