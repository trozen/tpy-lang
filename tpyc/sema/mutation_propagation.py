"""
Phase 2 of parameter mutation inference (8a).

After sema collects local mutation facts (direct_mutated_params, call_edges)
per function, this pass builds an intra-module call graph and propagates
mutation facts transitively through it. The per-call records it folds are
built in Phase 1 (`call_writes`).
"""

from __future__ import annotations
from typing import Iterable, Mapping

from ..identity_map import IdentitySet
from ..parse.nodes import LambdaParamSite
from ..typesys import (
    CallArgWrites, FunctionInfo, MutationCallEdge, CONST_PARAMS_METHODS,
    view_is_inherently_const, ReturnPassing, contains_type_kind_param,
    unwrap_readonly, declares_no_writes,
)
from ..type_def_registry import is_borrowing_view_type
from ..value_category import param_written
# `tpyc/thir/lower/expressions.py`, a frozen file, imports it from here
# (TODO.md "Drop the structural_protocol_slot re-export").
from .call_writes import structural_protocol_slot  # noqa: F401

# Methods never recorded receiver-unwritten, whatever their body does.
_NEVER_INFER_CONST = frozenset({"__init__", "__del__"}) | CONST_PARAMS_METHODS


def propagate_mutation_facts(functions: list[FunctionInfo]) -> None:
    """Propagate mutation facts through the intra-module call graph.

    For each function with Phase 1 facts (direct_mutated_params + call_edges),
    compute the final mutated_params by unioning direct mutations with
    transitive mutations from callees.

    Functions without Phase 1 facts (builtins, imports with already-resolved
    mutated_params) are treated as ground truth and not modified.
    """
    # Separate module-local functions (have Phase 1 facts) from external
    local_fis: list[FunctionInfo] = [
        fi for fi in functions if fi.direct_mutated_params is not None
    ]
    if not local_fis:
        return

    # Build identity set for fast membership check
    local_set = set(id(fi) for fi in local_fis)

    # Topological sort via Kahn's algorithm.
    # Adjacency: fi -> callees (from call_edges).
    # We want to process callees before callers, so edges go caller -> callee.
    in_degree: dict[int, int] = {id(fi): 0 for fi in local_fis}
    # callee_id -> list of callers
    reverse_adj: dict[int, list[FunctionInfo]] = {id(fi): [] for fi in local_fis}

    for fi in local_fis:
        seen_callees: set[int] = set()
        for edge in (fi.call_edges or []):
            # A twin's member is read like a callee: its facts decide what
            # the call writes.
            for dep in _edge_dependencies(edge):
                cid = id(dep)
                if cid in local_set and cid not in seen_callees:
                    seen_callees.add(cid)
                    in_degree[id(fi)] += 1
                    reverse_adj[cid].append(fi)

    # Start with leaf functions (no local callees)
    queue: list[FunctionInfo] = [fi for fi in local_fis if in_degree[id(fi)] == 0]
    order: list[FunctionInfo] = []

    while queue:
        fi = queue.pop()
        order.append(fi)
        for caller in reverse_adj.get(id(fi), []):
            in_degree[id(caller)] -= 1
            if in_degree[id(caller)] == 0:
                queue.append(caller)

    # Functions not in topo order are involved in cycles (or are acyclic
    # callers whose callees are in cycles -- their in-degree never reached
    # zero). Fixed-point iteration handles both cases correctly.
    ordered_set = set(id(fi) for fi in order)
    cycle_fis = [fi for fi in local_fis if id(fi) not in ordered_set]

    # Process ordered (acyclic) functions
    for fi in order:
        _resolve_single(fi)

    # Process cycle functions with fixed-point iteration
    if cycle_fis:
        _resolve_cycle(cycle_fis)

    # Clear call_edges -- no longer needed after propagation, and leaving
    # them on exported FunctionInfo would cause unnecessary deferrals in
    # cross-module callers.
    for fi in local_fis:
        fi.call_edges = None


def _edge_dependencies(edge: MutationCallEdge) -> list[FunctionInfo]:
    """The functions whose facts fold `edge`: its callee and the members
    of its arguments' twins."""
    twins = edge.writes.twin_members if edge.writes is not None else {}
    return [edge.callee_fi,
            *(m for slot in edge.param_map
              for m in twins.get(slot) or ())]


