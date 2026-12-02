"""A call on a receiver: what it does to the receiver's borrows and mutation facts.

`g.m()` is not the only spelling of a method call on `g`. `g[k]` calls
`__getitem__`, `k in g` `__contains__`, `g[k] = v` `__setitem__`,
`for x in g:` `__iter__`, `with g:` `__enter__` / `__exit__`, `await g`
`__poll__`. For borrow and mutation purposes every one of them is the same
call, so every site answers the same three questions here, once:

- may this receiver be mutated at all (`readonly[T]` forbids a
  non-readonly method),
- does the call invalidate a live loan into the receiver's storage,
- which param / self / loop variable does it mutate (Phase 1 marks, or a
  Phase-2 call edge for a receiver rooted at `self`).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..compilation_context import get_current_compiler
from ..parse import (
    TpyBinOp, TpyChainedCompare, TpyCoerce, TpyExpr, TpyFieldAccess, TpyMethodCall,
    TpyName, TpyStmt, TpySubscript, TpyUnaryOp,
)
from ..value_category import peel_coerce
from ..type_def_registry import is_borrowing_view_type, is_span, protocol_info_of
from ..parse import TpyFunction
from ..typesys import (
    CallArgWrites, FunctionInfo, ReadonlyCause, MutationCallEdge,
    body_method_info,
    NominalType, OptionalType, PtrType, readonly_reason,
    ReadonlyType, RecordInfo, RefType, TpyType, UnionType,
    is_binding, is_bodyless_binding, is_dyn_protocol, is_protocol_type, unwrap_own,
    unwrap_readonly, unwrap_ref_type, unwrap_send_sync,
    receiver_lends_handle,
)
from .context import (
    call_param_args, element_index_key,
    element_loan_mutation_warning, storage_loan_mutation_warning,
)
from .storage_walk import MarkRequest, StorageKey, mark_roots, receiver_leaves
from .defining_module import defined_in_library, defining_module_path

if TYPE_CHECKING:
    from .context import HandleConsumer, SemanticContext


@dataclass(frozen=True)
class ImplicitCall:
    """A method a node calls without spelling it: `fi` (None when no
    FunctionInfo names it -- a protocol method) on `receiver`."""
    fi: FunctionInfo | None
    receiver: TpyExpr
    method: str


def record_member_instantiation(ctx: 'SemanticContext',
                                callee: FunctionInfo | None,
                                receiver_type: TpyType | None,
                                site: TpyExpr | TpyStmt) -> None:
    """A member call on a receiver answers the callee's copy obligations at
    the receiver's class substitution: the edge a named call `b.m()`
    records (`MethodAnalyzer.analyze_method_call`), for a call no node
    spells (`b[i]`, `b.prop`, `len(b)`, `for x in b`, an operator)."""
    if (callee is None or receiver_type is None or ctx.protocols is None
            or not ctx.slot_step_commits()):
        return
    subst = ctx.protocols.type_ops.member_class_subst(callee, receiver_type)
    if subst:
        ctx.record_own_copy_instantiation(callee.root, subst, at=site)


def record_implicit_call(ctx: 'SemanticContext', site: TpyExpr | TpyStmt,
                         callee: FunctionInfo | None,
                         recv: TpyExpr, method: str) -> None:
    """Note that `site` calls `method` (`callee`) on `recv`. Every callee is
    kept, readonly ones included: a readonly method may still write a
    module global."""
    record_member_instantiation(ctx, callee, ctx.get_expr_type(recv), site)
    compiler = get_current_compiler()
    if compiler is None:
        return
    calls = compiler.implicit_calls.setdefault(site, [])
    if not any(c.fi is callee and c.receiver is recv and c.method == method
               for c in calls):
        calls.append(ImplicitCall(callee, recv, method))


def _user_record(ctx: 'SemanticContext', t: TpyType | None):
    t = unwrap_readonly(unwrap_own(unwrap_ref_type(t))) if t is not None else None
    if not (isinstance(t, NominalType) and t.is_user_record):
        return None
    return ctx.registry.get_record_for_type(t)


def truth_leaf_types(t: TpyType) -> list[TpyType]:
    """The types whose own truth a truth test of a `t` value may run:
    `t` itself, an Optional's or a `Ptr`'s payload, each union member."""
    t = unwrap_readonly(unwrap_own(unwrap_ref_type(t)))
    if isinstance(t, OptionalType):
        return truth_leaf_types(t.inner)
    if isinstance(t, PtrType):
        return truth_leaf_types(t.pointee)
    if isinstance(t, UnionType):
        return [leaf for m in t.members for leaf in truth_leaf_types(m)]
    return [t]


def check_erased_truth(ctx: 'SemanticContext', at: TpyExpr,
                       t: TpyType) -> None:
    """A `@dynamic` protocol value carries only the methods its protocol
    declares: without a `__bool__` there its truth is not known (a
    conformer may define one, or a `__bool__` above its `__len__`), so a
    truth test of it is refused."""
    for leaf in truth_leaf_types(t):
        if not is_dyn_protocol(leaf):
            continue
        assert ctx.protocols is not None
        methods = ctx.protocols.collect_protocol_methods(protocol_info_of(leaf))
        if not any(m.name == "__bool__" for m in methods):
            raise ctx.error(
                f"Cannot test the truth of a '{leaf}' value: its @dynamic "
                f"protocol declares no __bool__", at)


def check_erased_truth_leaves(ctx: 'SemanticContext',
                              leaves: 'list[TpyExpr]') -> None:
    """`check_erased_truth` on each leaf a truth test reaches."""
    for leaf in leaves:
        leaf = peel_coerce(leaf)
        leaf_t = ctx.get_expr_type(leaf)
        if leaf_t is not None:
            check_erased_truth(ctx, leaf, leaf_t)


def record_protocol_arg_calls(ctx: 'SemanticContext',
                              call: TpyExpr) -> None:
    """A runtime callee (one with no body sema sees) runs the methods of a
    structural protocol parameter on its argument -- `len(b)` runs
    `b.__len__` -- which for a user type are the type's own."""
    fi = getattr(call, "resolved_function_info", None)
    if fi is None or not is_bodyless_binding(fi):
        return
    for param, arg in call_param_args(call):
        pt = unwrap_readonly(unwrap_own(unwrap_ref_type(param.type)))
        if not is_protocol_type(pt) or is_dyn_protocol(pt):
            continue
        while isinstance(arg, TpyCoerce):
            arg = arg.expr
        record = _user_record(ctx, ctx.get_expr_type(arg))
        if record is None:
            continue
        for method in _protocol_methods(pt):
            for mfi in ctx.registry.get_method_overloads_with_parents(
                    record, method):
                record_implicit_call(ctx, call, mfi, arg, method)


