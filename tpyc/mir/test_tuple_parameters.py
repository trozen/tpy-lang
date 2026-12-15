"""Tuple parameter payloads keep value snapshots and borrowed referent identity."""

from dataclasses import replace

import pytest

from ..compilation_context import activate_compiler
from ..thir import nodes as th
from ..thir.testutil import passed_param
from ..thir.testutil import _compile, _entry
from ..thir.validate import THIRValidationError, validate_function as validate_thir
from ..type_def_registry import ParamPassing
from ..typesys import INT32, TupleType
from .testutil import lower_function
from .nodes import MIRBodyId, MIRFunction, MIRNotCovered
from .value import MIRFieldId, MIRValidationError
from .testutil import Reference, TupleValue, execute, reslot
from .prepare import validate_function


SOURCE = """\
from tpy import int32, readonly, Own
class Cell:
    value: int32
    def __init__(self, value: int32):
        self.value = value
    def method(self, pair: tuple[Cell]) -> int32:
        saved = pair[0]
        saved.value = 8
        return pair[0].value
class Observer:
    value: int32
    def __init__(self, pair: tuple[Cell]):
        saved = pair[0]
        saved.value = 9
        self.value = pair[0].value
class Outer:
    inner: Cell
    def __init__(self, value: int32):
        self.inner = Cell(value)
def mutable(pair: tuple[Cell], other: Cell) -> int32:
    saved = pair[0]
    other.value = 17
    saved.value = 18
    return pair[0].value
def mixed(pair: tuple[int32, bool, Cell]) -> int32:
    saved = pair[-1]
    if pair[1]:
        saved.value = 19
    return pair[0]
def duplicate(pair: tuple[Cell, Cell]) -> int32:
    saved = pair[0]
    pair[1].value = 20
    return saved.value
def readonly_capture(pair: readonly[tuple[Cell]], writer: Cell) -> int32:
    saved = pair[0]
    writer.value = 21
    return saved.value
def inferred_readonly(pair: tuple[Cell], writer: Cell) -> int32:
    saved = pair[0]
    writer.value = 22
    return saved.value
def mixed_access(pair: tuple[readonly[Cell], Cell]) -> int32:
    saved = pair[0]
    pair[1].value = 23
    return saved.value
def copy_tuple(pair: tuple[Cell, int32], other: Cell) -> int32:
    saved = pair
    pair[0].value = 24
    other.value = 26
    return saved[0].value
def readonly_copy(pair: readonly[tuple[Cell, int32]], other: Cell) -> int32:
    saved = pair
    other.value = 24
    return saved[0].value
def scalar_copy(pair: tuple[int32, bool]) -> int32:
    saved = pair
    current = pair
    current = (2, False)
    return saved[0]
def nested(pair: tuple[Outer]) -> int32:
    pair[0].inner.value = 25
    return pair[0].inner.value
def owned(pair: Own[tuple[Cell]]) -> int32:
    return pair[0].value
def owned_element(pair: tuple[Own[Cell]]) -> int32:
    return pair[0].value
def field_capture(o: readonly[Outer], writer: Cell) -> int32:
    saved = o.inner
    writer.value = 21
    return saved.value
def reseated(pair: tuple[Cell], other: Cell) -> int32:
    saved = pair[0]
    saved.value = 27
    saved = other
    saved.value = 28
    return pair[0].value
"""

Artifacts = tuple[dict[str, th.THIRFunction], tuple[th.THIRConstructor, ...]]


@pytest.fixture(scope="module")
def compiled():
    return _compile(SOURCE)


@pytest.fixture(scope="module")
def artifacts(compiled) -> Artifacts:
    compiler, modules = compiled
    with activate_compiler(compiler):
        emitted, ctx = compiler.generate_code_and_thir(_entry(modules))
        assert emitted
        return ({node.name: fn for node, fn in ctx.thir_functions.items()}, tuple(ctx.thir_constructors.values()))


def lower(fn: th.THIRFunction) -> MIRFunction:
    result = lower_function(fn, MIRBodyId("tuple_parameters", fn.name))
    assert isinstance(result, MIRFunction), result
    return result


