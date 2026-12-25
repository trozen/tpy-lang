"""A per-function state snapshot never clones a parse node or a FunctionInfo.

`SemanticContext.save_function_state` deep-copies `FunctionTrackingState` and
the restore installs that copy, so a cloned node would silently break every
consumer that reaches one by identity -- a `is` compare, or a fact stamped on
a node for a later phase to read off the body's own node. The same holds for
the registry `FunctionInfo`s a call edge points at, which Phase-2 mutation
propagation reads by identity. The containers around them must still be
copies, or a nested def's mutations would leak back into the enclosing scope.

The live scope, namespaces and function node (`LIVE_HANDLE_FIELDS`) come back
as themselves for a second reason: the enclosing analysis goes on binding into
them after the restore, so a copy would take bindings nothing else can see.

The oracle here walks the state itself rather than calling the seeding the
snapshot uses: a route the seeding fails to walk has to show up as a clone,
which it cannot do if both sides of the comparison are collected by it.
"""

from tpyc.sema.settled import Kind, Settled
import dataclasses
import re
from copy import deepcopy
from enum import Enum

from ..identity_map import IdentityMap, IdentitySet
from ..parse import nodes as N
from ..parse.nodes import is_parse_node
from ..placement import PlacementTable
from ..diagnostics import Diagnostic, DiagnosticLevel, Scope
from ..namespace import ConstantKind, Namespace
from ..prescan import LiteralLocals
from ..thir.testutil import _compile, _entry
from ..typesys import (INT32, FunctionInfo, MutationCallEdge, TypeRegistry,
                       PendingGenericInstanceInfo, RecordInfo, TpyType)
from .alias_rebind import BindKind
from .pending_num import DeferredIntOp
from .source_records import LeafPermission, SinkRead
from .context import (BindingProvenance, BorrowKind, BorrowTracker,
                      ConsumeCause, ConstantReads,
                      CompTarget, FunctionTrackingState, LoanInfo,
                      NestedMutationMark, NonOwningNotes, OwnIterMove,
                      CopyWords, PendingLocal, Operand, PendingOperation,
                      SemanticContext, SitedKey,
                      LIVE_HANDLE_FIELDS)
from .storage_walk import StorageKey
from .takings import Taking


class _Recorder:
    """A recorder closure as the analyzers write one: it holds the node it
    records on."""

    def __init__(self, node: N.TpyExpr) -> None:
        self.node = node

    def __call__(self, _elem: TpyType) -> None:
        pass


def _pending_copy(source: N.TpyName) -> CopyWords:
    """A copy warning the walk registered for settlement to emit."""
    return CopyWords(source.name, source, source, (),
                       DiagnosticLevel.WARNING,
                       lambda note: "copies B into owned storage" + note,
                       None)


def _placement() -> PlacementTable:
    table = PlacementTable()
    table.record(N.TpyPassStmt(), {'b': INT32})
    table.record(N.TpyIf(N.TpyName("c"), [], []), {'r': INT32}, per_arm=True)
    table.back_at_entry('e')
    return table


def _pending_operation() -> PendingOperation:
    return PendingOperation(
        N.TpyBinOp(N.TpyName("a"), "==", N.TpyName("b")),
        Operand(INT32), Operand(INT32))


