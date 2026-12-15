"""Malformed graph tests pin typing and loop-sensitive definite assignment."""

from collections import Counter
from dataclasses import replace

import pytest

from ..typesys import BOOL, INT32
from .nodes import (
    MIRAssign, MIRBlock, MIRBlockId, MIRBodyId, MIRBranch, MIRCompare, MIRConstant, MIRGoto, MIRFunction, MIRNot,
    MIRRead, MIRReturn, MIRSlot, MIRSlotId, MIRSlotKind, MIRPlace,
)
from .value import MIRHolding, MIRValidationError
from .testutil import bind_parameters, leaf_shape, reslot
from .prepare import validate_function
from .validate import BlockWorklist, dataflow_order, reverse_postorder, successors

B = MIRBodyId("test", "f")
P, X, Y = (MIRSlotId(B, i) for i in range(3))
A, C, D, E = (MIRBlockId(B, i) for i in range(4))
SLOTS = (MIRSlot(P, leaf_shape(BOOL), MIRSlotKind.PARAMETER, "flag"),
         MIRSlot(X, leaf_shape(INT32), MIRSlotKind.LOCAL, "x"), MIRSlot(Y, leaf_shape(INT32), MIRSlotKind.TEMPORARY))
GOOD = bind_parameters(MIRFunction(B, INT32, SLOTS,
                   (MIRBlock(A, (MIRAssign(MIRPlace(X), MIRConstant(1)), MIRAssign(MIRPlace(Y), MIRRead(MIRPlace(X)))), MIRReturn(Y)),), A))


def invalid(fn: MIRFunction, message: str) -> None:
    with pytest.raises(MIRValidationError, match=message):
        validate_function(fn)


@pytest.mark.parametrize("change,message", [
    ({"slots": (*SLOTS, SLOTS[0])}, "duplicate slot"),
    ({"blocks": (*GOOD.blocks, GOOD.blocks[0])}, "duplicate block"),
    ({"entry": C}, "missing entry"),
    ({"slots": (reslot(SLOTS[0], holding=MIRHolding.POINTER), *SLOTS[1:])}, "slot invalid holding"),
    ({"slots": (replace(SLOTS[0], kind="local"), *SLOTS[1:])}, "slot kind"),
    ({"blocks": (MIRBlock(A, (), MIRGoto(C)),)}, "invalid block target"),
    ({"blocks": (MIRBlock(A, (), None),)}, "terminator"),
    ({"blocks": (MIRBlock(A, (), MIRReturn()),)}, "missing return value"),
    ({"blocks": (MIRBlock(A, (), MIRReturn(P)),)}, "return type mismatch"),
    ({"blocks": (MIRBlock(A, (), MIRReturn(Y)),)}, "definite assignment"),
    ({"blocks": (MIRBlock(A, (MIRAssign(MIRPlace(X), MIRConstant(True)),), MIRReturn(X)),)}, "constant type"),
    ({"blocks": (MIRBlock(A, (MIRAssign(MIRPlace(X), MIRConstant(2**31)),), MIRReturn(X)),)}, "constant type"),
    ({"blocks": (MIRBlock(A, (MIRAssign(MIRPlace(X), MIRRead(MIRPlace(P))),), MIRReturn(X)),)}, "read type"),
    ({"blocks": (MIRBlock(A, (MIRAssign(MIRPlace(X), MIRNot(P)),), MIRReturn(X)),)}, "not operand or result"),
    ({"blocks": (MIRBlock(A, (MIRAssign(MIRPlace(P), MIRCompare("+", P, P)),), MIRReturn(X)),)}, "comparison"),
    ({"blocks": (MIRBlock(A, (MIRAssign(MIRPlace(P), MIRRead(MIRPlace(MIRSlotId(B, 99)))),), MIRReturn(X)),)}, "undeclared"),
    ({"blocks": (MIRBlock(A, (MIRAssign(MIRPlace(MIRSlotId(B, 99)), MIRConstant(1)),), MIRReturn(X)),)}, "undeclared"),
    ({"blocks": (MIRBlock(A, (), MIRBranch(X, A, A)),)}, "branch condition"),
])
def test_malformed_graphs(change: dict[str, object], message: str) -> None:
    invalid(replace(GOOD, **change), message)


def test_merges_intersect_predecessor_assignments() -> None:
    blocks = (MIRBlock(A, (), MIRBranch(P, C, D)),
              MIRBlock(C, (MIRAssign(MIRPlace(X), MIRConstant(1)),), MIRGoto(E)),
              MIRBlock(D, (), MIRGoto(E)), MIRBlock(E, (), MIRReturn(X)))
    invalid(replace(GOOD, blocks=blocks), "definite assignment")
    fixed = (*blocks[:2], replace(blocks[2], statements=(MIRAssign(MIRPlace(X), MIRConstant(2)),)), blocks[3])
    validate_function(replace(GOOD, blocks=fixed))


