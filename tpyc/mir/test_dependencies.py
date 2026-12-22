"""Copied holders retain storage independently of source reseats and last use."""

from collections.abc import Callable
from dataclasses import replace
from types import MappingProxyType
import random
import re

import pytest

from ..compilation_context import activate_compiler
from ..thir.testutil import _compile, _entry
from ..typesys import BOOL, INT32, OptionalType, ReadonlyType, TupleType, UnionType, VoidType
from .dependencies import (
    MIRDependencies, MIRReferent, MIRReferents, MIRUnseededLoan, _Unsettled, _dependencies, _flow, dump_dependencies,
)
from .collect import enumerate_bodies
from .liveness import MIRPoint, _liveness
from .testutil import dump_compiled_mir, lower_constructor, lower_function
from .nodes import (
    MIRAlias, MIRAssign, MIRBlock, MIRBlockId, MIRBodyId, MIRBorrow, MIRBranch, MIRCallStmt, MIRConstant, MIRCopy,
    MIRFunction, MIRGoto, MIRIsAlternative, MIRMove, MIRNotCovered, MIRPlace, MIRRead, MIRReturn, MIRSlot, MIRSlotId,
    MIRStatement,
    MIRBodyKind, MIRSlotKind, MIRStorageDuration, MIRStorageWrite, MIRStorageWriteMode, MIRConstruct, MIRUnionExtract, MIRWrap,
)
from .shapes import MIRDeref, MIRTupleIndex, MIRUnionPayload
from .value import MIRField, MIRFieldId, MIRHolding, MIRRecordLayout, MIRValidationError
from . import dependencies, liveness, presence, scope_lifetime, validate
from .validate import dataflow_order, successors
from .testutil import (
    compiled_definitions, construction, hand_record, bind_parameters, alias_shape, borrowed_shape, leaf_shape, optional_shape,
    owned_shape, reslot, tuple_shape, union_shape, prepared,
)
from ..thir.scalar_leaves import MIRClass
from .prepare import first_phase, validate_function
from .region_flow import MIRRegionFlow, outgoing_edges

B = MIRBodyId("dependencies", "test")
P, Q, FLAG, X, Y, Z, OUT, STORE, STORE2 = (MIRSlotId(B, i) for i in range(9))
A, C, D, E = (MIRBlockId(B, i) for i in range(4))
CELL = hand_record("Cell", "dependencies.Cell", value=INT32)
FIELD = MIRField(MIRFieldId(CELL, "value"), INT32)
LAYOUT = MIRRecordLayout(CELL, (FIELD,), True, True)


def reference(sid: MIRSlotId, *, param: bool = False, readonly: bool = False) -> MIRSlot:
    return MIRSlot(sid, borrowed_shape(CELL, readonly=readonly), MIRSlotKind.PARAMETER if param else MIRSlotKind.LOCAL)


def analyze(fn: MIRFunction) -> MIRDependencies:
    result = prepared(fn).dependencies
    assert isinstance(result, MIRDependencies), result
    return result


def external(sid: MIRSlotId, *path) -> frozenset[MIRReferent]:
    return frozenset({MIRReferent(MIRPlace(sid, path), external=True)})


def test_alias_snapshot_survives_source_reseat_and_last_use() -> None:
    slots = (reference(P, param=True), reference(Q, param=True), reference(X), reference(Y),
             MIRSlot(OUT, leaf_shape(INT32), MIRSlotKind.LOCAL))
    fn = bind_parameters(MIRFunction(B, INT32, slots, (MIRBlock(A, (
        MIRAssign(MIRPlace(X), MIRAlias(P)),
        MIRAssign(MIRPlace(Y), MIRAlias(X)),
        MIRAssign(MIRPlace(X), MIRAlias(Q)),
        MIRAssign(MIRPlace(OUT), MIRRead(MIRPlace(Y, (MIRDeref(), FIELD)))),
    ), MIRReturn(OUT)),), A))
    result = analyze(fn)
    point = MIRPoint(A, 3)
    assert result.referents[point][MIRPlace(X)] == external(Q)
    assert result.active[point] == {MIRPlace(Y): external(P)}
    assert result.holders[point] == {next(iter(external(P))): {MIRPlace(Y)}}
    assert result.active[MIRPoint(A, 4)] == {}
    with pytest.raises(TypeError):
        result.active[point][MIRPlace(Y)] = frozenset()
    assert dump_dependencies(result) == dump_dependencies(analyze(fn))


@pytest.mark.parametrize("shape", ["tuple", "optional", "union"])
def test_aggregate_copy_retains_original_payload(shape: str) -> None:
    member = borrowed_shape(CELL)
    if shape == "tuple":
        wrapper = MIRSlot(X, tuple_shape(TupleType((CELL, INT32)), (member, leaf_shape(INT32))), MIRSlotKind.LOCAL)
        scalar = MIRSlot(Z, leaf_shape(INT32), MIRSlotKind.PARAMETER)
        initial, copy, reseat = MIRConstruct((P, Z)), MIRCopy(MIRPlace(X)), MIRConstruct((Q, Z))
        path = (MIRTupleIndex(0),)
    elif shape == "optional":
        wrapper = MIRSlot(X, optional_shape(OptionalType(CELL), borrowed_shape(CELL)), MIRSlotKind.LOCAL)
        scalar = MIRSlot(Z, leaf_shape(BOOL), MIRSlotKind.TEMPORARY)
        initial, copy, reseat = MIRWrap(1, MIRPlace(P)), MIRCopy(MIRPlace(X)), MIRWrap(0)
        path = (MIRUnionPayload(1),)
    else:
        other = hand_record("Other", "dependencies.Other")
        wrapper = MIRSlot(X, union_shape(UnionType((CELL, other)), (member, borrowed_shape(other))), MIRSlotKind.LOCAL)
        scalar = MIRSlot(Z, leaf_shape(BOOL), MIRSlotKind.TEMPORARY)
        initial, copy, reseat = MIRWrap(0, MIRPlace(P)), MIRCopy(MIRPlace(X)), MIRWrap(0, MIRPlace(Q))
        path = (MIRUnionPayload(0),)
    statements = (MIRAssign(MIRPlace(X), initial), MIRAssign(MIRPlace(Y), copy), MIRAssign(MIRPlace(X), reseat))
    read = MIRAssign(MIRPlace(OUT), MIRRead(MIRPlace(Y, (*path, MIRDeref(), FIELD))))
    if shape == "tuple":
        blocks = (MIRBlock(A, (*statements, read), MIRReturn(OUT)),)
    else:
        guard = MIRIsAlternative(MIRPlace(Y), (1,)) if shape == "optional" else MIRIsAlternative(MIRPlace(Y), (0,))
        blocks = (MIRBlock(A, (*statements, MIRAssign(MIRPlace(Z), guard)), MIRBranch(Z, C, D)),
                  MIRBlock(C, (read,), MIRReturn(OUT)),
                  MIRBlock(D, (MIRAssign(MIRPlace(OUT), MIRConstant(0)),), MIRReturn(OUT)))
    fn = bind_parameters(MIRFunction(B, INT32, (reference(P, param=True), reference(Q, param=True), wrapper,
                     replace(wrapper, id=Y), scalar, MIRSlot(OUT, leaf_shape(INT32), MIRSlotKind.LOCAL)), blocks, A))
    result = analyze(fn)
    point = MIRPoint(A, 3)
    assert result.active[point] == {MIRPlace(Y, path): external(P)}
    assert result.referents[point].get(MIRPlace(X, path), frozenset()) == (
        frozenset() if shape == "optional" else external(Q))


