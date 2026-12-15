"""The statements that begin a region slot's storage anew, what the
validator refuses twice in one activation, and what a summary slot's
writes keep: a slot a holder still reaches an older activation of when it
begins again joins every write with what its object held before."""

from dataclasses import replace

import pytest

from ..thir.testutil import _compile, _entry
from ..typesys import STRVIEW
from .collect import enumerate_bodies
from .dependencies import MIRDependencies, MIRUnseededLoan, _write_entries
from .liveness import MIRPoint
from .nodes import (
    MIRAssign, MIRBlock, MIRBodyId, MIRBorrow, MIRCall, MIRConstruct, MIRFunction, MIRMove, MIRPlace, MIRSlot, MIRSlotId,
    MIRStorageDuration, MIRStorageInit, MIRStorageWrite, MIRStorageWriteMode, MIRWrap,
)
from .prepare import validate_function
from .reach import MIRReferent, initializes_region_storage
from .scope_lifetime import inspect_scope_lifetimes
from .test_cyclic_record_storage import fresh_source
from .test_retention import BUILT, LOOP, SITE
from .test_scope_inspection import scoped_loop
from .testutil import hand_record, prepared
from .value import MIRField, MIRFieldId, MIRValidationError


def _site_build() -> tuple[MIRFunction, MIRBlock, MIRAssign]:
    fn, _ = scoped_loop("record")
    block = next(b for b in fn.blocks if b.id == LOOP)
    build = block.statements[0]
    assert isinstance(build, MIRAssign) and build.target == MIRPlace(SITE)
    return fn, block, build


@pytest.mark.parametrize("form, named", [
    ("initialize", True), ("construct", True), ("in_place", False), ("fact_less", False), ("body_duration", False),
])
def test_a_region_root_begun_anew_names_its_slot(form: str, named: bool) -> None:
    fn, _, build = _site_build()
    slots = {s.id: s for s in fn.slots}
    stmt = {
        "initialize": build,
        "construct": MIRStorageInit(MIRPlace(SITE), None, None),
        "in_place": replace(build, storage_write=MIRStorageWrite(MIRStorageWriteMode.IN_PLACE)),
        "fact_less": replace(build, storage_write=None),
        "body_duration": build,
    }[form]
    if form == "body_duration":
        slots[SITE] = replace(slots[SITE], storage_duration=MIRStorageDuration.BODY)
    assert initializes_region_storage(stmt, slots) == (SITE if named else None)


def test_the_validator_refuses_a_second_named_initialization_in_one_activation() -> None:
    # The two readings are one set: what the trigger names, the validator refuses twice per activation.
    fn, block, build = _site_build()
    assert initializes_region_storage(build, {s.id: s for s in fn.slots}) == SITE
    twice = replace(block, statements=(build, *block.statements))
    with pytest.raises(MIRValidationError, match="repeated initialization within region activation"):
        validate_function(replace(fn, blocks=tuple(twice if b.id == LOOP else b for b in fn.blocks)))


def test_a_consumed_region_slot_stays_begun_in_its_activation() -> None:
    # Built, moved out, built again in one activation: two records of one
    # activation, which one abstract object cannot tell apart.
    fn, build = fresh_source(scoped_loop("record")[0])
    block = fn.blocks[1]
    move = replace(block.statements[0], value=MIRMove(BUILT))
    once = replace(block, statements=(build, move, *block.statements[1:]))
    validate_function(replace(fn, blocks=(fn.blocks[0], once, *fn.blocks[2:])))
    again = replace(block, statements=(build, move, build, *block.statements[1:]))
    with pytest.raises(MIRValidationError, match="repeated initialization within region activation"):
        validate_function(replace(fn, blocks=(fn.blocks[0], again, *fn.blocks[2:])))


# Loops whose record storage is begun each pass: the owned sum (`t`, a
# branch-site Optional) and the owned tuple (`t`) are region storage only
# once the test moves them there, since sema hoists one a holder outside the
# loop reaches; `alias` is the holder the tests rebind to `keep`, which
# outlives the loop and is read after the next pass begins the storage.
SOURCE = '''\
from tpy import StrView, int32

class Vw:
    s: StrView
    n: int32
    def __init__(self, s: str, n: int32) -> None:
        self.s = s
        self.n = n

class Inner:
    s: StrView
    def __init__(self, x: str) -> None:
        self.s = x

class Outer:
    inner: Inner
    def __init__(self, x: str) -> None:
        self.inner = Inner(x)

def ident_o(o: Outer) -> Outer:
    return o

def owned_sum(k: int32, a: str, b: str, flag: bool) -> int32:
    total = 0
    i = 0
    base = Vw(b, 0)
    keep = base
    while i < k:
        if flag:
            t = Vw(a, i)
        else:
            t = Vw(a, i)
        total += len(keep.s)
        keep.s = b
        alias = t
        total += len(alias.s)
        i += 1
    return total

def owned_tuple(k: int32, a: str, b: str) -> int32:
    total = 0
    i = 0
    base = Vw(b, 0)
    keep = base
    while i < k:
        t = (Vw(a, i), 2)
        total += len(keep.s)
        keep.s = b
        alias = t[0]
        total += len(alias.s)
        i += 1
    return total

def filled(a: Outer, x: str, c: bool) -> None:
    buf = x + "!"
    h = a
    h2 = a
    while c:
        h2 = h
        h = ident_o(Outer(x))
        h.inner = Inner(buf)
        print(len(h2.inner.s))
'''