def _protocol_methods(protocol: NominalType) -> list[str]:
    out: list[str] = []
    pending = [protocol]
    seen: set[str] = set()
    while pending:
        info = protocol_info_of(pending.pop())
        if info is None or info.name in seen:
            continue
        seen.add(info.name)
        out += [m.name for m in info.methods]
        pending += info.parent_protocols
    return out


def implicit_calls(node: TpyExpr | TpyStmt) -> list[ImplicitCall]:
    """The dunder calls `node` makes without spelling them, as sema resolved
    them. A chained comparison's calls are made by the pairs sema builds for
    it, which no tree walk reaches."""
    compiler = get_current_compiler()
    if compiler is None:
        return []
    out = list(compiler.implicit_calls.get(node, ()))
    if isinstance(node, TpyChainedCompare):
        for pair in node.pairs or ():
            out += compiler.implicit_calls.get(pair, ())
    return out


def call_mutates_receiver(fi: FunctionInfo, *, handle_climbs: bool = False) -> bool:
    """Whether calling `fi` may mutate its receiver: its C++ member is not
    const (`emitted_const`), or it lends a writable handle into the receiver
    (`receiver_lends_handle`) -- nothing tracks the copies of a handle, so
    the call is the write, whatever is done with its result -- unless the one
    name the handle reaches its referent through climbs to the receiver
    (`handle_climbs`: a `for` loop variable, `loop_var_iterable`).

    The mutable clone of an @auto_readonly accessor (Box.get / Rc.get /
    Deref, a reference-returning `__getitem__`) that lends a reference does
    not mutate the receiver -- a mutation THROUGH its result climbs the loan
    the binding takes, or roots back to the receiver at the mutation site."""
    if receiver_lends_handle(fi) and not handle_climbs:
        return True
    return not (fi.emitted_const or fi.is_pure
                or fi.is_auto_readonly_mutable_clone)