def test_local_storage_copy_move_and_replacement_keep_distinct_origins() -> None:
    storage = MIRSlot(STORE, owned_shape(CELL), MIRSlotKind.TEMPORARY, storage_duration=MIRStorageDuration.BODY)
    third = MIRSlotId(B, 9)
    slots = (MIRSlot(P, leaf_shape(INT32), MIRSlotKind.PARAMETER), reference(X),
             reference(Y), reference(Z),
             storage, replace(storage, id=STORE2), replace(storage, id=third))
    fn = bind_parameters(MIRFunction(B, VoidType(), slots, (MIRBlock(A, (
        MIRAssign(MIRPlace(STORE), construction(LAYOUT, P), storage_write=MIRStorageWrite(MIRStorageWriteMode.INITIALIZE)),
        MIRAssign(MIRPlace(X), MIRBorrow(MIRPlace(STORE))),
        MIRAssign(MIRPlace(Y), MIRAlias(X)),
        MIRAssign(MIRPlace(STORE2), MIRCopy(MIRPlace(X, (MIRDeref(),)))),
        MIRAssign(MIRPlace(third), MIRMove(STORE2)),
        MIRAssign(MIRPlace(Z), MIRBorrow(MIRPlace(third))),
        # The moved-from storage is built again before it is borrowed.
        MIRAssign(MIRPlace(STORE2), construction(LAYOUT, P), storage_write=MIRStorageWrite(MIRStorageWriteMode.INITIALIZE)),
        MIRAssign(MIRPlace(X), MIRBorrow(MIRPlace(STORE2))),
        MIRAssign(MIRPlace(Y, (MIRDeref(),)), construction(LAYOUT, P),
                  storage_write=MIRStorageWrite(MIRStorageWriteMode.IN_PLACE, Y)),
        MIRAssign(MIRPlace(Y, (MIRDeref(), FIELD)), MIRRead(MIRPlace(P))),
        MIRAssign(MIRPlace(Z, (MIRDeref(), FIELD)), MIRRead(MIRPlace(P))),
    ), MIRReturn()),), A, records=(LAYOUT,)))
    result = analyze(fn)
    state = result.referents[MIRPoint(A, 9)]
    for holder, root in ((X, STORE2), (Y, STORE), (Z, third)):
        assert state[MIRPlace(holder)] == {MIRReferent(MIRPlace(root))}
    assert MIRPlace(Y) in result.active[MIRPoint(A, 9)]
    assert MIRPlace(Y) not in result.active[MIRPoint(A, 10)]


def test_tuple_leaves_and_parameter_payloads_keep_separate_origins() -> None:
    layout = (borrowed_shape(CELL),) * 2
    pair = MIRSlot(X, tuple_shape(TupleType((CELL, CELL)), layout), MIRSlotKind.LOCAL)
    slots = (reference(P, param=True), reference(Q, param=True), pair,
             replace(pair, id=Y), replace(pair, id=Z, kind=MIRSlotKind.PARAMETER))
    fn = bind_parameters(MIRFunction(B, VoidType(), slots, (MIRBlock(A, (
        MIRAssign(MIRPlace(X), MIRConstruct((P, Q))),
        MIRAssign(MIRPlace(Y), MIRCopy(MIRPlace(X))),
        MIRAssign(MIRPlace(X), MIRCopy(MIRPlace(Z))),
        MIRAssign(MIRPlace(Y), MIRCopy(MIRPlace(Y))),
    ), MIRReturn()),), A))
    state = analyze(fn).referents[MIRPoint(A, 4)]
    for index, param in enumerate((P, Q)):
        path = (MIRTupleIndex(index),)
        assert state[MIRPlace(Y, path)] == external(param)
        assert state[MIRPlace(X, path)] == external(Z, *path)


def test_record_union_extraction_survives_switch_to_other_alternative() -> None:
    other = hand_record("Other", "dependencies.Other")
    layout = tuple(borrowed_shape(t) for t in (CELL, other))
    wrapper = MIRSlot(X, union_shape(UnionType((CELL, other)), layout), MIRSlotKind.LOCAL)
    first = MIRPlace(X, (MIRUnionPayload(0),))
    slots = (reference(P, param=True), reslot(reference(Q, param=True), type=other), wrapper,
             reference(Y), MIRSlot(FLAG, leaf_shape(BOOL), MIRSlotKind.TEMPORARY),
             MIRSlot(OUT, leaf_shape(INT32), MIRSlotKind.LOCAL))
    fn = bind_parameters(MIRFunction(B, INT32, slots, (
        MIRBlock(A, (MIRAssign(MIRPlace(X), MIRWrap(0, MIRPlace(P))),
                     MIRAssign(MIRPlace(FLAG), MIRIsAlternative(MIRPlace(X), (0,)))), MIRBranch(FLAG, C, D)),
        MIRBlock(C, (MIRAssign(MIRPlace(Y), MIRUnionExtract(first)),
                     MIRAssign(MIRPlace(X), MIRWrap(1, MIRPlace(Q))),
                     MIRAssign(MIRPlace(OUT), MIRRead(MIRPlace(Y, (MIRDeref(), FIELD))))), MIRReturn(OUT)),
        MIRBlock(D, (MIRAssign(MIRPlace(OUT), MIRConstant(0)),), MIRReturn(OUT)),
    ), A))
    result = analyze(fn)
    state = result.referents[MIRPoint(C, 2)]
    assert first not in state
    assert state[MIRPlace(X, (MIRUnionPayload(1),))] == external(Q)
    assert result.active[MIRPoint(C, 2)] == {MIRPlace(Y): external(P)}


def test_inline_paths_append_to_original_origin_and_preserve_readonly() -> None:
    parent = hand_record("Parent", "dependencies.Parent")
    child = MIRField(MIRFieldId(parent, "child"), CELL)
    slots = (reslot(reference(P, param=True, readonly=True), type=parent),
             reference(X, readonly=True), reference(Y, readonly=True),
             MIRSlot(OUT, leaf_shape(INT32), MIRSlotKind.LOCAL))
    fn = bind_parameters(MIRFunction(B, INT32, slots, (MIRBlock(A, (
        MIRAssign(MIRPlace(X), MIRBorrow(MIRPlace(P, (MIRDeref(), child)))),
        MIRAssign(MIRPlace(Y), MIRAlias(X)),
        MIRAssign(MIRPlace(OUT), MIRRead(MIRPlace(Y, (MIRDeref(), FIELD)))),
    ), MIRReturn(OUT)),), A), fields=(child,))
    result = analyze(fn)
    assert result.active[MIRPoint(A, 2)] == {MIRPlace(Y): external(P, child)}
    assert result.function.slots[2].readonly


@pytest.mark.parametrize("readonly,mutual", [(False, False), (True, False), (True, True)])
def test_recursive_field_graph_is_rejected_before_unbounded_path_growth(readonly: bool, mutual: bool) -> None:
    other = hand_record("Other", "dependencies.Other") if mutual else CELL
    target_type = ReadonlyType(other) if readonly else other
    child = MIRField(MIRFieldId(CELL, "child"), target_type)
    projections = (MIRDeref(), child)
    if mutual:
        projections += (MIRField(MIRFieldId(other, "parent"), ReadonlyType(CELL)),)
    fn = bind_parameters(MIRFunction(B, VoidType(), (reference(P, param=True, readonly=readonly), reference(X, readonly=readonly)), (
        MIRBlock(A, (MIRAssign(MIRPlace(X), MIRAlias(P)),), MIRGoto(C)),
        MIRBlock(C, (MIRAssign(MIRPlace(X), MIRBorrow(MIRPlace(X, projections))),), MIRGoto(C)),
    ), A), fields=projections[1:])
    result = prepared(fn)
    assert isinstance(result, MIRNotCovered) and result.reason == "recursive inline field paths"