@pytest.fixture(scope="module")
def compiled() -> tuple[object, dict[str, MIRFunction]]:
    compiler, modules = _compile(SOURCE)
    entry = _entry(modules)
    ctx = compiler.collect_thir(entry, tolerate_reject=True)
    with compiler.mir_analysis([(entry, ctx)]) as program:
        bodies = {v.name: v.function for v in enumerate_bodies(entry.ast, entry.analyzer, ctx, entry.name,
                                                                program.definitions, compiler.thir_reject_by_node,
                                                                program.workspace)}
    return compiler, bodies


def _slot(fn: MIRFunction, name: str) -> MIRSlot:
    return next(s for s in fn.slots if s.name == name)


def _rebound(fn: MIRFunction, rebind: bool) -> MIRFunction:
    """`fn` with `alias` bound and read through `keep`, the holder that
    outlives the loop (`rebind`)."""
    if not rebind:
        return fn
    alias, keep = _slot(fn, "alias").id, _slot(fn, "keep").id

    def moved(stmt: object) -> object:
        if isinstance(stmt, MIRAssign) and stmt.target == MIRPlace(alias):
            return replace(stmt, target=MIRPlace(keep))
        if isinstance(stmt, MIRAssign) and isinstance(stmt.value, MIRBorrow) and stmt.value.source.root == alias:
            return replace(stmt, value=replace(stmt.value, source=replace(stmt.value.source, root=keep)))
        return stmt
    return replace(fn, blocks=tuple(replace(b, statements=tuple(map(moved, b.statements))) for b in fn.blocks))


def _region_sum(fn: MIRFunction) -> tuple[MIRFunction, MIRSlotId]:
    """`owned_sum` with its first branch site's sum as storage of the loop
    pass, begun empty at the pass's first block."""
    site = next(s for s in fn.slots if s.shape.owned_sum)
    entry = next(b for b in fn.blocks if b.id == fn.entry)
    init = next(s for s in entry.statements if isinstance(s, MIRStorageInit) and s.target.root == site.id)
    fill = next(b for b in fn.blocks if any(isinstance(s, MIRAssign) and isinstance(s.value, MIRWrap)
                                            and s.target.root == site.id for s in b.statements))
    parents = {r.id: r.parent for r in fn.regions}
    region = fill.region
    while parents[region] != entry.region:
        region = parents[region]
    first = next(r.entry for r in fn.regions if r.id == region)
    blocks = tuple(replace(b, statements=tuple(s for s in b.statements if s is not init)) if b.id == entry.id else
                   replace(b, statements=(init, *b.statements)) if b.id == first else b for b in fn.blocks)
    slots = tuple(replace(s, storage_duration=region, residence=region) if s.id == site.id else s
                  for s in fn.slots)
    return replace(fn, slots=slots, blocks=blocks), site.id


def _dependencies(fn: MIRFunction) -> MIRDependencies:
    validate_function(fn)
    prep = prepared(fn)
    assert isinstance(prep.dependencies, MIRDependencies), prep.dependencies
    return prep.dependencies


def _held(fn: MIRFunction, deps: MIRDependencies, point: MIRPoint, root: MIRSlotId) -> dict[str, set[str]]:
    """What each stored-loan entry of `root`'s object holds at `point`, by
    the names of the slots its loans view."""
    names = {s.id: s.name for s in fn.slots}
    return {str(key): {names[ref.place.root] for ref in refs}
            for key, refs in deps.referents[point].items() if key.root == root}


def _point_of(fn: MIRFunction, match) -> MIRPoint:
    return next(MIRPoint(b.id, i) for b in fn.blocks for i, s in enumerate(b.statements) if match(s))