def readonly_receiver_may_run(fi: FunctionInfo, *,
                              handle_climbs: bool = False) -> bool:
    """Whether a readonly receiver may run `fi`, by its declaration alone:
    declared readonly (any cause), `@pure`, or the mutable clone of an
    `@auto_readonly` pair (a readonly receiver runs its const half), and
    lending no writable handle into the receiver (`handle_climbs` as for
    `call_mutates_receiver`). The inferred C++ const never admits a call: it
    is an optimization, and it differs between one module and several. A
    static or class method takes no receiver: nothing to declare."""
    root = fi.root
    if root.is_staticmethod or root.is_classmethod:
        return True
    if receiver_lends_handle(fi) and not handle_climbs:
        return False
    return fi.declares_readonly_receiver or fi.is_auto_readonly_mutable_clone


def _callee_label(fi: FunctionInfo) -> str:
    root = fi.root
    owner = root.owning_type_qname
    return f"{owner.rsplit('.', 1)[-1]}.{root.name}" if owner else root.name


def _current_method_info(ctx: SemanticContext) -> FunctionInfo | None:
    """The FunctionInfo of the method body being analyzed, found through
    its `self` binding's record."""
    cur = ctx.func.current_function if ctx.func is not None else None
    if not isinstance(cur, TpyFunction) or not cur.is_method:
        return None
    binding = (ctx.func.current_ns.lookup("self")
               if ctx.func.current_ns is not None else None)
    t = getattr(binding, "type", None)
    if t is None:
        return None
    record = ctx.registry.get_record_for_type(
        unwrap_readonly(unwrap_own(unwrap_ref_type(t))))
    return body_method_info(record, cur)


def _readonly_receiver_why(ctx: SemanticContext, recv: TpyExpr | None) -> str:
    """Why a receiver rooted at `self` is readonly: the enclosing method's
    recorded causes (`readonly_reason` names the strongest)."""
    leaves = receiver_leaves(recv) if recv is not None else []
    if not any(_roots_at_self(leaf) for leaf in leaves):
        return ""
    fi = _current_method_info(ctx)
    if fi is None or not fi.readonly_causes:
        return ""
    cur = ctx.func.current_function
    assert isinstance(cur, TpyFunction)
    return (f"; 'self' is readonly because "
            f"{readonly_reason(repr(cur.name), fi.readonly_causes)}")


def _roots_at_self(e: TpyExpr) -> bool:
    while True:
        e = peel_coerce(e)
        if isinstance(e, (TpyFieldAccess, TpySubscript)):
            e = e.obj
        elif isinstance(e, TpyMethodCall):
            e = e.obj
        else:
            return isinstance(e, TpyName) and e.name == "self"


def readonly_receiver_refusal(ctx: SemanticContext, fi: FunctionInfo | None,
                              method: str, recv: TpyExpr | None) -> str:
    """The diagnostic for a readonly receiver's call of `fi` that
    `readonly_receiver_may_run` refuses (`readonly_receiver_reason`)."""
    msg = f"Cannot call non-readonly method '{method}' on readonly reference"
    if fi is None:
        return msg
    return f"{msg}: {readonly_receiver_reason(ctx, fi, recv)}"


def readonly_receiver_reason(ctx: SemanticContext, fi: FunctionInfo,
                             recv: TpyExpr | None) -> str:
    """Why a readonly receiver (`recv`, None for one the program does not
    spell) may not run `fi`, every refusal of one -- an explicit or
    implicit call, a `__span__` conversion, a `__call__` at a callable
    slot -- worded here: the declaration to edit -- for a library method,
    the user-side lever -- and why the receiver is readonly. Never worded
    from the inferred const, which differs between one module and several."""
    name = _callee_label(fi)
    why = _readonly_receiver_why(ctx, recv)
    generated = _generated_caller_note(ctx, fi, recv)
    if generated:
        why = ""
    if fi.declares_readonly_receiver or fi.is_auto_readonly_mutable_clone:
        return (f"'{name}' hands out a writable reference into its "
                f"receiver{generated}{why}")
    if defined_in_library(ctx, fi):
        if _receiver_is_nocopy(ctx, recv):
            return (f"library method '{name}' is not declared readonly -- "
                    f"call it on a mutable value{why}")
        return (f"library method '{name}' is not declared readonly -- call "
                f"it on a mutable value (or a copy()){why}")
    decl = fi.root.body or fi.root.declaration
    if decl is not None and decl.readonly_opt_out:
        return (f"'{name}' is declared @readonly(False), so it does not run "
                f"on a readonly receiver{generated}{why}")
    remedy = _receiver_remedy(fi)
    return (f"'{name}' is not declared readonly{generated}"
            f"{f' -- {remedy}' if remedy else ''}{why}")


