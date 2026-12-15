"""Returned aliases preserve parameter origins and emitted access independently."""

from dataclasses import replace
from tpyc.thir.testutil import passed_decls
from pathlib import Path

import pytest

from ..compilation_context import activate_compiler
from ..thir.testutil import _compile, _entry
from ..thir.nodes import (
    THIRConstructor, THIRBorrowedRecord, THIRCallableSignature, THIRFunction, THIRFunctionIdentity, THIRResolvedCallee,
)
from ..type_def_registry import ParamPassing
from ..typesys import Representation, INT32, NominalType, RefType
from ..mir_workspace import MIRCallWorkspace, analyze_call_workspace
from .call_contract import (
    signature_params,
    MIRCallSummary, MIRReturnOrigin, MIRSummaryState, result_problem, summary_problem,
)
from .definitions import MIRDefinitions
from .dependencies import MIRReferent, resolve_call_returns
from .presence import present_call
from .dump import dump_function
from .testutil import lower_constructor, lower_function
from .nodes import (
    MIRAlias, MIRAssign, MIRBodyId, MIRBorrow, MIRCall, MIRFunction, MIRNotCovered, MIRReturn, MIRPoint,
    MIRPlace, MIRStorageWrite, MIRStorageWriteMode,
)
from .shapes import MIRDeref
from .value import MIRField, MIRValidationError
from .retention import analyze_retention
from .scope_lifetime import inspect_scope_lifetimes
from .summaries import summarize_function
from .testutil import (
    no_layouts, compiled_definitions, bind_parameters, Reference, bound, execute, reslot, prepared,
    workspace_functions,
)
from .test_scope_inspection import scoped_loop
from .test_retention import CELL, SAVED
from .prepare import validate_function


SOURCE = '''from tpy import int32, readonly, pure, Own

class Cell:
    value: int32
    def __init__(self, value: int32):
        self.value = value
    def method(self) -> int32:
        saved = identity(self)
        saved.value = 32
        return self.value

class Caller:
    value: int32
    def __init__(self, value: int32):
        self.value = 0
        local = Cell(value)
        saved = identity(local)
        saved.value = 33
        self.value = local.value

def identity(cell: Cell) -> Cell:
    return cell

def choose(flag: bool, a: Cell, b: Cell) -> Cell:
    return a if flag else b

def exits(flag: bool, a: Cell, b: Cell) -> Cell:
    if flag:
        return a
    return b

def reseat(flag: bool, a: Cell, b: Cell) -> Cell:
    saved = a
    if flag:
        saved = b
    return saved

def independent(a: Cell, b: Cell) -> Cell:
    n = b.value
    return a

def writing(a: Cell, b: Cell) -> Cell:
    b.value = 9
    return a

def observe(cell: readonly[Cell]) -> readonly[Cell]:
    return cell

def readonly_choice(flag: bool, a: Cell, b: readonly[Cell]) -> readonly[Cell]:
    if flag:
        return a
    return b

def readonly_forward(cell: readonly[Cell]) -> readonly[Cell]:
    return observe(cell)

@readonly
def decorated(cell: Cell) -> readonly[Cell]:
    return cell

@pure
def pure_identity(cell: Cell) -> readonly[Cell]:
    return cell

def owned(value: int32) -> Own[Cell]:
    return Cell(value)

def forward(cell: Cell) -> Cell:
    return identity(cell)

def binding(flag: bool, a: Cell, b: Cell) -> int32:
    saved = choose(flag, a, b)
    saved.value = 31
    return saved.value

def permuted(flag: bool, a: Cell, b: Cell) -> Cell:
    return choose(flag, b, a)

def second(a: Cell, b: Cell) -> Cell:
    return identity(b)

def repeated(flag: bool, a: Cell) -> Cell:
    return permuted(flag, a, a)

def overwrite(a: Cell, b: Cell) -> Cell:
    holder = a
    saved = identity(holder)
    holder = identity(b)
    saved = identity(saved)
    return saved

def readonly_binding(a: Cell) -> int32:
    saved = observe(a)
    a.value = 17
    return saved.value

def forwarded_write(a: Cell, b: Cell) -> Cell:
    saved = writing(a, b)
    saved.value = 21
    return saved

def lazy(flag: bool, a: Cell, b: Cell) -> Cell:
    return identity(a) if flag else identity(b)

def local_storage(value: int32) -> int32:
    local = Cell(value)
    saved = identity(local)
    local.value = 23
    return saved.value

def loop(flag: bool, a: Cell, b: Cell) -> int32:
    saved = identity(a)
    while flag:
        saved = identity(b)
        flag = False
    return saved.value

def range_loop(a: Cell, b: Cell) -> int32:
    saved = identity(a)
    for i in range(2):
        saved = identity(b)
    return saved.value

def temporary() -> int32:
    saved = observe(Cell(1))
    return saved.value

def recursive(a: Cell) -> Cell:
    return recursive(a)

def tuple_result(a: Cell) -> tuple[Cell]:
    return (a,)

def optional_result(a: Cell) -> Cell | None:
    return a

class Outer:
    cell: Cell
    def __init__(self, value: int32):
        self.cell = Cell(value)

def projected(outer: Outer) -> Cell:
    return outer.cell
'''