def _populated() -> FunctionTrackingState:
    """A state holding a parse node in every shape the walk has to reach."""
    stmt = N.TpyPassStmt()
    stmt2 = N.TpyPassStmt()
    expr = N.TpyName("x")
    func = N.TpyFunction("f", [], None, [])
    loc = N.SourceLocation(line=3)
    call = N.TpyMethodCall(N.TpyName("obj"), "m", [])
    tracker = BorrowTracker()
    # A node behind a plain attribute of a state object, not in a container.
    tracker.current_stmt = N.TpyPassStmt()
    # A loan names the binding site its source resolved to.
    tracker.loans[StorageKey.of_name("xs")] = {
        "v": LoanInfo(BorrowKind.ALIAS, source_sites=(N.TpyPassStmt(),))}
    pre_analyzed: IdentityMap = IdentityMap()
    pre_analyzed[call] = [INT32]
    binds: IdentityMap = IdentityMap()
    binds[N.TpyVarDecl("y", None, expr)] = BindKind.RVALUE
    gates: IdentityMap = IdentityMap()
    gates[N.TpyPassStmt()] = frozenset({'p'})
    frame_rebinds: IdentityMap = IdentityMap()
    frame_rebinds[N.TpyVarDecl("g", None, None)] = None
    rewrites: IdentityMap = IdentityMap()
    rewrites[expr] = (stmt, N.TpyBoolLiteral(True))
    nested = N.TpyNestedDef(func)
    escapes: IdentitySet = IdentitySet([nested])
    captured_defs: IdentityMap = IdentityMap()
    captured_defs[N.TpyLambda([], N.TpyName("h"))] = {'h': nested}
    return FunctionTrackingState(
        current_function=func,
        body_root=func,
        compound_stack=[stmt],
        decided_rewrites=rewrites,
        base_init_calls=[(N.TpyMethodCall(N.TpyName("Base"), "__init__", []),
                          "Base.__init__(self, ...)")],
        super_del_call=N.TpyMethodCall(N.TpyName("super"), "__del__", []),
        pending_loop_vars={'i': PendingLocal(INT32, (stmt,), stmt2,
                                             head_first=True)},
        write_history={'x': [(INT32, expr, stmt)]},
        nested_def_nodes={'f': [nested]},
        nested_def_escapes=escapes,
        closure_captured_defs=captured_defs,
        pending_yield_root_checks=[(expr, INT32, loc)],
        pending_view_storage_checks=[(expr, INT32, loc, INT32, False)],
        unread_coro_locals={'c': stmt},
        consume_causes={'it': (ConsumeCause.TRAVERSAL, N.TpyName("it"))},
        var_decl_by_name={'x': N.TpyVarDecl("x", None, None)},
        first_bindings={'w': (N.TpyVarDecl("w", None, None),)},
        fresh_bindings={'v': [(N.TpyVarDecl("v", None, None), INT32)]},
        placement=_placement(),
        literal_locals=LiteralLocals(single_stores={'s': N.TpyName("v")}),
        pending_return_borrows=[
            {'b': ("return b", [(N.TpyReturn(N.TpyName("b")), None)])}],
        # Fields whose annotation says nothing about what they hold.
        pre_analyzed_method_args=pre_analyzed,
        bind_kinds=binds,
        gate_sites=gates,
        frame_rebind_sites=frame_rebinds,
        genexpr_source_loans=((StorageKey.of_name("g"), LoanInfo(
            BorrowKind.ITER, source_sites=(N.TpyPassStmt(),))),),
        binding_provenance={'t': BindingProvenance(borrow_source_roots=(
            frozenset({SitedKey(StorageKey.of_name("r"), stmt2)})))},
        nested_mutation_marks=[NestedMutationMark(
            StorageKey.of_name("xs"), through_field=False, structural=False,
            via_element=True, receiver=False,
            callee=FunctionInfo(name="callee", params=[], return_type=INT32),
            slot=0)],
        frame_binding_nodes={'g': [N.TpyVarDecl("g", None, None)]},
        pass_scoped_frames={'g': N.TpyPassStmt()},
        pending_elem_type_fields=[(N.TpyName("comp"), 'result_elem_type')],
        pending_composite_exprs=[N.TpyName("z")],
        pending_container_exprs=[N.TpyName("ys")],
        pending_num_deferred=[DeferredIntOp(N.TpyName("p"), (INT32,),
                                            lambda _types: None)],
        pending_num_splices=[N.TpyName("q")],
        int_tparam_reads=[(N.TpyName("n"), N.TpyName("n"))],
        awaiting_container=[(1, N.TpyName("ys"))],
        pending_operations=[_pending_operation()],
        enclosing_operations=[_pending_operation()],
        after_list_resolution=[(INT32, _Recorder(N.TpyName("rows")))],
        arm_decl_sites=[(N.TpyIf(N.TpyName("c"), [], []), "r",
                         N.TpyVarDecl("r", None, N.TpyName("c")))],
        borrow_tracker=tracker,
        owning_reads=[OwnIterMove("b", N.TpyName("b"), N.TpyName("c")),
                      _pending_copy(N.TpyName("e"))],
        kept_reads=[N.TpyName("kr")],
        tuple_sinks=[SinkRead(N.TpyName("t"), INT32)],
        union_landings=IdentityMap([(N.TpyName("u"),
                                     {("value", None): {(): INT32}})]),
        body_takings=IdentityMap([(N.TpyName("v"), {("value", None): Taking(
            N.TpyName("w"), INT32, frozenset())})]),
        body_settled=IdentityMap([(N.TpyName("s"), {("value", None): {
            (): Settled(N.TpyIntLiteral(1), INT32, "A", Kind.CHECK)}})]),
        noted_places=[N.TpyFieldAccess(N.TpyName("np"), "f")],
        nonowning_sites={'a': NonOwningNotes([(N.TpyName("b"), None)])},
        comp_targets=[CompTarget("b", N.TpyName("comp"), 0, 1)],
        current_call_edges=[MutationCallEdge(
            callee_fi=FunctionInfo(name="callee", params=[], return_type=INT32),
            param_map={})],
        current_awaited_subframes=[
            FunctionInfo(name="awaited", params=[], return_type=INT32)],
        # A node and a FunctionInfo behind an ordinary class, which no
        # annotation of a node type announces.
        pending_generic_instances={1: PendingGenericInstanceInfo(
            instance_id=1, variable_name="g",
            record_info=RecordInfo(name="R", fields=[]),
            type_params=[], inferred={},
            expr=N.TpyCall(N.TpyName("R"), []))},
        current_ns=_namespace_with_function(),
        own_ns=_namespace_with_function(),
        current_scope=Scope(namespace=_namespace_with_function()),
        constant_reads=ConstantReads(
            frozenset((ConstantKind.FINAL,)), loc, None, None,
            N.TpyName("k"), "Final variable 'K'", loc),
    )