@pytest.mark.parametrize("same", [False, True])
def test_capture_preserves_shared_identity(artifacts: Artifacts, same: bool) -> None:
    functions, _ = artifacts
    fn = lower(functions["mutable"])
    cell = fn.slots[0].shape.elements[0].type
    value = MIRFieldId(cell, "value")
    heap = {1: {value: 1}, 2: {value: 2}}
    assert execute(fn, TupleValue((Reference(1),)), Reference(1 if same else 2), heap=heap) == 18
    assert heap[2][value] == (2 if same else 17)


# An undeclared tuple parameter the body only reads is not made readonly: const is declared only.
@pytest.mark.parametrize("name,written,readonly", [("readonly_capture", 21, True), ("inferred_readonly", 22, False)])
def test_readonly_capture_observes_another_writer(artifacts: Artifacts, name: str, written: int,
                                                  readonly: bool) -> None:
    functions, _ = artifacts
    fn = lower(functions[name])
    value = MIRFieldId(fn.slots[0].shape.elements[0].type, "value")
    assert next(slot for slot in fn.slots if slot.name == "saved").readonly is readonly
    assert execute(fn, TupleValue((Reference(1),)), Reference(1), heap={1: {value: 1}}) == written


def test_mixed_scalar_snapshots_and_negative_index(artifacts: Artifacts) -> None:
    functions, _ = artifacts
    fn = lower(functions["mixed"])
    value = MIRFieldId(fn.slots[0].shape.elements[-1].type, "value")
    assert functions["mixed"].body[0].init.tuple_index == 2
    heap = {1: {value: 1}}
    assert execute(fn, TupleValue((5, True, Reference(1))), heap=heap) == 5
    assert heap[1][value] == 19


@pytest.mark.parametrize("name,written", [("duplicate", 20), ("mixed_access", 23)])
@pytest.mark.parametrize("same", [False, True])
def test_duplicate_and_mixed_access_referents(artifacts: Artifacts, name: str, written: int, same: bool) -> None:
    functions, _ = artifacts
    fn = lower(functions[name])
    value = MIRFieldId(fn.slots[0].shape.elements[0].type, "value")
    heap = {1: {value: 1}, 2: {value: 2}}
    assert execute(fn, TupleValue((Reference(1), Reference(1 if same else 2))), heap=heap) == (
        written if same else 1)


def test_parameter_tuple_copies_and_nested_paths(artifacts: Artifacts) -> None:
    functions, _ = artifacts
    fn = lower(functions["copy_tuple"])
    value = MIRFieldId(fn.slots[0].shape.elements[0].type, "value")
    assert execute(fn, TupleValue((Reference(1), 1)), Reference(1), heap={1: {value: 1}}) == 26
    assert execute(fn, TupleValue((Reference(1), 1)), Reference(2), heap={1: {value: 1}, 2: {value: 2}}) == 24
    assert execute(lower(functions["scalar_copy"]), TupleValue((24, True))) == 24
    nested = lower(functions["nested"])
    outer = nested.slots[0].shape.elements[0].type
    assert execute(nested, TupleValue((Reference(1),)), heap={1: {MIRFieldId(outer, "inner"): {value: 1}}}) == 25


def test_parameter_facts_reach_method_and_constructor(artifacts: Artifacts) -> None:
    functions, constructors = artifacts
    for body in (functions["method"], next(c for c in constructors if c.record_name == "Observer")):
        assert body.params[0].tuple_layout is not None
        # The element alias binds the parameter's element itself, the read
        # its reassignment twin converts.
        decl = body.body[0]
        assert isinstance(decl.init, th.THIRSubscript) and decl.init.tuple_index == 0
        assert isinstance(decl.init.receiver, th.THIRName) and decl.init.receiver.name == "pair"


@pytest.mark.parametrize("name", ["owned", "owned_element"])
def test_owned_tuple_parameters_remain_uncovered(artifacts: Artifacts, name: str) -> None:
    functions, _ = artifacts
    assert functions[name].params[0].tuple_layout is None
    assert isinstance(lower_function(functions[name], MIRBodyId("tuples", name)), MIRNotCovered)