Artifacts = tuple[dict[str, THIRFunction], dict[str, MIRFunction | MIRNotCovered], MIRDefinitions]


@pytest.fixture(scope="module")
def compiled():
    return _compile(SOURCE)


@pytest.fixture(scope="module")
def artifacts(compiled) -> Artifacts:
    compiler, modules = compiled
    with activate_compiler(compiler):
        _, ctx = compiler.generate_code_and_thir(_entry(modules))
        definitions = compiled_definitions(compiler, tuple(ctx.thir_constructors.values()))
        functions = {node.name: fn for node, fn in ctx.thir_functions.items()}
        bodies = {name: lower_function(fn, MIRBodyId("main", name), definitions=definitions)
                  for name, fn in functions.items()}
        return functions, bodies, definitions


@pytest.mark.parametrize("name, origins, readonly", [
    ("identity", {0}, False), ("choose", {1, 2}, False), ("exits", {1, 2}, False),
    ("reseat", {1, 2}, False), ("independent", {0}, False), ("writing", {0}, False),
    ("observe", {0}, True), ("readonly_choice", {1, 2}, True), ("pure_identity", {0}, True),
])
def test_leaf_return_origins(artifacts: Artifacts, name: str, origins: set[int], readonly: bool) -> None:
    functions, bodies, definitions = artifacts
    body = bodies[name]
    assert isinstance(body, MIRFunction), body
    validate_function(body)
    result = summarize_function(functions[name], body, prepared(body), definitions)
    assert result.state is MIRSummaryState.KNOWN, result.reason
    assert result.summary.returns == {MIRReturnOrigin(i) for i in origins}
    assert body.borrowed_result.readonly is readonly
    assert result.summary.callee.signature.borrowed_result == body.borrowed_result
    assert bool(result.summary.writes) is (name == "writing")
    assert "result borrowed " + ("readonly" if readonly else "mutable") in dump_function(body)
    deps = prepared(body).dependencies
    assert not isinstance(deps, MIRNotCovered)
    for block in body.blocks:
        if isinstance(block.terminator, MIRReturn):
            point = MIRPoint(block.id, len(block.statements))
            assert deps.active[point][MIRPlace(block.terminator.value)]


def test_owned_result_is_not_a_borrow(artifacts: Artifacts) -> None:
    # An `Own[Cell]` result is storage the body moves out: no borrowed
    # result and no return origins.
    functions, bodies, definitions = artifacts
    assert functions["owned"].resolved_callee.signature.borrowed_result is None
    body = bodies["owned"]
    assert isinstance(body, MIRFunction) and body.borrowed_result is None, body
    result = summarize_function(functions["owned"], body, prepared(body), definitions)
    assert result.state is MIRSummaryState.KNOWN, result.reason
    assert result.summary.returns == frozenset() and result.summary.borrowed_result is None


def test_decorated_result_preserves_emitted_access(artifacts: Artifacts) -> None:
    functions, bodies, definitions = artifacts
    assert bodies["decorated"].borrowed_result.readonly
    result = summarize_function(functions["decorated"], bodies["decorated"], prepared(bodies["decorated"]), definitions)
    # The declared readonly return agrees with the const parameter it returns.
    assert result.state is MIRSummaryState.KNOWN, result.reason