def _namespace_with_function() -> Namespace:
    ns = Namespace()
    ns.bind_function(FunctionInfo(name="bound", params=[], return_type=INT32))
    return ns


# Every field of `_populated()` that holds a parse node or a FunctionInfo.
# The equality below turns a new field that could hold one into a test
# failure, so it cannot start being cloned unnoticed.
_FIXTURE_FIELDS = {
    'current_function', 'body_root', 'compound_stack', 'decided_rewrites',
    'base_init_calls',
    'super_del_call', 'pending_loop_vars', 'write_history', 'nested_def_nodes',
    'nested_def_escapes', 'closure_captured_defs',
    'pending_yield_root_checks',
    'pending_view_storage_checks',
    'unread_coro_locals', 'consume_causes', 'var_decl_by_name', 'first_bindings',
    'fresh_bindings', 'placement',
    'literal_locals',
    'pending_return_borrows',
    'pre_analyzed_method_args', 'bind_kinds', 'gate_sites',
    'frame_rebind_sites', 'binding_provenance', 'genexpr_source_loans',
    'nested_mutation_marks',
    'frame_binding_nodes',
    'pass_scoped_frames',
    'pending_elem_type_fields', 'pending_composite_exprs',
    'pending_container_exprs', 'arm_decl_sites',
    'pending_num_deferred', 'pending_num_splices', 'int_tparam_reads',
    'awaiting_container',
    'after_list_resolution', 'pending_operations', 'enclosing_operations',
    'borrow_tracker', 'owning_reads', 'kept_reads', 'tuple_sinks',
    'union_landings', 'body_takings', 'body_settled',
    'noted_places',
    'nonowning_sites',
    'comp_targets',
    'current_call_edges', 'current_awaited_subframes',
    'pending_generic_instances', 'current_ns', 'own_ns', 'current_scope',
    'constant_reads',
}

# Classes that cannot hold a parse node or a FunctionInfo, however they are
# nested: a field built only out of these is the one shape the fixture may
# skip. Anything else counts as able to hold one -- including a bare `list`,
# an `object`, and any class not named here -- so a new node-holding field
# fails this guard instead of slipping past it.
_LEAF_VALUE_NAMES = {
    'str', 'int', 'float', 'bool', 'bytes', 'None',
    'SourceLocation',   # a position, the one non-node record nodes carry
    'TpyType',          # deliberately not carried by identity; see the seeder
    'TryTier', 'ValueRange', '_ClassConstantSentinel', 'LiteralValue',
    'LoopClauseEdges',  # sets of names only
    'StorageKey',       # a name and member names
    'OwnSlot',          # a param name and an element index
    'ViewTypeFamily',   # a static descriptor of the str / bytes family
    'InPlaceWrites',    # name -> name sets only
    'NonOwningBind',    # a line and element indices
    'Diagnostic',       # a message, a level and a SourceLocation
    'SemanticError',    # a message and a SourceLocation
}
_CONTAINER_NAMES = {'list', 'dict', 'set', 'frozenset', 'tuple'}


