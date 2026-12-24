"""The tuple-element-vs-singleton sweep.

Element `i` of a tuple at a position behaves as its type does there on its own
(docs/PITFALLS.md `tuple-equals-scalar`). A cell is one program; most positions
have two, `S` with the single value and `T` with the value in a tuple. The grid
is eight element forms over six positions; the `x` row holds what does not fit
it (unpacks, yields, loops, closures).
"""

from __future__ import annotations

import re

from sweeps.survey import Built, Sweep

PRELUDE = '''from typing import Iterator
from tpy import Own, int32, nocopy


class Cell:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


@nocopy
class NCell:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Other:
    def __init__(self) -> None:
        pass


def sink(x: Own[Cell]) -> int32:
    return x.n

'''

CELLS: dict[str, str] = {}

# ------------------------------------------------------------ borrow (ref)
CELLS["borrow__param__S"] = '''
def probe_fn(p: Cell) -> None:
    p.n = 9

def main() -> None:
    b = Cell(1)
    probe_fn(b)
    print(b.n)
'''
CELLS["borrow__param__T"] = '''
def probe_fn(p: tuple[Cell, int32]) -> None:
    p[0].n = 9

def main() -> None:
    b = Cell(1)
    probe_fn((b, 1))
    print(b.n)
'''
CELLS["borrow__return__S"] = '''
def probe_fn(b: Cell) -> Cell:
    return b

def main() -> None:
    b = Cell(1)
    r = probe_fn(b)
    r.n = 9
    print(b.n)
'''
CELLS["borrow__return__T"] = '''
def probe_fn(b: Cell) -> tuple[Cell, int32]:
    return (b, 1)

def main() -> None:
    b = Cell(1)
    r = probe_fn(b)
    r[0].n = 9
    print(b.n)
'''
CELLS["borrow__field__S"] = '''
class H:
    probe_f: Cell

    def __init__(self, v: Cell) -> None:
        self.probe_f = v

def main() -> None:
    b = Cell(1)
    h = H(b)
    h.probe_f.n = 9
    print(b.n)
'''
CELLS["borrow__field__T"] = '''
class H:
    probe_f: tuple[Cell, int32]

    def __init__(self, v: tuple[Cell, int32]) -> None:
        self.probe_f = v

def main() -> None:
    b = Cell(1)
    h = H((b, 1))
    h.probe_f[0].n = 9
    print(b.n)
'''
CELLS["borrow__collection__S"] = '''
def main() -> None:
    b = Cell(1)
    probe_xs: list[Cell] = []
    probe_xs.append(b)
    probe_xs[0].n = 9
    print(b.n)
'''
CELLS["borrow__collection__T_lit"] = '''
def main() -> None:
    b = Cell(1)
    probe_xs: list[tuple[Cell, int32]] = []
    probe_xs.append((b, 1))
    probe_xs[0][0].n = 9
    print(b.n)
'''
CELLS["borrow__collection__T_local"] = '''
def main() -> None:
    b = Cell(1)
    probe_xs: list[tuple[Cell, int32]] = []
    t = (b, 1)
    probe_xs.append(t)
    probe_xs[0][0].n = 9
    print(b.n)
'''
CELLS["borrow__collection__T_call"] = '''
def mk(b: Cell) -> tuple[Cell, int32]:
    return (b, 1)

def main() -> None:
    b = Cell(1)
    probe_xs: list[tuple[Cell, int32]] = []
    probe_xs.append(mk(b))
    probe_xs[0][0].n = 9
    print(b.n)
'''
CELLS["borrow__local__S"] = '''
def main() -> None:
    b = Cell(1)
    probe_loc = b
    probe_loc.n = 9
    print(b.n)
'''
CELLS["borrow__local__T"] = '''
def main() -> None:
    b = Cell(1)
    probe_loc = (b, 1)
    probe_loc[0].n = 9
    print(b.n)
'''
CELLS["borrow__global__S"] = '''
V = Cell(1)
probe_g: Cell = V

def main() -> None:
    probe_g.n = 9
    print(V.n)
'''
CELLS["borrow__global__T"] = '''
V = Cell(1)
probe_g: tuple[Cell, int32] = (V, 1)

def main() -> None:
    probe_g[0].n = 9
    print(V.n)
'''

