"""MIR over Optional record fields (`p: P | None`, a plain loan-free payload
stored inline): the field predicate, the layout of a field place, THIR's
identity rule for the field's accesses, the lowered reads, and the presence
kill rule at writes and calls that may reach the field."""

import copy
from dataclasses import dataclass, replace
from types import MappingProxyType

import pytest

from ..compilation_context import activate_compiler
from ..thir import nodes as th
from ..thir.scalar_leaves import MIRClass, modeled_field, optional_record_field
from ..thir.testutil import _compile, _entry
from ..thir.validate import THIRValidationError, validate_function as validate_thir
from ..typesys import INT32, STR, NominalType, OptionalType, ReadonlyType, TupleType
from .definitions import declared_fields
from .value import MIRRecords
from .collect import MIRBodyVerdict, MIRVerdictStatus, enumerate_bodies
from .dump import dump_function
from .nodes import (
    MIRAssign, MIRBodyId, MIRConstant, MIRFunction, MIRNotCovered, MIRPlace, MIRRead, MIRSlot, MIRSlotId, MIRSlotKind, place_shape,
    MIRWrap, MIRIsAlternative, MIRCopy, MIRStorageWrite, MIRStorageWriteMode, MIRSuspend,
)
from .value import MIRField, MIRFieldId
from .testutil import lower_constructor
from .dependencies import MIRReferent, resolve_referents
from .liveness import MIRPoint
from .presence import EMPTY, Resolve, _State, _kill_field_facts, _transfer
from .shapes import MIRDeref, MIRUnionPayload
from .testutil import (
    bind_parameters, borrowed_shape, cursor_shape, leaf_shape, owned_shape, reslot, tuple_shape, prepared,
)
from .value import MIRValidationError
from .prepare import validate_function
from .reach import _may_hold

SOURCE = """\
from tpy import int32, StrView, copy, readonly


class P:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


class V:
    s: StrView

    def __init__(self, s: StrView) -> None:
        self.s = s


class Deep:
    p: P

    def __init__(self, p: P) -> None:
        self.p = copy(p)


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class Shapes:
    k: int32 | None
    v: V | None
    d: Deep | None
    r: readonly[P | None]
    g: Box[int32]

    def __init__(self) -> None:
        self.k = None
        self.v = None
        self.d = None
        self.r = None
        self.g = Box(1)


class H:
    p: P | None
    n: int32

    def __init__(self, p: P | None, n: int32) -> None:
        self.p = p
        self.n = n


class Empty:
    p: P | None

    def __init__(self) -> None:
        self.p = None


class Built:
    p: P | None

    def __init__(self, x: int32) -> None:
        self.p = P(x)


def clear(h: H) -> None:
    h.p = None


def bump_n(h: H) -> None:
    h.n += 1


def read(h: H) -> int32:
    if h.p is not None:
        return h.p.x
    return 0


def kill_alias(a: H, b: H) -> int32:
    if a.p is not None:
        b.p = None
        return a.p.x
    return 0


def keep_scalar(a: H, b: H) -> int32:
    if a.p is not None:
        b.n = 2
        return a.p.x
    return 0


def kill_call(a: H, b: H) -> int32:
    if a.p is not None:
        clear(b)
        return a.p.x
    return 0


def keep_call(a: H, b: H) -> int32:
    if a.p is not None:
        bump_n(b)
        return a.p.x
    return 0


def lend(h: H) -> int32:
    o = h.p
    if o is not None:
        return o.x
    return 0


def lend_absent(h: H) -> int32:
    h.p = None
    o = h.p
    if o is not None:
        return o.x
    return 0


def copy_ro(dst: H, src: readonly[H]) -> None:
    dst.p = copy(src.p)


def lend_ro(h: readonly[H]) -> int32:
    o = h.p
    if o is not None:
        return o.x
    return 0


class S:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class HS:
    p: S | None

    def __init__(self, p: S | None) -> None:
        self.p = p


def copy_s(dst: HS, src: HS) -> None:
    dst.p = copy(src.p)
"""


