"""
Phase 2 of parameter mutation inference (8a).

After sema collects local mutation facts (direct_mutated_params, call_edges)
per function, this pass builds an intra-module call graph and propagates
mutation facts transitively through it.
"""

from __future__ import annotations
from typing import (TYPE_CHECKING, Any, Callable, Mapping,
                    Optional, Sequence)

from ..identity_map import IdentitySet
from ..typesys import (
    OwnType, PtrType, ReadonlyType, TupleType, VoidType, substitute_self,
    substitute_type_params_structural, unwrap_ref_type,
    AnyType, NominalType, PendingContainerType, TpyType, TypeParamRef,
    peel_binding,
    CallArgWrites, FunctionInfo, MutationCallEdge, CONST_PARAMS_METHODS,
    view_is_inherently_const, ReturnPassing, contains_type_kind_param,
    unwrap_readonly, unwrap_qualifiers, is_dyn_protocol,
    declares_no_writes, is_binding, NoneType, OptionalType, UnionType,
)
from ..type_def_registry import (
    is_borrowing_view_type, methods_at_reference, protocol_effective_fields,
    protocol_effective_methods, protocol_info_of,
)
from ..modules.type_resolution import _structural_at_reference
from ..parse.nodes import TpyName
from ..value_category import (
    frame_factory_callee, held_type, param_written, peel_coerce,
    protocol_binding, protocol_slot, protocol_twin_slot,
)

if TYPE_CHECKING:
    from ..parse.nodes import TpyExpr
    from ..typesys import TypeRegistry
    from .context import CallOperands, SemanticContext

# Methods that must never be inferred const regardless of body analysis.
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

    def __init__(self, fi: FunctionInfo, *, from_resolved: bool = False):
        # A cycle's fixed point refolds from the CURRENT estimate; a single
        # function (and a fresh cycle iteration) starts from the direct marks.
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
    """Back-propagate const inference: set emits_const for methods proven non-self-mutating.

    A method is eligible for const inference when:
    - It is a method (is_method=True) but not a staticmethod.
    - It is not already readonly (explicit @readonly or built-in).
    - It is not in _NEVER_INFER_CONST (constructors, in-place operators).
    - It is not a consuming method (Own[Self] receiver).
    - Phase 1 + Phase 2 determined self_mutated=False.
    - The return value is not self's own storage (`return_lends_self_storage`).

    The last condition prevents the compiler from silently changing "-> T" (mutable ref)
    to "const T&" behind the user's back. If a method returns a reference into self's
    storage, making it const overrides the user's declared mutable return type. A
    reference reached through a `Ptr` or borrowing view self holds stays writable
    under a const receiver, so it does not count.

    Only the emission fact is set (`emits_const`): codegen emits `const`;
    `declared_readonly` stays what the declaration says.
    """
    for fi in all_fis:
        if not fi.emits_const and const_inferable(fi) and not fi.self_mutated:
            fi.emits_const = True


def const_inferable(fi: FunctionInfo) -> bool:
    """Whether `infer_method_const` makes `fi` const once Phase 2 finds it
    does not mutate its self -- every condition but that one."""
    if not fi.is_method or fi.is_staticmethod:
        return False
    if fi.is_consuming:
        return False
    if fi.is_auto_readonly_mutable_clone:
        # The const sibling is already readonly. Flipping the mutable clone
        # too would give the pair two identical signatures and break
        # overload resolution.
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
        # Return value is self's storage -- auto-const would change
        # the return from T& to const T&, overriding the user's declared type.
        # Inherently-const views carry no mutable alias, so auto-const is safe.
        # A by-value result holding an open `T` (bare or as `T | None`) is
        # marked lending only because its instantiation may be a view;
        # returned by value, const changes no declared reference.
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