def test_readonly_auto_copy_keeps_its_source_access(artifacts: Artifacts) -> None:
    functions, _ = artifacts
    # The `auto` copy of a declared-readonly tuple parameter holds the same
    # `const Cell*` the parameter does: the copy is a borrow tuple whose
    # one source is const, so its payload fact is readonly and the copy
    # still aliases the parameter's referent.
    fn = lower(functions["readonly_copy"])
    saved = next(slot for slot in fn.slots if slot.name == "saved")
    assert saved.shape.elements[0].readonly
    value = MIRFieldId(fn.slots[0].shape.elements[0].type, "value")
    heap = {1: {value: 1}}
    assert execute(fn, TupleValue((Reference(1), 5)), Reference(1), heap=heap) == 24


def test_capture_representation_and_readonly_are_verified(artifacts: Artifacts) -> None:
    functions, _ = artifacts
    # The element alias through a tuple parameter binds as its reassignment
    # twin does, which names no stored member; a field alias does.
    fn = functions["field_capture"]
    decl = fn.body[0]
    assert decl.storage_borrow is not None
    bad = replace(fn, body=(replace(decl, init=replace(decl.init, form=th.Form.BORROW)), *fn.body[1:]))
    with pytest.raises(THIRValidationError, match="storage borrow disagrees"):
        validate_thir(bad)
    # MIR refuses a forged element read: the element alias read bare
    # (no deref of the element it binds).
    rc = functions["readonly_capture"]
    rdecl = rc.body[0]
    assert isinstance(rdecl.init, th.THIRSubscript) and rdecl.init.deref
    forged = replace(rc, body=(replace(rdecl, init=replace(rdecl.init, deref=False)), *rc.body[1:]))
    assert isinstance(lower_function(forged, MIRBodyId("tuples", "bad")), MIRNotCovered)
    mir = lower(fn)
    holder = next(slot for slot in mir.slots if slot.name == "saved")
    with pytest.raises(MIRValidationError, match="borrow increases access"):
        validate_function(replace(mir, slots=tuple(reslot(s, readonly=False) if s == holder else s for s in mir.slots)))


def test_parameter_layout_is_required_and_cannot_increase_access(artifacts: Artifacts) -> None:
    functions, _ = artifacts
    fn = functions["readonly_capture"]
    param = fn.params[0]
    missing = replace(fn, params=(replace(param, tuple_layout=None), *fn.params[1:]))
    assert isinstance(lower_function(missing, MIRBodyId("tuples", "missing")), MIRNotCovered)
    layout = replace(param.tuple_layout, elements=(replace(param.tuple_layout.elements[0], readonly=False),))
    bad = replace(fn, params=(replace(param, tuple_layout=layout), *fn.params[1:]))
    with pytest.raises(THIRValidationError, match="invalid tuple member fact"):
        validate_thir(bad)
    assert isinstance(lower_function(bad, MIRBodyId("tuples", "bad")), MIRNotCovered)


def test_empty_tuple_parameter_at_internal_boundary() -> None:
    # Empty tuple source syntax retains its frontend gate; its IR payload has no elements.
    fn = th.THIRFunction("empty", (passed_param("pair", TupleType(()), tuple_layout=th.THIRTupleLayout(()), passing=ParamPassing.CONST_REF),),
                         INT32, (th.THIRReturn(th.THIRLiteral(INT32, 1)),), th.THIRFunctionLayout())
    validate_thir(fn)
    assert execute(lower(fn), TupleValue(())) == 1


def test_rebound_tuple_element_writes_each_referent(artifacts: Artifacts) -> None:
    # A rebound element capture is a reseatable pointer over the raw element
    # (`Cell* saved = std::get<0>(pair);`): the member's place all the same.
    functions, _ = artifacts
    fn = lower(functions["reseated"])
    value = MIRFieldId(fn.slots[0].shape.elements[0].type, "value")
    heap = {1: {value: 1}, 2: {value: 2}}
    assert execute(fn, TupleValue((Reference(1),)), Reference(2), heap=heap) == 27
    assert heap[2][value] == 28