@dataclass(frozen=True)
class _Program:
    compiler: object
    types: dict[str, NominalType]
    fields: dict[str, object]
    verdicts: dict[str, MIRBodyVerdict]
    functions: dict[str, th.THIRFunction]
    constructors: dict[str, th.THIRConstructor]
    definitions: object


# Function scope: the per-test reset drops the records' TypeDefs, which the
# field predicate reads.
@pytest.fixture
def program():
    compiler, modules = _compile(SOURCE)
    entry = _entry(modules)
    _, ctx = compiler.generate_code_and_thir(entry)
    with compiler.mir_analysis(((entry, ctx),)) as mir:
        verdicts = enumerate_bodies(entry.ast, entry.analyzer, ctx, entry.name, mir.definitions,
                                    compiler.thir_reject_by_node, mir.workspace)
        # A generic record's constructor has no one layout.
        layouts = {c.record_name: c.record_layout for c in ctx.thir_constructors.values()
                   if c.record_layout is not None}
        yield _Program(compiler, {name: layout.type for name, layout in layouts.items()},
                       {f"{name}.{f.name}": f.type for name, layout in layouts.items() for f in layout.fields},
                       {v.body.declaration.split("@")[0]: v for v in verdicts},
                       {node.name: fn for node, fn in ctx.thir_functions.items()},
                       {c.record_name: c for c in ctx.thir_constructors.values()}, mir.definitions)


@pytest.fixture(autouse=True)
def active(program):
    with activate_compiler(program.compiler):
        yield


# --- the field predicate ------------------------------------------------------------

def test_an_optional_of_a_plain_loan_free_record_is_a_modeled_field(program: _Program) -> None:
    typ = program.fields["H.p"]
    assert optional_record_field(typ) == program.types["P"]
    assert modeled_field(typ)


def test_an_optional_scalar_field_is_modeled_with_no_record_payload(program: _Program) -> None:
    assert optional_record_field(program.fields["Shapes.k"]) is None
    assert modeled_field(program.fields["Shapes.k"])


@pytest.mark.parametrize("name", [
    # A payload holding a loan would key a stored loan under the payload.
    "Shapes.v",
    # A payload with a record field is no plain record: its places run deeper than one field.
    "Shapes.d",
])
def test_other_optional_fields_stay_unmodeled(program: _Program, name: str) -> None:
    assert optional_record_field(program.fields[name]) is None
    assert not modeled_field(program.fields[name])


def test_a_readonly_optional_field_keeps_its_payload(program: _Program) -> None:
    typ = program.fields["Shapes.r"]
    assert isinstance(typ, ReadonlyType)
    assert optional_record_field(typ) == program.types["P"]


# --- the layout of a field place ------------------------------------------------------

BODY = MIRBodyId("optional_fields", "example")


def _holder(program: _Program, index: int, kind: MIRSlotKind = MIRSlotKind.PARAMETER,
            owned: bool = False) -> MIRSlot:
    typ = program.types["H"]
    return MIRSlot(MIRSlotId(BODY, index), owned_shape(typ) if owned else borrowed_shape(typ), kind)


def _member(program: _Program, name: str) -> MIRField:
    owner = program.types[name.split(".")[0]]
    return MIRField(MIRFieldId(owner, name.split(".")[1]), program.fields[name])


def _declared() -> MIRRecords:
    """No layout, the compilation's declared fields: what a walk reads."""
    return MIRRecords({}, declared_fields())