@pytest.mark.parametrize("taken", [False, True])
def test_a_recursive_field_path_counts_only_where_a_feasible_path_takes_it(taken: bool) -> None:
    # The borrow of `x.child` sits behind a constant test: presence rules its block out when the
    # constant is false, and a path no run takes completes no cycle.
    child = MIRField(MIRFieldId(CELL, "child"), CELL)
    fn = bind_parameters(MIRFunction(B, VoidType(), (
        reference(P, param=True), reference(X), MIRSlot(FLAG, leaf_shape(BOOL), MIRSlotKind.LOCAL)), (
        MIRBlock(A, (MIRAssign(MIRPlace(X), MIRAlias(P)), MIRAssign(MIRPlace(FLAG), MIRConstant(taken))),
                 MIRBranch(FLAG, C, D)),
        MIRBlock(C, (MIRAssign(MIRPlace(X), MIRBorrow(MIRPlace(X, (MIRDeref(), child)))),), MIRReturn()),
        MIRBlock(D, (), MIRReturn()),
    ), A), fields=(child,))
    result = prepared(fn)
    if taken:
        assert isinstance(result, MIRNotCovered) and result.reason == "recursive inline field paths"
    else:
        assert not isinstance(result, MIRNotCovered)
        assert MIRPoint(C, 0) not in result.presence.points


def test_missing_and_malformed_backing_facts_fail_explicitly() -> None:
    storage = MIRSlot(STORE, owned_shape(CELL), MIRSlotKind.TEMPORARY)
    fn = bind_parameters(MIRFunction(B, VoidType(), (storage, MIRSlot(P, leaf_shape(INT32), MIRSlotKind.PARAMETER)), (
        MIRBlock(A, (MIRAssign(MIRPlace(STORE), construction(LAYOUT, P), storage_write=MIRStorageWrite(MIRStorageWriteMode.INITIALIZE)),), MIRReturn()),), A,
        records=(LAYOUT,)))
    with pytest.raises(MIRValidationError, match="owned storage needs a placement"):
        prepared(fn).dependencies
    for duration in ("body", MIRStorageDuration.CALLER):
        with pytest.raises(MIRValidationError, match="storage duration"):
            validate_function(bind_parameters(replace(fn, slots=(replace(storage, storage_duration=duration), fn.slots[1]))))


@pytest.mark.parametrize("local", [False, True])
def test_scalar_union_alias_depends_on_wrapper_but_scalar_copy_does_not(local: bool) -> None:
    typ = UnionType((INT32, BOOL))
    wrapper = MIRSlot(P, union_shape(typ, (leaf_shape(INT32), leaf_shape(BOOL))), MIRSlotKind.PARAMETER,
                      storage_duration=MIRStorageDuration.CALLER)
    source = Q if local else P
    payload = MIRPlace(source, (MIRUnionPayload(0),))
    slots = (wrapper, MIRSlot(FLAG, leaf_shape(BOOL), MIRSlotKind.TEMPORARY),
             MIRSlot(X, alias_shape(INT32, readonly=True), MIRSlotKind.LOCAL, alias_source=payload),
             MIRSlot(OUT, leaf_shape(INT32), MIRSlotKind.LOCAL))
    prefix = ()
    if local:
        slots += (replace(wrapper, id=Q, kind=MIRSlotKind.LOCAL, storage_duration=MIRStorageDuration.BODY),)
        prefix = (MIRAssign(MIRPlace(Q), MIRCopy(MIRPlace(P)),
                            storage_write=MIRStorageWrite(MIRStorageWriteMode.INITIALIZE)),)
    fn = bind_parameters(MIRFunction(B, INT32, slots, (
        MIRBlock(A, (*prefix, MIRAssign(MIRPlace(FLAG), MIRIsAlternative(MIRPlace(source), (0,)))), MIRBranch(FLAG, C, D)),
        MIRBlock(C, (MIRAssign(MIRPlace(X), MIRUnionExtract(payload)),
                     MIRAssign(MIRPlace(OUT), MIRRead(MIRPlace(X)))), MIRReturn(OUT)),
        MIRBlock(D, (MIRAssign(MIRPlace(OUT), MIRConstant(0)),), MIRReturn(OUT)),
    ), A))
    result = analyze(fn)
    assert result.active[MIRPoint(C, 1)] == {MIRPlace(X): {MIRReferent(payload)}}
    assert result.active[MIRPoint(C, 2)] == {}
    without_duration = bind_parameters(replace(fn, slots=tuple(replace(s, storage_duration=None) if s.id == source else s for s in slots)))
    rejected = prepared(without_duration)
    assert isinstance(rejected, MIRNotCovered) and "missing storage duration" in rejected.reason


def loop_function() -> MIRFunction:
    slots = (reference(P, param=True), reference(Q, param=True), reference(X), reference(Y),
             MIRSlot(FLAG, leaf_shape(BOOL), MIRSlotKind.PARAMETER),
             MIRSlot(OUT, leaf_shape(INT32), MIRSlotKind.LOCAL))
    return bind_parameters(MIRFunction(B, INT32, slots, (
        MIRBlock(A, (MIRAssign(MIRPlace(X), MIRAlias(P)), MIRAssign(MIRPlace(Y), MIRAlias(Q))), MIRGoto(C)),
        MIRBlock(C, (), MIRBranch(FLAG, D, E)),
        MIRBlock(D, (MIRAssign(MIRPlace(X), MIRAlias(Y)), MIRAssign(MIRPlace(Y), MIRAlias(P))), MIRGoto(C)),
        MIRBlock(E, (MIRAssign(MIRPlace(OUT), MIRRead(MIRPlace(X, (MIRDeref(), FIELD)))),), MIRReturn(OUT)),
    ), A))


@pytest.mark.parametrize("same_object", [False, True])
def test_fixed_point_contains_concrete_paths_with_aliased_parameters(same_object: bool) -> None:
    fn = loop_function()
    result = analyze(fn)
    liveness = prepared(fn).liveness
    assert result.active[MIRPoint(E, 0)] == {MIRPlace(X): external(P) | external(Q)}
    assert dict(result.referents) == dict(analyze(replace(fn, blocks=tuple(reversed(fn.blocks)))).referents)
    # Enumerate paths with concrete object identities, independent of the worklist.
    objects = {P: 100, Q: 100 if same_object else 200}
    blocks = {b.id: b for b in fn.blocks}
    pending = [(fn.entry, objects.copy(), 0)]
    checked = 0
    while pending:
        bid, state, depth = pending.pop()
        block = blocks[bid]
        for index in range(len(block.statements) + 1):
            point = MIRPoint(bid, index)
            for holder in liveness.points[point] & {P, Q, X, Y}:
                refs = result.active[point][MIRPlace(holder)]
                assert state[holder] in {objects[r.place.root] for r in refs}
                checked += 1
            if index < len(block.statements):
                stmt = block.statements[index]
                if isinstance(stmt.value, MIRAlias):
                    state[stmt.target.root] = state[stmt.value.source]
        if depth < 8:
            pending.extend((dest, state.copy(), depth + 1) for dest in successors(block.terminator))
    assert checked > 15


def test_known_empty_unreachable_invalid_and_uncovered_are_distinct() -> None:
    fn = bind_parameters(MIRFunction(B, VoidType(), (), (MIRBlock(A, (), MIRReturn()), MIRBlock(C, (), MIRReturn())), A))
    result = analyze(fn)
    assert result.active[MIRPoint(A, 0)] == {}
    assert MIRPoint(C, 0) not in result.active
    with pytest.raises(MIRValidationError, match="different MIR function"):
        _dependencies(first_phase(replace(fn)).presence, _liveness(fn), MIRRegionFlow(fn))
    recursive = MIRField(MIRFieldId(CELL, "child"), CELL)
    recursive_fn = bind_parameters(MIRFunction(B, VoidType(), (reference(P, param=True), reference(X)), (MIRBlock(A, (
        MIRAssign(MIRPlace(X), MIRBorrow(MIRPlace(P, (MIRDeref(), recursive)))),
    ), MIRReturn()),), A), fields=(recursive,))
    uncovered = prepared(recursive_fn)
    assert isinstance(uncovered, MIRNotCovered) and "recursive inline" in uncovered.reason
    assert "not covered" in dump_dependencies(uncovered)
    with pytest.raises(MIRValidationError, match="storage duration"):
        validate_function(bind_parameters(replace(recursive_fn, slots=(replace(reference(P, param=True), storage_duration=MIRStorageDuration.BODY), reference(X)))))