@pytest.mark.parametrize("rebind", [False, True])
def test_a_storage_init_drops_the_older_entries_unless_the_slot_is_a_summary_slot(
        compiled: tuple[object, dict[str, MIRFunction]], rebind: bool) -> None:
    # The region exit keeps the older record's entries for the holders that
    # outlive it; a new activation's record begins empty, unless a holder
    # still reaches the older one (`keep`), which then keeps them.
    fn, site = _region_sum(compiled[1]["owned_sum"])
    fn = _rebound(fn, rebind)
    deps = _dependencies(fn)
    assert deps.summary_slots == (frozenset({site}) if rebind else frozenset())
    begin = _point_of(fn, lambda s: isinstance(s, MIRStorageInit) and s.target.root == site)
    before = _held(fn, deps, begin, site)
    assert list(before.values()) == [{"a", "b"} if rebind else {"a"}]
    after = _held(fn, deps, MIRPoint(begin.block, begin.index + 1), site)
    assert after == (before if rebind else {})
    if rebind:
        conflicts = inspect_scope_lifetimes(prepared(fn)).conflicts
        assert any(c.ended.root == site and c.holder.root == _slot(fn, "keep").id for c in conflicts)


def test_the_validator_refuses_a_second_storage_begin_in_one_activation(
        compiled: tuple[object, dict[str, MIRFunction]]) -> None:
    # The CONSTRUCT reading of the trigger: a sum begun twice in one pass.
    fn, site = _region_sum(compiled[1]["owned_sum"])
    validate_function(fn)
    begin = _point_of(fn, lambda s: isinstance(s, MIRStorageInit) and s.target.root == site)
    block = next(b for b in fn.blocks if b.id == begin.block)
    init = block.statements[begin.index]
    assert initializes_region_storage(init, {s.id: s for s in fn.slots}) == site
    twice = replace(block, statements=(init, *block.statements))
    with pytest.raises(MIRValidationError, match="repeated payload initialization"):
        validate_function(replace(fn, blocks=tuple(twice if b.id == block.id else b for b in fn.blocks)))


@pytest.mark.parametrize("rebind", [False, True])
def test_a_summary_sums_reset_keeps_the_older_records_loans(
        compiled: tuple[object, dict[str, MIRFunction]], rebind: bool) -> None:
    # A whole write emptying the sum ends the payload's entries of a plain
    # slot; a summary slot's object stands for the older records too.
    fn, site = _region_sum(compiled[1]["owned_sum"])
    fn = _rebound(fn, rebind)
    fill = _point_of(fn, lambda s: isinstance(s, MIRAssign) and s.target == MIRPlace(site)
                     and isinstance(s.value, MIRWrap))
    block = next(b for b in fn.blocks if b.id == fill.block)
    reset = replace(block.statements[fill.index], value=MIRWrap(0))
    statements = (*block.statements[:fill.index], reset, *block.statements[fill.index:])
    fn = replace(fn, blocks=tuple(replace(b, statements=statements) if b.id == block.id else b for b in fn.blocks))
    deps = _dependencies(fn)
    after_reset = _held(fn, deps, MIRPoint(fill.block, fill.index + 1), site)
    # Older records' loans: `a` from their fills, `b` from `keep.s = b`.
    assert list(after_reset.values()) == ([{"a", "b"}] if rebind else [])
    assert bool(deps.overwritten.get(MIRPoint(fill.block, fill.index))) is not rebind


@pytest.mark.parametrize("rebind", [False, True])
def test_a_summary_tuples_construction_joins_the_older_records_loans(
        compiled: tuple[object, dict[str, MIRFunction]], rebind: bool) -> None:
    fn = _rebound(compiled[1]["owned_tuple"], rebind)
    t = _slot(fn, "t").id
    deps = _dependencies(fn)
    assert deps.summary_slots == (frozenset({t}) if rebind else frozenset())
    build = _point_of(fn, lambda s: isinstance(s, MIRAssign) and s.target == MIRPlace(t)
                      and isinstance(s.value, MIRConstruct))
    after = _held(fn, deps, MIRPoint(build.block, build.index + 1), t)
    # The new record views `a`; an older one `b`, stored through `keep`.
    assert list(after.values()) == [{"a", "b"} if rebind else {"a"}]
    assert bool(deps.overwritten.get(build)) is not rebind


def test_a_record_written_through_a_summary_slots_holder_joins(
        compiled: tuple[object, dict[str, MIRFunction]]) -> None:
    # `h` reaches only the newest record, yet `h.inner = Inner(buf)` keeps
    # the `x` the new record stores beside the `buf` an older one does.
    fn = compiled[1]["filled"]
    temp = next(s.id for s in fn.slots if s.shape.is_storage and s.name is None)
    deps = _dependencies(fn)
    assert deps.summary_slots == frozenset({temp})
    fill = _point_of(fn, lambda s: isinstance(s, MIRAssign) and s.target.projections
                     and isinstance(s.value, MIRCall))
    assert list(_held(fn, deps, MIRPoint(fill.block, fill.index + 1), temp).values()) == [{"x", "buf"}]
    assert not deps.overwritten.get(fill)