def test_borrowed_call_requires_known_callee(artifacts: Artifacts) -> None:
    _, bodies, _ = artifacts
    assert isinstance(bodies["forward"], MIRNotCovered)
    assert bodies["forward"].reason == "call needs finalized known summary"


def test_result_contract_rejects_missing_or_wrong_origins(artifacts: Artifacts) -> None:
    functions, bodies, definitions = artifacts
    summary = summarize_function(functions["identity"], bodies["identity"], prepared(bodies["identity"]), definitions).summary
    for origins, message in (
        (frozenset(), "missing or unexpected return origins"),
        (frozenset({MIRReturnOrigin(-1)}), "invalid return parameter"),
        (frozenset({MIRReturnOrigin(1)}), "invalid return parameter"),
        (frozenset({True}), "invalid call summary identity or facts"),
        (frozenset({0}), "invalid call summary identity or facts"),
    ):
        assert summary_problem(replace(summary, returns=origins), no_layouts()) == message
    readonly = summarize_function(functions["observe"], bodies["observe"], prepared(bodies["observe"]), definitions).summary
    # The readonly loan bound at the callee's own declared type.
    lent = tuple(replace(b, declared=t)
                 for b, t in zip(readonly.parameters, signature_params(summary.callee.signature)))
    assert summary_problem(replace(summary, parameters=lent), no_layouts()) == (
        "unsupported return origin type or access")


def test_return_access_is_validated_without_thir(artifacts: Artifacts) -> None:
    _, bodies, _ = artifacts
    body = bodies["decorated"]
    assert isinstance(body, MIRFunction)
    with pytest.raises(MIRValidationError, match="^unsupported return type or access$"):
        validate_function(replace(body, borrowed_result=None))
    body = bodies["observe"]
    with pytest.raises(MIRValidationError, match="^unsupported return type or access$"):
        validate_function(replace(body, borrowed_result=replace(body.borrowed_result, readonly=False)))
    body = bodies["identity"]
    returned = next(block.terminator.value for block in body.blocks if isinstance(block.terminator, MIRReturn))
    # The parameter it returns, lent readonly (and bound so): the result it returns stays mutable.
    slots = tuple(reslot(slot, readonly=True) if slot.id == returned else slot
                  for slot in body.slots)
    with pytest.raises(MIRValidationError, match="^borrowed return type or access mismatch$"):
        validate_function(bind_parameters(replace(body, slots=slots)))


def test_borrowed_return_requires_verified_layout(artifacts: Artifacts) -> None:
    body = artifacts[1]["identity"]
    with pytest.raises(MIRValidationError, match="missing borrowed return record layout"):
        validate_function(replace(body, records=()))


@pytest.mark.parametrize("generic", [False, True])
def test_result_contract_excludes_generic_and_protocol_records(generic: bool) -> None:
    typ = NominalType("Other", type_args=(INT32,) if generic else (),
                      is_protocol=not generic, _module_qname="test.Other")
    assert result_problem(typ, THIRBorrowedRecord(typ, False), Representation.REFERENCE) is not None


@pytest.mark.parametrize("name", ["choose", "exits", "reseat"])
@pytest.mark.parametrize("flag", [False, True])
def test_return_preserves_selected_identity(artifacts: Artifacts, name: str, flag: bool) -> None:
    _, bodies, _ = artifacts
    a, b = Reference(11), Reference(22)
    selected = b if flag and name == "reseat" or not flag and name != "reseat" else a
    assert execute(bodies[name], flag, a, b) == selected


@pytest.fixture(scope="module")
def workspace(artifacts: Artifacts, compiled) -> MIRCallWorkspace:
    with activate_compiler(compiled[0]):
        functions, _, definitions = artifacts
        # The constructors too: a construction calls its constructor's summary.
        constructors = tuple((MIRBodyId("main", f"{d.constructor.record_name}.__init__"), d.constructor)
                             for d in definitions.records.values()
                             if not isinstance(d, str) and isinstance(d.constructor, THIRConstructor))
        return analyze_call_workspace(
            tuple((MIRBodyId("main", n), fn) for n, fn in functions.items()) + constructors, definitions)