SOURCE = """\
from tpy import int32
class Cell:
    value: int32
    def __init__(self, value: int32):
        self.value = value
    def observe(self, source: Cell) -> int32:
        saved = source
        self.value = 7
        return saved.value
class Other:
    value: int32
def record_union(value: Cell | Other) -> int32:
    if isinstance(value, Cell):
        return value.value
    return value.value
def retained(flag: bool) -> int32:
    current: Cell | None = Cell(1)
    saved: Cell | None = current
    if flag:
        current = Cell(2)
    current = None
    if saved is not None:
        return saved.value
    return 0
def scalar(value: int32 | bool) -> int32:
    saved = value
    if isinstance(saved, int32):
        return saved
    return 0
"""


def test_real_producer_stamps_storage_duration_and_constructor_entry() -> None:
    compiler, modules = _compile(SOURCE)
    with activate_compiler(compiler):
        entry = _entry(modules)
        (_header, source), ctx = compiler.generate_code_and_thir(entry)
        definitions = compiled_definitions(compiler, tuple(ctx.thir_constructors.values()))
        bodies = {node.name: lower_function(thir, MIRBodyId("producer", node.name), definitions=definitions)
                  for node, thir in ctx.thir_functions.items()}
        for node, ctor in ctx.thir_constructors.items():
            bodies[node.name] = lower_constructor(ctor, MIRBodyId("producer", "ctor"), definitions=definitions)
        for fn in bodies.values():
            assert isinstance(fn, MIRFunction), fn
            result = analyze(fn)
            if fn.kind is MIRBodyKind.CONSTRUCTOR:
                # A constructor's record is its own storage: no caller loan is seeded for it.
                params = {s.id for s in fn.slots if s.kind is MIRSlotKind.PARAMETER}
                assert all(place.root in params for place in result.entry_active)
        retained = bodies["retained"]
        # The initial record and the reseat's own sum live for the body; the
        # reseat's record is built in its full expression, then moved in.
        roots = [s for s in retained.slots if s.shape.owns_storage and s.storage_duration is MIRStorageDuration.BODY]
        assert len(roots) == 2 and roots[1].shape.owned_sum
        # Branch OWN backing must be hoisted before the conditional, not scoped to it.
        body = source[source.index(" retained("):].split("\n}\n", 1)[0]
        before_branch = body[:body.index("if (")]
        hoisted = re.search(r"std::optional<Cell> (__slot_\d+);", before_branch)
        assert hoisted
        assert re.search(r"Cell __slot_\d+ = Cell\(1\);", before_branch)
        assert f"current = &*::tpy::slot_write({hoisted[1]}, Cell(2));" in body[body.index("if ("):]
        result = analyze(retained)
        saved = next(s for s in retained.slots if s.name == "saved")
        carried = [refs for live in result.active.values() for leaf, refs in live.items() if leaf.root == saved.id]
        assert carried and all(refs == {MIRReferent(MIRPlace(roots[0].id))} for refs in carried)
        scalar = bodies["scalar"]
        wrappers = [s for s in scalar.slots if s.shape.cls is MIRClass.UNION]
        assert {s.storage_duration for s in wrappers} == {MIRStorageDuration.BODY, MIRStorageDuration.CALLER}
        parameter = next(s for s in bodies["record_union"].slots if s.kind is MIRSlotKind.PARAMETER)
        assert parameter.storage_duration is None
        # Undeclared readonly: the borrow form's alternatives are mutable even though the body only reads.
        assert re.search(r"record_union\(::tpy::Union<Cell\*, Other\*> value\)", source)
        assert re.search(r"scalar\(const ::tpy::Union<bool, int32_t>& value\)", source)
        bad = bind_parameters(replace(bodies["record_union"], slots=tuple(
            replace(s, storage_duration=MIRStorageDuration.CALLER) if s.id == parameter.id else s
            for s in bodies["record_union"].slots)))
        with pytest.raises(MIRValidationError, match="invalid storage duration fact"):
            validate_function(bad)
        assert all(s.storage_duration is None for fn in bodies.values() for s in fn.slots
                   if s.shape.holding is MIRHolding.POINTER)


CONSTRUCT_SOURCE = """\
from tpy import StrView, int32
class P:
    def __init__(self, x: int32) -> None:
        self.x = x
class Tok:
    s: StrView
    n: int32
    def __init__(self, s: str, n: int32) -> None:
        self.s = s
        self.n = n
class W:
    def __init__(self, t: Tok) -> None:
        self.t = t
def rebind(flag: bool) -> int32:
    a = P(1)
    t = (a, 2)
    if flag:
        a = P(5)
    return t[0].x + a.x
def rec_tmp(k: int32) -> int32:
    w = W(Tok("x" * (4 + k), 2))
    return len(w.t.s)
"""


def test_a_construct_fills_each_member_from_its_operand() -> None:
    # One rule for every construct: member i takes operand i's state.
    compiler, modules = _compile(CONSTRUCT_SOURCE)
    with activate_compiler(compiler):
        _, ctx = compiler.generate_code_and_thir(_entry(modules))
        definitions = compiled_definitions(compiler, tuple(ctx.thir_constructors.values()))
        bodies = {node.name: lower_function(thir, MIRBodyId("construct", node.name), definitions=definitions)
                  for node, thir in ctx.thir_functions.items()}
        # A tuple's holder member takes its operand's loan: `t[0]` keeps the
        # first `P` after `a` is rebound to the second.
        rebind = bodies["rebind"]
        assert isinstance(rebind, MIRFunction), rebind
        slots = {s.name: s.id for s in rebind.slots if s.name is not None}
        first, = (s.id for s in rebind.slots if s.shape.is_storage and s.storage_duration is MIRStorageDuration.BODY)
        site, = (s.id for s in rebind.slots if s.shape.owned_sum)
        state = analyze(rebind).referents
        held = {refs for point, live in state.items() for leaf, refs in live.items()
                if leaf == MIRPlace(slots["t"], (MIRTupleIndex(0),))}
        assert held == {frozenset({MIRReferent(MIRPlace(first))})}
        assert any(live.get(MIRPlace(slots["a"])) == {MIRReferent(MIRPlace(site, (MIRUnionPayload(1),)))}
                   for live in state.values())
        # A storage member moved in from a temporary carries the loans its
        # object stores: `w.t.s` holds the buffer the `*` operation built.
        rec_tmp = bodies["rec_tmp"]
        assert isinstance(rec_tmp, MIRFunction), rec_tmp
        tok, w = (s for s in rec_tmp.slots if s.shape.is_storage and s.type.name in ("Tok", "W"))
        buffer, = (s.id for s in rec_tmp.slots if s.shape.leaf_storage)
        layouts = rec_tmp.record_layouts
        member, = layouts[w.type].fields
        view, _ = layouts[tok.type].fields
        stored = {refs for live in analyze(rec_tmp).referents.values() for leaf, refs in live.items()
                  if leaf == MIRPlace(w.id, (member, view))}
        assert stored == {frozenset({MIRReferent(MIRPlace(buffer))})}


