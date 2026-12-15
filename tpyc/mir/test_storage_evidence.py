"""Storage-origin evidence certifies only complete facts about required roots."""

from dataclasses import replace
from types import MappingProxyType

import pytest

from ..compilation_context import activate_compiler
from ..thir.nodes import THIRBorrowedRecord
from ..thir.testutil import _compile, _entry
from ..typesys import BOOL, INT32, NominalType, OptionalType, ReadonlyType
from ..mir_workspace import analyze_call_workspace
from .collect import call_definitions
from .definitions import MIRDefinitions
from .dependencies import _dependencies
from .testutil import lower_constructor, lower_function
from .nodes import (
    MIRStorageInit,
    MIRAlias, MIRAssign, MIRBlock, MIRBlockId, MIRBodyId, MIRBorrow, MIRBranch, MIRConstant, MIRCopy, MIREdge,
    MIRFunction, MIRGoto, MIRPlace, MIRPoint, MIRRead, MIRStorageWrite,
    MIRStorageWriteMode, MIRRegion, MIRRegionId, MIRReturn, MIRSlot, MIRSlotId, MIRSlotKind, MIRStorageDuration,
    MIRWrap, MIRIsAlternative, MIRNotCovered,
)
from .shapes import MIRDeref, MIRUnionPayload
from .value import MIRField, MIRFieldId, MIRRecordLayout, MIRValidationError
from .scope_lifetime import analyze_scope_ends, inspect_scope_lifetimes
from .storage_evidence import (
    MIRStorageConflictKind, MIRStorageEvidence, MIRStorageVerdict, _storage_evidence,
    certify_storage_origins,
)
from .test_payload_inspection import ALIAS, EXTRACT, READ, RESULT, alias_function
from .test_payload_lifetime import CURRENT, payload, write
from .test_scope_inspection import stale_scalar_alias
from .validate import MIRPresenceError
from .testutil import (
    compiled_definitions, bind_parameters, construction, borrowed_shape, leaf_shape, optional_shape, owned_shape, reslot, prepared,
    with_calls, workspace_functions,
)


SOURCE = '''from tpy import int32, readonly

class Cell:
    value: int32
    def __init__(self, value: int32):
        self.value = value

class Hooked:
    value: int32
    def __init__(self, value: int32):
        self.value = value
    def __del__(self) -> None:
        pass

def observe(cell: Cell) -> readonly[Cell]:
    return cell

def choose(flag: bool, a: readonly[Cell], b: readonly[Cell]) -> readonly[Cell]:
    return a if flag else b

def poke(cell: Cell) -> None:
    cell.value = 2

def direct_escape(flag: bool) -> int32:
    saved = Cell(0)
    if flag:
        local = Cell(1)
        saved = local
    return saved.value

def call_escape(flag: bool, owner: Cell) -> int32:
    saved = observe(owner)
    if flag:
        local = Cell(1)
        saved = observe(local)
    return saved.value

def chain_escape(flag: bool, owner: Cell) -> int32:
    saved = observe(owner)
    if flag:
        local = Cell(1)
        first = observe(local)
        second = first
        saved = choose(flag, second, owner)
    return saved.value

def reseat_escape(flag: bool, owner: Cell) -> int32:
    outer = observe(owner)
    if flag:
        local = Cell(1)
        saved = observe(local)
        outer = saved
        saved = observe(owner)
    return outer.value

def loop_replaced(flag: bool, owner: Cell) -> int32:
    saved = observe(owner)
    result = 0
    while flag:
        earlier = saved
        local = Cell(1)
        result = earlier.value
        saved = observe(local)
        flag = False
    return result

def dead_alias(flag: bool) -> int32:
    result = 0
    if flag:
        local = Cell(1)
        alias = local
        result = alias.value
    return result

def reseat_safe(flag: bool, owner: Cell) -> int32:
    result = 0
    if flag:
        local = Cell(1)
        saved = observe(local)
        earlier = saved
        saved = observe(owner)
        result = earlier.value
    return result

def durable(flag: bool, owner: Cell) -> int32:
    saved = observe(owner)
    result = 0
    if flag:
        local = Cell(1)
        probe = observe(local)
        result = probe.value
        saved = choose(flag, owner, owner)
    return saved.value

def loop_reread(flag: bool, owner: Cell) -> int32:
    saved = observe(owner)
    result = 0
    while flag:
        result = saved.value
        local = Cell(1)
        saved = observe(local)
        flag = False
    return result

def loop_scoped(flag: bool) -> int32:
    result = 0
    while flag:
        local = Cell(1)
        saved = observe(local)
        result = saved.value
        flag = False
    return result

def returns_external(flag: bool, owner: Cell) -> readonly[Cell]:
    local = Cell(1)
    saved = choose(flag, local, owner)
    if saved.value > 0:
        return owner
    return owner

def writes_local(flag: bool) -> int32:
    local = Cell(1)
    poke(local)
    return local.value

class Holder:
    value: int32
    def __init__(self, value: int32):
        self.value = value
    def escape(self, flag: bool, owner: Cell) -> int32:
        saved = observe(owner)
        if flag:
            local = Cell(1)
            saved = observe(local)
        return saved.value

class Observer:
    value: int32
    def __init__(self, flag: bool):
        self.value = 0
        outer = Cell(0)
        saved = observe(outer)
        if flag:
            local = Cell(1)
            saved = observe(local)
        self.value = saved.value
'''