@pytest.mark.parametrize("name, roots", [
    ("forward", {0}), ("permuted", {1, 2}), ("repeated", {1}),
    ("second", {1}),
    ("readonly_forward", {0}),
    ("overwrite", {0}), ("forwarded_write", {0}), ("lazy", {1, 2}),
])
def test_workspace_return_substitution(workspace: MIRCallWorkspace, name: str, roots: set[int]) -> None:
    result = next(r for key, r in workspace.summaries.items() if key.name == name)
    assert result.state is MIRSummaryState.KNOWN, result.reason
    assert result.summary.returns == {MIRReturnOrigin(i) for i in roots}
    if name == "forwarded_write":
        assert {w.parameter for w in result.summary.writes} == {0, 1}


@pytest.mark.parametrize("name", ["binding", "readonly_binding", "local_storage", "loop", "range_loop"])
def test_call_results_are_live_alias_holders(workspace: MIRCallWorkspace, name: str) -> None:
    body = workspace_functions(workspace)[MIRBodyId("main", name)]
    assert isinstance(body, MIRFunction), body
    dependencies = prepared(body).dependencies
    assert not isinstance(dependencies, MIRNotCovered)
    # The calls returning a borrow (a construction fills owned storage).
    calls = [(block, index, stmt) for block in body.blocks for index, stmt in enumerate(block.statements)
             if isinstance(stmt, MIRAssign) and isinstance(stmt.value, MIRCall)
             and not body.slots[stmt.target.root.index].shape.is_storage]
    assert calls
    for block, index, stmt in calls:
        origins = dependencies.referents[MIRPoint(block.id, index + 1)][stmt.target]
        assert origins
        assert all(r.external is (name != "local_storage") for r in origins)
        assert all(not r.place.projections for r in origins)
    saved = next(slot for slot in body.slots if slot.name == "saved")
    assert saved.readonly is (name == "readonly_binding")
    assert "returns={" in dump_function(body)


def test_a_holder_of_a_temporary_argument_outlives_its_statement(workspace: MIRCallWorkspace) -> None:
    # `saved = observe(Cell(1))`: the binding's full expression owns the
    # temporary, which ends before `saved` is read.
    body = workspace_functions(workspace)[MIRBodyId("main", "temporary")]
    assert isinstance(body, MIRFunction), body
    result = inspect_scope_lifetimes(prepared(body))
    assert not isinstance(result, MIRNotCovered) and result.conflicts


@pytest.mark.parametrize("name, reason", [
    ("recursive", "recursive or recursion-dependent call"),
    ("tuple_result", "unsupported return type"),
    ("optional_result", "unsupported return type"),
])
def test_incomplete_result_evidence_stays_opaque(workspace: MIRCallWorkspace, name: str, reason: str) -> None:
    result = next(r for key, r in workspace.summaries.items() if key.name == name)
    assert result.state is MIRSummaryState.OPAQUE
    assert result.reason == reason


def test_a_member_result_borrows_the_member_place(workspace: MIRCallWorkspace) -> None:
    # `return outer.cell`: the result holder borrows the inline member.
    body = workspace_functions(workspace)[MIRBodyId("main", "projected")]
    assert isinstance(body, MIRFunction), body
    borrow, = (s for b in body.blocks for s in b.statements
               if isinstance(s, MIRAssign) and isinstance(s.value, MIRBorrow))
    assert borrow.value.source.projections[0] == MIRDeref()
    assert isinstance(borrow.value.source.projections[-1], MIRField)
    returned, = (b.terminator.value for b in body.blocks if isinstance(b.terminator, MIRReturn))
    assert returned == borrow.target.root


def test_alias_of_kept_local_storage_publishes_nothing(workspace: MIRCallWorkspace) -> None:
    # `saved` aliases `local` through the call's returned borrow; `local` is
    # storage the body keeps to its end, so neither the write through it nor
    # the read through `saved` is the caller's.
    result = next(r for key, r in workspace.summaries.items() if key.name == "local_storage")
    assert result.state is MIRSummaryState.KNOWN, result.reason
    assert result.summary.writes == frozenset() and result.summary.returns == frozenset()