def test_loop_backedge_cannot_initialize_first_iteration() -> None:
    blocks = (MIRBlock(A, (), MIRGoto(C)),
              MIRBlock(C, (MIRAssign(MIRPlace(Y), MIRRead(MIRPlace(X))), MIRAssign(MIRPlace(X), MIRConstant(1))), MIRBranch(P, C, D)),
              MIRBlock(D, (), MIRReturn(Y)))
    invalid(replace(GOOD, blocks=blocks), "definite assignment")
    validate_function(replace(GOOD, blocks=(replace(blocks[0], statements=(MIRAssign(MIRPlace(X), MIRConstant(0)),)),
                                           *blocks[1:])))


def test_entry_backedge_keeps_parameter_only_boundary() -> None:
    fn = replace(GOOD, blocks=(MIRBlock(A, (MIRAssign(MIRPlace(Y), MIRRead(MIRPlace(X))), MIRAssign(MIRPlace(X), MIRConstant(1))), MIRGoto(A)),))
    invalid(fn, "definite assignment")


def test_unreachable_predecessor_does_not_poison_definite_assignment() -> None:
    blocks = (MIRBlock(A, (MIRAssign(MIRPlace(X), MIRConstant(1)),), MIRGoto(C)),
              MIRBlock(C, (), MIRReturn(X)), MIRBlock(D, (), MIRGoto(C)))
    validate_function(replace(GOOD, blocks=blocks))


def test_foreign_body_ids_do_not_alias_same_index() -> None:
    foreign = MIRBodyId("other", "f")
    invalid(replace(GOOD, slots=(replace(SLOTS[0], id=MIRSlotId(foreign, 0)), *SLOTS[1:])), "foreign")
    invalid(replace(GOOD, blocks=(MIRBlock(MIRBlockId(foreign, 1), (), MIRReturn()), *GOOD.blocks)), "foreign")



def count_visits(monkeypatch: pytest.MonkeyPatch) -> list[Counter[MIRBlockId]]:
    """Each worklist's visits per block, over every analysis the validation runs."""
    worklists: list[Counter[MIRBlockId]] = []
    init, pop = BlockWorklist.__init__, BlockWorklist.pop

    def counting_init(self: BlockWorklist, *args: object, **kwargs: object) -> None:
        self.visits = Counter()
        worklists.append(self.visits)
        init(self, *args, **kwargs)

    def counting_pop(self: BlockWorklist) -> MIRBlockId:
        bid = pop(self)
        self.visits[bid] += 1
        return bid

    monkeypatch.setattr(BlockWorklist, "__init__", counting_init)
    monkeypatch.setattr(BlockWorklist, "pop", counting_pop)
    return worklists


def test_chain_defining_a_slot_per_block_settles_in_one_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    # Every block defines a new slot, so each block's state differs: a worklist
    # visiting a block before its predecessor settles revisits all that follow.
    n = 120
    ids = [MIRBlockId(B, i) for i in range(n)]
    slots = tuple(MIRSlot(MIRSlotId(B, 10 + i), leaf_shape(INT32), MIRSlotKind.LOCAL, f"v{i}") for i in range(n))
    blocks = tuple(MIRBlock(bid, (MIRAssign(MIRPlace(slot.id), MIRConstant(i)),),
                            MIRGoto(ids[i + 1]) if i + 1 < n else MIRReturn(slots[-1].id))
                   for i, (bid, slot) in enumerate(zip(ids, slots)))
    visits = count_visits(monkeypatch)
    validate_function(replace(GOOD, slots=(*SLOTS, *slots), blocks=blocks, entry=ids[0]))
    assert visits and all(max(counts.values()) == 1 for counts in visits)


def test_unequal_branch_arms_visit_each_join_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # A join reached first through a short arm is revisited after the long arm
    # unless the worklist waits for both: every later block is then revisited.
    diamonds = 40
    ids = iter(MIRBlockId(B, i) for i in range(10 * diamonds + 2))
    blocks: list[MIRBlock] = []
    head = next(ids)
    for _ in range(diamonds):
        arm = [next(ids) for _ in range(4)]
        short, join = next(ids), next(ids)
        blocks += [MIRBlock(head, (), MIRBranch(P, arm[0], short)),
                   *(MIRBlock(a, (), MIRGoto(b)) for a, b in zip(arm, arm[1:])),
                   MIRBlock(arm[-1], (MIRAssign(MIRPlace(X), MIRConstant(1)),), MIRGoto(join)),
                   MIRBlock(short, (MIRAssign(MIRPlace(X), MIRConstant(2)),), MIRGoto(join))]
        head = join
    blocks.append(MIRBlock(head, (), MIRReturn(X)))
    visits = count_visits(monkeypatch)
    validate_function(replace(GOOD, blocks=tuple(blocks), entry=blocks[0].id))
    assert visits and all(max(counts.values()) == 1 for counts in visits)