def _receiver_remedy(fi: FunctionInfo) -> str:
    """The declaration that lets a readonly receiver run `fi`, read off its
    signature: `@readonly` makes every parameter readonly too, so a method
    taking a parameter `@readonly` would change (`param_readonly_as_declared`)
    is offered `self: readonly[Self]` alone, and one taking no parameter is
    offered no `readonly[Self]`. A protocol requirement (a signature with
    no def behind it) cannot take `self: readonly[Self]`: it is offered
    `@readonly` only where that keeps its parameters, else nothing."""
    params = [p for p in fi.params if not p.is_kwargs]
    annotatable = fi.root.body is not None or fi.root.declaration is not None
    if not fi.params_readonly_as_declared:
        return ("if it does not write self, annotate 'self: readonly[Self]' "
                "(its parameters stay writable)" if annotatable else "")
    remedy = "if it does not write self, mark it '@readonly'"
    rt = fi.return_type
    if rt is not None and (
            isinstance(rt, RefType)
            or is_borrowing_view_type(unwrap_readonly(unwrap_ref_type(rt)))):
        remedy += (" (or '@auto_readonly' with an 'auto_readonly[...]' "
                   "result, since it hands out a borrow of its receiver)")
    if params and annotatable:
        remedy += (", or annotate 'self: readonly[Self]' if it writes only "
                   "through its parameters")
    return remedy


def _receiver_is_nocopy(ctx: SemanticContext, recv: TpyExpr | None) -> bool:
    t = ctx.get_expr_type(recv) if recv is not None else None
    return t is not None and ctx.is_type_nocopy(
        unwrap_readonly(unwrap_own(unwrap_ref_type(t))))


def _generated_caller_note(ctx: SemanticContext, fi: FunctionInfo,
                           recv: TpyExpr | None) -> str:
    """Where a call a macro generated runs `fi` -- the user wrote neither
    the call nor its readonly receiver: the callee's definition, and the
    field read through a readonly `self`."""
    cur = ctx.func.current_function if ctx.func is not None else None
    if not (isinstance(cur, TpyFunction) and cur.is_macro_generated):
        return ""
    decl = fi.root.body or fi.root.declaration
    loc = decl.loc if decl is not None else None
    path = (loc.file if loc is not None and loc.file
            else defining_module_path(ctx, fi))
    at = (f" (defined at {os.path.basename(str(path))}:{loc.line})"
          if loc is not None and path else "")
    field = peel_coerce(recv) if recv is not None else None
    by = f"'@{cur.macro_origin}'" if cur.macro_origin else "the generated code"
    if (isinstance(field, TpyFieldAccess) and isinstance(field.obj, TpyName)
            and field.obj.name == "self"):
        return (f"{at}; {by} reaches it through 'self.{field.field}', "
                f"readonly in the generated '{cur.name}'")
    return f"{at}; {by} calls it from its readonly '{cur.name}'"


def consumer_decides(consumer: 'HandleConsumer | None',
                     fi: FunctionInfo) -> bool:
    """Whether the receiver credit of a call of `fi` written as
    `consumer`'s operand is the consumer's to decide (`HandleConsumer`): the
    call writes its receiver only through the handle it lends, and the
    consumer is a slot or a haystack (a loop's handle climbs to the
    receiver through the loop variable instead)."""
    return (consumer is not None and not consumer.loop
            and receiver_lends_handle(fi)
            and not call_mutates_receiver(fi, handle_climbs=True))