Artifacts = tuple[dict[str, MIRFunction], MIRDefinitions]


@pytest.fixture(scope="module")
def compiled():
    return _compile(SOURCE)


@pytest.fixture(scope="module")
def artifacts(compiled) -> Artifacts:
    compiler, modules = compiled
    with activate_compiler(compiler):
        entry = _entry(modules)
        _, ctx = compiler.generate_code_and_thir(entry)
        definitions = compiled_definitions(compiler, tuple(ctx.thir_constructors.values()))
        workspace = analyze_call_workspace(call_definitions(ctx, entry.name), definitions)
        bodies = {body.declaration.split("@")[0]: fn for body, fn in workspace_functions(workspace).items()}
        method = next(fn for fn in ctx.thir_functions.values() if fn.name == "escape")
        bodies["escape"] = lower_function(method, MIRBodyId("main", "escape"),
                                          definitions=definitions, summaries=workspace.summaries)
        ctor = next(c for c in ctx.thir_constructors.values() if c.record_name == "Observer")
        bodies["Observer"] = lower_constructor(ctor, MIRBodyId("main", "Observer"), definitions=definitions,
                                               summaries=workspace.summaries)
        return bodies, definitions


def _storage(fn: MIRFunction) -> frozenset[MIRSlotId]:
    return frozenset(s.id for s in fn.slots if s.shape.owns_storage)


def _named(fn: MIRFunction, sid: MIRSlotId) -> str | None:
    return next(s.name for s in fn.slots if s.id == sid)


def _source(artifacts: Artifacts, name: str) -> tuple[MIRFunction, MIRStorageEvidence]:
    bodies, definitions = artifacts
    fn = bodies[name]
    assert isinstance(fn, MIRFunction), fn
    return fn, certify_storage_origins(prepared(fn), _storage(fn), definitions)


@pytest.mark.parametrize("name, kind, holder", [
    ("direct_escape", MIRStorageConflictKind.SCOPE_END, "saved"),
    ("call_escape", MIRStorageConflictKind.SCOPE_END, "saved"),
    ("chain_escape", MIRStorageConflictKind.SCOPE_END, "saved"),
    # Reseating `saved` does not erase the dependency `outer` already copied.
    ("reseat_escape", MIRStorageConflictKind.SCOPE_END, "outer"),
    ("escape", MIRStorageConflictKind.SCOPE_END, "saved"),
    ("Observer", MIRStorageConflictKind.SCOPE_END, "saved"),
])
def test_escaping_dependencies_conflict(artifacts: Artifacts, name: str,
                                        kind: MIRStorageConflictKind, holder: str) -> None:
    fn, evidence = _source(artifacts, name)
    assert evidence.verdict is MIRStorageVerdict.CONFLICT, evidence.gaps
    assert not evidence.gaps
    assert {c.kind for c in evidence.conflicts} == {kind}
    assert {_named(fn, c.holder.root) for c in evidence.conflicts} == {holder}
    assert all(c.origin.root in evidence.required and c.loc is not None for c in evidence.conflicts)
    assert not evidence.certifies(fn, evidence.required)


def test_infeasible_second_pass_refills_nothing(artifacts: Artifacts) -> None:
    # `loop_replaced`'s loop sets `flag = False` on its only pass, so the
    # hoisted site's fill is always a first fill of an empty sum: it
    # replaces nothing `earlier` holds (presence proves the second pass
    # infeasible; the fill's old selection is empty).
    fn, evidence = _source(artifacts, "loop_replaced")
    assert evidence.verdict is MIRStorageVerdict.CERTIFIED, (evidence.conflicts, evidence.gaps)


@pytest.mark.parametrize("name", ["dead_alias", "reseat_safe", "durable", "loop_reread",
                                  "loop_scoped", "returns_external", "writes_local"])
