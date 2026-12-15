"""The placement table's invariants (`tpyc.placement`)."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from tpyc.identity_map import IdentityMap
from tpyc.parse import nodes as N
from tpyc.placement import (EMPTY_PLACEMENT, PlacementSealedError,
                            PlacementTable)
from tpyc.thir.lower.context import _Prescan
from tpyc.typesys import INT32, STR


def test_records_on_one_statement_extend_its_one_dict() -> None:
    table = PlacementTable()
    stmt = N.TpyPassStmt()
    first = table.record(stmt, {"z": INT32})
    second = table.record(stmt, {"a": STR})
    assert second is first
    assert table.ahead_of(stmt) is first
    # In the order recorded, never re-sorted.
    assert list(table.ahead_of(stmt)) == ["z", "a"]
    assert table.front_maps == [first]


def test_an_incremental_update_reaches_the_table() -> None:
    table = PlacementTable()
    stmt = N.TpyPassStmt()
    table.record(stmt, {"x": None})["x"] = INT32
    assert table.ahead_of(stmt)["x"] is INT32


def test_inner_and_outer_records_each_keep_their_dict() -> None:
    table = PlacementTable()
    inner, outer = N.TpyPassStmt(), N.TpyPassStmt()
    inner_map = table.record(inner, {"i": INT32})
    outer_map = table.record(outer, {"i": INT32})
    assert inner_map is not outer_map
    assert table.ahead_of(inner) is inner_map
    assert table.ahead_of(outer) is outer_map
    assert table.sites_of("i") == [inner, outer]
    assert table.front_maps == [inner_map, outer_map]


def test_a_repeated_record_adds_no_second_site() -> None:
    table = PlacementTable()
    stmt = N.TpyPassStmt()
    table.record(stmt, {"x": INT32})
    table.record(stmt, {"x": INT32})
    assert table.sites_of("x") == [stmt]


def test_per_arm_records_place_nothing_in_front() -> None:
    table = PlacementTable()
    stmt = N.TpyPassStmt()
    arms = table.record(stmt, {"x": INT32}, per_arm=True)
    assert table.arm_decls(stmt) is arms
    assert not table.ahead_of(stmt)
    assert table.sites_of("x") == ()
    assert dict(table.front_names()) == {}
    # resolve_all settles the per-arm dict too.
    assert table.front_maps == [arms]


def test_misses_answer_empty() -> None:
    table = PlacementTable()
    stmt = N.TpyPassStmt()
    assert dict(table.ahead_of(stmt)) == {}
    assert dict(table.arm_decls(stmt)) == {}
    assert table.sites_of("x") == ()


def test_entry_backing() -> None:
    table = PlacementTable()
    table.back_at_entry("x")
    assert table.entry_backed_names() == {"x"}
    assert table.backs_at_entry("x") and not table.backs_at_entry("y")
    # A reader holds a snapshot, never the live set.
    assert isinstance(table.entry_backed_names(), frozenset)


def test_the_sealed_table_rejects_writes() -> None:
    table = PlacementTable()
    stmt = N.TpyPassStmt()
    table.record(stmt, {"x": INT32})
    table.seal()
    with pytest.raises(PlacementSealedError):
        table.record(stmt, {"y": INT32})
    with pytest.raises(PlacementSealedError):
        table.back_at_entry("y")
    assert EMPTY_PLACEMENT.sealed


def test_a_deep_copy_keeps_statement_keys_by_identity() -> None:
    table = PlacementTable()
    stmt = N.TpyPassStmt()
    table.record(stmt, {"x": INT32})
    copied = deepcopy(table, {id(stmt): stmt})
    assert stmt in copied.ahead
    assert copied.sites_of("x")[0] is stmt


def _rejected_trial(table: PlacementTable, during: object,
                    before: object) -> PlacementTable:
    """Snapshot `table`, record inside the trial (on a new statement, the
    existing name `x` on it too, on `before` again, a new entry backing),
    then answer the restored state: the snapshot, as
    `restore_function_state` reinstalls it."""
    snap = deepcopy(table, {id(before): before, id(during): during})
    table.record(during, {"z": INT32})
    table.record(during, {"x": INT32})
    table.record(during, {"q": INT32}, per_arm=True)
    table.record(before, {"w": INT32})
    table.back_at_entry("v")
    return snap


def _trial_fixture() -> tuple[PlacementTable, N.TpyStmt, N.TpyStmt,
                              dict, dict]:
    table = PlacementTable()
    before, during = N.TpyPassStmt(), N.TpyPassStmt()
    kept = table.record(before, {"x": INT32})
    kept_arms = table.record(before, {"y": INT32}, per_arm=True)
    table.back_at_entry("x")
    return table, before, during, kept, kept_arms


# One test per field, each its snapshot rule (the `PlacementTable`
# docstring).

def test_snapshot_shares_ahead() -> None:
    # A statement's one dict is never rolled back.
    table, before, during, kept, _ = _trial_fixture()
    snap = _rejected_trial(table, during, before)
    assert snap.ahead is table.ahead
    assert snap.ahead_of(during) == {"z": INT32, "x": INT32}
    assert snap.ahead_of(before) is kept
    assert dict(kept) == {"x": INT32, "w": INT32}


def test_snapshot_shares_arms() -> None:
    # The per-arm dicts follow the same rule.
    table, before, during, _, kept_arms = _trial_fixture()
    snap = _rejected_trial(table, during, before)
    assert snap.arms is table.arms
    assert snap.arm_decls(during) == {"q": INT32}
    assert snap.arm_decls(before) is kept_arms


def test_snapshot_copies_front_sites_deeply() -> None:
    # A trial's site of an existing name must not reach the restored
    # state; the statements are the parse tree's, kept by identity.
    table, before, during, _, _ = _trial_fixture()
    snap = _rejected_trial(table, during, before)
    assert snap.front_sites is not table.front_sites
    assert snap.sites_of("x") == [before]
    assert snap.sites_of("x")[0] is before
    assert snap.sites_of("z") == () and snap.sites_of("w") == ()
    assert set(snap.front_names()) == {"x"}


def test_snapshot_copies_front_maps_shallowly() -> None:
    # Each dict is kept as itself: resolve_all settles the dicts registered
    # before the trial (the ones lowering reads) and none the trial
    # registered.
    table, before, during, kept, kept_arms = _trial_fixture()
    snap = _rejected_trial(table, during, before)
    assert snap.front_maps is not table.front_maps
    assert len(snap.front_maps) == 2
    assert snap.front_maps[0] is kept and snap.front_maps[1] is kept_arms
    assert all(m is not snap.ahead_of(during) for m in snap.front_maps)
    assert all(m is not snap.arm_decls(during) for m in snap.front_maps)


def test_snapshot_copies_entry_backing_deeply() -> None:
    # A trial's entry backing must not reach the restored state.
    table, before, during, _, _ = _trial_fixture()
    snap = _rejected_trial(table, during, before)
    assert snap.entry_backed is not table.entry_backed
    assert snap.entry_backed_names() == {"x"}
    assert snap.backs_at_entry("x") and not snap.backs_at_entry("v")


def test_a_miss_on_an_analyzed_body_raises() -> None:
    func = N.TpyFunction("f", [], None, [])
    analyzer = SimpleNamespace(function_placements=IdentityMap())
    with pytest.raises(KeyError):
        _Prescan(func, analyzer)