def _origin_after_back_edge(supplied: bool, stopped_trigger: bool = False,
                            fired: list[MIRPoint] | None = None, split: bool = False) -> MIRDependencies:
    """A loop whose guarded write block runs before the block that supplies
    its origin: the origin reaches the write only round the back edge. With
    `stopped_trigger`, the write block's first statement names a summary
    slot on a state that still lacks the origin, the visit its write then
    stops; each point it does so at is appended to `fired`. With `split`,
    the write is the block's second statement, so the statement that names
    the slot completes before the visit stops."""
    head, write, late, origin, exit_ = (MIRBlockId(B, i) for i in range(10, 15))
    # A second flag: a branch on the same unwritten flag again has one feasible arm.
    flag2 = MIRSlotId(B, 9)
    noop = MIRAssign(MIRPlace(OUT), MIRConstant(0))
    writes = 1 if split else 0
    blocks = (MIRBlock(A, (noop,), MIRGoto(head)),
              MIRBlock(head, (noop,), MIRBranch(FLAG, late, write)),
              MIRBlock(write, (noop,) * (writes + 1), MIRGoto(head)),
              MIRBlock(late, (noop,), MIRBranch(flag2, origin, exit_)),
              MIRBlock(origin, (noop,), MIRGoto(head)),
              MIRBlock(exit_, (noop,), MIRReturn(OUT)))
    fn = bind_parameters(MIRFunction(B, INT32, (MIRSlot(FLAG, leaf_shape(BOOL), MIRSlotKind.PARAMETER),
                                                MIRSlot(OUT, leaf_shape(INT32), MIRSlotKind.LOCAL),
                                                MIRSlot(flag2, leaf_shape(BOOL), MIRSlotKind.PARAMETER)), blocks, A))
    key, stored = MIRPlace(P), MIRPlace(X)
    seen, written = MIRReferent(MIRPlace(Q), external=True), MIRReferent(MIRPlace(Y), external=True)

    def transfer(point: MIRPoint, stmt: MIRStatement, state: dict[MIRPlace, frozenset[MIRReferent]],
                 summary: frozenset[MIRSlotId]) -> frozenset[MIRPlace]:
        if point.block == origin and supplied:
            state[key] = frozenset({seen})
        elif point.block == write and point.index == writes:
            if key not in state:
                raise MIRUnseededLoan(key)
            state[stored] = frozenset({written})
        return frozenset()

    def trigger(point: MIRPoint, stmt: MIRStatement, state: MIRReferents) -> MIRSlotId | None:
        if stopped_trigger and point == MIRPoint(write, 0) and key not in state:
            if fired is not None:
                fired.append(point)
            return OUT
        return None

    slots = {s.id: s for s in fn.slots}
    first = first_phase(fn)
    return _flow(first.presence, _liveness(fn), first.regions, slots, {}, transfer, MappingProxyType({}), frozenset(),
                 trigger=trigger)


def test_unseeded_write_waits_for_an_origin_arriving_round_the_loop() -> None:
    # The first visit of `write` sees no origin; the visit after the back edge
    # does, so only the settled states decide the verdict.
    result = _origin_after_back_edge(True)
    assert isinstance(result, MIRDependencies)
    # the retried write ran: what it stores reaches the loop's exit
    exit_ = MIRBlockId(B, 14)
    assert result.referents[MIRPoint(exit_, 0)][MIRPlace(X)] == frozenset({MIRReferent(MIRPlace(Y), external=True)})


@pytest.mark.parametrize("split", [False, True], ids=["same statement", "later statement"])
def test_a_visit_stopped_at_an_unseeded_loan_publishes_no_summary_slot(monkeypatch: pytest.MonkeyPatch,
                                                                       split: bool) -> None:
    # The forward order ranks `write` after `late` and `origin`, so `write`
    # is first visited with its origin in place. Reversed, the worklist
    # takes `write` straight after `head`, before `origin` ever ran: that
    # visit finds a summary slot, then stops at the unseeded write; only
    # the visit that completes decides, and it finds none. Split, the
    # statement that found the slot completed before the visit stopped:
    # the block's visit, not the statement, publishes.
    monkeypatch.setattr(dependencies, "dataflow_order", lambda fn: dataflow_order(fn)[::-1])
    fired: list[MIRPoint] = []
    result = _origin_after_back_edge(True, stopped_trigger=True, fired=fired, split=split)
    assert fired, "the trigger fired on no visit"
    assert isinstance(result, MIRDependencies)
    assert result.summary_slots == frozenset()


def test_unseeded_write_still_refuses_in_the_final_pass() -> None:
    # no block supplies the origin: the settled state still lacks it
    with pytest.raises(MIRUnseededLoan):
        _origin_after_back_edge(False)