def test_contained_or_external_dependencies_certify(artifacts: Artifacts, name: str) -> None:
    fn, evidence = _source(artifacts, name)
    assert evidence.verdict is MIRStorageVerdict.CERTIFIED, (evidence.conflicts, evidence.gaps)
    assert evidence.certifies(fn, evidence.required)
    if name == "loop_scoped":
        # Every iteration ends its own activation of the same static backing.
        assert all(isinstance(s.storage_duration, MIRRegionId) for s in fn.slots if s.id in evidence.required)


def test_certificate_is_bound_to_the_exact_function_and_roots(artifacts: Artifacts) -> None:
    fn, evidence = _source(artifacts, "durable")
    assert evidence.function is fn and evidence.required == _storage(fn)
    twin = replace(fn)
    assert twin == fn and not evidence.certifies(twin, evidence.required)
    parameter = next(s.id for s in fn.slots if s.kind is MIRSlotKind.PARAMETER)
    assert not evidence.certifies(fn, evidence.required | {parameter})


def test_conflict_on_other_storage_withholds_but_is_not_attributed(artifacts: Artifacts) -> None:
    bodies, definitions = artifacts
    fn = bodies["direct_escape"]
    body = frozenset(s.id for s in fn.slots if s.storage_duration is MIRStorageDuration.BODY)
    evidence = certify_storage_origins(prepared(fn), body, definitions)
    assert evidence.verdict is MIRStorageVerdict.NOT_COVERED
    assert not evidence.conflicts
    assert any("outside the required origins" in g.reason for g in evidence.gaps)


# Hand-built bodies over the verified `Cell` definition from the source above.

def _cell(definitions: MIRDefinitions, name: str = "Cell") -> tuple[NominalType, MIRRecordLayout]:
    typ = next(t for t in definitions.records if t.name == name)
    return typ, definitions.get(None, typ).layout


def _ref(sid: MIRSlotId, typ: NominalType, kind: MIRSlotKind, residence: MIRRegionId | None = None) -> MIRSlot:
    return MIRSlot(sid, borrowed_shape(typ, readonly=True), kind, residence=residence)


LOOP = MIRBodyId("storage_evidence", "loop")
FLAG, OWNER, VALUE, SAVED, BACKING, OUT, EARLIER = (MIRSlotId(LOOP, i) for i in range(7))
ENTRY, HEADER, ITERATION, AFTER = (MIRBlockId(LOOP, i) for i in range(4))
ROOT, INNER = MIRRegionId(LOOP, 0), MIRRegionId(LOOP, 1)


def activation(definitions: MIRDefinitions, *, retain: bool, optional: bool = False) -> MIRFunction:
    """Each iteration constructs a fresh region activation of one static backing."""
    cell, layout = _cell(definitions)
    field = layout.fields[0]
    backing = MIRSlot(BACKING, optional_shape(OptionalType(cell), owned_shape(cell)) if optional
                      else owned_shape(cell), MIRSlotKind.LOCAL, storage_duration=INNER, residence=INNER)
    built = MIRSlot(MIRSlotId(LOOP, 7), owned_shape(cell), MIRSlotKind.TEMPORARY, storage_duration=INNER,
                    residence=INNER)
    read = MIRAssign(MIRPlace(OUT), MIRRead(MIRPlace(SAVED, (MIRDeref(), field))))
    if optional:
        lent = MIRPlace(BACKING, (MIRUnionPayload(1),))
        iteration = (MIRStorageInit(MIRPlace(BACKING), 0, MIRConstant(None)),
                     MIRAssign(MIRPlace(built.id), construction(layout, VALUE),
                               storage_write=MIRStorageWrite(MIRStorageWriteMode.INITIALIZE)),
                     MIRAssign(MIRPlace(BACKING), MIRWrap(1, MIRPlace(built.id)),
                               storage_write=MIRStorageWrite(MIRStorageWriteMode.IN_PLACE)),
                     MIRAssign(MIRPlace(SAVED), MIRBorrow(lent)), read)
    else:
        construct = MIRAssign(MIRPlace(BACKING), construction(layout, VALUE),
                              storage_write=MIRStorageWrite(MIRStorageWriteMode.INITIALIZE))
        iteration = (construct, MIRAssign(MIRPlace(SAVED), MIRBorrow(MIRPlace(BACKING))), read)
    if not retain:
        iteration += (MIRAssign(MIRPlace(SAVED), MIRAlias(OWNER)),)
    return bind_parameters(MIRFunction(LOOP, INT32, (
        MIRSlot(FLAG, leaf_shape(BOOL), MIRSlotKind.PARAMETER),
        _ref(OWNER, cell, MIRSlotKind.PARAMETER),
        MIRSlot(VALUE, leaf_shape(INT32), MIRSlotKind.PARAMETER),
        _ref(SAVED, cell, MIRSlotKind.LOCAL, ROOT), backing,
        MIRSlot(OUT, leaf_shape(INT32), MIRSlotKind.LOCAL, residence=ROOT)) + ((built,) if optional else ()), (
        MIRBlock(ENTRY, (MIRAssign(MIRPlace(SAVED), MIRAlias(OWNER)), MIRAssign(MIRPlace(OUT), MIRRead(MIRPlace(VALUE)))),
                 MIRGoto(HEADER), ROOT),
        MIRBlock(HEADER, (), MIRBranch(FLAG, ITERATION, AFTER), ROOT),
        MIRBlock(ITERATION, iteration, MIRGoto(HEADER), INNER),
        # Reading `saved` after the loop keeps it live across every iteration end.
        MIRBlock(AFTER, (read,), MIRReturn(OUT), ROOT)),
        ENTRY, (layout,), regions=(MIRRegion(ROOT, None, ENTRY), MIRRegion(INNER, ROOT, ITERATION))))