# ------------------------------------------------------------ Own[T] (ref)
CELLS["own__param__S"] = '''
def probe_fn(x: Own[Cell]) -> int32:
    return sink(x)

def main() -> None:
    print(probe_fn(Cell(1)))
'''
CELLS["own__param__T"] = '''
def probe_fn(p: tuple[Own[Cell], int32]) -> int32:
    x, k = p
    return sink(x) + k

def main() -> None:
    print(probe_fn((Cell(1), 1)))
'''
CELLS["own__return__S"] = '''
def probe_fn() -> Own[Cell]:
    return Cell(1)

def main() -> None:
    r = probe_fn()
    r.n = 9
    print(sink(r))
'''
CELLS["own__return__T"] = '''
def probe_fn() -> tuple[Own[Cell], int32]:
    return (Cell(1), 1)

def main() -> None:
    x, k = probe_fn()
    x.n = 9
    print(sink(x) + k)
'''
CELLS["own__field__S"] = '''
class H:
    probe_f: Own[Cell]

    def __init__(self) -> None:
        self.probe_f = Cell(1)

def main() -> None:
    print(H().probe_f.n)
'''
CELLS["own__field__T"] = '''
class H:
    probe_f: tuple[Own[Cell], int32]

    def __init__(self) -> None:
        self.probe_f = (Cell(1), 1)

def main() -> None:
    print(H().probe_f[0].n)
'''
CELLS["own__collection__S"] = '''
def main() -> None:
    probe_xs: list[Own[Cell]] = []
    probe_xs.append(Cell(1))
    print(probe_xs[0].n)
'''
CELLS["own__collection__T"] = '''
def main() -> None:
    probe_xs: list[tuple[Own[Cell], int32]] = []
    probe_xs.append((Cell(1), 1))
    print(probe_xs[0][0].n)
'''
CELLS["own__local__S"] = '''
def main() -> None:
    probe_loc: Own[Cell] = Cell(1)
    print(probe_loc.n)
'''
CELLS["own__local__T"] = '''
def main() -> None:
    probe_loc: tuple[Own[Cell], int32] = (Cell(1), 1)
    print(probe_loc[0].n)
'''
CELLS["own__global__S"] = '''
probe_g: Own[Cell] = Cell(1)

def main() -> None:
    print(probe_g.n)
'''
CELLS["own__global__T"] = '''
probe_g: tuple[Own[Cell], int32] = (Cell(1), 1)

def main() -> None:
    print(probe_g[0].n)
'''

# ------------------------------------------------------------ mixed Own+borrow
# No singleton twin: the twins are the `own` and `borrow` rows.
_MK_MIXED = '''
def mk(b: Cell) -> tuple[Own[Cell], Cell]:
    return (Cell(1), b)
'''
CELLS["mixed__param__T_consume"] = '''
def probe_fn(p: tuple[Own[Cell], Cell]) -> int32:
    o, b = p
    b.n = 77
    return sink(o)

def main() -> None:
    b = Cell(1)
    print(probe_fn((Cell(2), b)), b.n)
'''
CELLS["mixed__param__T_read"] = '''
def probe_fn(p: tuple[Own[Cell], Cell]) -> int32:
    p[1].n = 77
    return p[0].n

def main() -> None:
    b = Cell(1)
    print(probe_fn((Cell(2), b)), b.n)
'''
CELLS["mixed__param__T_write_own"] = '''
def probe_fn(p: tuple[Own[Cell], Cell]) -> int32:
    p[0].n = 99
    return p[0].n

def main() -> None:
    b = Cell(1)
    print(probe_fn((Cell(2), b)), b.n)
'''
CELLS["mixed__return__T"] = _MK_MIXED + '''
def main() -> None:
    b = Cell(2)
    o, x = mk(b)
    x.n = 9
    o.n = 5
    print(b.n, sink(o))
'''
CELLS["mixed__field__T"] = _MK_MIXED + '''
class H:
    probe_f: tuple[Cell, Cell]

    def __init__(self, b: Cell) -> None:
        self.probe_f = mk(b)

def main() -> None:
    b = Cell(2)
    h = H(b)
    h.probe_f[1].n = 9
    print(b.n)
'''
CELLS["mixed__collection__T_call"] = _MK_MIXED + '''
def main() -> None:
    b = Cell(2)
    probe_xs: list[tuple[Cell, Cell]] = []
    probe_xs.append(mk(b))
    probe_xs[0][1].n = 9
    print(b.n)
'''
CELLS["mixed__collection__T_local"] = _MK_MIXED + '''
def main() -> None:
    b = Cell(2)
    probe_xs: list[tuple[Cell, Cell]] = []
    t = mk(b)
    probe_xs.append(t)
    probe_xs[0][1].n = 9
    print(b.n)
'''
CELLS["mixed__local__T"] = _MK_MIXED + '''
def main() -> None:
    b = Cell(2)
    probe_loc = mk(b)
    probe_loc[1].n = 9
    probe_loc[0].n = 5
    print(b.n, probe_loc[0].n)
'''
CELLS["mixed__global__T"] = _MK_MIXED + '''
V = Cell(2)
probe_g: tuple[Cell, Cell] = mk(V)

def main() -> None:
    probe_g[1].n = 9
    print(V.n)
'''