def binding_param_writes(t: TpyType, registry: 'TypeRegistry',
                         field_at: 'FieldAt', *,
                         twin_answers: bool = False) -> tuple[bool, bool]:
    """What a binding may write through a parameter of declared type `t`,
    read off the signature: (the argument itself, storage the argument
    borrows). A reference type is written, both ways, unless spelled
    `readonly[...]`; a value type is a copy, written through only where it
    is a view or pointer over writable elements (`Span[T]`, `Ptr[T]`). A
    protocol's members and fields say what a call through it may reach;
    `twin_answers`: its methods are answered at the call by the argument's
    own implementations (`CallArgWrites.twin_members`), so only its
    fields count for the argument itself; a `@dynamic` protocol, and a
    protocol nested in an Optional, tuple or union, is written. An open
    `T` may be anything until the instantiation answers. A value record --
    a TPy one or a `@native` value class -- is written through iff a field
    or base can write. `field_at` reads a field at its owner's
    arguments (sema's `field_type_of`). An `Own[...]` value is handed over,
    so only a handed-over handle still reaches the caller's storage
    (`Own[Span[T]]` views the caller's elements). A type the walk is
    already inside of answers not written at its own arguments (a cycle,
    whose other members answer), and written at others (a polymorphic
    recursion, `Chain[T]` reaching `Chain[list[T]]`, read conservatively);
    an answer that met such a revisit is not reused, so no answer depends
    on the order the members are walked in."""
    # Per type the walk is inside of, the type arguments it is asked at;
    # the answer of each type it has finished without revisiting a type
    # it was inside of, which a later visit reuses (a type reached along
    # two paths is walked once); and how many revisits the walk has met.
    active: dict[str, tuple[object, ...]] = {}
    done: dict[tuple[str, tuple[object, ...]], bool] = {}
    revisits = 0

    def can_write(x: TpyType) -> bool:
        x = unwrap_ref_type(x)
        if isinstance(x, ReadonlyType):
            return False
        if isinstance(x, OwnType):
            return handed_over(x)
        if isinstance(x, NominalType) and not x.is_protocol and not x.is_value_type():
            return True
        return borrowed(x)

    def handed_over(x: OwnType) -> bool:
        # Only a handle still reaches the caller's storage once handed
        # over: every other value is the callee's own copy.
        inner = unwrap_ref_type(x.wrapped)
        if isinstance(inner, PtrType):
            return borrowed(inner)
        return (isinstance(inner, NominalType)
                and is_borrowing_view_type(inner) and borrowed(inner))

    def inside(x: 'NominalType', walk: Callable[[], bool]) -> bool:
        nonlocal revisits
        qname = x.qualified_name()
        args = tuple(x.type_args)
        found = done.get((qname, args))
        if found is not None:
            return found
        if qname in active:
            revisits += 1
            return active[qname] != args
        active[qname] = args
        before = revisits
        try:
            result = walk()
        finally:
            del active[qname]
        # An answer resting on a revisit depends on which type the walk
        # entered first: reused, it would make the order matter.
        if revisits == before:
            done[(qname, args)] = result
        return result

    def borrowed(x: TpyType) -> bool:
        x = unwrap_ref_type(x)
        if isinstance(x, ReadonlyType):
            return False
        if isinstance(x, OwnType):
            return handed_over(x)
        if isinstance(x, (TypeParamRef, AnyType)):
            return True
        if isinstance(x, PtrType):
            return not isinstance(x.pointee, ReadonlyType)
        if isinstance(x, (OptionalType, TupleType, UnionType)):
            return any(can_write(m) for m in x.inner_types())
        if isinstance(x, (VoidType, NoneType)):
            return False
        if not isinstance(x, NominalType):
            # A type the walk does not open (a recursive alias): as written.
            return not x.is_value_type()
        if is_borrowing_view_type(x):
            # A view's elements are the viewed storage itself; an opaque
            # one names none, and may reach anything unless its type is
            # const by nature.
            if not x.type_args:
                return not view_is_inherently_const(x)
            return any(isinstance(a, TpyType) and not isinstance(a, ReadonlyType)
                       for a in x.type_args)
        if x.is_dynamic_protocol:
            # No twin answers a `@dynamic` protocol's members at the call:
            # conservatively written.
            return True
        if not x.is_protocol:
            if not x.is_value_type():
                return True
            # A value record is a copy, but a field may still borrow
            # storage it does not own (`s: Span[int32]`). A `@native`
            # record's declared fields and bases are its signature, read
            # as a TPy record's are.
            record = registry.get_record_for_type(x)
            if record is None:
                return False
            # Each field and base as a read of `x` sees it (`field_at`:
            # substituted, in its storage form -- `Own[P]` holds a `P`).
            return inside(x, lambda: any(
                can_write(field_at(t, x, record)) for t in
                (*(f.type for f in record.fields), *record.parents)))
        return inside(x, lambda: protocol_reaches(x))

    def protocol_reaches(x: 'NominalType') -> bool:
        members = _protocol_members(x, field_at)
        if members is None:
            # An unresolved protocol may write anything.
            return True
        results, fields = members
        return (any(r is not None and can_write(r) for _, r in results)
                or any(can_write(f) for f in fields))

    def argument(x: TpyType, top: bool) -> bool:
        x = unwrap_ref_type(x)
        if isinstance(x, (ReadonlyType, OwnType)):
            return False
        if isinstance(x, (TypeParamRef, AnyType)):
            return True
        if isinstance(x, (OptionalType, TupleType, UnionType)):
            return any((isinstance(unwrap_ref_type(m), NominalType)
                        and unwrap_ref_type(m).is_protocol)
                       or argument(m, False) for m in x.inner_types())
        if isinstance(x, (VoidType, NoneType)):
            return False
        if not isinstance(x, NominalType):
            return not x.is_value_type()
        if not x.is_protocol:
            return not x.is_value_type()
        if x.is_dynamic_protocol:
            return True
        members = _protocol_members(x, field_at)
        if members is None:
            return True
        results, fields = members
        if top and twin_answers:
            return bool(fields)
        return bool(fields) or any(not ro for ro, _ in results)

    return argument(t, True), borrowed(t)