@pytest.mark.parametrize("optional", [False, True])
def test_loop_activation_checks_each_end_before_the_backedge(artifacts: Artifacts, optional: bool) -> None:
    definitions = artifacts[1]
    unsafe = certify_storage_origins(prepared(activation(definitions, retain=True, optional=optional)),
                                     frozenset({BACKING}), definitions)
    assert unsafe.verdict is MIRStorageVerdict.CONFLICT
    # The backedge ends this activation while `saved` stays live into the next one.
    assert {c.site for c in unsafe.conflicts} == {MIREdge(ITERATION)}
    assert {(c.origin, c.holder) for c in unsafe.conflicts} == {(MIRPlace(BACKING), MIRPlace(SAVED))}
    safe = certify_storage_origins(prepared(activation(definitions, retain=False, optional=optional)),
                                   frozenset({BACKING}), definitions)
    assert safe.verdict is MIRStorageVerdict.CERTIFIED, (safe.conflicts, safe.gaps)


def _without_selection(prepared, *, edge: MIREdge | None = None, point: MIRPoint | None = None):
    """The preparation with the sum's selection fact dropped at an edge or a point."""
    presence = prepared.presence

    def drop(facts: frozenset) -> frozenset:
        return frozenset(f for f in facts if f[0] != MIRPlace(BACKING))

    if edge is not None:
        presence = replace(presence, edges=MappingProxyType(
            {e: drop(f) if e == edge else f for e, f in presence.edges.items()}))
    if point is not None:
        presence = replace(presence, points=MappingProxyType(
            {p: drop(f) if p == point else f for p, f in presence.points.items()}))
    return replace(prepared, presence=presence)


@pytest.mark.parametrize("retain", [False, True])
def test_missing_end_selection_still_ends_the_sum(artifacts: Artifacts, retain: bool) -> None:
    # An owned sum's scope end ends the slot whatever it may hold: a missing
    # selection fact neither drops the end nor its conflict.
    definitions = artifacts[1]
    fn = activation(definitions, retain=retain, optional=True)
    ready = _without_selection(prepared(fn), edge=MIREdge(ITERATION))
    evidence = _storage_evidence(ready, frozenset({BACKING}), definitions)
    assert evidence.verdict is (MIRStorageVerdict.CONFLICT if retain else MIRStorageVerdict.CERTIFIED)
    assert {c.site for c in evidence.conflicts} == ({MIREdge(ITERATION)} if retain else set())


def reused(definitions: MIRDefinitions, *, retain: bool) -> MIRFunction:
    """One body-lifetime optional backing is reassigned on every iteration."""
    cell, layout = _cell(definitions)
    field = layout.fields[0]
    fn = activation(definitions, retain=False, optional=True)
    slots = tuple(replace(s, storage_duration=MIRStorageDuration.BODY, residence=ROOT) if s.id == BACKING else s
                  for s in fn.slots) + (_ref(EARLIER, cell, MIRSlotKind.LOCAL, ROOT),)
    built = MIRSlotId(LOOP, 7)
    replace_site = (MIRAssign(MIRPlace(built), construction(layout, VALUE),
                              storage_write=MIRStorageWrite(MIRStorageWriteMode.INITIALIZE)),
                    MIRAssign(MIRPlace(BACKING), MIRWrap(1, MIRPlace(built)),
                              storage_write=MIRStorageWrite(MIRStorageWriteMode.IN_PLACE)))
    read_earlier = MIRAssign(MIRPlace(OUT), MIRRead(MIRPlace(EARLIER, (MIRDeref(), field))))
    iteration = ((MIRAssign(MIRPlace(EARLIER), MIRAlias(SAVED)),) if retain else ()) + (
        *replace_site, *((read_earlier,) if retain else ()),
        MIRAssign(MIRPlace(SAVED), MIRBorrow(MIRPlace(BACKING, (MIRUnionPayload(1),)))))
    entry, header, _, after = fn.blocks
    return replace(fn, slots=slots, blocks=(
        replace(entry, statements=(MIRStorageInit(MIRPlace(BACKING), 0, MIRConstant(None)), *entry.statements)),
        header, MIRBlock(ITERATION, iteration, MIRGoto(HEADER), INNER), after))