class _Facts:
    """One function's mutation facts folded over its direct marks and its
    call edges: the four lattices (`mutated`, `direct` -- the part written
    other than through a structural protocol --, `structural`, `elem`) and
    the self flag, each monotone in the callees' facts."""
    __slots__ = ("mutated", "direct", "structural", "elem", "self_mutated")

    def __init__(self, fi: FunctionInfo | None, *,
                 from_resolved: bool = False):
        # A cycle's fixed point refolds from the CURRENT estimate; a single
        # function (and a fresh cycle iteration) starts from the direct marks;
        # no function starts from nothing (`edges_written_slots`).
        if fi is None:
            self.mutated, self.direct = set(), set()
            self.structural, self.elem = set(), set()
            self.self_mutated = False
            return
        if from_resolved:
            self.mutated = set(fi.mutated_params or frozenset())
            self.direct = self.mutated - fi.protocol_only_mutated_params
            self.structural = set(fi.structural_mutated_params or frozenset())
            self.elem = set(fi.elem_mutated_params or frozenset())
        else:
            self.mutated = set(fi.direct_mutated_params or frozenset())
            self.direct = (self.mutated
                           - fi.direct_protocol_only_mutated_params)
            self.structural = set(fi.direct_structural_mutated_params or frozenset())
            self.elem = set(fi.direct_elem_mutated_params or frozenset())
        self.self_mutated = bool(fi.direct_self_mutated)

    def fold_edge(self, edge: MutationCallEdge) -> None:
        callee = edge.callee_fi
        callee_mp = callee.mutated_params
        callee_smp = callee.structural_mutated_params
        for callee_idx, caller_idx in edge.param_map.items():
            writes, elem = slot_writes(edge, callee_idx)
            if writes:
                self.mutated.add(caller_idx)
                if not _protocol_only_write(edge, callee_idx):
                    self.direct.add(caller_idx)
            if elem:
                self.elem.add(caller_idx)
        if edge.receiver_idx is not None:
            writes, elem = slot_writes(edge, -1)
            if writes:
                self.mutated.add(edge.receiver_idx)
                if not _protocol_only_write(edge, -1):
                    self.direct.add(edge.receiver_idx)
            if elem:
                self.elem.add(edge.receiver_idx)
        # Structural mutation propagation: more specific than mutated_params.
        # -1 in a callee's structural set is its own receiver.
        if callee_smp is not None:
            for callee_idx, caller_idx in edge.param_map.items():
                if callee_idx in callee_smp and callee_idx not in edge.lent:
                    self.structural.add(caller_idx)
            if edge.receiver_idx is not None and -1 in callee_smp:
                self.structural.add(edge.receiver_idx)
        elif callee_mp is None:
            # Unknown callee: conservative -- treat all flowing params as structurally mutated
            # A binding restructures only an argument it writes itself
            # (`_writes_argument`), never what a lent slot lends.
            answers = record_answers(edge.writes, callee)
            for callee_idx, caller_idx in edge.param_map.items():
                if not answers or writes_argument(
                        edge.writes, callee_idx,
                        lent=callee_idx in edge.lent,
                        forwarded=callee_idx in edge.forward_slots):
                    self.structural.add(caller_idx)
            # The receiver as `slot_writes` answers it: a `@readonly` /
            # `@pure` declaration restructures no receiver either.
            if edge.receiver_idx is not None and slot_writes(edge, -1)[0]:
                self.structural.add(edge.receiver_idx)

    def store(self, fi: FunctionInfo) -> bool:
        """Write the facts to `fi`; True when any of them changed."""
        # Sentinel -1 means the receiver: `self` passed as an argument, or
        # the receiver of a `self.m()` call. Convert to the self_mutated flag;
        # the structural and element sets keep it, as the direct facts do, so
        # a caller reaching this receiver through its own `self.m()` sees
        # what the callee does to it. `mutated` has the flag as its encoding.
        for lattice in (self.mutated, self.structural, self.elem):
            if -1 in lattice:
                self.self_mutated = True
        self.mutated.discard(-1)
        new = (frozenset(self.mutated),
               frozenset(self.mutated - self.direct),
               frozenset(self.structural), frozenset(self.elem),
               self.self_mutated)
        old = (fi.mutated_params, fi.protocol_only_mutated_params,
               fi.structural_mutated_params, fi.elem_mutated_params,
               fi.self_mutated)
        (fi.mutated_params, fi.protocol_only_mutated_params,
         fi.structural_mutated_params, fi.elem_mutated_params,
         fi.self_mutated) = new
        return new != old


