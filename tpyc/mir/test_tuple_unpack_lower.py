"""A per-target tuple unpack over a place lowers as its target writes; the
sources MIR cannot read in place refuse with their own reason."""

import pytest

from ..thir import nodes as th
from ..thir.testutil import _compile, _entry
from ..compilation_context import activate_compiler
from ..mir_workspace import analyze_call_workspace
from .collect import call_definitions
from .nodes import MIRFunction, MIRNotCovered
from .testutil import compiled_definitions, workspace_functions


SOURCE = '''from tpy import int32, nocopy, readonly

@nocopy
class Cell:
    value: int32
    xs: list[int32]
    def __init__(self, value: int32):
        self.value = value
        self.xs = [value]

def items(cell: readonly[Cell]) -> readonly[list[int32]]:
    return cell.xs

def discard(t: tuple[Cell, int32]) -> int32:
    _, _ = t
    return t[1]

def pair(v: int32) -> tuple[int32, int32]:
    return (v, v + 1)

def held(v: int32) -> int32:
    a, n = pair(v)
    return a + n

def planned(t: tuple[Cell, int32], value: int32) -> int32:
    a, n = t
    answer = n
    for c in items(Cell(value)):
        answer += c
    return answer + a.value

def held_planned(v: int32, value: int32) -> int32:
    a, n = pair(v)
    answer = n
    for c in items(Cell(value)):
        answer += c
    return answer + a

def rebound_planned(value: int32) -> int32:
    cells = (Cell(1),)
    cells = (Cell(2),)
    answer = cells[0].value
    for c in items(Cell(value)):
        answer += c
    return answer
'''


Artifacts = tuple[dict[str, th.THIRFunction], dict[str, 'MIRFunction | MIRNotCovered']]


@pytest.fixture(scope="module")
def artifacts() -> Artifacts:
    compiler, modules = _compile(SOURCE)
    with activate_compiler(compiler):
        entry = _entry(modules)
        _, ctx = compiler.generate_code_and_thir(entry)
        definitions = compiled_definitions(compiler, tuple(ctx.thir_constructors.values()))
        workspace = analyze_call_workspace(call_definitions(ctx, entry.name), definitions)
    fns = {node.name: fn for node, fn in ctx.thir_functions.items()}
    bodies = {key.declaration.split("@")[0]: body for key, body in workspace_functions(workspace).items()}
    return fns, bodies


def _unpack(fn: th.THIRFunction) -> th.THIRTupleUnpack:
    return next(s for s in fn.body if isinstance(s, th.THIRTupleUnpack))


def test_all_discard_unpack_lowers(artifacts: Artifacts) -> None:
    assert _unpack(artifacts[0]["discard"]).writes == ()
    assert isinstance(artifacts[1]["discard"], MIRFunction)


def test_held_source_refuses_with_its_reason(artifacts: Artifacts) -> None:
    assert _unpack(artifacts[0]["held"]).holder is not None
    result = artifacts[1]["held"]
    assert isinstance(result, MIRNotCovered)
    assert result.node_kind == "THIRTupleUnpack"
    assert result.reason == "unpack source held in a temporary is unsupported"


def test_unpack_beside_a_planned_temporary_lowers(
        artifacts: Artifacts) -> None:
    # The loop head's named argument needs a complete temporary plan, which
    # the unpack before it must not make unplannable.
    fn = artifacts[0]["planned"]
    assert _unpack(fn).holder is None
    assert fn.temp_plan is not None and fn.temp_plan.placements
    assert isinstance(artifacts[1]["planned"], MIRFunction)


@pytest.mark.parametrize("name", ["held_planned", "rebound_planned"])
def test_holder_and_tuple_target_unpacks_stay_unplanned(
        artifacts: Artifacts, name: str) -> None:
    # Only a per-target unpack without a holder is planned: the holder line
    # and a tuple target's element binds declare no temporaries the plan
    # places, so a body with one beside a planned temporary is unplanned.
    fn = artifacts[0][name]
    unpack = _unpack(fn)
    assert unpack.holder is not None or unpack.tuple_target is not None
    assert fn.temp_plan is None