def _overload_invalidates(m: FunctionInfo) -> bool:
    # A bodyless binding (a builtin's method) answers by its declaration;
    # a bodied method by the structural mutation inferred from its body --
    # only a method that directly grows / shrinks self's storage invalidates
    # references; getters and field-only writes are safe. None means not yet
    # analyzed (forward ref) -> conservative. Indirect structural mutation
    # through same-class method calls is not detected here
    # (BUGS.md#transitive-receiver-growth-unchecked): Phase 2 propagation
    # runs after body analysis. The mutable clone of an @auto_readonly pair
    # hands out a borrow but does not mutate its receiver.
    if (m.emits_const or m.native_mutates
            or m.is_auto_readonly_mutable_clone):
        return False
    if is_binding(m):
        return True
    smp = m.root.direct_structural_mutated_params
    return smp is None or -1 in smp


def _builtin_record_of(ctx: SemanticContext,
                       obj_type: TpyType) -> RecordInfo | None:
    qname = obj_type.qualified_name()
    return ctx.registry.get_builtin_record(qname) if qname else None


def is_invalidating_method(ctx: SemanticContext, obj_type: TpyType,
                           method_name: str) -> bool:
    """Check if a method invalidates iterators/references on a container,
    looked up BY NAME through the receiver's MRO (the explicit `g.m()`
    path), so an inherited method answers by the class that defines it.

    Each overload answers by `_overload_invalidates`: its declaration
    when it has no body, else its inferred direct structural mutation.
    """
    owner = _method_definer(ctx, obj_type, method_name)
    if owner is None:
        return False
    return any(_overload_invalidates(m)
               for m in owner.get_method_overloads(method_name))


def _method_definer(ctx: SemanticContext, obj_type: TpyType,
                    method_name: str) -> RecordInfo | None:
    record = (_builtin_record_of(ctx, obj_type)
              or ctx.registry.get_record_for_type(obj_type))
    if record is None:
        return None
    found = ctx.registry.mro_method_definer(record, method_name)
    return found[1] if found is not None else None


def method_writes_receiver(ctx: SemanticContext, obj_type: TpyType,
                           method_name: str) -> bool:
    """Whether calling `method_name` on an `obj_type` receiver may write
    it: some overload of that name (resolved through the MRO) is not
    `@readonly`. A name the type does not define answers True -- the
    caller is asking a syntactic candidate and cannot prove it harmless."""
    owner = _method_definer(ctx, obj_type, method_name)
    overloads = owner.get_method_overloads(method_name) if owner is not None else []
    return not overloads or any(not m.emits_const for m in overloads)


def callee_invalidates(callee: FunctionInfo) -> bool:
    """`is_invalidating_method` for a callee already resolved (through the
    MRO), so an inherited dunder is answered by its own facts."""
    return _overload_invalidates(callee)


def _invalidates(ctx: SemanticContext, obj_type: TpyType, method: str,
                 callee: FunctionInfo | None) -> bool:
    if callee is not None:
        return callee_invalidates(callee)
    return is_invalidating_method(ctx, obj_type, method)


def check_receiver_call_loans(ctx: SemanticContext, recv: TpyExpr,
                              obj_type: TpyType, method: str,
                              site: TpyExpr | TpyStmt, *,
                              callee: FunctionInfo | None = None,
                              label: str | None = None) -> None:
    """Warn when calling `method` on `recv` may invalidate a live loan.

    Resolves aliases, so `alias.append()` warns when `items` has element
    borrows, and field-path receivers (`self.items.append()`). A resolved
    `callee` answers the invalidation question itself; without one the
    method is looked up by name. `label` names the operation in the
    warning where no call is written (`slice assignment`)."""
    if label is None:
        label = f"'{method}'"
    bt = ctx.func.borrow_tracker
    storage = bt.resolve_obj_storage(recv)
    if storage is not None:
        if (bt.has_element_borrow(storage)
                and _invalidates(ctx, obj_type, method, callee)):
            ctx.warning(storage_loan_mutation_warning(
                bt, storage, label), site)
    elif isinstance(recv, TpySubscript):
        # The receiver is itself an element read, which no storage key can
        # spell. A loan taken out of an element of the SAME container is
        # clobbered by a reallocating method on any of its elements, so the
        # conflict is asked of the container the receiver came out of.
        elem_of = bt.resolve_obj_storage(recv.obj)
        hit = (bt.element_hop_loan(elem_of, element_index_key(recv.index))
               if elem_of is not None else None)
        if hit is not None and _invalidates(ctx, obj_type, method, callee):
            ctx.warning(element_loan_mutation_warning(
                f"{elem_of}[...]", label, hit), site)