def _resolve_single(fi: FunctionInfo) -> None:
    """Compute the mutation facts for a function whose callees are resolved."""
    facts = _Facts(fi)
    for edge in (fi.call_edges or []):
        facts.fold_edge(edge)
    facts.store(fi)


def _resolve_cycle(cycle_fis: list[FunctionInfo]) -> None:
    """Resolve mutation facts for functions in cycles via fixed-point iteration.

    Every lattice is monotone (only grows), so convergence is guaranteed. We
    bound iterations as a safety measure.
    """
    # Initialize with direct mutations
    for fi in cycle_fis:
        _Facts(fi).store(fi)

    # Safety bound: each iteration must add at least one element to one of
    # the four per-param lattices or set a self flag somewhere.
    max_iters = sum(4 * len(fi.params) + 1 for fi in cycle_fis) + 1

    for _ in range(max_iters):
        changed = False
        for fi in cycle_fis:
            facts = _Facts(fi)
            for edge in (fi.call_edges or []):
                facts.fold_edge(edge)
            if facts.store(fi):
                changed = True
        if not changed:
            break
    else:
        # Did not converge -- conservatively mark all params/self flowing through
        # unresolved edges
        for fi in cycle_fis:
            facts = _Facts(fi, from_resolved=True)
            facts.self_mutated = bool(fi.self_mutated)
            for edge in (fi.call_edges or []):
                if edge.callee_fi.mutated_params is None:
                    for _callee_idx, caller_idx in edge.param_map.items():
                        facts.mutated.add(caller_idx)
                        facts.direct.add(caller_idx)
                        facts.structural.add(caller_idx)
                        facts.elem.add(caller_idx)
                    if edge.receiver_idx is not None:
                        facts.mutated.add(edge.receiver_idx)
                        facts.direct.add(edge.receiver_idx)
                        facts.structural.add(edge.receiver_idx)
            facts.store(fi)


def infer_method_const(all_fis: list[FunctionInfo]) -> None:
    """Back-propagate the receiver write fact: mark methods proven
    non-self-mutating.

    A method is eligible when:
    - It is a method (is_method=True) but not a staticmethod.
    - It is not already readonly (explicit @readonly or built-in).
    - It is not in _NEVER_INFER_CONST (constructors, in-place operators).
    - It is not a consuming method (Own[Self] receiver).
    - Phase 1 + Phase 2 determined self_mutated=False.
    - The return value is not self's own storage (`return_lends_self_storage`).

    The last condition: a method returning a mutable reference into self's
    storage hands the caller write access to self, so its receiver is not
    unwritten. A reference reached through a `Ptr` or borrowing view self
    holds is not self's storage, so it does not count.

    Sets the write fact (`receiver_unwritten`), which sema's effect readers
    take. The C++ spelling (`emits_const`) is never inferred: it follows
    the declaration.
    """
    for fi in all_fis:
        if not fi.receiver_unwritten and const_inferable(fi) and not fi.self_mutated:
            fi.receiver_unwritten = True


def const_inferable(fi: FunctionInfo) -> bool:
    """Whether `infer_method_const` records `fi`'s receiver unwritten once
    Phase 2 finds it does not mutate its self -- every condition but that
    one."""
    if not fi.is_method or fi.is_staticmethod:
        return False
    if fi.is_consuming:
        return False
    if fi.is_auto_readonly_mutable_clone:
        # The const sibling is the pair's readonly half; the mutable clone
        # is the half a call picks for a mutable receiver.
        return False
    # An accessor's receiver keeps its declared const-ness: an inferred enum
    # getter returning a module list would const-project the list
    # (BUGS.md#enum-property-getter-non-const).
    if fi.is_property_getter or fi.is_property_setter:
        return False
    if fi.name in _NEVER_INFER_CONST:
        return False
    if fi.direct_self_mutated is None:
        # Phase 1 facts not collected (should not happen for local methods)
        return False
    if fi.root.return_lends_self_storage:
        # Return value is self's storage -- the caller can write self
        # through it. Inherently-const views carry no mutable alias.
        # A by-value result holding an open `T` (bare or as `T | None`) is
        # marked lending only because its instantiation may be a view;
        # returned by value, it hands out no reference into self.
        ret = unwrap_readonly(fi.return_type)
        return (view_is_inherently_const(fi.return_type)
                or (ret.is_value_type()
                    and ret.return_passing() is ReturnPassing.VALUE
                    and contains_type_kind_param(ret)
                    and not is_borrowing_view_type(ret)))
    return True