def test_a_field_place_carries_an_owned_payload_layout(program: _Program) -> None:
    holder = _holder(program, 0)
    shapes = MIRSlot(MIRSlotId(BODY, 1), borrowed_shape(program.types["Shapes"]), MIRSlotKind.PARAMETER)
    slots = {holder.id: holder, shapes.id: shapes}

    def layout(place: MIRPlace) -> object:
        shape = place_shape(place, slots, _declared())
        return shape.payload if shape.cls is MIRClass.OPTIONAL else None

    field = MIRPlace(holder.id, (MIRDeref(), _member(program, "H.p")))
    assert layout(field) == owned_shape(program.types["P"])
    readonly = MIRPlace(shapes.id, (MIRDeref(), _member(program, "Shapes.r")))
    assert layout(readonly) == owned_shape(program.types["P"], True)
    # A scalar field, the payload itself and the root holder have no wrapper layout.
    assert layout(MIRPlace(holder.id, (MIRDeref(), _member(program, "H.n")))) is None
    assert layout(MIRPlace(field.root, (*field.projections, MIRUnionPayload(1)))) is None
    assert layout(MIRPlace(holder.id)) is None


@pytest.mark.parametrize("name,init", [
    ("H.__init__", "  (*%3).__main__.H::p = copy %0 [initialize] @ 52:17"),
    ("Empty.__init__", "  (*%1).__main__.Empty::p = wrap[0] [initialize] @ 60:8"),
    ("Built.__init__", "  (*%2).__main__.Built::p = wrap[1] %4 [initialize] @ 67:17"),
])
def test_the_dump_spells_each_optional_member_initializer(program: _Program, name: str, init: str) -> None:
    verdict = program.verdicts[name]
    assert verdict.status in (MIRVerdictStatus.COVERED, MIRVerdictStatus.CERTIFIED), verdict.describe()
    assert init in dump_function(verdict.function).splitlines()


# --- THIR's identity rule for the field's accesses --------------------------------------

def _accesses(fn: th.THIRFunction) -> tuple[th.THIRIf, th.THIRFieldAccess, th.THIRFieldAccess]:
    branch = fn.body[0]
    assert isinstance(branch, th.THIRIf)
    whole = branch.condition.operand
    narrowed = branch.then_body[0].value.receiver
    assert isinstance(whole, th.THIRFieldAccess) and isinstance(narrowed, th.THIRFieldAccess)
    return branch, whole, narrowed


def test_thir_publishes_the_identity_of_both_accesses(program: _Program) -> None:
    _, whole, narrowed = _accesses(program.functions["read"])
    p = program.types["P"]
    assert whole.field_identity == narrowed.field_identity == th.THIRFieldIdentity(
        program.types["H"], "p", OptionalType(p))
    assert whole.form is narrowed.form is th.Form.STORAGE
    assert not whole.narrowed_deref and narrowed.narrowed_deref
    assert whole.result_type == OptionalType(p) and narrowed.result_type == p


def _with_access(fn: th.THIRFunction, *, whole: th.THIRFieldAccess | None = None,
                 narrowed: th.THIRFieldAccess | None = None) -> th.THIRFunction:
    branch, old_whole, old_narrowed = _accesses(fn)
    ret = branch.then_body[0]
    condition = replace(branch.condition, operand=whole or old_whole)
    value = replace(ret.value, receiver=narrowed or old_narrowed)
    return replace(fn, body=(replace(branch, condition=condition,
                                     then_body=(replace(ret, value=value), *branch.then_body[1:])),
                             *fn.body[1:]))


def test_the_identity_rule_admits_the_assign_target_spelling(program: _Program) -> None:
    fn = program.functions["read"]
    _, whole, _ = _accesses(fn)
    # An assign target inside a narrowed region keeps the payload's type, unflagged.
    validate_thir(_with_access(fn, whole=replace(whole, result_type=program.types["P"])))


@pytest.mark.parametrize("change", ["narrowed_whole_type", "whole_value_form", "whole_wrong_type"])
def test_the_identity_rule_refuses_a_mismatched_access(program: _Program, change: str) -> None:
    fn = program.functions["read"]
    _, whole, narrowed = _accesses(fn)
    match change:
        case "narrowed_whole_type":
            changed = _with_access(fn, narrowed=replace(narrowed, result_type=whole.result_type))
        case "whole_value_form":
            changed = _with_access(fn, whole=replace(whole, form=th.Form.VALUE))
        case _:
            changed = _with_access(fn, whole=replace(whole, result_type=INT32))
    with pytest.raises(THIRValidationError, match="field identity disagrees with its access"):
        validate_thir(changed)