# ------------------------------------------------------------ value rows
# Every tuple program comes in both read shapes -- `T_sub` binds `t[0]`,
# `T_unpack` binds `x, k = t` -- and both bind the element to a `probe_x`
# local before printing it. The binding is the point: for an
# immutable value the rule is about whether the read takes a view or a copy.
_VALUE_ROWS = (
    ("value", "int32", "7"),
    ("bigint", "int", "2**70"),
    ("str", "str", '"hello"'),
    ("bytes", "bytes", 'b"hello"'),
)


def _read(src: str, how: str, indent: str = "    ") -> str:
    if how == "sub":
        return (f"{indent}probe_x = {src}[0]\n"
                f"{indent}print(probe_x, {src}[1])")
    return f"{indent}probe_x, k = {src}\n{indent}print(probe_x, k)"


for _row, _ann, _lit in _VALUE_ROWS:
    CELLS[f"{_row}__param__S"] = f'''
def probe_fn(p: {_ann}) -> None:
    print(p)

def run(v: {_ann}) -> None:
    probe_fn(v)

def main() -> None:
    run({_lit})
'''
    CELLS[f"{_row}__return__S"] = f'''
def probe_fn(v: {_ann}) -> {_ann}:
    return v

def main() -> None:
    print(probe_fn({_lit}))
'''
    CELLS[f"{_row}__field__S"] = f'''
class H:
    probe_f: {_ann}

    def __init__(self, v: {_ann}) -> None:
        self.probe_f = v

def main() -> None:
    print(H({_lit}).probe_f)
'''
    CELLS[f"{_row}__collection__S"] = f'''
def run(v: {_ann}) -> None:
    probe_xs: list[{_ann}] = []
    probe_xs.append(v)
    print(probe_xs[0])

def main() -> None:
    run({_lit})
'''
    CELLS[f"{_row}__local__S"] = f'''
def run(v: {_ann}) -> None:
    probe_loc: {_ann} = v
    print(probe_loc)

def main() -> None:
    run({_lit})
'''
    CELLS[f"{_row}__global__S"] = f'''
probe_g: {_ann} = {_lit}

def main() -> None:
    print(probe_g)
'''
    for _how in ("sub", "unpack"):
        CELLS[f"{_row}__param__T_{_how}"] = f'''
def probe_fn(p: tuple[{_ann}, int32]) -> None:
{_read("p", _how)}

def run(v: {_ann}) -> None:
    probe_fn((v, 1))

def main() -> None:
    run({_lit})
'''
        CELLS[f"{_row}__return__T_{_how}"] = f'''
def probe_fn(v: {_ann}) -> tuple[{_ann}, int32]:
    return (v, 1)

def main() -> None:
    r = probe_fn({_lit})
{_read("r", _how)}
'''
        CELLS[f"{_row}__field__T_{_how}"] = f'''
class H:
    probe_f: tuple[{_ann}, int32]

    def __init__(self, v: {_ann}) -> None:
        self.probe_f = (v, 1)

def main() -> None:
    h = H({_lit})
{_read("h.probe_f", _how)}
'''
        CELLS[f"{_row}__collection__T_{_how}"] = f'''
def run(v: {_ann}) -> None:
    probe_xs: list[tuple[{_ann}, int32]] = []
    probe_xs.append((v, 1))
{_read("probe_xs[0]", _how)}

def main() -> None:
    run({_lit})
'''
        CELLS[f"{_row}__local__T_{_how}"] = f'''
def run(v: {_ann}) -> None:
    probe_loc: tuple[{_ann}, int32] = (v, 1)
{_read("probe_loc", _how)}

def main() -> None:
    run({_lit})
'''
        CELLS[f"{_row}__global__T_{_how}"] = f'''
probe_g: tuple[{_ann}, int32] = ({_lit}, 1)

def main() -> None:
{_read("probe_g", _how)}
'''

