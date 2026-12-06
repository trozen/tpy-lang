"""Copied holders retain storage independently of source reseats and last use."""

from dataclasses import replace
import re

import pytest

from ..compilation_context import activate_compiler
from ..thir.testutil import _compile, _entry
from ..typesys import BOOL, INT32, OptionalType, ReadonlyType, TupleType, UnionType, VoidType
from .dependencies import MIRDependencies, MIRReferent, _dependencies, dump_dependencies
from .liveness import MIRPoint, _liveness
from .testutil import lower_constructor, lower_function
from .nodes import (
    MIRAlias, MIRAssign, MIRBlock, MIRBlockId, MIRBodyId, MIRBorrow, MIRBranch, MIRConstant, MIRCopy,
    MIRFunction, MIRGoto, MIRIsAlternative, MIRMove, MIRNotCovered, MIRPlace, MIRRead, MIRReturn, MIRSlot, MIRSlotId,
    MIRBodyKind, MIRSlotKind, MIRStorageDuration, MIRStorageWrite, MIRStorageWriteMode, MIRConstruct, MIRUnionExtract, MIRWrap,
)
from .shapes import MIRDeref, MIRTupleIndex, MIRUnionPayload
from .value import MIRField, MIRFieldId, MIRHolding, MIRRecordLayout, MIRValidationError
from .validate import successors
from .testutil import (
    compiled_definitions, construction, hand_record, bind_parameters, alias_shape, borrowed_shape, leaf_shape, optional_shape,
    owned_shape, reslot, tuple_shape, union_shape, prepared,
)
from ..thir.scalar_leaves import MIRClass
from .prepare import first_phase, validate_function
from .region_flow import MIRRegionFlow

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
        assert f"current = &*({hoisted[1]} = Cell(2));" in body[body.index("if ("):]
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