def test_reassigned_backing_keeps_prior_alias(artifacts: Artifacts) -> None:
    definitions = artifacts[1]
    unsafe = certify_storage_origins(prepared(reused(definitions, retain=True)), frozenset({BACKING}), definitions)
    assert unsafe.verdict is MIRStorageVerdict.CONFLICT
    conflict, = unsafe.conflicts
    assert conflict.kind is MIRStorageConflictKind.REPLACEMENT and conflict.holder == MIRPlace(EARLIER)
    fn = reused(definitions, retain=False)
    assert certify_storage_origins(prepared(fn), frozenset({BACKING}), definitions).verdict is MIRStorageVerdict.CERTIFIED
    # Without its selection fact the refill replaces every storage alternative:
    # still nothing a live holder retains.
    ready = _without_selection(prepared(fn), point=MIRPoint(ITERATION, 1))
    evidence = _storage_evidence(ready, frozenset({BACKING}), definitions)
    assert evidence.verdict is MIRStorageVerdict.CERTIFIED, (evidence.conflicts, evidence.gaps)


def test_unmaterialized_required_origin_is_not_covered(artifacts: Artifacts) -> None:
    definitions = artifacts[1]
    fn = reused(definitions, retain=False)
    entry = fn.blocks[0]
    # The Optional backing is built empty on entry and filled only by the loop, which never runs.
    fn = replace(fn, blocks=(replace(entry, statements=(
        *entry.statements, MIRAssign(MIRPlace(FLAG), MIRConstant(False)))), *fn.blocks[1:]))
    ready = prepared(fn)
    assert BACKING in ready.presence.feasible_slots
    evidence = certify_storage_origins(ready, frozenset({BACKING}), definitions)
    assert evidence.verdict is MIRStorageVerdict.NOT_COVERED
    assert any("never materialized" in g.reason for g in evidence.gaps)


def test_infeasible_refill_replaces_nothing(artifacts: Artifacts) -> None:
    definitions = artifacts[1]
    fn = reused(definitions, retain=True)
    entry = fn.blocks[0]
    fn = replace(fn, blocks=(replace(entry, statements=(
        *entry.statements, MIRAssign(MIRPlace(FLAG), MIRConstant(False)))), *fn.blocks[1:]))
    ready = prepared(fn)
    assert MIRPoint(ITERATION, 1) not in ready.presence.points
    evidence = certify_storage_origins(ready, frozenset({BACKING}), definitions)
    assert not evidence.conflicts


def _drop_origins(deps, holder: MIRPlace):
    return replace(deps, referents=MappingProxyType({
        point: MappingProxyType({leaf: refs for leaf, refs in state.items() if leaf != holder})
        for point, state in deps.referents.items()}))


@pytest.mark.parametrize("retain", [False, True])
def test_live_holder_without_origins_is_unknown(artifacts: Artifacts, retain: bool) -> None:
    definitions = artifacts[1]
    ready = prepared(activation(definitions, retain=retain))
    deps = _drop_origins(ready.dependencies, MIRPlace(SAVED))
    evidence = _storage_evidence(replace(ready, dependencies=deps), frozenset({BACKING}), definitions)
    assert not evidence.conflicts
    assert evidence.verdict is MIRStorageVerdict.NOT_COVERED
    assert any("has unknown origins" in g.reason for g in evidence.gaps)


RETURN = MIRBodyId("storage_evidence", "result")
R_FLAG, R_OWNER, R_VALUE, R_LOCAL, R_SPARE, R_SAVED = (MIRSlotId(RETURN, i) for i in range(6))
R_ENTRY, R_LOCAL_ARM, R_OWNER_ARM = (MIRBlockId(RETURN, i) for i in range(3))