def record_receiver_edges(ctx: SemanticContext, callee: FunctionInfo,
                          targets: 'list[tuple[int, bool, bool]]',
                          bindings: 'tuple[object, ...]',
                          captured: 'tuple[tuple[str, bool, bool], ...]' = (), *,
                          param_edge: MutationCallEdge | None = None,
                          slot: int = -1,
                          protocol_receivers: frozenset[int] = frozenset(),
                          writes: 'CallArgWrites | None' = None,
                          forwarded: frozenset[int] = frozenset(),
                          ) -> None:
    """File the Phase-2 edges of a deferred write through `callee`'s slot
    `slot` (-1: its receiver): one per caller param in `targets`
    (`WriteReach.params`: element-stepped or lent as each says), the loop
    bindings the argument climbs through on the first -- or on
    `param_edge`, the call's argument edge, which then also carries the
    first param. In a nested def, the enclosing function's `captured` names
    get theirs at the replay (`defer_nested_writes`). A receiver param in
    `protocol_receivers` reached as itself is written through its protocol
    only (`MutationCallEdge.protocol_receiver`). `writes`: the call's
    record of what it writes through each slot (`CallArgWrites`), carried
    by every edge filed here -- `param_edge`'s own when it is given.
    `forwarded`: the caller params in `targets` the argument forwards at
    `slot` (`MutationCallEdge.forward_slots`)."""
    fn = ctx.func
    if param_edge is not None:
        writes = param_edge.writes
    ctx.defer_nested_writes(callee, slot, captured, writes)
    edges: list[MutationCallEdge] = []
    for i, (idx, elem, lent) in enumerate(targets):
        edge = (param_edge if i == 0 and param_edge is not None
                else MutationCallEdge(callee_fi=callee.root, param_map={},
                                      writes=writes))
        if slot == -1:
            edge.receiver_idx = idx
            edge.protocol_receiver = (idx in protocol_receivers
                                      and not elem and not lent)
        else:
            edge.param_map = {**edge.param_map, slot: idx}
            if lent:
                edge.lent = edge.lent | {slot}
            if idx in forwarded:
                edge.forward_slots = edge.forward_slots | {slot}
        if elem:
            edge.elem_step = edge.elem_step | {slot}
        edges.append(edge)
    if bindings:
        if not edges:
            edges.append(param_edge if param_edge is not None
                         else MutationCallEdge(callee_fi=callee.root,
                                               param_map={}, writes=writes))
        edges[0].bindings = {**edges[0].bindings, slot: tuple(bindings)}
    for edge in edges:
        if edge is param_edge:
            continue
        if edge.receiver_idx is not None or edge.param_map:
            fn.current_call_edges.append(edge)
        if edge.bindings:
            ctx.binding_edges.append(edge)


def credit_receiver_mutation(ctx: SemanticContext, recv: TpyExpr,
                             obj_type: TpyType | None, method: str, *,
                             callee: FunctionInfo | None = None,
                             eager: bool = False,
                             edges_recorded: bool = False) -> None:
    """Record that a mutating call of `method` mutates `recv`.

    A receiver rooted at `self` (`self`, `self.f`, a loop variable over a
    self field, a local alias of one) is deferred to Phase 2 through a call
    edge on `callee`, so a callee that turns out not to mutate its self does
    not demote the enclosing method. `edges_recorded` says the caller's
    call-edge recorder already filed that edge (an explicit method call).
    `eager` marks the receiver directly instead of deferring, whether or not
    a callee is known; with no callee the mark is always eager, and so is a
    call lending a writable handle (`receiver_lends_handle`: the callee's
    own body does not write its self). A known
    `callee` also answers the structural-mutation question from its own facts
    (an inherited dunder included); without one the method is looked up by
    name.
    """
    eager = eager or callee is not None and receiver_lends_handle(callee)
    for leaf in receiver_leaves(recv):
        _credit_leaf(ctx, leaf, obj_type, method, callee, eager, edges_recorded)