# --- reads --------------------------------------------------------------------------------

def test_a_narrowed_read_projects_into_the_payload(program: _Program) -> None:
    fn = program.verdicts["read"].function
    assert isinstance(fn, MIRFunction)
    holder = next(s.id for s in fn.slots if s.name == "h")
    field = MIRPlace(holder, (MIRDeref(), _member(program, "H.p")))
    values = [stmt.value for block in fn.blocks for stmt in block.statements if isinstance(stmt, MIRAssign)]
    assert MIRIsAlternative(field, (1,)) in values
    payload_x = MIRPlace(holder, (*field.projections, MIRUnionPayload(1), _member(program, "P.x")))
    assert MIRRead(payload_x) in values


# --- the presence kill rule ---------------------------------------------------------------

@pytest.mark.parametrize("name,covered", [
    # `b` may be `a`: emptying b.p ends the proof that a.p is engaged.
    ("kill_alias", False),
    # A callee that may empty b.p, through its published write of param0.p.
    ("kill_call", False),
    # Writing another field, directly or through a callee, keeps the proof.
    ("keep_scalar", True),
    ("keep_call", True),
])
def test_a_field_selection_dies_at_a_write_that_may_reach_it(program: _Program, name: str, covered: bool) -> None:
    verdict = program.verdicts[name]
    if covered:
        assert verdict.status in (MIRVerdictStatus.COVERED, MIRVerdictStatus.CERTIFIED) and not verdict.conflicts, verdict.describe()
    else:
        assert verdict.status is MIRVerdictStatus.UNCOVERED
        assert verdict.reason == "payload access without current presence proof"


def _parameter_resolve(slots: dict[MIRSlotId, MIRSlot], layouts: MIRRecords) -> Resolve:
    """Each borrowed parameter naming its own external origin, at every point."""
    state = {MIRPlace(s.id): frozenset({MIRReferent(MIRPlace(s.id), external=True)})
             for s in slots.values() if s.kind is MIRSlotKind.PARAMETER}
    return lambda point, place: resolve_referents(place, state, slots, layouts)


def _kills(written: MIRPlace, fact: MIRPlace, slots: dict[MIRSlotId, MIRSlot], layouts: MIRRecords,
           mode: MIRStorageWriteMode = MIRStorageWriteMode.IN_PLACE) -> bool:
    """Whether a write of `written` (with the storage write fact `mode`)
    ends a selection on the wrapper field `fact`, by the presence kill rule."""
    state = _State(frozenset({(fact, frozenset({1}))}))
    stmt = MIRAssign(written, MIRConstant(0), storage_write=MIRStorageWrite(mode))
    after = _kill_field_facts(state, stmt, MIRPoint(None, 0), slots, layouts, _parameter_resolve(slots, layouts))
    return not after.present