# Bodies whose dependency facts the visit order must not change: stored
# loans seeded only round a back edge, dead records a holder still reaches,
# loop temporaries rebuilt while a holder reaches the older record (summary
# slots, alone, two, nested, through `break` / `continue`), dead branches,
# literals stored in a loop temporary, and their callers.
ORDER_SOURCE = """\
from typing import Optional
from tpy import Own, StrView, int32

class Tok:
    s: StrView
    def __init__(self, x: str) -> None:
        self.s = x

class Lit:
    s: StrView
    def __init__(self, s: StrView) -> None:
        self.s = s

class Box:
    t: Tok
    def __init__(self, t: Tok) -> None:
        self.t = t

class Opt:
    opt: Optional[int32]
    def __init__(self) -> None:
        self.opt = None

def ident(t: Tok) -> Tok:
    return t

def set_v(t: Tok, v: StrView) -> None:
    t.s = v

def set_lit(t: Lit, v: StrView) -> None:
    t.s = v

def make_from(old: Tok) -> Own[Tok]:
    return Tok(old.s)

def make_lit() -> Own[Lit]:
    return Lit("hello")

def seeded(a: Tok, x: str, c: bool, d: bool) -> None:
    bad = a
    if True:
        local = Tok(x)
        bad = local
    p = a
    while c:
        if d:
            print(len(p.s))
            bad.s = x
            continue
        p = bad

def still(a: Tok, add: bool, x: str, c: bool) -> None:
    bad = a
    if add:
        local = Tok(x)
        bad = local
    p = a
    while c:
        print(len(p.s))
        p = bad

def wrong_facts(a: Tok, x: str, c: bool, d: bool) -> None:
    buf = "hello" + "!"
    bad = a
    if True:
        local = Tok(buf)
        bad = local
    p = a
    while c:
        if d:
            set_v(a, p.s)
            bad.s = x
            continue
        p = bad

def wrong_facts_caller(a: Tok, x: str) -> None:
    wrong_facts(a, x, True, True)
    print(len(a.s))

def untracked(a: Tok, b: Box, x: str, cond: bool, add: bool, c: bool) -> None:
    bad = a
    src = b.t
    if add:
        local = Tok(x)
        bad = local
    dst = a
    if cond:
        dst = b.t
    while c:
        bad.s = x
        set_v(dst, src.s)

def overlap(a: Tok, x: str, c: bool) -> None:
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        h = ident(Tok(x))
        set_v(a, h2.s)
        set_v(h, buf)

def direct_write(a: Tok, x: str, c: bool) -> None:
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        h = ident(Tok(x))
        h.s = x
        set_v(a, h2.s)
        h.s = buf

def last_use_at_rebuild(a: Tok, x: str, c: bool) -> None:
    buf = x + "!"
    h = a
    while c:
        h = ident(make_from(h))
        h.s = buf

def clean(c: bool, flag: bool, a: Tok, safe: Tok, x: str) -> int:
    buf = x + "!"
    opt: Optional[int32] = None
    if flag:
        opt = 1
    h = safe
    total = 0
    while c:
        tok = Tok(x)
        alias_tok = tok
        set_v(a, tok.s)
        total += len(h.s)
        h = safe
        if opt is None:
            if opt is not None:
                set_v(alias_tok, buf)
                h = ident(alias_tok)
                continue
    return total

def field_opt_kill(b: Opt, a: Tok, safe: Tok, x: str, c: bool) -> int:
    buf = x + "!"
    total = 0
    if b.opt is None:
        h = safe
        while c:
            tok = Tok(x)
            alias_tok = tok
            set_v(a, tok.s)
            total += len(h.s)
            h = safe
            if b.opt is not None:
                set_v(alias_tok, buf)
                h = ident(alias_tok)
                continue
    return total

def two_slot_cascade(a: Tok, x: str, c: bool, flag: bool) -> None:
    buf = x + "!"
    h1 = a
    h2 = a
    k1 = a
    k2 = a
    while c:
        h2 = h1
        k2 = k1
        h1 = ident(Tok(x))
        k1 = ident(Tok(h2.s))
        set_v(h1, buf)
        set_v(k1, h2.s)
        set_v(a, k2.s)

def break_continue(a: Tok, x: str, c: bool, k: bool) -> None:
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        if k:
            continue
        h = ident(Tok(x))
        if len(h2.s) > 3:
            break
        set_v(a, h2.s)
        set_v(h, buf)

def nested_two(a: Tok, x: str, c: bool, k: bool) -> None:
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        while k:
            h2 = h
            h = ident(Tok(x))
            set_v(h, buf)
        h = ident(Tok(x))
        set_v(a, h2.s)

def static_loop(a: Lit, x: str, n: int) -> int:
    buf = x + "!"
    v: StrView = x
    i = 0
    while i < n:
        t = make_lit()
        if i == 0:
            v = t.s
        elif i == 1:
            set_lit(t, buf)
            print(len(t.s))
        else:
            s_cur: StrView = t.s
            a.s = s_cur
        i += 1
    return len(v)

def static_caller(x: str) -> int:
    a = Lit(x)
    r = static_loop(a, x, 3)
    return r + len(a.s)

def static_through_call(a: Lit, x: str, n: int) -> int:
    buf = x + "!"
    v: StrView = x
    i = 0
    while i < n:
        t = make_lit()
        if i == 0:
            v = t.s
        elif i == 1:
            set_lit(t, buf)
            print(len(t.s))
        else:
            set_lit(a, t.s)
        i += 1
    return len(v)

class Hello:
    s: StrView
    def __init__(self) -> None:
        self.s = "hello"

def static_ctor(x: str, n: int32) -> int32:
    v: StrView = x
    total: int32 = 0
    i: int32 = 0
    while i < n:
        t = Hello()
        total += len(v)
        v = t.s
        i += 1
    return total + len(v)

def strong_write_before_trigger(a: Tok, x: str, c: bool) -> None:
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        h = ident(Tok(x))
        h.s = buf
        set_v(a, h2.s)

class Outer:
    inner: Tok
    def __init__(self, x: str) -> None:
        self.inner = Tok(x)

def setter(t: Tok, x: str) -> None:
    t.s = x

def copy_tok(dst: Tok, src: Tok) -> None:
    set_v(dst, src.s)

def v_transfer(a: Tok, add: bool, x: str, c: bool, d: bool) -> None:
    bad = a
    if add:
        local = Tok(x)
        bad = local
    p = a
    q = a
    while c:
        setter(q, x)
        if d:
            print(len(p.s))
            q = bad
            continue
        p = bad

def v_transfer_src(a: Tok, b: Tok, add: bool, x: str, c: bool, d: bool) -> None:
    bad = a
    if add:
        local = Tok(x)
        bad = local
    p = a
    q = a
    while c:
        copy_tok(b, p)
        if d:
            set_v(q, a.s)
            p = bad
            continue
        q = bad

def v_join_src(a: Tok, b: Tok, local_first: bool, x: str) -> None:
    local = Tok(x)
    p = a
    if local_first:
        p = local
    copy_tok(b, p)

def v_return(a: Tok, add: bool, x: str, c: bool, d: bool) -> None:
    bad = a
    if add:
        local = Tok(x)
        bad = local
    p = a
    q = a
    while c:
        r = ident(p)
        print(len(r.s))
        if d:
            q.s = x
            q = bad
            continue
        p = ident(bad)

def v_fill(a: Outer, add: bool, x: str, c: bool, d: bool) -> None:
    bad = a
    if add:
        local = Outer(x)
        bad = local
    p = a
    q = a
    while c:
        q.inner = Tok(x)
        if d:
            print(len(p.inner.s))
            q = bad
            continue
        p = bad

def read_only_before(a: Tok, x: str, c: bool, d: bool) -> None:
    buf = x + "!"
    h = a
    while c:
        if d:
            h = ident(Tok(x))
            set_v(h, buf)
            d = False
            continue
        set_v(a, h.s)
"""

# Every reference to the visit order: the dependency fixpoint's and the
# passes it reads.
_ORDERED = (dependencies, presence, liveness, scope_lifetime, validate)


def _full_facts(dep: MIRDependencies | MIRNotCovered | None) -> str:
    """Every fact the dependency pass publishes, beside its dump: the
    holder and overwritten maps, the caller stores and the pinned keys."""
    if not isinstance(dep, MIRDependencies):
        return dump_dependencies(dep) if dep is not None else "none\n"
    out = [dump_dependencies(dep)]
    for point in sorted(dep.holders, key=lambda p: (p.block.index, p.index)):
        out.append(f"holders {point}: " + "; ".join(sorted(
            f"{ref}<-{sorted(map(str, owners))}" for ref, owners in dep.holders[point].items())))
    for point in sorted(dep.overwritten, key=lambda p: (p.block.index, p.index)):
        out.append(f"overwritten {point}: {sorted(map(str, dep.overwritten[point]))}")
    out.extend(sorted(f"store {store.key} {store.point} {store.result} {sorted(map(str, store.loans))}"
                      for store in dep.caller_stores))
    out.append(f"pinned {sorted(map(str, dep.pinned))}")
    return "\n".join(out) + "\n"


def _mir_under(order: Callable[[list[MIRBlockId]], list[MIRBlockId]], monkeypatch: pytest.MonkeyPatch,
               bodies: dict[str, tuple[MIRFunction, MIRDependencies]] | None = None) -> dict[str, str]:
    """Each body's verdict, its full dependency facts and its summary
    slots, with every visit order reference ordered by `order`; the whole
    `--dump-mir` text under the key `dump`. Each covered body's function
    and dependency facts go to `bodies`, when given."""
    for module in _ORDERED:
        monkeypatch.setattr(module, "dataflow_order", lambda fn: order(list(dataflow_order(fn))))
    compiler, modules = _compile(ORDER_SOURCE)
    entry = _entry(modules)
    _, ctx = compiler.generate_code_and_thir(entry)
    found: dict[str, str] = {}
    with compiler.mir_analysis([(entry, ctx)]) as mir:
        for v in enumerate_bodies(entry.ast, entry.analyzer, ctx, entry.name, mir.definitions,
                                  compiler.thir_reject_by_node, mir.workspace):
            dep = v.analyses.dependencies if v.analyses is not None else None
            slots = sorted(s.index for s in dep.summary_slots) if isinstance(dep, MIRDependencies) else None
            name = v.body.declaration.split("@")[0]
            found[name] = f"{v.describe()}\nsummary slots {slots}\n{_full_facts(dep)}"
            if bodies is not None and isinstance(dep, MIRDependencies):
                bodies[name] = (v.function, dep)
    found["dump"] = dump_compiled_mir(compiler, entry, ctx)
    return found