@pytest.mark.parametrize("name", ["loop", "range_loop"])
def test_borrowed_origin_joins_across_a_back_edge(workspace: MIRCallWorkspace, name: str) -> None:
    # `saved` enters the loop borrowing `a` and leaves the loop body borrowing
    # `b`: after the loop, where the entry edge and the back edge join, it may
    # borrow either.
    result = next(r for key, r in workspace.summaries.items() if key.name == name)
    assert result.state is MIRSummaryState.KNOWN, result.reason
    assert result.summary.writes == frozenset() and result.summary.returns == frozenset()
    body = workspace_functions(workspace)[MIRBodyId("main", name)]
    saved = next(s.id for s in body.slots if s.name == "saved")
    a, b = (MIRReferent(MIRPlace(next(s.id for s in body.slots if s.name == n)), external=True) for n in "ab")
    deps = prepared(body).dependencies
    exit_block = next(block for block in body.blocks if isinstance(block.terminator, MIRReturn))
    joined = deps.referents[MIRPoint(exit_block.id, len(exit_block.statements))][MIRPlace(saved)]
    assert joined == {a, b}
    origins = {ref for refs in deps.referents.values() for leaf, values in refs.items()
               if leaf.root == saved for ref in values}
    assert origins == {a, b}


def test_imported_return_roots_are_substituted(tmp_path: Path) -> None:
    (tmp_path / "helper.py").write_text(SOURCE[:SOURCE.index("def binding")])
    compiler, modules = _compile('''from helper import Cell, identity as imported
def caller(flag: bool, a: Cell, b: Cell) -> Cell:
    return imported(b)
''', extra_lib_dirs=[tmp_path])
    with activate_compiler(compiler):
        functions = []
        constructors = []
        for module in modules:
            if module.name not in ("main", "helper"):
                continue
            _, ctx = compiler.generate_code_and_thir(module)
            functions.extend((MIRBodyId(module.name, fn.name), fn) for fn in ctx.thir_functions.values())
            constructors.extend(ctx.thir_constructors.values())
        result = analyze_call_workspace(tuple(functions), MIRDefinitions(tuple(constructors)))
        summary = next(v for k, v in result.summaries.items() if k.name == "caller")
        assert summary.state is MIRSummaryState.KNOWN, summary.reason
        assert summary.summary.returns == {MIRReturnOrigin(2)}


def test_returned_holder_participates_in_storage_analysis(workspace: MIRCallWorkspace) -> None:
    body = workspace_functions(workspace)[MIRBodyId("main", "local_storage")]
    local = next(s for s in body.slots if s.name == "local")
    value = next(s for s in body.slots if s.name == "value")
    saved = next(s for s in body.slots if s.name == "saved")
    # Replace storage after the call; a content write alone does not end its loans.
    built, = (s.value for b in body.blocks for s in b.statements
              if isinstance(s, MIRAssign) and isinstance(s.value, MIRCall) and body.slots[s.target.root.index].shape.is_storage)
    blocks = tuple(replace(block, statements=tuple(
        MIRAssign(MIRPlace(local.id, (MIRDeref(),)), replace(built, arguments=(value.id,)),
                  storage_write=MIRStorageWrite(MIRStorageWriteMode.IN_PLACE, local.id))
        if isinstance(stmt, MIRAssign) and stmt.target.projections else stmt
        for stmt in block.statements)) for block in body.blocks)
    changed = replace(body, blocks=blocks)
    retention = analyze_retention(prepared(changed))
    assert not isinstance(retention, MIRNotCovered)
    assert any(conflict.holder == MIRPlace(saved.id) for conflict in retention.conflicts)
    original = analyze_retention(prepared(body))
    assert not isinstance(original, MIRNotCovered) and not original.conflicts
    scope = inspect_scope_lifetimes(prepared(body))
    assert not isinstance(scope.ends, MIRNotCovered)
    assert scope.conflicts == () and not scope.freshness