def test_the_kill_decides_reach_on_events_and_referents(program: _Program) -> None:
    a, b = _holder(program, 0), _holder(program, 1)
    own_a = _holder(program, 2, MIRSlotKind.LOCAL, owned=True)
    own_b = _holder(program, 3, MIRSlotKind.LOCAL, owned=True)
    slots = {s.id: s for s in (a, b, own_a, own_b)}
    layouts = _declared()
    p, n = _member(program, "H.p"), _member(program, "H.n")
    fact = MIRPlace(a.id, (MIRDeref(), p))
    # Under one root: a write of the fact's place or of the storage around it.
    assert _kills(MIRPlace(a.id, (MIRDeref(),)), fact, slots, layouts)
    # A write strictly inside the payload replaces no storage of the wrapper
    # (it is no storage destination) and keeps the selection.
    assert not _kills(MIRPlace(a.id, (MIRDeref(), p, MIRUnionPayload(1))), fact, slots, layouts)
    assert not _kills(MIRPlace(a.id, (MIRDeref(), n)), fact, slots, layouts)
    # Rebinding the holder retargets the fact's place.
    assert _kills(MIRPlace(a.id), fact, slots, layouts)
    # Under another holder: the same member, or storage that may hold it.
    assert _kills(MIRPlace(b.id, (MIRDeref(), p)), fact, slots, layouts)
    assert not _kills(MIRPlace(b.id, (MIRDeref(), n)), fact, slots, layouts)
    # The body's own storage is never a parameter's object.
    assert not _kills(MIRPlace(own_a.id), fact, slots, layouts)
    # Rebinding another holder writes no storage.
    assert not _kills(MIRPlace(b.id), fact, slots, layouts)
    # A root write of the body's own value -- a tuple (only ever initialized),
    # a generic record, a scalar -- writes storage no parameter reaches,
    # whatever its type may hold.
    tup = MIRSlot(MIRSlotId(BODY, 4), tuple_shape(TupleType((INT32, program.types["H"])),
                                                  (leaf_shape(INT32), owned_shape(program.types["H"]))),
                  MIRSlotKind.LOCAL)
    other = MIRSlot(MIRSlotId(BODY, 8), tuple_shape(TupleType((INT32, program.types["P"])),
                                                    (leaf_shape(INT32), owned_shape(program.types["P"]))),
                    MIRSlotKind.LOCAL)
    gen = MIRSlot(MIRSlotId(BODY, 5), owned_shape(program.fields["Shapes.g"]), MIRSlotKind.LOCAL)
    num = MIRSlot(MIRSlotId(BODY, 6), leaf_shape(INT32), MIRSlotKind.LOCAL)
    slots.update({s.id: s for s in (tup, gen, num, other)})
    initialize = MIRStorageWriteMode.INITIALIZE
    assert not _kills(MIRPlace(tup.id), fact, slots, layouts, initialize)
    assert not _kills(MIRPlace(other.id), fact, slots, layouts, initialize)
    assert not _kills(MIRPlace(gen.id), fact, slots, layouts)
    assert not _kills(MIRPlace(num.id), fact, slots, layouts)
    # A generic record member may hold it (a place MIR never builds: the
    # field is unmodeled, so the question is the type's alone).
    assert _may_hold(program.fields["Shapes.g"], p.id, layouts.fields)
    # Rebinding an iterator's cursor writes no storage.
    cursor = MIRSlot(MIRSlotId(BODY, 7), cursor_shape(program.fields["Shapes.g"]), MIRSlotKind.LOCAL)
    slots[cursor.id] = cursor
    assert not _kills(MIRPlace(cursor.id), fact, slots, layouts)
    # Two of the body's own objects are distinct storage, and a parameter's
    # field is never the body's own.
    assert not _kills(MIRPlace(own_b.id, (p,)), MIRPlace(own_a.id, (p,)), slots, layouts)
    assert not _kills(MIRPlace(b.id, (MIRDeref(), p)), MIRPlace(own_a.id, (p,)), slots, layouts)

    # Fail closed, for a write of the body's own storage that keeps the
    # selection with its fact and its referents: a storage write without
    # its fact (what it replaces is unknown), or with no referents known.
    state = _State(frozenset({(fact, frozenset({1}))}))
    own_write = MIRAssign(MIRPlace(own_b.id), MIRConstant(0))
    assert not _kill_field_facts(state, own_write, MIRPoint(None, 0), slots, layouts,
                                 _parameter_resolve(slots, layouts)).present
    own_write = replace(own_write, storage_write=MIRStorageWrite(MIRStorageWriteMode.IN_PLACE))
    for unknown in (frozenset(), None):
        assert not _kill_field_facts(state, own_write, MIRPoint(None, 0), slots, layouts,
                                     lambda point, place, unknown=unknown: unknown).present