def _verdict(found: dict[str, str], name: str) -> tuple[str, str]:
    describe, slots = found[name].split("\n")[:2]
    return describe, slots


def test_the_settled_states_do_not_depend_on_the_visit_order(monkeypatch: pytest.MonkeyPatch) -> None:
    # A visit that reaches a read before the entry it needs is seeded round
    # the loop, or a rebuild before the holder that reaches the older record,
    # must not decide the facts.
    bodies: dict[str, tuple[MIRFunction, MIRDependencies]] = {}
    forward = _mir_under(lambda blocks: blocks, monkeypatch, bodies)
    covered = ("seeded", "still", "wrong_facts", "overlap", "direct_write", "two_slot_cascade",
               "break_continue", "nested_two", "strong_write_before_trigger", "v_transfer", "v_transfer_src", "v_return", "v_fill")
    for name in covered:
        assert "scope_end" in _verdict(forward, name)[0], (name, forward[name])
    assert _verdict(forward, "v_transfer_src")[0] == "covered (storage: conflict), conflicts: scope_end, summary: known"
    # The call stores in `b.s` what `p.s` may hold, a transfer from a source
    # member: `x` (through `local`, its only source) or `a.s`'s incoming
    # loan, joined with `b.s`'s own incoming loan.
    fn, dep = bodies["v_transfer_src"]
    a, b, x = fn.slots[0].id, fn.slots[1].id, fn.slots[3].id
    view, = fn.record_layouts[fn.slots[0].type].fields
    after = [MIRPoint(block.id, index + 1) for block in fn.blocks for index, stmt in enumerate(block.statements)
             if isinstance(stmt, MIRCallStmt) and stmt.call.summary.callee.identity.name == "copy_tok"]
    stored = {point: dep.referents[point].get(MIRPlace(b, (view,))) for point in after}
    assert after and all(refs == {
        MIRReferent(MIRPlace(x), external=True), MIRReferent(MIRPlace(a, (view,)), external=True, held=True),
        MIRReferent(MIRPlace(b, (view,)), external=True, held=True)} for refs in stored.values()), stored
    # With no loop, `b.s` holds no earlier loan of `a.s`'s: `a.s`'s incoming
    # loan (only `a` supplies it) and `x` (only `local` does) reach `b.s`
    # only through the call's transfer, joined with `b.s`'s own.
    fn, dep = bodies["v_join_src"]
    a, b, x = fn.slots[0].id, fn.slots[1].id, fn.slots[3].id
    view, = fn.record_layouts[fn.slots[0].type].fields
    after = [MIRPoint(block.id, index + 1) for block in fn.blocks for index, stmt in enumerate(block.statements)
             if isinstance(stmt, MIRCallStmt) and stmt.call.summary.callee.identity.name == "copy_tok"]
    assert len(after) == 1
    stored = dep.referents[after[0]].get(MIRPlace(b, (view,)))
    assert stored == {MIRReferent(MIRPlace(a, (view,)), external=True, held=True),
                      MIRReferent(MIRPlace(x), external=True),
                      MIRReferent(MIRPlace(b, (view,)), external=True, held=True)}, stored
    # A loop temporary rebuilt while a holder reaches the older record keeps every record's loans.
    for name in ("wrong_facts", "overlap", "direct_write"):
        assert "store_escape" in _verdict(forward, name)[0], (name, forward[name])
    assert _verdict(forward, "overlap")[1] != "summary slots []"
    # `--dump-mir` prints the body's summary slots in its dependency section.
    overlap_slots = ", ".join(f"%{s.index}" for s in sorted(bodies["overlap"][1].summary_slots, key=lambda s: s.index))
    overlap_dump = forward["dump"].split("fn main::overlap@", 1)[1].split("\nfn ", 1)[0]
    assert f"\n  summary slots: {overlap_slots}\n" in overlap_dump, overlap_dump
    assert _verdict(forward, "two_slot_cascade")[1].count(",") == 1
    # Every slot of a two-slot body, in index order.
    cascade = sorted(bodies["two_slot_cascade"][1].summary_slots, key=lambda s: s.index)
    assert len(cascade) == 2
    cascade_dump = forward["dump"].split("fn main::two_slot_cascade@", 1)[1].split("\nfn ", 1)[0]
    cascade_slots = ", ".join(f"%{s.index}" for s in cascade)
    assert f"\n  summary slots: {cascade_slots}\n" in cascade_dump, cascade_dump
    assert _verdict(forward, "nested_two")[1].count(",") == 1
    assert _verdict(forward, "wrong_facts_caller")[0].startswith("uncovered (call needs finalized known summary")
    assert _verdict(forward, "untracked")[0].startswith(
        "incomplete (dependencies: view member read of an object with no stored loan")
    # No holder reaches an older record: no summary slot.
    for name in ("seeded", "still", "last_use_at_rebuild", "clean", "field_opt_kill", "static_loop",
                 "static_through_call", "static_ctor", "read_only_before"):
        assert _verdict(forward, name)[1] == "summary slots []", (name, forward[name])
    # A holder read before the rebuild -- in the iteration after the one
    # that built its record -- escapes the older record's view without a
    # summary slot.
    assert "store_escape" in _verdict(forward, "read_only_before")[0], forward["read_only_before"]
    # A literal stored in a loop temporary names no record a holder reaches through it.
    for name in ("static_loop", "static_through_call", "static_ctor"):
        assert "store_escape" not in _verdict(forward, name)[0] and "summary: known" in _verdict(forward, name)[0]
    assert _verdict(forward, "static_caller")[0].startswith(("covered", "certified")), forward["static_caller"]
    orders = {"reverse": lambda blocks: blocks[::-1]}
    orders.update({f"shuffle {seed}": (lambda seed: lambda blocks: random.Random(seed).sample(blocks, len(blocks)))(seed)
                   for seed in range(3)})
    for label, order in orders.items():
        other = _mir_under(order, monkeypatch)
        for name in forward:
            assert other[name] == forward[name], (label, name)


def test_a_region_exit_keeps_stored_loans_and_drops_the_reset_holders() -> None:
    # A holder outliving the region may still reach the ended record and read its view member.
    member = MIRPlace(X, (FIELD,))
    held = frozenset({MIRReferent(MIRPlace(P), external=True)})
    state = {MIRPlace(X): held, member: held, MIRPlace(Y): frozenset({MIRReferent(MIRPlace(X))})}
    assert dependencies._carry(state, frozenset({X}), frozenset({member})) == {
        member: held, MIRPlace(Y): frozenset({MIRReferent(MIRPlace(X))})}


NO_ORIGIN_SOURCE = """\
from tpy import StrView

class Tok:
    s: StrView
    def __init__(self, x: str) -> None:
        self.s = x

def set_v(t: Tok, v: StrView) -> None:
    t.s = v

def call(a: Tok, x: str) -> None:
    set_v(a, x)
"""


def test_a_call_transfer_with_no_origin_refuses_only_on_a_settled_state() -> None:
    # The fixpoint's state may still gain the origin: only the final pass refuses.
    compiler, modules = _compile(NO_ORIGIN_SOURCE)
    entry = _entry(modules)
    _, ctx = compiler.generate_code_and_thir(entry)
    with compiler.mir_analysis([(entry, ctx)]) as mir:
        verdict = next(v for v in enumerate_bodies(entry.ast, entry.analyzer, ctx, entry.name, mir.definitions,
                                                   compiler.thir_reject_by_node, mir.workspace) if v.name == "call")
    fn, prep = verdict.function, verdict.analyses.prepared
    present = next(iter(prep.presence.calls.values()))
    transfer, = present.effects.transfers
    slots = {s.id: s for s in fn.slots}
    key = MIRPlace(fn.slots[0].id, (FIELD,))
    with activate_compiler(compiler):
        assert dependencies.transfer_loans(present.call, transfer, key, _Unsettled({}, frozenset()), slots,
                                           fn.record_layouts) == frozenset()
        with pytest.raises(MIRUnseededLoan, match="call transfer with no origin"):
            dependencies.transfer_loans(present.call, transfer, key, {}, slots, fn.record_layouts)