# ------------------------------------------------------------ nocopy (ref)
# The `borrow` row over a `@nocopy` record. A copy of one is a compile error,
# so a position that silently copies a `Cell` is refused here.
for _name in [n for n in CELLS if n.startswith("borrow__")]:
    CELLS["nocopy__" + _name[len("borrow__"):]] = re.sub(
        r"\bCell\b", "NCell", CELLS[_name])

# ------------------------------------------------------------ x: off-grid positions
# A borrowed reference element at the positions a grid does not hold.
_G = '''
def g(b: Cell) -> tuple[Cell, int32]:
    return (b, 1)
'''
CELLS["x__unpack_local__T"] = '''
def main() -> None:
    b = Cell(1)
    t = (b, 1)
    x, k = t
    x.n = 9
    print(b.n, k)
'''
CELLS["x__unpack_call__T"] = _G + '''
def main() -> None:
    b = Cell(1)
    x, k = g(b)
    x.n = 9
    print(b.n, k)
'''
CELLS["x__unpack_relay__T"] = _G + '''
def relay(b: Cell) -> tuple[Cell, int32]:
    return g(b)

def main() -> None:
    b = Cell(1)
    x, k = relay(b)
    x.n = 9
    print(b.n, k)
'''
CELLS["x__unpack_live_own__S"] = '''
def mk() -> Own[Cell]:
    return Cell(1)

def main() -> None:
    t = mk()
    x = t
    x.n = 9
    print(t.n)
'''
CELLS["x__unpack_live_own__T"] = '''
def mk() -> tuple[Own[Cell], int32]:
    return (Cell(1), 1)

def main() -> None:
    t = mk()
    x, k = t
    x.n = 9
    print(t[0].n, k)
'''
CELLS["x__unpack_live_literal__T"] = '''
def main() -> None:
    t = (Cell(1), 1)
    x, k = t
    x.n = 9
    print(t[0].n, k)
'''
CELLS["x__unpack_field__T"] = '''
class H:
    f: tuple[Cell, int32]

    def __init__(self) -> None:
        self.f = (Cell(1), 1)

def main() -> None:
    h = H()
    x, k = h.f
    x.n = 9
    print(h.f[0].n, k)
'''
CELLS["x__rebind_unpack__S"] = '''
def main() -> None:
    b = Cell(1)
    a = b
    a = Cell(5)
    a.n = 6
    print(b.n)
'''
CELLS["x__rebind_unpack__T"] = _G + '''
def main() -> None:
    b = Cell(1)
    x, k = g(b)
    x = Cell(5)
    x.n = 6
    print(b.n, k)
'''
CELLS["x__swap__T"] = '''
def main() -> None:
    first = Cell(1)
    second = Cell(2)
    probe_a = first
    probe_b = second
    probe_a, probe_b = probe_b, probe_a
    probe_a.n = 9
    print(first.n, second.n)
'''
CELLS["x__return_two__T"] = '''
def pick(a: Cell, b: Cell) -> tuple[Cell, Cell]:
    return (b, a)

def main() -> None:
    a = Cell(1)
    b = Cell(2)
    x, y = pick(a, b)
    x.n = 8
    y.n = 9
    print(a.n, b.n)
'''
CELLS["x__method_return__S"] = '''
class H:
    b: Cell

    def __init__(self) -> None:
        self.b = Cell(1)

    def get(self) -> Cell:
        return self.b

def main() -> None:
    h = H()
    probe_loc = h.get()
    probe_loc.n = 9
    print(h.b.n)
'''
CELLS["x__method_return__T"] = '''
class H:
    t: tuple[Cell, int32]

    def __init__(self) -> None:
        self.t = (Cell(1), 1)

    def get(self) -> tuple[Cell, int32]:
        return self.t

def main() -> None:
    h = H()
    probe_loc = h.get()
    probe_loc[0].n = 9
    print(h.t[0].n)
'''
CELLS["x__yield__S"] = '''
def gen(b: Cell) -> Iterator[Cell]:
    yield b

def main() -> None:
    b = Cell(1)
    for probe_loc in gen(b):
        probe_loc.n = 9
    print(b.n)
'''
CELLS["x__yield_unpack__T"] = '''
def gen(b: Cell) -> Iterator[tuple[Cell, int32]]:
    yield (b, 1)

def main() -> None:
    b = Cell(1)
    for x, k in gen(b):
        x.n = 9
    print(b.n)
'''
CELLS["x__yield_whole__T"] = '''
def gen(b: Cell) -> Iterator[tuple[Cell, int32]]:
    yield (b, 1)

def main() -> None:
    b = Cell(1)
    for probe_loc in gen(b):
        probe_loc[0].n = 9
    print(b.n)
'''
CELLS["x__yield_repack__T"] = '''
def mk() -> tuple[Own[Cell], int32]:
    return (Cell(1), 1)

def gen() -> Iterator[tuple[Cell, int32]]:
    t = mk()
    yield (t[0], t[1])
    print(t[0].n)

def main() -> None:
    for x, k in gen():
        x.n = 9
'''
CELLS["x__for__S"] = '''
def main() -> None:
    ys = [Cell(1), Cell(2)]
    for bx in ys:
        bx.n = 9
    print(ys[0].n, ys[1].n)
'''
CELLS["x__for_unpack__T"] = '''
def main() -> None:
    xs = [(Cell(1), 1), (Cell(2), 2)]
    for bx, k in xs:
        bx.n = 9 + k
    print(xs[0][0].n, xs[1][0].n)
'''
CELLS["x__enumerate__T"] = '''
def main() -> None:
    ys = [Cell(1), Cell(2)]
    for i, bx in enumerate(ys):
        bx.n = 9 + i
    print(ys[0].n, ys[1].n)
'''
CELLS["x__zip__T"] = '''
def main() -> None:
    ys = [Cell(1), Cell(2)]
    zs = [Cell(3), Cell(4)]
    for x, y in zip(ys, zs):
        x.n = y.n + 10
    print(ys[0].n, ys[1].n)
'''
CELLS["x__dict_items__T"] = '''
def main() -> None:
    d = {"a": Cell(1)}
    for k, v in d.items():
        v.n = 9
    print(d["a"].n)
'''
CELLS["x__closure__S"] = '''
def main() -> None:
    b = Cell(1)
    probe_loc = b

    def inner() -> None:
        probe_loc.n = 9

    inner()
    print(b.n)
'''
CELLS["x__closure__T"] = '''
def main() -> None:
    b = Cell(1)
    probe_loc = (b, 1)

    def inner() -> None:
        probe_loc[0].n = 9

    inner()
    print(b.n)
'''
CELLS["x__walrus__S"] = '''
def g1(b: Cell) -> Cell:
    return b

def main() -> None:
    b = Cell(1)
    if (r := g1(b)).n == 1:
        r.n = 9
    print(b.n)
'''
CELLS["x__walrus__T"] = _G + '''
def main() -> None:
    b = Cell(1)
    if (t := g(b))[1] == 1:
        t[0].n = 9
    print(b.n)
'''
CELLS["x__finally_return__S"] = '''
def g1(b: Cell) -> Cell:
    try:
        return b
    finally:
        b.n = 7

def main() -> None:
    b = Cell(1)
    probe_loc = g1(b)
    print(probe_loc.n)
    probe_loc.n = 9
    print(b.n)
'''
CELLS["x__finally_return__T"] = '''
def g2(b: Cell) -> tuple[Cell, int32]:
    try:
        return (b, 1)
    finally:
        b.n = 7

def main() -> None:
    b = Cell(1)
    probe_loc = g2(b)
    print(probe_loc[0].n)
    probe_loc[0].n = 9
    print(b.n)
'''
CELLS["x__read_elem__S"] = '''
def main() -> None:
    ys = [Cell(1), Cell(2)]
    probe_loc = ys[0]
    probe_loc.n = 9
    print(ys[0].n)
'''
CELLS["x__read_elem__T"] = '''
def main() -> None:
    xs = [(Cell(1), 1), (Cell(2), 2)]
    probe_loc = xs[0]
    probe_loc[0].n = 9
    print(xs[0][0].n)
'''
CELLS["x__optional_elem__S"] = '''
def main() -> None:
    b = Cell(1)
    x: Cell | None = b
    if x is not None:
        x.n = 9
    print(b.n)
'''
CELLS["x__optional_elem__T"] = '''
def main() -> None:
    b = Cell(1)
    t: tuple[Cell | None, int32] = (b, 1)
    x = t[0]
    if x is not None:
        x.n = 9
    print(b.n)
'''
CELLS["x__nested__T"] = '''
def main() -> None:
    b = Cell(1)
    probe_loc = (1, (b, 2))
    probe_loc[1][0].n = 9
    print(b.n)
'''
CELLS["x__dict_value__S"] = '''
def main() -> None:
    b = Cell(1)
    d: dict[str, Cell] = {}
    d["a"] = b
    d["a"].n = 9
    print(b.n)
'''
CELLS["x__dict_value__T"] = '''
def main() -> None:
    b = Cell(1)
    d: dict[str, tuple[Cell, int32]] = {}
    d["a"] = (b, 1)
    d["a"][0].n = 9
    print(b.n)
'''
CELLS["x__own_arg__S"] = '''
def take(x: Own[Cell]) -> int32:
    return x.n

def main() -> None:
    b = Cell(1)
    print(take(b))
    b.n = 9
    print(b.n)
'''
CELLS["x__own_arg__T"] = '''
def take(p: Own[tuple[Cell, int32]]) -> int32:
    return p[0].n

def main() -> None:
    b = Cell(1)
    t = (b, 1)
    print(take(t))
    b.n = 9
    print(b.n)
'''
CELLS["x__method_param__S"] = '''
class H:
    def __init__(self) -> None:
        pass

    def probe_fn(self, p: Cell) -> None:
        p.n = 9

def main() -> None:
    b = Cell(1)
    H().probe_fn(b)
    print(b.n)
'''
CELLS["x__method_param__T"] = '''
class H:
    def __init__(self) -> None:
        pass

    def probe_fn(self, p: tuple[Cell, int32]) -> None:
        p[0].n = 9

def main() -> None:
    b = Cell(1)
    H().probe_fn((b, 1))
    print(b.n)
'''
CELLS["x__union_elem__S"] = '''
def probe_fn(p: Cell | Other) -> None:
    if isinstance(p, Cell):
        p.n = 9

def main() -> None:
    b = Cell(1)
    probe_fn(b)
    print(b.n)
'''
CELLS["x__union_elem__T"] = '''
def probe_fn(p: tuple[Cell | Other, int32]) -> None:
    x = p[0]
    if isinstance(x, Cell):
        x.n = 9

def main() -> None:
    b = Cell(1)
    probe_fn((b, 1))
    print(b.n)
'''
CELLS["x__comprehension__T"] = '''
def main() -> None:
    xs = [(Cell(1), 1), (Cell(2), 2)]
    probe_xs = [bx.n + k for bx, k in xs]
    print(probe_xs)
'''


def programs() -> dict[str, list[str]]:
    return {cell: [cell] for cell in CELLS}


def build(program: str, cells: list[str]) -> Built:
    text = PRELUDE + CELLS[program] + "\n\nmain()\n"
    # Past the prelude, which has warnings of its own.
    first = PRELUDE.count("\n") + 1
    return Built(text, {program: [(first, text.count("\n"))]})


SWEEP = Sweep("tuple_element", programs, build)
