"""`init_has_effects` over storage shapes no placeholder of a test case
reaches on its own: an open array extent decides (MAYBE). And the cycle
walk it and MOVE share (`typesys.CycleWalk`): a record met again while its
own answer is in progress leaves nothing stored that the assumption
decided."""

from __future__ import annotations

from ..compilation_context import activate_compiler
from ..thir.testutil import _compile, _entry
from ..typesys import CycleWalk
from .init_effects import InitEffects, init_has_effects

SOURCE = """\
from tpy import Array, ValueType, int32

class Noisy(ValueType):
    v: int32
    def __init__(self, v: int32 = 0) -> None:
        print("noisy", v)
        self.v = v

class Quiet(ValueType):
    v: int32
    def __init__(self, v: int32 = 0) -> None:
        self.v = v

def arrays[N: int](a: Array[Noisy, N], b: Array[Noisy, 0],
                   c: Array[Noisy, 2], d: Array[Quiet, N]) -> None:
    pass

def tuples[N: int](t: tuple[Array[Noisy, N], int32],
                   u: tuple[Array[Noisy, 2], Array[Noisy, N]]) -> None:
    pass
"""


def _param_types(fn: str) -> tuple:
    compiler, modules = _compile(SOURCE)
    func = next(f for f in _entry(modules).ast.functions if f.name == fn)
    return compiler, dict(func.params)


def test_open_extent_is_maybe() -> None:
    compiler, params = _param_types("arrays")
    with activate_compiler(compiler):
        assert init_has_effects(params["a"])[0] is InitEffects.MAYBE
        assert init_has_effects(params["b"])[0] is InitEffects.NO
        effects, rec = init_has_effects(params["c"])
        assert effects is InitEffects.YES and rec is not None
        assert rec.name == "Noisy"
        assert init_has_effects(params["d"])[0] is InitEffects.NO


def test_open_extent_inside_a_tuple() -> None:
    compiler, params = _param_types("tuples")
    with activate_compiler(compiler):
        assert init_has_effects(params["t"])[0] is InitEffects.MAYBE
        # A concrete element that builds wins over the open one.
        assert init_has_effects(params["u"])[0] is InitEffects.YES


def test_cycle_walk_stores_no_assumed_answer() -> None:
    # `a` reaches `b`, `b` reaches `a` again; `a` has effects of its own,
    # found after `b` answered under the assumption that `a` has none.
    reaches = {"a": ["b"], "b": ["a"]}
    own = {"a": True, "b": False}
    stored: dict[str, bool] = {}
    walk = CycleWalk()

    def ask(k: str) -> bool:
        if k in stored:
            return stored[k]

        def compute() -> bool:
            found = False
            for n in reaches[k]:
                found = ask(n) or found
            return found or own[k]

        return walk.visit(k, compute, False,
                          lambda r: stored.__setitem__(k, r), lambda r: r)

    assert ask("a") is True
    assert "b" not in stored
    assert stored["a"] is True
    assert ask("b") is True