def returning(definitions: MIRDefinitions, *, escape: bool) -> MIRFunction:
    cell, layout = _cell(definitions)
    region = MIRRegionId(RETURN, 0)
    storage = MIRSlot(R_LOCAL, owned_shape(cell), MIRSlotKind.LOCAL, storage_duration=MIRStorageDuration.BODY,
                      residence=region)
    once = MIRStorageWrite(MIRStorageWriteMode.INITIALIZE)
    local_arm = MIRBorrow(MIRPlace(R_LOCAL)) if escape else MIRAlias(R_OWNER)
    return bind_parameters(MIRFunction(RETURN, ReadonlyType(cell), (
        MIRSlot(R_FLAG, leaf_shape(BOOL), MIRSlotKind.PARAMETER),
        _ref(R_OWNER, cell, MIRSlotKind.PARAMETER),
        MIRSlot(R_VALUE, leaf_shape(INT32), MIRSlotKind.PARAMETER), storage,
        replace(storage, id=R_SPARE),
        _ref(R_SAVED, cell, MIRSlotKind.LOCAL, region)), (
        MIRBlock(R_ENTRY, (MIRAssign(MIRPlace(R_LOCAL), construction(layout, R_VALUE), storage_write=once),
                           MIRAssign(MIRPlace(R_SPARE), construction(layout, R_VALUE), storage_write=once)),
                 MIRBranch(R_FLAG, R_LOCAL_ARM, R_OWNER_ARM), region),
        MIRBlock(R_LOCAL_ARM, (MIRAssign(MIRPlace(R_SAVED), local_arm),), MIRReturn(R_SAVED), region),
        MIRBlock(R_OWNER_ARM, (MIRAssign(MIRPlace(R_SAVED), MIRAlias(R_OWNER)),), MIRReturn(R_SAVED), region)),
        R_ENTRY, (layout,), regions=(MIRRegion(region, None, R_ENTRY),),
        borrowed_result=THIRBorrowedRecord(cell, True)))


def test_borrowed_return_needs_explicit_origin_proof(artifacts: Artifacts) -> None:
    definitions = artifacts[1]
    fn = returning(definitions, escape=True)
    # No successor is live after a return, so scope-end inspection sees nothing.
    assert inspect_scope_lifetimes(prepared(fn)).conflicts == ()
    evidence = certify_storage_origins(prepared(fn), frozenset({R_LOCAL}), definitions)
    assert evidence.verdict is MIRStorageVerdict.CONFLICT
    conflict, = evidence.conflicts
    assert conflict.kind is MIRStorageConflictKind.RETURN_ESCAPE
    assert (conflict.origin, conflict.holder, conflict.site) == (MIRPlace(R_LOCAL), MIRPlace(R_SAVED),
                                                               MIREdge(R_LOCAL_ARM))
    other = certify_storage_origins(prepared(fn), frozenset({R_SPARE}), definitions)
    assert other.verdict is MIRStorageVerdict.NOT_COVERED and not other.conflicts
    external = returning(definitions, escape=False)
    assert certify_storage_origins(prepared(external), frozenset({R_LOCAL}), definitions).verdict is MIRStorageVerdict.CERTIFIED


def test_missing_return_origin_is_not_covered(artifacts: Artifacts) -> None:
    definitions = artifacts[1]
    ready = prepared(returning(definitions, escape=True))
    deps = _drop_origins(ready.dependencies, MIRPlace(R_SAVED))
    evidence = _storage_evidence(replace(ready, dependencies=deps), frozenset({R_LOCAL}), definitions)
    assert evidence.verdict is MIRStorageVerdict.NOT_COVERED
    assert any(g.reason == "borrowed return has unknown origins" for g in evidence.gaps)


def test_absent_payload_needs_a_positive_selection_fact(artifacts: Artifacts) -> None:
    definitions = artifacts[1]
    cell, _ = _cell(definitions)
    fn = returning(definitions, escape=False)
    maybe, guard = MIRSlotId(RETURN, 6), MIRSlotId(RETURN, 7)
    region = fn.regions[0].id
    entry = fn.blocks[0]
    fn = replace(fn, slots=(*fn.slots, MIRSlot(maybe, optional_shape(OptionalType(cell), borrowed_shape(cell)),
                                               MIRSlotKind.LOCAL, residence=region),
        MIRSlot(guard, leaf_shape(BOOL), MIRSlotKind.LOCAL, residence=region)), blocks=(replace(entry, statements=(
            *entry.statements, MIRAssign(MIRPlace(maybe), MIRWrap(0)),
            MIRAssign(MIRPlace(guard), MIRIsAlternative(MIRPlace(maybe), (1,))))), *fn.blocks[1:]))
    assert certify_storage_origins(prepared(fn), frozenset({R_LOCAL}), definitions).verdict is MIRStorageVerdict.CERTIFIED
    ready = prepared(fn)
    presence = ready.presence
    unknown = replace(ready, presence=replace(presence, points=MappingProxyType(
        {p: frozenset(f for f in facts if f[0] != MIRPlace(maybe)) for p, facts in presence.points.items()})))
    unknown = replace(unknown, dependencies=_dependencies(unknown.presence, unknown.liveness, unknown.regions))
    evidence = _storage_evidence(unknown, frozenset({R_LOCAL}), definitions)
    assert evidence.verdict is MIRStorageVerdict.NOT_COVERED
    assert any(f"%{maybe.index} has unknown origins" in g.reason for g in evidence.gaps)