def test_a_summary_slots_first_write_fills_its_absent_entry() -> None:
    # A write that may land on a summary slot's object or an ordinary one:
    # the summary entry no write filled yet takes the new loan (its older
    # records held nothing there), the ordinary entry joins, and neither is
    # replaced.
    body = MIRBodyId("summary_slots", "first_write")
    summary, plain, newest, prior = (MIRSlotId(body, i) for i in range(4))
    view = MIRField(MIRFieldId(hand_record("Tok", "summary_slots.Tok", s=STRVIEW), "s"), STRVIEW)
    summary_entry, plain_entry = (MIRPlace(slot, (view,)) for slot in (summary, plain))
    old = frozenset({MIRReferent(MIRPlace(prior))})
    new = frozenset({MIRReferent(MIRPlace(newest))})
    state = {plain_entry: old}
    objects = frozenset({MIRReferent(MIRPlace(summary)), MIRReferent(MIRPlace(plain))})
    replaced = _write_entries(objects, {(view,): new}, state, frozenset({summary_entry, plain_entry}),
                              "missing stored loan", frozenset({summary}))
    assert state == {summary_entry: new, plain_entry: old | new}
    assert replaced == frozenset()


def test_a_mixed_write_on_seeded_entries_joins_each() -> None:
    # A write that may land on either object replaces neither: once both
    # entries hold loans, each keeps its own and takes the new one.
    body = MIRBodyId("summary_slots", "seeded_mixed")
    summary, plain, newest, prior_summary, prior_plain = (MIRSlotId(body, i) for i in range(5))
    view = MIRField(MIRFieldId(hand_record("Tok", "summary_slots.Tok", s=STRVIEW), "s"), STRVIEW)
    summary_entry, plain_entry = (MIRPlace(slot, (view,)) for slot in (summary, plain))
    old_summary = frozenset({MIRReferent(MIRPlace(prior_summary))})
    old_plain = frozenset({MIRReferent(MIRPlace(prior_plain))})
    new = frozenset({MIRReferent(MIRPlace(newest))})
    state = {summary_entry: old_summary, plain_entry: old_plain}
    objects = frozenset({MIRReferent(MIRPlace(summary)), MIRReferent(MIRPlace(plain))})
    replaced = _write_entries(objects, {(view,): new}, state, frozenset({summary_entry, plain_entry}),
                              "missing stored loan", frozenset({summary}))
    assert state == {summary_entry: old_summary | new, plain_entry: old_plain | new}
    assert replaced == frozenset()


def _mixed_write(state_of: str, tracked: str) -> None:
    """The write of `test_a_summary_slots_first_write_fills_its_absent_entry`
    on a settled state holding only the `state_of` entry, with only the
    entries named in `tracked` in the layouts' stored loans. The summary
    slot is slot 0, the ordinary one slot 1."""
    body = MIRBodyId("summary_slots", "mixed_write")
    summary, plain, newest, prior = (MIRSlotId(body, i) for i in range(4))
    view = MIRField(MIRFieldId(hand_record("Tok", "summary_slots.Tok", s=STRVIEW), "s"), STRVIEW)
    entries = {"summary": MIRPlace(summary, (view,)), "plain": MIRPlace(plain, (view,))}
    state = {entries[state_of]: frozenset({MIRReferent(MIRPlace(prior))})}
    objects = frozenset({MIRReferent(MIRPlace(summary)), MIRReferent(MIRPlace(plain))})
    _write_entries(objects, {(view,): frozenset({MIRReferent(MIRPlace(newest))})}, state,
                   frozenset(entries[name] for name in tracked.split()), "missing stored loan",
                   frozenset({summary}))


def test_a_summary_slots_untracked_absent_entry_still_refuses() -> None:
    # The first-write exception covers only an entry the layouts track: one
    # they do not is never filled, so the settled write refuses it.
    with pytest.raises(MIRUnseededLoan, match="missing stored loan") as refused:
        _mixed_write("plain", "plain")
    assert refused.value.key is not None and refused.value.key.root.index == 0


def test_a_mixed_write_refuses_the_ordinary_objects_absent_entry() -> None:
    # The summary slot's object takes the first-write exception; the
    # ordinary object beside it joins, which needs its entry's loans.
    with pytest.raises(MIRUnseededLoan, match="missing stored loan") as refused:
        _mixed_write("summary", "summary plain")
    assert refused.value.key is not None and refused.value.key.root.index == 1