def _fields_that_can_hold_a_node() -> set[str]:
    """Fields the fixture has to populate -- every one whose annotation is not
    built purely out of leaf value classes. A bare container name with no
    argument (`list`, `IdentityMap`) says nothing about its contents, so it
    is not a leaf either."""
    found: set[str] = set()
    for f in dataclasses.fields(FunctionTrackingState):
        text = str(f.type)
        words = set(re.findall(r"\w+", text))
        bare_container = text.strip() in _CONTAINER_NAMES
        if bare_container or (words - _CONTAINER_NAMES) - _LEAF_VALUE_NAMES:
            found.add(f.name)
    return found


def _reachable_identities(value: object, seen: 'set[int] | None' = None,
                          found: 'dict | None' = None) -> dict:
    """Every parse node and FunctionInfo reachable from `value`, by id.

    Written out in full on purpose: it is the oracle the snapshot's own
    seeding is checked against, so it shares no code with it.
    """
    if seen is None:
        seen = set()
    if found is None:
        found = {}
    if isinstance(value, (str, bytes, bytearray, int, float, complex, bool,
                          type(None), type, Enum)):
        return found
    key = id(value)
    if key in seen:
        return found
    seen.add(key)
    if is_parse_node(value) or isinstance(value, FunctionInfo):
        found[key] = value
    elif isinstance(value, TpyType):
        pass
    elif isinstance(value, IdentityMap):
        for entry_key, entry in value.items():
            _reachable_identities(entry_key, seen, found)
            _reachable_identities(entry, seen, found)
    elif isinstance(value, IdentitySet):
        for member in value:
            _reachable_identities(member, seen, found)
    elif isinstance(value, dict):
        for entry_key, entry in value.items():
            _reachable_identities(entry_key, seen, found)
            _reachable_identities(entry, seen, found)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            _reachable_identities(item, seen, found)
    else:
        for item in vars(value).values() if hasattr(value, '__dict__') else ():
            _reachable_identities(item, seen, found)
        for cls in type(value).__mro__:
            for name in getattr(cls, '__slots__', ()):
                _reachable_identities(getattr(value, name, None), seen, found)
    return found


def test_fixture_covers_every_field_that_can_hold_a_node() -> None:
    assert _fields_that_can_hold_a_node() == _FIXTURE_FIELDS
    # Covered in name only is not covered: each field has to REACH a node or
    # a FunctionInfo, which a default-constructed object would not (and which
    # being merely truthy does not say).
    state = _populated()
    for name in sorted(_FIXTURE_FIELDS):
        assert _reachable_identities(getattr(state, name)), name


def test_the_copy_holds_no_cloned_node() -> None:
    state = _populated()
    before = _reachable_identities(vars(state))
    copied = deepcopy(state)
    after = _reachable_identities(vars(copied))
    # Same ids, both states alive: every object the copy holds IS the one the
    # original held.
    assert len(after) == len(before)
    for key, obj in after.items():
        assert key in before, f"{type(obj).__name__} in the copy is a clone"
    # The routes only an object-descending walk reaches.
    assert copied.borrow_tracker.current_stmt is state.borrow_tracker.current_stmt
    assert (copied.current_call_edges[0].callee_fi
            is state.current_call_edges[0].callee_fi)
    assert copied.current_awaited_subframes[0] is state.current_awaited_subframes[0]
    # The placement table copies each field as the store it replaced
    # (docs/ARCHITECTURE.md "Placement table"): the per-statement maps are the very
    # ones, the settle list is the copy's own over the same dicts, and the
    # names' sites and entry backing are its own.
    assert copied.placement.ahead is state.placement.ahead
    assert copied.placement.arms is state.placement.arms
    assert copied.placement.front_maps is not state.placement.front_maps
    assert all(a is b for a, b in zip(copied.placement.front_maps,
                                      state.placement.front_maps,
                                      strict=True))
    assert copied.placement.front_sites is not state.placement.front_sites
    assert copied.placement.entry_backed is not state.placement.entry_backed
    assert copied.placement.entry_backed == state.placement.entry_backed == {'e'}
    assert copied.owning_reads[1].source is state.owning_reads[1].source
    assert (copied.pending_generic_instances[1].expr
            is state.pending_generic_instances[1].expr)
    assert (copied.current_ns.lookup("bound").func_infos[0]
            is state.current_ns.lookup("bound").func_infos[0])