def test_missing_placement_or_write_facts_are_not_covered(artifacts: Artifacts) -> None:
    definitions = artifacts[1]
    fn = returning(definitions, escape=True)
    # Owned storage without a placement is invalid MIR, not an evidence gap.
    unplaced = replace(fn, slots=tuple(replace(s, storage_duration=None) if s.id == R_LOCAL else s
                                       for s in fn.slots))
    with pytest.raises(MIRValidationError, match="owned storage needs a placement"):
        certify_storage_origins(prepared(unplaced), frozenset({R_SPARE}), definitions)
    unstated = replace(fn, blocks=tuple(replace(b, statements=tuple(
        replace(stmt, storage_write=None) if stmt.target == MIRPlace(R_LOCAL) else stmt
        for stmt in b.statements)) for b in fn.blocks))
    # A construction is a call: without its write fact it is invalid MIR too.
    with pytest.raises(MIRValidationError, match="call result type or target mismatch"):
        certify_storage_origins(prepared(unstated), frozenset({R_SPARE}), definitions)
    # A copy of a lent record states no fact and still validates: the scope
    # analysis cannot tell what it begins, so the evidence is not covered.
    copied = replace(fn, blocks=tuple(replace(b, statements=tuple(
        replace(stmt, value=MIRCopy(MIRPlace(R_OWNER, (MIRDeref(),))), storage_write=None)
        if stmt.target == MIRPlace(R_LOCAL) else stmt for stmt in b.statements)) for b in fn.blocks))
    evidence = certify_storage_origins(prepared(copied), frozenset({R_SPARE}), definitions)
    assert evidence.verdict is MIRStorageVerdict.NOT_COVERED
    assert any("missing storage initialization/write fact" in g.reason for g in evidence.gaps)


OPTIONAL_LOCAL = '''from tpy import int32
def f(n: int32) -> int32:
    q: int32 | None = n
    if q is not None:
        return q
    return 0
'''


def test_a_scope_root_without_placement_is_not_covered() -> None:
    compiler, modules = _compile(OPTIONAL_LOCAL)
    with activate_compiler(compiler):
        _, ctx = compiler.generate_code_and_thir(_entry(modules))
        fn = lower_function(next(f for f in ctx.thir_functions.values() if f.name == "f"), MIRBodyId("main", "f"))
    assert isinstance(fn, MIRFunction), fn
    q = next(s for s in fn.slots if s.name == "q")
    # A scalar Optional local owns no storage, so the validator does not
    # require its placement; the scope analysis needs it to end the local.
    unplaced = replace(fn, slots=tuple(replace(s, storage_duration=None) if s.id == q.id else s for s in fn.slots))
    assert analyze_scope_ends(prepared(unplaced)) == MIRNotCovered(
        fn.id, "scope ends", f"missing storage placement for %{q.id.index}", slot=q.id)


def test_a_required_origin_only_dead_code_names_is_not_demanded(artifacts: Artifacts) -> None:
    definitions = artifacts[1]
    fn = activation(definitions, retain=True)
    entry = fn.blocks[0]
    # The loop never runs: its backing exists on no run, so nothing about it needs proof.
    fn = replace(fn, blocks=(replace(entry, statements=(
        *entry.statements, MIRAssign(MIRPlace(FLAG), MIRConstant(False)))), *fn.blocks[1:]))
    ready = prepared(fn)
    assert BACKING not in ready.presence.feasible_slots
    evidence = certify_storage_origins(ready, frozenset({BACKING}), definitions)
    assert not any("never materialized" in g.reason for g in evidence.gaps)