# A field type read at its owner's arguments: (field type, the owner as
# the asked type restates it, the owner's declaration) -> the type a read
# sees (sema's `TypeOperations.field_type_of`).
FieldAt = Callable[[TpyType, 'NominalType', Any], TpyType]


def _protocol_members(x: 'NominalType', field_at: FieldAt
                      ) -> 'tuple[tuple[tuple[bool, TpyType | None], ...], tuple[TpyType, ...]] | None':
    """The members of protocol `x` a call through it may run, at its type
    arguments: per method (whether it is `@readonly`, its result type) and
    the field types, along its ancestors; None for an unresolved protocol,
    whose members are not known."""
    info = protocol_info_of(x)
    if info is None:
        return None
    members = tuple((m.is_readonly, _self_as(m.return_type, x))
                    for m in methods_at_reference(
                        protocol_effective_methods(info, at=_structural_at_reference),
                        x, info, substitute_type_params_structural))
    fields = tuple(field_at(ft, x, info) for _, ft in protocol_effective_fields(
        info, substitute_type_params_structural))
    return members, fields


def _self_as(t: 'TpyType | None', x: 'NominalType') -> 'TpyType | None':
    """A member's result type with `Self`, at any depth, read as the type
    `x` it is asked of (`TypeOperations.substitute_self`)."""
    if not isinstance(t, TpyType):
        return None
    return substitute_self(t, x)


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
    or its C++ member stays non-const for another reason (a declared
    mutable return into self, a consuming or never-const method, a withheld
    const). A
    receiver edge reads this, not `self_mutated` alone, or a caller whose
    receiver is const by inference would call a non-const member."""
    if callee.is_staticmethod:
        # A static or class method (`is_staticmethod` covers both) has no
        # receiver for the call to need.
        return False
    return callee.self_mutated or not (
        callee.emitted_const
        or (const_inferable(callee) and not callee.root.const_withheld))


def structural_protocol_slot(ptype: 'TpyType | None') -> 'NominalType | None':
    """The structural protocol a parameter names (`protocol_slot`); None
    for a `@dynamic` one, whose members no twin answers at the call."""
    proto = protocol_slot(ptype)
    return None if proto is None or is_dyn_protocol(proto) else proto


def caller_protocol_param(ctx: 'SemanticContext', idx: int
                          ) -> 'tuple[str, NominalType] | None':
    """The name and declared structural protocol of the current body's
    parameter `idx`, when it is one."""
    fn = ctx.func
    name = next((n for n, i in fn.current_param_name_to_idx.items()
                 if i == idx), None)
    if name is None or name in fn.current_rebound_params:
        return None
    proto = structural_protocol_slot(ctx.declared_type(name))
    if proto is None:
        return None
    return name, proto


def forwards_protocol_param(ctx: 'SemanticContext', fi: FunctionInfo,
                            i: int, arg: 'TpyExpr | None', caller_idx: int,
                            ) -> bool:
    """Argument `arg` of `fi`'s structural-protocol slot `i` is the current
    body's own protocol parameter `caller_idx` (or a whole alias of it,
    `protocol_alias_param`), whose declared protocol statically conforms to
    the slot's: every member the callee may call through the slot is one
    the caller's twin resolves (`MutationCallEdge.forward_slots`)."""
    if not 0 <= i < len(fi.params):
        return False
    proto = structural_protocol_slot(fi.params[i].type)
    caller = caller_protocol_param(ctx, caller_idx)
    if proto is None or caller is None:
        return False
    name, caller_proto = caller
    arg = peel_coerce(arg) if arg is not None else None
    return (isinstance(arg, TpyName)
            and ctx.protocol_alias_param(arg.name) == name
            and ctx.protocols.type_conforms_to_protocol(caller_proto, proto))