def test_a_suspension_ends_every_field_selection_and_keeps_the_root_ones(program: _Program) -> None:
    holder = _holder(program, 0)
    value = MIRSlot(MIRSlotId(BODY, 1), leaf_shape(INT32), MIRSlotKind.LOCAL)
    flag = MIRSlotId(BODY, 2)
    slots = {holder.id: holder, value.id: value}
    layouts = _declared()
    field = MIRPlace(holder.id, (MIRDeref(), _member(program, "H.p")))
    # A root place's selection (an Optional local's, a cursor's) is the body's own.
    root = MIRPlace(MIRSlotId(BODY, 3))
    facts = frozenset({(field, frozenset({1})), (root, frozenset({0}))})
    state = _State(facts, {flag: (frozenset({(field, frozenset({0}))}), frozenset({(root, frozenset({1}))}))})
    # The caller runs at a suspension and may write any field it reaches.
    after = _kill_field_facts(state, MIRSuspend(value.id), MIRPoint(None, 0), slots, layouts,
                              _parameter_resolve(slots, layouts))
    assert after.present == frozenset({(root, frozenset({0}))})
    assert after.conditions == {flag: (EMPTY, frozenset({(root, frozenset({1}))}))}
    # A field fact a stored boolean alone holds (`absent = t.m is None` before the yield, `if absent`
    # after it): no field selection in `present` to find it by.
    stored = _State(frozenset({(root, frozenset({0}))}), {flag: (EMPTY, frozenset({(field, frozenset({0}))}))})
    after = _kill_field_facts(stored, MIRSuspend(value.id), MIRPoint(None, 0), slots, layouts,
                              _parameter_resolve(slots, layouts))
    assert after.present == stored.present
    assert after.conditions == {}


def test_a_whole_field_write_selects_what_it_writes(program: _Program) -> None:
    holder = _holder(program, 0)
    slots = {holder.id: holder}
    layouts = _declared()
    field = MIRPlace(holder.id, (MIRDeref(), _member(program, "H.p")))
    state = _State(frozenset({(field, frozenset({1}))}))
    resolve = _parameter_resolve(slots, layouts)

    def kill(at: _State, stmt: MIRAssign) -> _State:
        return _kill_field_facts(at, stmt, MIRPoint(None, 0), slots, layouts, resolve)
    emptied = _transfer(state, MIRAssign(field, MIRWrap(0)), set(), slots=slots, layouts=layouts, kill=kill)
    assert emptied.present == frozenset({(field, frozenset({0}))})
    scalar = MIRPlace(holder.id, (MIRDeref(), _member(program, "H.n")))
    kept = _transfer(state, MIRAssign(scalar, MIRConstant(1)), set(), slots=slots, layouts=layouts, kill=kill)
    assert kept.present == state.present


def test_may_hold_looks_through_aggregates(program: _Program) -> None:
    fields = program.definitions.fields
    member = _member(program, "H.p").id
    p, h = program.types["P"], program.types["H"]
    # Leaves and records that do not declare the member cannot hold it.
    assert not _may_hold(INT32, member, fields)
    assert not _may_hold(program.fields["V.s"], member, fields)
    assert not _may_hold(p, member, fields)
    # A tuple, an Optional and a union hold it only through an element.
    assert not _may_hold(TupleType((INT32, INT32)), member, fields)
    assert not _may_hold(TupleType((ReadonlyType(INT32), INT32)), member, fields)
    assert not _may_hold(OptionalType(p), member, fields)
    assert _may_hold(TupleType((INT32, h)), member, fields)
    assert _may_hold(OptionalType(h), member, fields)
    assert _may_hold(h, member, fields)
    # A record whose fields MIR does not model (a generic one) may.
    assert _may_hold(program.fields["Shapes.g"], member, fields)


