# Stores into pending containers and locals, a generic default, undecided
# union elements, the whole-container conversion, joins of selects and
# dict literals, a printed literal.
from typing import Iterator
from tpy import int8, int64, float32


def gen_default[T](y: T, x: T = 24) -> int:  # tpyc: settled(24: T)
    return 1


def take_u(xs: list[int8 | int64]) -> int:
    return len(xs)


def take_i64(xs: list[int64]) -> int:
    return len(xs)


def acc() -> Iterator[int64]:
    # a rebinding of a pending local takes the cell's type
    t = 30  # tpyc: settled(30: int64)
    t = 35  # tpyc: settled(35: int64)
    for i in range(3):
        t = t + int64(i)
        yield t


def stores() -> None:
    # an entry stored into an empty pending container: the part it decides
    ws = []
    ws.append(25)  # tpyc: settled(25: int64)
    ws.append(int64(1))
    d = {}
    d["k"] = 26  # tpyc: settled(26: int32)
    c = 27  # tpyc: settled(27: int64)
    c = int64(5)
    n = 3
    # a repeat's element at a union element type is undecided
    print("s_pending", len(ws), len(d), c, take_u([28] * n), gen_default(int64(3)))  # tpyc: settled(28: undecided)
    # an argument at a pending container's leaf, method form
    xs = [1, 2]
    xs.append(int64(5))
    print("s_leaf", xs.count(36))  # tpyc: settled(36: int64)


def more(n8: int8, c: bool, f32: float32) -> None:
    k = 3
    # the whole repeat converts to the parameter's element type
    print("s_whole", take_i64([31] * k))  # tpyc: settled(31: int64)
    d: dict[str, float] = {"a": 32} or {"b": 2.5}  # tpyc: settled(32: float)
    w = n8 or 33  # tpyc: settled(33: int8)
    z = 34 if c else n8  # tpyc: settled(34: int8)
    q = f32 or 2.25  # tpyc: settled(2.25: float32)
    print("s_join", z, q)
    print("s_print", 29, len(d), w, list(acc()))  # tpyc: settled(29: int32)


def main() -> None:
    stores()
    more(1, True, 1.5)