def test_the_live_handles_come_back_as_themselves() -> None:
    state = _populated()
    field_names = {f.name for f in dataclasses.fields(FunctionTrackingState)}
    assert LIVE_HANDLE_FIELDS <= field_names
    copied = deepcopy(state)
    for name in sorted(LIVE_HANDLE_FIELDS):
        live = getattr(state, name)
        # An unset handle would make the identity check below vacuous.
        assert live is not None, name
        assert getattr(copied, name) is live, name


def test_snapshot_still_copies_the_containers() -> None:
    state = _populated()
    copied = deepcopy(state)
    assert copied is not state
    assert copied.compound_stack is not state.compound_stack
    assert copied.nested_def_nodes is not state.nested_def_nodes
    assert copied.write_history is not state.write_history
    assert copied.borrow_tracker is not state.borrow_tracker
    # The dict-of-lists is the shape a shallow copy would get wrong: the
    # snapshot must not share the inner list with the live state.
    assert copied.write_history['x'] is not state.write_history['x']
    # The copy's tracker stamps its loans from the copy's own scope.
    assert copied.borrow_tracker.binder_of.__self__ is copied
    copied.compound_stack.append(N.TpyPassStmt())
    copied.write_history['x'].append((INT32, N.TpyName("y"), N.TpyPassStmt()))
    assert len(state.compound_stack) == 1
    assert len(state.write_history['x']) == 1


def test_a_trial_keeps_a_registered_copy_on_its_source() -> None:
    """A copy warning registered in the function state while a trial runs
    survives the restore on the source it speaks for (by identity), and
    what the rejected candidate reported goes with the trial."""
    ctx = SemanticContext(TypeRegistry(), Scope())
    source = N.TpyName("x")
    ctx.func.owning_reads.append(_pending_copy(source))
    with ctx.trial_scope():
        ctx.diagnostics.append(
            Diagnostic(DiagnosticLevel.ERROR, "trial candidate rejected"))
    assert ctx.diagnostics == []
    (held,) = ctx.func.owning_reads
    assert isinstance(held, CopyWords) and held.source is source


# The loop variable's copy into `eat`'s Own parameter is registered when the
# Regime C lambda trial on the next line snapshots and restores the state.
_TRIAL_AFTER_HELD_COPY = """\
from tpy import Fn, Own, int32, dispatch


class B:
    def __init__(self, v: int32) -> None:
        self.v = v


def eat(x: Own[B]) -> int32:
    return x.v


@dispatch
def m[T, U](f: Fn[[T], U], xs: list[T]) -> int32:
    return len(xs)


@dispatch
def m[T, U](f: Fn[[T, T], U], xs: list[T]) -> int32:
    return 2 * len(xs)


def run(bs: list[B]) -> None:
    ys: list[int32] = [1, 2]
    for x in bs:
        print(eat(x))
        print(m(lambda a: a + 1, ys))
"""


def test_a_lambda_trial_keeps_the_loop_copy_warned() -> None:
    _compiler, modules = _compile(_TRIAL_AFTER_HELD_COPY)
    ctx = _entry(modules).analyzer.ctx
    warned = [d for d in ctx.diagnostics
              if d.message.startswith("copies B into owned storage")]
    assert len(warned) == 1
    perms = [leaf.permission for key, record in ctx.source_records.items()
             if isinstance(key, N.TpyName) and key.name == "x"
             for leaf in record.leaves.values()]
    assert perms == [LeafPermission.WARNED]