def test_call_result_retains_storage_across_scope_exit() -> None:
    body, observed = scoped_loop("record")
    ref = THIRBorrowedRecord(CELL, False)
    callee = THIRResolvedCallee(THIRFunctionIdentity("retention", "identity"),
                                THIRCallableSignature((RefType(CELL),), RefType(CELL), ref, passed_decls((RefType(CELL),), (ParamPassing.MUT_REF,)),
                                                      Representation.REFERENCE))
    summary = MIRCallSummary(callee, (bound(RefType(CELL), ParamPassing.MUT_REF, ref=ref),),
                             frozenset({0}), frozenset(), frozenset(), frozenset({MIRReturnOrigin(0)}), frozenset(), True)
    blocks = tuple(replace(block, statements=tuple(
        replace(stmt, value=MIRCall(summary, (stmt.value.source,)))
        if isinstance(stmt, MIRAssign) and stmt.target == MIRPlace(SAVED) and isinstance(stmt.value, MIRAlias)
        else stmt for stmt in block.statements)) for block in body.blocks)
    changed = replace(body, blocks=blocks, call_summaries=(*body.call_summaries, summary))
    assert any(isinstance(stmt, MIRAssign) and isinstance(stmt.value, MIRCall)
               for block in changed.blocks for stmt in block.statements)
    actual = inspect_scope_lifetimes(prepared(changed))
    assert not isinstance(actual.conflicts, MIRNotCovered)
    assert len(actual.conflicts) == 1 and actual.conflicts[0].holder == observed
    assert actual.conflicts == inspect_scope_lifetimes(prepared(body)).conflicts


@pytest.mark.parametrize("damage", ["projected", "scalar", "readonly"])
def test_call_result_target_is_validated(workspace: MIRCallWorkspace, damage: str) -> None:
    body = workspace_functions(workspace)[MIRBodyId("main", "readonly_binding" if damage == "readonly" else "binding")]
    block, index, stmt = next((block, index, stmt) for block in body.blocks
                              for index, stmt in enumerate(block.statements)
                              if isinstance(stmt, MIRAssign) and isinstance(stmt.value, MIRCall))
    if damage == "readonly":
        changed = bind_parameters(replace(body, slots=tuple(reslot(s, readonly=False) if s.id == stmt.target.root else s
                                            for s in body.slots)))
        message = "call result type or access mismatch"
    else:
        if damage == "projected":
            a = next(s for s in body.slots if s.name == "a")
            target = MIRPlace(a.id, (MIRDeref(), body.records[0].fields[0]))
            message = "call needs whole result holder"
        else:
            target = MIRPlace(next(s.id for s in body.slots if s.type == INT32))
            message = "call result type or access mismatch"
        statements = (*block.statements[:index], replace(stmt, target=target), *block.statements[index + 1:])
        changed = replace(body, blocks=tuple(replace(b, statements=statements) if b.id == block.id else b
                                             for b in body.blocks))
    with pytest.raises(MIRValidationError, match=message):
        validate_function(changed)


def test_missing_actual_origin_is_not_an_empty_result(workspace: MIRCallWorkspace) -> None:
    body = workspace_functions(workspace)[MIRBodyId("main", "binding")]
    call = next(stmt.value for block in body.blocks for stmt in block.statements
                if isinstance(stmt, MIRAssign) and isinstance(stmt.value, MIRCall))
    slots = {s.id: s for s in body.slots}
    assert resolve_call_returns(present_call(call, frozenset(), slots), {}, slots, body.record_layouts) is None


def test_scalar_summary_cannot_claim_borrowed_origins(workspace: MIRCallWorkspace) -> None:
    result = next(r for key, r in workspace.summaries.items() if key.name == "readonly_binding")
    assert result.state is MIRSummaryState.KNOWN
    assert summary_problem(replace(result.summary, returns=frozenset({MIRReturnOrigin(0)})), no_layouts()) == (
        "missing or unexpected return origins")


def test_method_and_constructor_callers(workspace: MIRCallWorkspace) -> None:
    compiler, modules = _compile(SOURCE)
    _, ctx = compiler.generate_code_and_thir(_entry(modules))
    definitions = compiled_definitions(compiler, tuple(ctx.thir_constructors.values()))
    method = next(fn for node, fn in ctx.thir_functions.items() if node.name == "method")
    constructor = next(fn for fn in ctx.thir_constructors.values() if fn.record_name == "Caller")
    bodies = (
        lower_function(method, MIRBodyId("main", "method"),
                       definitions=definitions, summaries=workspace.summaries),
        lower_constructor(constructor, MIRBodyId("main", "Caller"),
                          definitions=definitions, summaries=workspace.summaries),
    )
    for body in bodies:
        assert isinstance(body, MIRFunction), body
        deps = prepared(body).dependencies
        assert not isinstance(deps, MIRNotCovered)
        saved = next(s for s in body.slots if s.name == "saved")
        assert any(MIRPlace(saved.id) in holders for holders in deps.active.values())