def declared_arg_type(ctx: 'SemanticContext',
                      arg: 'TpyExpr | None') -> 'TpyType | None':
    """The type the binding argument `arg` names declares in the scope
    being analyzed, which its protocol twin is asked at
    (`protocol_twin_slot`'s `declared_of`). Read where the call is
    analyzed: a check re-asked after Phase 2 runs once every function
    scope has closed."""
    name = peel_coerce(arg) if arg is not None else None
    return ctx.declared_type(name.name) if isinstance(name, TpyName) else None


def protocol_twin_members(ctx: 'SemanticContext', fi: FunctionInfo, i: int,
                          arg: 'TpyExpr | None', declared: 'TpyType | None',
                          ) -> 'tuple[FunctionInfo, ...] | None':
    """The members of argument `arg`'s twin a call through `fi`'s
    structural-protocol slot `i` may run on it and that may write it
    (`CallArgWrites.twin_members`): the twin is the type the call's
    C++ deduces (`protocol_twin_slot`, at the argument's `declared` type,
    `declared_arg_type`); a twin asked at a declared Optional or union
    runs the members of each type it may hold; a member declared to write
    nothing is left out, as its receiver edge would be. None: no twin or a
    member that does not resolve."""
    slot = fi.params[i].type
    proto = structural_protocol_slot(slot)
    if proto is None:
        return None
    # Asked as at a written parameter whatever the callee's facts say so
    # far: they are not final here, and the answer must not depend on
    # which body sema reached first.
    twin = protocol_twin_slot(
        slot, arg, ctx, lambda _name: declared,
        frame=fi.is_async or frame_factory_callee(fi),
        writes=True, binding=protocol_binding(fi))
    if twin is slot or twin is None:
        # The C++ keeps the protocol's rows (a generic protocol, a builtin
        # value), but a call through it still runs the argument's own
        # members.
        twin = _held_argument_type(ctx, arg, declared)
        if twin is None:
            return None
    held = unwrap_qualifiers(twin)
    members: list[FunctionInfo] = []
    for alt in (held.inner_types() if isinstance(held, (OptionalType, UnionType))
                else (held,)):
        if isinstance(alt, NoneType):
            continue
        alt = unwrap_qualifiers(alt)
        # A protocol, type parameter or `Any` arm conforms by its bound:
        # no member of its own resolves.
        found = (None if isinstance(alt, (TypeParamRef, AnyType))
                 else ctx.protocols.protocol_members_on(alt, proto))
        if found is None:
            return None
        members += found
    return tuple(m for m in members if not declares_no_writes(m))