@pytest.mark.parametrize("damage", ["hooked", "layout"])
@pytest.mark.parametrize("dead", [False, True])
def test_storage_records_need_verified_hook_free_definitions(artifacts: Artifacts, damage: str, dead: bool) -> None:
    definitions = artifacts[1]
    fn = activation(definitions, retain=False)
    if damage == "hooked":
        hooked = next(t for t in definitions.records if t.name == "Hooked")
        _, layout = _cell(definitions)
        field = MIRField(MIRFieldId(hooked, layout.fields[0].id.name), INT32)
        hooked_layout = MIRRecordLayout(hooked, (field,), True, True)
        # The backing is now a `Hooked`, built by its own constructor.
        fn = with_calls(replace(fn, records=(*fn.records, hooked_layout),
                     slots=tuple(reslot(s, type=hooked) if s.id == BACKING else s for s in fn.slots),
                     blocks=tuple(replace(b, statements=tuple(
                         replace(stmt, value=MIRAlias(OWNER)) if stmt.target == MIRPlace(SAVED)
                         and isinstance(stmt.value, MIRBorrow)
                         else replace(stmt, value=construction(hooked_layout, *stmt.value.arguments))
                         if stmt.target == MIRPlace(BACKING) else stmt for stmt in b.statements))
                         for b in fn.blocks)))
        reason = "custom record special member"
    else:
        fn = replace(fn, records=(replace(fn.records[0], copyable=not fn.records[0].copyable),))
        reason = "layout differs"
    if dead:
        # The loop never runs: storage only it names exists on no run, so its definition needs no proof.
        entry = fn.blocks[0]
        fn = replace(fn, blocks=(replace(entry, statements=(
            *entry.statements, MIRAssign(MIRPlace(FLAG), MIRConstant(False)))), *fn.blocks[1:]))
    evidence = certify_storage_origins(prepared(fn), frozenset({BACKING}), definitions)
    assert any(reason in g.reason for g in evidence.gaps) is not dead
    if not dead:
        assert evidence.verdict is MIRStorageVerdict.NOT_COVERED


def _region(fn: MIRFunction) -> MIRFunction:
    root = MIRRegionId(fn.id, 0)
    return replace(fn, slots=tuple(s if s.kind is MIRSlotKind.PARAMETER else replace(s, residence=root)
                                   for s in fn.slots),
                   blocks=tuple(replace(b, region=root) for b in fn.blocks), regions=(MIRRegion(root, None, fn.entry),))


@pytest.mark.parametrize("tag, verdict", [(1, MIRStorageVerdict.CONFLICT), (2, MIRStorageVerdict.NOT_COVERED)])
def test_stale_alias_never_certifies(tag: int, verdict: MIRStorageVerdict) -> None:
    # Retagging ends the payload; a same-tag write does not, but the alias is still stale.
    fn = _region(alias_function(EXTRACT, write(False, tag), READ))
    evidence = certify_storage_origins(prepared(fn), frozenset({CURRENT}), MIRDefinitions())
    assert evidence.verdict is verdict
    assert any(g.reason.startswith("stale alias") for g in evidence.gaps)
    if tag == 1:
        conflict, = evidence.conflicts
        assert conflict.kind is MIRStorageConflictKind.PAYLOAD_END
        assert (conflict.origin, conflict.holder) == (payload(False), MIRPlace(ALIAS))


def test_stale_alias_across_scope_end_conflicts() -> None:
    evidence = certify_storage_origins(prepared(stale_scalar_alias()), frozenset({CURRENT}), MIRDefinitions())
    conflict, = evidence.conflicts
    assert conflict.kind is MIRStorageConflictKind.SCOPE_END and conflict.holder == MIRPlace(ALIAS)


def test_malformed_mir_and_requests_raise(artifacts: Artifacts) -> None:
    definitions = artifacts[1]
    fn = activation(definitions, retain=False)
    with pytest.raises(MIRPresenceError, match="presence proof"):
        unchecked = MIRAssign(MIRPlace(RESULT), MIRRead(payload(False)))
        certify_storage_origins(prepared(_region(alias_function(write(False, 0), unchecked))),
                                frozenset({CURRENT}), MIRDefinitions())
    # Repeated initialization is a producer defect, never an uncovered result.
    iteration = fn.blocks[2]
    twice = replace(fn, blocks=(*fn.blocks[:2], replace(iteration, statements=(
        iteration.statements[0], *iteration.statements)), fn.blocks[3]))
    with pytest.raises(MIRValidationError, match="repeated initialization within region activation"):
        certify_storage_origins(prepared(twice), frozenset({BACKING}), definitions)
    for roots in (frozenset(), frozenset({OWNER}), frozenset({MIRSlotId(RETURN, BACKING.index)})):
        with pytest.raises(MIRValidationError):
            certify_storage_origins(prepared(fn), roots, definitions)
    ready = prepared(fn)
    with pytest.raises(MIRValidationError, match="different MIR function"):
        _storage_evidence(replace(ready, liveness=replace(ready.liveness, function=replace(fn))),
                          frozenset({BACKING}), definitions)
    with pytest.raises(MIRValidationError, match="different MIR function"):
        _storage_evidence(replace(ready, dependencies=replace(ready.dependencies, function=replace(fn))),
                          frozenset({BACKING}), definitions)