def _credit_leaf(ctx: SemanticContext, recv: TpyExpr, obj_type: TpyType | None,
                 method: str, callee: FunctionInfo | None, eager: bool,
                 edges_recorded: bool) -> None:
    fn = ctx.func
    defers = not eager and (edges_recorded or callee is not None)
    # Structural mutation is tracked directly: Phase 2 does not propagate
    # structural self-mutation through call edges. A direct `self`
    # receiver is the callee's own self and stays with its facts.
    is_direct_self = isinstance(recv, TpyName) and recv.name == "self"
    structural = (not is_direct_self and obj_type is not None
                  and _invalidates(ctx, obj_type, method, callee))
    names_by_idx = {i: n for n, i in fn.current_param_name_to_idx.items()}
    for credit in ctx.receiver_credits(recv):
        name = credit.name
        deferred = defers and credit.deferred
        if deferred:
            for idx, _elem, _lent in credit.targets:
                pname = names_by_idx.get(idx)
                if pname is not None and pname != "self":
                    fn.current_receiver_deferred_param_names.add(pname)
            if not edges_recorded:
                assert callee is not None
                record_receiver_edges(ctx, callee, list(credit.targets),
                                      credit.bindings, credit.captured)
        # A loop binding's receiver edge decides the binding too. A mutating
        # method crosses the member paths its receiver borrows.
        mark_roots(ctx, [StorageKey.of_name(name)], MarkRequest(
            params=not deferred,
            loop_vars=not (deferred and credit.bindings),
            through_field=True, structural=structural))
        ctx.mark_all_view_borrowers_mutated(
            fn.borrow_tracker.effective_storage(name))


def receiver_is_readonly(ctx: SemanticContext, recv: TpyExpr | None,
                         recv_type: TpyType | None = None) -> bool:
    """Whether a call's receiver is a readonly reference: its type (the
    caller's `recv_type` when it has one, else the recorded type of each
    operand the receiver may be), or an operand NAME whose declared scope
    type is readonly (which isinstance narrowing does not strip). The one
    test for explicit and implicit calls alike; a receiver no expression
    spells (an operator's promoted operand) is judged by its type."""
    leaves = receiver_leaves(recv) if recv is not None else []
    types = ([recv_type] if recv_type is not None
             else [ctx.get_expr_type(leaf) for leaf in leaves])
    if any(t is not None
           and isinstance(unwrap_send_sync(unwrap_ref_type(t)), ReadonlyType)
           for t in types):
        return True
    return any(isinstance(leaf, TpyName) and ctx.is_readonly_name(leaf.name)
               for leaf in leaves)


def implicit_readonly_result_hint(ctx: SemanticContext, obj: TpyExpr) -> str:
    """The way out of a write through the result of a method readonly
    without the user spelling it (`readonly_result`): the place written,
    or the local it is read off, is that call's result."""
    while True:
        obj = peel_coerce(obj)
        if isinstance(obj, (TpyFieldAccess, TpySubscript)):
            obj = obj.obj
        elif (isinstance(obj, TpyName)
                and (decl := ctx.func.var_decl_by_name.get(obj.name)) is not None
                and decl.init is not None):
            obj = decl.init
        else:
            break
    fi = (obj.resolved_function_info if isinstance(obj, TpyMethodCall)
          else obj.resolved_binop.method
          if isinstance(obj, TpyBinOp) and obj.resolved_binop is not None
          else obj.resolved_unaryop.method
          if isinstance(obj, TpyUnaryOp) and obj.resolved_unaryop is not None
          else None)
    reason = fi.root.implicit_readonly_result if fi is not None else None
    if reason is ReadonlyCause.PURE:
        how = f"'@pure' method '{fi.name}' returns it readonly; drop @pure"
    elif reason is ReadonlyCause.FROZEN:
        how = (f"method '{fi.name}' of a frozen record returns it readonly; "
               f"mark it @readonly(False)")
    elif reason is ReadonlyCause.DUNDER:
        how = (f"'{fi.name}' returns it readonly; declare '-> Own[...]' "
               f"to return a fresh value")
    else:
        return ""
    return f" ({how}, or copy() the result)"



def implicit_call_mutates_receiver(ctx: SemanticContext, recv: TpyExpr,
                                   callee: FunctionInfo, *,
                                   handle_climbs: bool = False) -> bool:
    """`call_mutates_receiver` for the callee an implicit dunder call on
    `recv` runs. A dunder is found by name, so an `@auto_readonly` pair
    answers with its mutable clone; a readonly receiver runs the const
    clone, which mutates and lends nothing -- as an explicit call's overload
    resolution picks it."""
    if callee.is_auto_readonly_mutable_clone and receiver_is_readonly(ctx, recv):
        return False
    return call_mutates_receiver(callee, handle_climbs=handle_climbs)