def test_a_composed_payload_needs_a_movable_record(program: _Program) -> None:
    # The payload is built in a temporary and moved into the member.
    definitions = copy.copy(program.definitions)
    records = dict(definitions.records)
    p = program.types["P"]
    records[p] = replace(records[p], layout=replace(records[p].layout, movable=False))
    object.__setattr__(definitions, "records", MappingProxyType(records))
    built = lower_constructor(program.constructors["Built"], MIRBodyId("main", "Built.__init__"),
                              definitions=definitions)
    assert isinstance(built, MIRNotCovered) and built.reason == "optional field payload needs movable record"


# --- writes ---------------------------------------------------------------------------------

def test_a_payload_field_write_is_a_field_write_never_a_payload_replacement(program: _Program) -> None:
    # `h.p.x = n` under the presence proof `read` already holds: a store
    # into a field of the inline payload, a place like any field. Through
    # `read`'s own (undeclared, so mutable) holder it validates; through a
    # holder made readonly it is refused for the holder's access. The payload itself is never
    # replaced in place (`h.p[payload] = ...`): a field write replaces it.
    fn = program.verdicts["read"].function
    holder = next(s for s in fn.slots if s.name == "h")
    payload = MIRPlace(holder.id, (MIRDeref(), _member(program, "H.p"), MIRUnionPayload(1)))
    payload_x = MIRPlace(payload.root, (*payload.projections, _member(program, "P.x")))
    blocks = list(fn.blocks)
    index, block = next((i, b) for i, b in enumerate(blocks)
                        if any(isinstance(s, MIRAssign) and s.value == MIRRead(payload_x) for s in b.statements))
    read = next(s for s in block.statements if isinstance(s, MIRAssign) and s.value == MIRRead(payload_x))

    def storing(store: MIRAssign, readonly: bool) -> MIRFunction:
        blocks[index] = replace(block, statements=(*block.statements, store))
        written = replace(fn, blocks=tuple(blocks))
        return written if not readonly else bind_parameters(replace(written, slots=tuple(
            reslot(s, readonly=True) if s.id == holder.id else s for s in written.slots)))
    assert not holder.readonly
    validate_function(storing(MIRAssign(payload_x, MIRRead(read.target)), readonly=False))
    with pytest.raises(MIRValidationError, match="^store through readonly reference$"):
        validate_function(storing(MIRAssign(payload_x, MIRRead(read.target)), readonly=True))
    with pytest.raises(MIRValidationError, match="optional payload replacement is forbidden"):
        validate_function(storing(MIRAssign(payload, MIRCopy(payload)), readonly=False))


# --- copies of an Optional field ------------------------------------------------------------

def _copy(fn: MIRFunction) -> tuple[MIRPoint, MIRAssign]:
    return next((MIRPoint(b.id, i), s) for b in fn.blocks for i, s in enumerate(b.statements)
                if isinstance(s, MIRAssign) and isinstance(s.value, MIRCopy))


def test_an_inline_field_copied_into_a_pointer_optional_lends_its_payload(program: _Program) -> None:
    # `o = h.p`: the copy keeps the field's selection and lends its inline
    # payload where it lies (`optional_to_ptr`), copying no record.
    fn = program.verdicts["lend"].function
    point, copy = _copy(fn)
    h, o = (next(s for s in fn.slots if s.name == name) for name in ("h", "o"))
    field = MIRPlace(h.id, (MIRDeref(), _member(program, "H.p")))
    assert copy.value == MIRCopy(field) and copy.target == MIRPlace(o.id)
    slots = {s.id: s for s in fn.slots}
    assert o.shape.payload.is_pointer and place_shape(field, slots, fn.record_layouts).payload.is_storage
    dependencies = prepared(fn).dependencies
    after = dependencies.referents[MIRPoint(point.block, point.index + 1)]
    payload = MIRPlace(h.id, (_member(program, "H.p"), MIRUnionPayload(1)))
    assert after[MIRPlace(o.id, (MIRUnionPayload(1),))] == frozenset({MIRReferent(payload, True)})
    assert program.verdicts["lend"].conflicts == ()