def resolve_loop_bindings(binders: 'list[tuple[object, bool]]',
                          writes: 'list[object]',
                          edges: 'list[MutationCallEdge]') -> None:
    """Decide every loop and comprehension binding's constness once the
    mutation facts it reads are final: a binding that may bind const at all
    (`binders`) binds const unless the body writes through it (`writes`) or
    a call edge's callee writes through a slot the binding reaches
    (`MutationCallEdge.bindings`) -- one decider, whatever order the
    callees were analyzed in."""
    written = IdentitySet(writes)
    for edge in edges:
        for slot, sites in edge.bindings.items():
            if any(slot_writes(edge, slot)):
                written.update(sites)
    for node, eligible in binders:
        node.const_loop_var = eligible and node not in written
        if isinstance(node, LambdaParamSite):
            node.written = node in written


def edges_written_slots(edges: 'Iterable[MutationCallEdge]') -> set[int]:
    """The caller slots `edges` write, themselves or their elements, folded
    as a function's facts fold its call edges (`_Facts.fold_edge`), with the
    callees' facts as they stand."""
    facts = _Facts(None)
    for edge in edges:
        facts.fold_edge(edge)
    return facts.mutated | facts.elem


def slot_writes(edge: MutationCallEdge, slot: int) -> tuple[bool, bool]:
    """What the callee of a resolved edge writes through callee slot `slot`
    (-1: the receiver): (the storage the slot refers to, its elements).
    The one per-slot rule: `fold_edge` reads it for the caller's params,
    `resolve_loop_bindings` for the loop bindings the argument climbs
    through.

    An unknown callee writes every slot, a parameter's elements too --
    except at a binding, which writes only through a slot its parameter
    type lends writable or whose argument it writes
    (the call's record, `CallArgWrites`): its signature is its whole
    contract, as it is for its TPy twin -- at a protocol slot the
    argument's own members answer, as for a TPy body writing the slot only
    through its protocol (`twin_writes`). `next(it)` of an
    `Iterator[int32]` advances the handle, it does not touch `xs`. A slot
    bound through a lending call reaches the caller's
    storage only through what the callee writes THROUGH it; what the
    callee does to the slot itself (advances the combinator) touches
    nothing the caller passed. A receiver is written when the call needs a
    mutable receiver. An element-stepped slot (a loop binding over the
    caller's storage) turns any write into a write of the elements -- the
    converse of the lent leg."""
    callee = edge.callee_fi
    emp = callee.elem_mutated_params
    if slot == -1:
        writes = receiver_written(callee)
        elem = writes and emp is not None and -1 in emp
    elif slot in edge.lent and not record_answers(edge.writes, callee):
        writes = elem = (emp is not None and slot in emp
                         if callee.mutated_params is not None else True)
    else:
        writes = slot_written(edge.writes, callee, slot,
                              lent=slot in edge.lent,
                              forwarded=slot in edge.forward_slots)
        elem = (writes if record_answers(edge.writes, callee)
                or callee.mutated_params is None
                else emp is not None and slot in emp)
    if slot in edge.elem_step and (writes or elem):
        writes = elem = True
    return writes, elem


def record_answers(w: 'CallArgWrites | None', fi: FunctionInfo) -> bool:
    """THE rule for whose answer a committed call's argument writes are:
    the call's record `w` when the callee's signature is its whole contract
    (`CallArgWrites.by_signature`) and no analyzed body speaks for it,
    else the callee's mutation facts. Every reader asks this, then
    `slot_written`."""
    return (w is not None and w.by_signature
            and (w.declared or fi.root.mutated_params is None))


def receiver_written(fi: FunctionInfo) -> bool:
    """Whether a call to `fi` writes its receiver: unless declared to write
    nothing, when its facts are missing or it needs a mutable receiver."""
    return not declares_no_writes(fi) and (
        fi.mutated_params is None or receiver_must_be_mutable(fi))