def _held_argument_type(ctx: 'SemanticContext', arg: 'TpyExpr | None',
                        declared: 'TpyType | None') -> 'TpyType | None':
    """The type argument `arg` holds -- a literal-seeded local as its
    declaration settled it, a name declared Optional or union as that
    type, whatever a narrowed read says."""
    arg = peel_coerce(arg) if arg is not None else None
    at = ctx.get_expr_type(arg) if arg is not None else None
    if not isinstance(at, TpyType):
        return None
    if not isinstance(declared, TpyType):
        return held_type(at)
    if isinstance(peel_binding(declared), (OptionalType, UnionType)):
        return peel_binding(declared)
    if isinstance(held_type(at), PendingContainerType):
        return held_type(declared)
    return held_type(at)


def readonly_param(t: 'TpyType | None') -> bool:
    """A parameter spelled `readonly[...]`: declared unwritten, whatever
    the argument's own members do."""
    return isinstance(t, ReadonlyType) or isinstance(
        unwrap_ref_type(t), ReadonlyType)


def call_arg_writes(ctx: 'SemanticContext', fi: FunctionInfo,
                    args: 'Sequence[TpyExpr | None]',
                    declared_of: 'Callable[[TpyExpr | None], TpyType | None]',
                    ) -> CallArgWrites:
    """The record of what a call to `fi` passing `args` (by parameter
    index) writes through each slot (`CallArgWrites`), built once where the
    call is committed: the twin members of each structural-protocol slot's
    argument not spelled `readonly[...]`, asked at the type `declared_of`
    says its name declares (`declared_arg_type`); the slots whose parameter
    type no call writes through; and, for a callee whose signature is its
    whole contract, the slots its instantiated parameter types write
    (`binding_param_writes`; a protocol slot with a twin counts only its
    fields for the argument itself, its methods answered by the twin)."""
    # A slot is a protocol slot as declared: a generic's `T` instantiated
    # at a protocol type stays a type parameter, which a `@pure` /
    # `@readonly` declaration answers.
    declared_params = fi.root.params
    twin = {i: protocol_twin_members(ctx, fi, i, arg, declared_of(arg))
            for i, arg in enumerate(args[:len(fi.params)])
            if arg is not None and i < len(declared_params)
            and not readonly_param(declared_params[i].type)
            and structural_protocol_slot(declared_params[i].type) is not None}
    declared = declares_no_writes(fi)
    by_signature = declared or is_binding(fi) or fi.root.special_handling
    field_at = ctx.protocols.type_ops.field_type_of
    lent: set[int] = set()
    itself: set[int] = set()
    sealed: set[int] = set()
    for i, param in enumerate(fi.params):
        # A body answers its protocol slots by what it calls; only a
        # binding has nothing but the protocol's members to answer with.
        if ((is_binding(fi) or protocol_slot(param.type) is None)
                and param.type is not None and not any(
                    binding_param_writes(param.type, ctx.registry, field_at))):
            sealed.add(i)
        if not by_signature:
            continue
        argument, borrowed = binding_param_writes(
            param.type, ctx.registry, field_at, twin_answers=i in twin)
        if borrowed or (argument and protocol_slot(param.type) is None):
            lent.add(i)
        if argument:
            itself.add(i)
    return CallArgWrites(by_signature=by_signature, declared=declared,
                         lent=frozenset(lent), itself=frozenset(itself),
                         sealed=frozenset(sealed), twin_members=twin)


def commit_call_writes(ctx: 'SemanticContext', site: object,
                       ops: 'CallOperands | None') -> 'CallArgWrites | None':
    """THE commit of what call `site`, passing `ops`, writes through each
    callee slot (`call_arg_writes`), made where sema analyzes the call and
    kept for the readers that meet it later
    (`SemanticContext.call_arg_writes`)."""
    if ops is None or ops.fi is None:
        return None
    writes = call_arg_writes(ctx, ops.fi, ops.args,
                             lambda arg: declared_arg_type(ctx, arg))
    ctx.call_arg_writes[site] = writes
    return writes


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