def _unsettled_on_one_edge(final_only: bool) -> MIRDependencies:
    """A diamond whose one arm stores a loan (with `final_only`, in the
    final pass alone: its settled exit then carries an entry the join's
    settled input lacks)."""
    then, other, join = (MIRBlockId(B, i) for i in range(20, 23))
    noop = MIRAssign(MIRPlace(OUT), MIRConstant(0))
    blocks = (MIRBlock(A, (noop,), MIRBranch(FLAG, then, other)),
              MIRBlock(then, (noop,), MIRGoto(join)),
              MIRBlock(other, (noop,), MIRGoto(join)),
              MIRBlock(join, (noop,), MIRReturn(OUT)))
    fn = bind_parameters(MIRFunction(B, INT32, (MIRSlot(FLAG, leaf_shape(BOOL), MIRSlotKind.PARAMETER),
                                                reference(P, param=True), reference(X),
                                                MIRSlot(OUT, leaf_shape(INT32), MIRSlotKind.LOCAL)), blocks, A))
    key = MIRPlace(P, (FIELD,))
    stored = frozenset({MIRReferent(MIRPlace(Q), external=True)})

    def transfer(point: MIRPoint, stmt: MIRStatement, state: dict[MIRPlace, frozenset[MIRReferent]],
                 summary: frozenset[MIRSlotId]) -> frozenset[MIRPlace]:
        if point.block == then and not (final_only and isinstance(state, _Unsettled)):
            state[key] = stored
        return frozenset()

    slots = {s.id: s for s in fn.slots}
    first = first_phase(fn)
    return _flow(first.presence, _liveness(fn), first.regions, slots, {}, transfer, MappingProxyType({}),
                 frozenset({key}))


def test_an_entry_the_final_pass_adds_on_an_edge_is_an_internal_error() -> None:
    # The final pass must reproduce the settled states it walks.
    assert isinstance(_unsettled_on_one_edge(False), MIRDependencies)
    with pytest.raises(MIRValidationError, match="dependency state not settled on an edge"):
        _unsettled_on_one_edge(True)


def _dead_arm() -> MIRFunction:
    """A union holding its `Cell` alternative tested for `Other`: the true
    arm `C` is presence-dead and rebinds `Y` to `Q`; the false arm `D` to
    `P`; both join in `E`, which reads through `Y`."""
    other = hand_record("Other", "dependencies.Other")
    layout = tuple(borrowed_shape(t) for t in (CELL, other))
    wrapper = MIRSlot(X, union_shape(UnionType((CELL, other)), layout), MIRSlotKind.LOCAL)
    slots = (reference(P, param=True), reference(Q, param=True), wrapper, reference(Y),
             MIRSlot(FLAG, leaf_shape(BOOL), MIRSlotKind.TEMPORARY), MIRSlot(OUT, leaf_shape(INT32), MIRSlotKind.LOCAL))
    return bind_parameters(MIRFunction(B, INT32, slots, (
        MIRBlock(A, (MIRAssign(MIRPlace(X), MIRWrap(0, MIRPlace(P))),
                     MIRAssign(MIRPlace(FLAG), MIRIsAlternative(MIRPlace(X), (1,)))), MIRBranch(FLAG, C, D)),
        MIRBlock(C, (MIRAssign(MIRPlace(Y), MIRAlias(Q)),), MIRGoto(E)),
        MIRBlock(D, (MIRAssign(MIRPlace(Y), MIRAlias(P)),), MIRGoto(E)),
        MIRBlock(E, (MIRAssign(MIRPlace(OUT), MIRRead(MIRPlace(Y, (MIRDeref(), FIELD)))),), MIRReturn(OUT)),
    ), A))


def test_a_presence_dead_block_gets_no_dependency_state() -> None:
    fn = _dead_arm()
    presence = prepared(fn).presence
    assert MIRPoint(C, 0) not in presence.points
    result = analyze(fn)
    # The dead arm has no state, and its rebind of `Y` never reaches the join.
    assert not any(point.block == C for point in result.referents)
    assert result.active[MIRPoint(E, 0)] == {MIRPlace(Y): external(P)}


def test_feasible_edges_are_the_presence_filter_over_the_terminator() -> None:
    fn = _dead_arm()
    presence = prepared(fn).presence
    for block in fn.blocks:
        expected = tuple((e, t) for e, t in outgoing_edges(block.id, block.terminator)
                         if t is not None and e in presence.edges)
        assert presence.feasible_edges(block) == expected
    entry = next(b for b in fn.blocks if b.id == A)
    assert [t for _, t in presence.feasible_edges(entry)] == [D]
    # A body exit is feasible though it has no target block.
    exit_, = (e for e, t in outgoing_edges(E, MIRReturn(OUT)))
    assert presence.feasible(exit_)


def test_flow_follows_only_the_feasible_edges_of_its_presence() -> None:
    # The final pass never visits the dead arm, nor indexes the dead edge's target.
    fn = _dead_arm()
    first = first_phase(fn)
    seen: list[MIRPoint] = []

    def transfer(point: MIRPoint, stmt: MIRStatement, state: dict[MIRPlace, frozenset[MIRReferent]],
                 summary: frozenset[MIRSlotId]) -> frozenset[MIRPlace]:
        seen.append(point)
        return frozenset()

    slots = {s.id: s for s in fn.slots}
    result = _flow(first.presence, _liveness(fn), first.regions, slots, {}, transfer, MappingProxyType({}),
                   frozenset())
    assert all(point.block != C for point in seen)
    assert {point.block for point in result.referents} == {A, D, E}


UNSEEDED_JOIN_SOURCE = '''\
from typing import Optional
from tpy import StrView, int32

class Tok:
    s: StrView
    def __init__(self, x: str) -> None:
        self.s = x

class Holder:
    t: Tok
    def __init__(self, x: str) -> None:
        self.t = Tok(x)

def copy_s(dst: Tok, src: StrView) -> None:
    dst.s = src

def example(a: Tok, b: Holder, opt: Optional[int32]) -> int32:
    src = b.t
    n = 0
    if opt is None:
        if opt is not None:
            n = 1
        else:
            copy_s(a, src.s)
        n += 3
    return n

def hazard(a: Tok, x: str) -> None:
    buf = x + "!"
    a.s = buf
'''


def test_an_unseeded_loan_before_its_join_in_block_order_refuses_the_body() -> None:
    # The join after the live `else` arm is numbered through the dead arm, so it comes first in body order; the
    # `else` arm stops at an unseeded loan and never hands it state. The body refuses with that gap (no internal
    # error), and the warning of the body beside it stands.
    compiler, modules = _compile(UNSEEDED_JOIN_SOURCE)
    entry = _entry(modules)
    _, ctx = compiler.generate_code_and_thir(entry)
    with compiler.mir_analysis([(entry, ctx)]) as mir:
        verdicts = {v.name: v for v in enumerate_bodies(entry.ast, entry.analyzer, ctx, entry.name, mir.definitions,
                                                         compiler.thir_reject_by_node, mir.workspace)}
        example = verdicts["example"]
        refused = example.analyses.dependencies
        assert isinstance(refused, MIRNotCovered) and refused.reason == "view member read of an object with no stored loan"
        assert example.describe().startswith("incomplete (dependencies: view member read")
    warnings = [d.message for _, d in compiler.report_mir_warnings([(entry, ctx)], strict=True)]
    assert any("'buf' is freed when 'hazard' returns" in w for w in warnings), warnings