def test_an_absent_field_selection_stays_absent_through_the_copy(program: _Program) -> None:
    # `h.p = None; o = h.p`: the copy selects what the field selects.
    fn = program.verdicts["lend_absent"].function
    point, _ = _copy(fn)
    o = next(s for s in fn.slots if s.name == "o")
    presence = prepared(fn).presence
    assert dict(presence.points[MIRPoint(point.block, point.index + 1)]).get(MIRPlace(o.id)) == frozenset({0})


def test_a_copy_from_a_readonly_holder_into_mutable_storage_validates(program: _Program) -> None:
    # `dst.p = copy(src.p)` through `readonly[H]`: storage takes a copy, so
    # no loan of the source's access reaches the target.
    verdict = program.verdicts["copy_ro"]
    fn = verdict.function
    _, copy = _copy(fn)
    src = next(s for s in fn.slots if s.name == "src")
    assert src.readonly and copy.value.source.root == src.id and copy.target.projections
    validate_function(fn)
    assert verdict.status in (MIRVerdictStatus.COVERED, MIRVerdictStatus.CERTIFIED)


def _with_copy(fn: MIRFunction, **changes: object) -> MIRFunction:
    """`fn` with its one copy's value changed (`replace` of the MIRCopy)."""
    point, copy = _copy(fn)
    blocks = tuple(replace(b, statements=tuple(replace(s, value=replace(s.value, **changes)) if i == point.index else s
                                               for i, s in enumerate(b.statements)))
                   if b.id == point.block else b for b in fn.blocks)
    return replace(fn, blocks=blocks)


def test_a_wrapper_copy_with_a_wrong_exit_fact_is_rejected(program: _Program) -> None:
    # `dst.p = copy(src.p)` of a loan-free `P` copies no buffer: never may-raise.
    fn = program.verdicts["copy_ro"].function
    assert _copy(fn)[1].value.may_raise is False
    with pytest.raises(MIRValidationError, match="^wrapper copy exit fact mismatch$"):
        validate_function(_with_copy(fn, may_raise=True))


def test_a_wrapper_copy_into_storage_needs_a_copyable_member(program: _Program) -> None:
    fn = program.verdicts["copy_ro"].function
    p = program.types["P"]
    forged = replace(fn, records=tuple(replace(r, copyable=False) if r.type == p else r for r in fn.records))
    with pytest.raises(MIRValidationError, match="^wrapper copy storage member mismatch$"):
        validate_function(forged)


def test_a_wrapper_copy_of_a_payload_with_a_buffer_may_raise(program: _Program) -> None:
    # `dst.p = copy(src.p)` with `S.name: str`: the payload's copy copies the
    # string's buffer, so the copy may raise; a cleared flag is rejected.
    verdict = program.verdicts["copy_s"]
    fn = verdict.function
    _, copy = _copy(fn)
    assert copy.value.may_raise is True and copy.target.projections
    validate_function(fn)
    with pytest.raises(MIRValidationError, match="^wrapper copy exit fact mismatch$"):
        validate_function(_with_copy(fn, may_raise=False))


def test_an_inline_payload_lent_from_a_readonly_holder_stays_readonly(program: _Program) -> None:
    # `o = h.p` with `h: readonly[H]`: the lent payload holder takes the
    # access of the place the payload lies in; a mutable `o` is rejected.
    fn = program.verdicts["lend_ro"].function
    h, o = (next(s for s in fn.slots if s.name == name) for name in ("h", "o"))
    assert h.readonly and o.shape.payload.is_pointer and o.shape.payload.readonly
    validate_function(fn)
    mutable = reslot(o, members=(None, replace(o.shape.payload, readonly=False)))
    forged = replace(fn, slots=tuple(mutable if s.id == o.id else s for s in fn.slots))
    with pytest.raises(MIRValidationError, match="^wrapper copy member type or access mismatch$"):
        validate_function(forged)