def slot_written(w: 'CallArgWrites | None', fi: FunctionInfo, slot: int, *,
                 lent: bool = False, forwarded: bool = False) -> bool:
    """THE per-slot answer: whether committed call `w` to `fi` writes what
    it passes at slot `slot`. Where the record answers (`record_answers`):
    the storage a lent argument reaches (`CallArgWrites.lent`) unless
    declared to write nothing, or the argument itself (`writes_argument`).
    Elsewhere the callee's facts (its `mutated_params`; missing facts
    write), and at a slot it writes only through its protocol the
    argument's own members (`twin_writes`), as for a binding. `lent`: the
    argument is a handle a call builds over the caller's storage;
    `forwarded`: it is the caller's own protocol parameter
    (`MutationCallEdge.forward_slots`)."""
    if record_answers(w, fi):
        assert w is not None
        if not w.declared and slot in w.lent:
            return True
        return writes_argument(w, slot, lent=lent, forwarded=forwarded)
    written = fi.root.mutated_params
    if written is None:
        return True
    if slot not in written:
        return False
    if (w is not None and not forwarded
            and slot in fi.root.protocol_only_mutated_params):
        return twin_writes(w, slot)
    return True


def writes_argument(w: CallArgWrites, slot: int, *, lent: bool = False,
                    forwarded: bool = False) -> bool:
    """Whether a callee the record answers for (`record_answers`) writes
    the argument at callee slot `slot` itself: the parameter type says so
    (`CallArgWrites.itself`) or, at a protocol slot, a member the
    argument's twin resolves writes it (`twin_writes`). An argument lent
    through a call is a handle: what the callee does to it reaches nothing
    the caller passed."""
    if lent:
        return False
    # A caller's own protocol parameter forwarded to the slot is written
    # through its protocol only: the caller's callers resolve it at their
    # twins (`_protocol_only_write`), as for a TPy body's slot.
    twin = slot in w.twin_members and (
        forwarded or twin_writes(w, slot))
    if w.declared:
        # A `@readonly` / `@pure` declaration covers what the callee does
        # itself, not the argument's own members it runs.
        return twin
    return slot in w.itself or twin


def twin_writes(w: CallArgWrites, slot: int) -> bool:
    """Whether a callee writing structural-protocol slot `slot` only
    through its protocol writes the argument: some member the twin
    resolves needs a mutable receiver, read off its current facts, as a
    receiver edge's callee is. An argument with no resolved twin is
    written."""
    members = w.twin_members.get(slot)
    if members is None:
        return True
    return any(receiver_must_be_mutable(m) for m in members)


def _protocol_only_write(edge: MutationCallEdge, slot: int) -> bool:
    """Whether what the callee of `edge` writes through slot `slot` (-1:
    the receiver) is a write of the caller's parameter through its own
    protocol only: a protocol member called on the parameter, or the
    parameter forwarded to a slot the callee writes only through its
    protocol."""
    if slot == -1:
        return edge.protocol_receiver
    if slot not in edge.forward_slots:
        return False
    w = edge.writes
    if record_answers(w, edge.callee_fi):
        # The record writes a protocol argument through its members, unless
        # its parameter type says it writes the argument itself.
        assert w is not None
        return slot in w.twin_members and (w.declared or slot not in w.itself)
    return slot in edge.callee_fi.protocol_only_mutated_params


def receiver_must_be_mutable(callee: FunctionInfo) -> bool:
    """Whether a call needs a mutable receiver: the callee writes its self,
    or it is never recorded receiver-unwritten for another reason (a
    declared mutable return into self, a consuming or never-const method, a
    withheld const). A receiver edge reads this, not `self_mutated` alone."""
    if callee.is_staticmethod:
        # A static or class method (`is_staticmethod` covers both) has no
        # receiver for the call to need.
        return False
    return callee.self_mutated or not (
        callee.receiver_kept_unwritten
        or (const_inferable(callee) and not callee.root.const_withheld))


def call_param_written(records: 'Mapping[object, CallArgWrites]',
                       call: object, fi: 'FunctionInfo | None',
                       index: int) -> bool:
    """Whether committed call `call` to `fi` writes through parameter
    `index`, asked once mutation facts are final: the call's record where
    it answers (`record_answers`), else the signature's answer
    (`param_written`) narrowed by the argument's own members at a slot the
    callee writes only through its protocol (`slot_written`). A call no
    record stands behind answers by the signature."""
    w = records.get(call) if call is not None else None
    if w is None or fi is None:
        return param_written(fi, index)
    if record_answers(w, fi):
        return slot_written(w, fi, index)
    return param_written(fi, index) and slot_written(w, fi, index)