def test_reverse_postorder_puts_blocks_before_successors_except_back_edges() -> None:
    # entry -> loop head; head -> long arm (3 blocks) | short arm -> join; join -> head | exit;
    # emitted in an order that puts the join and the exit before the arms
    ids = [MIRBlockId(B, i) for i in range(8)]
    entry, head, join, exit_, long1, long2, long3, short = ids
    blocks = (MIRBlock(entry, (MIRAssign(MIRPlace(X), MIRConstant(0)),), MIRGoto(head)),
              MIRBlock(head, (), MIRBranch(P, long1, short)),
              MIRBlock(join, (), MIRBranch(P, head, exit_)),
              MIRBlock(exit_, (), MIRReturn(X)),
              MIRBlock(long1, (), MIRGoto(long2)), MIRBlock(long2, (), MIRGoto(long3)),
              MIRBlock(long3, (), MIRGoto(join)), MIRBlock(short, (), MIRGoto(join)),
              MIRBlock(MIRBlockId(B, 99), (), MIRGoto(join)))
    order = reverse_postorder(replace(GOOD, blocks=blocks, entry=entry))
    rank = {bid: i for i, bid in enumerate(order)}
    assert set(order) == set(ids)
    back_edges = {(join, head)}
    for block in blocks[:-1]:
        for target in successors(block.terminator):
            if (block.id, target) not in back_edges:
                assert rank[block.id] < rank[target]


def test_block_worklist_hands_out_the_earliest_queued_block_once() -> None:
    order = [MIRBlockId(B, i) for i in range(5)]
    work = BlockWorklist(order, (order[3],))
    work.push(order[1])
    work.push(order[3])
    work.push(order[4])
    popped = []
    while work:
        bid = work.pop()
        popped.append(bid)
        if bid == order[1]:
            work.push(order[2])
    assert popped == [order[1], order[2], order[3], order[4]]


def test_dataflow_order_settles_a_loop_before_the_blocks_after_it() -> None:
    # The head branches to the body first, so reverse postorder alone ranks
    # the exit path ahead of the body and would revisit it on every pass
    # round the loop.
    entry, head, body, exit1, exit2 = (MIRBlockId(B, i) for i in range(5))
    blocks = (MIRBlock(entry, (MIRAssign(MIRPlace(X), MIRConstant(0)),), MIRGoto(head)),
              MIRBlock(head, (), MIRBranch(P, body, exit1)),
              MIRBlock(body, (MIRAssign(MIRPlace(X), MIRConstant(1)),), MIRGoto(head)),
              MIRBlock(exit1, (), MIRGoto(exit2)), MIRBlock(exit2, (), MIRReturn(X)))
    fn = replace(GOOD, blocks=blocks, entry=entry)
    rpo = reverse_postorder(fn)
    assert rpo.index(exit1) < rpo.index(body)
    assert dataflow_order(fn) == [entry, head, body, exit1, exit2]


def test_dataflow_order_settles_an_inner_loop_before_the_rest_of_the_outer_body() -> None:
    # Ordering the outer loop's blocks by reverse postorder alone ranks the
    # block after the inner loop ahead of the inner body, so it would run on
    # every pass round the inner loop.
    entry, outer, inner, inner_body, after, done = (MIRBlockId(B, i) for i in range(6))
    blocks = (MIRBlock(entry, (MIRAssign(MIRPlace(X), MIRConstant(0)),), MIRGoto(outer)),
              MIRBlock(outer, (), MIRBranch(P, inner, done)),
              MIRBlock(inner, (), MIRBranch(P, inner_body, after)),
              MIRBlock(inner_body, (MIRAssign(MIRPlace(X), MIRConstant(1)),), MIRGoto(inner)),
              MIRBlock(after, (), MIRGoto(outer)), MIRBlock(done, (), MIRReturn(X)))
    fn = replace(GOOD, blocks=blocks, entry=entry)
    rpo = reverse_postorder(fn)
    assert rpo.index(after) < rpo.index(inner_body)
    assert dataflow_order(fn) == [entry, outer, inner, inner_body, after, done]


def test_blocks_after_a_loop_are_visited_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # The body assigns a slot the head did not have on entry, so the head's
    # state changes after the first pass round the loop; the exit chain must
    # wait for that instead of being walked once per pass.
    entry, head, body = (MIRBlockId(B, i) for i in range(3))
    exits = [MIRBlockId(B, 3 + i) for i in range(30)]
    blocks = (MIRBlock(entry, (MIRAssign(MIRPlace(X), MIRConstant(0)),), MIRGoto(head)),
              MIRBlock(head, (), MIRBranch(P, body, exits[0])),
              MIRBlock(body, (MIRAssign(MIRPlace(Y), MIRConstant(1)),), MIRGoto(head)),
              *(MIRBlock(a, (), MIRGoto(b)) for a, b in zip(exits, exits[1:])),
              MIRBlock(exits[-1], (), MIRReturn(X)))
    visits = count_visits(monkeypatch)
    validate_function(replace(GOOD, blocks=blocks, entry=entry))
    assert visits and all(counts[bid] == 1 for counts in visits for bid in exits)