def check_implicit_readonly_receiver(
        ctx: SemanticContext, recv: TpyExpr, callee: FunctionInfo | None,
        method: str, site: TpyExpr | TpyStmt, *, record: bool = True,
        handle_climbs: bool = False) -> None:
    """A readonly receiver may run an implicit dunder call only when the
    dunder is declared readonly (`readonly_receiver_may_run`). With no
    callee the caller has already judged the call mutating. `record=False`
    for a call the frame rules count elsewhere (an awaited frame runs what
    the calls that built it may write)."""
    if record:
        record_implicit_call(ctx, site, callee, recv, method)
    if not receiver_is_readonly(ctx, recv):
        return
    if callee is not None and readonly_receiver_may_run(
            callee, handle_climbs=handle_climbs):
        return
    raise ctx.error(readonly_receiver_refusal(ctx, callee, method, recv), site)


def check_readonly_deref_hop(ctx: SemanticContext, deref: FunctionInfo | None,
                             recv: TpyExpr | None,
                             site: TpyExpr | TpyStmt) -> None:
    """A member reached through a readonly value's `__deref__` (`h.f`,
    `h.m()` on a member of its target) runs that `__deref__` on a readonly
    receiver: only a declared-readonly one (`readonly_receiver_may_run`).
    `recv` is the receiver expression when the hop is the first."""
    if deref is not None and not readonly_receiver_may_run(deref):
        raise ctx.error(readonly_receiver_refusal(ctx, deref, "__deref__",
                                                  recv), site)


def readonly_span_refusal(ctx: SemanticContext, actual: TpyType,
                          expected: TpyType) -> str | None:
    """Why a readonly `actual` may not convert to span `expected` through
    its `__span__` (the conversion runs it on the readonly value): no
    variant is declared readonly (`readonly_receiver_may_run`). None when
    the conversion does not apply or may run."""
    if not (is_span(expected) and isinstance(actual, NominalType)):
        return None
    record = ctx.registry.get_record_for_type(actual)
    spans = (ctx.registry.get_method_overloads_with_parents(record, "__span__")
             if record is not None else [])
    if not spans or any(readonly_receiver_may_run(fi) for fi in spans):
        return None
    return readonly_receiver_reason(ctx, spans[0], None)


def credit_implicit_receiver_call(
        ctx: SemanticContext, recv: TpyExpr, obj_type: TpyType | None,
        callee: FunctionInfo | None, method: str, site: TpyExpr | TpyStmt, *,
        eager: bool = False, check_loans: bool = True,
        record: bool = True, handle_climbs: bool = False,
        label: str | None = None) -> None:
    """The receiver effects of a dunder call no call node spells.

    `callee` is the resolved dunder (found through the MRO); it decides
    whether the call mutates the receiver and whether it may invalidate
    loans into it. With None the caller has already decided the call
    mutates (an awaited coroutine handle, a protocol method with no
    FunctionInfo) and the method is looked up by name. A readonly receiver
    (read off `recv` itself) rejects a mutating call. `eager` marks the
    receiver directly rather than deferring a `self`-rooted one to Phase 2.
    `check_loans=False` when the caller asked `check_receiver_call_loans`
    itself, before registering a loan the call must not see (the for
    statement's own iteration loan). `record` as for
    `check_implicit_readonly_receiver`, `handle_climbs` as for
    `call_mutates_receiver`, `label` as for `check_receiver_call_loans`.
    """
    if record:
        record_implicit_call(ctx, site, callee, recv, method)
    else:
        record_member_instantiation(ctx, callee, obj_type, site)
    # Acceptance before the effect gate: an inferred-const callee writes
    # nothing, but a readonly receiver still needs it declared readonly.
    check_implicit_readonly_receiver(ctx, recv, callee, method, site,
                                     record=False, handle_climbs=handle_climbs)
    if callee is not None and not implicit_call_mutates_receiver(
            ctx, recv, callee, handle_climbs=handle_climbs):
        return
    if check_loans and obj_type is not None:
        check_receiver_call_loans(ctx, recv, obj_type, method, site,
                                  callee=callee, label=label)
    credit_receiver_mutation(ctx, recv, obj_type, method, callee=callee,
                             eager=eager)

