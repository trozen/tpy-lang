# The spelled parts of a holed annotation type their positions as in the
# spelled twin, printed beside it: callables, a tuple's empty list, selects,
# markers, and wide literals that warn as the unannotated binding does. The
# module's function `_` binds no type: `_` stays a hole.
from typing import Callable, Optional

from tpy import Own, Ptr, Send, int32, int64


def inc(x: int32) -> int32:
    return x + 1


def _() -> int32:
    return 0


def callables() -> None:
    # A plain named function at an open callable result.
    f: Callable[[int32], _] = inc  # tpyc: type(/Callable\[\[int32\], int32\]/)
    f_t: Callable[[int32], int32] = inc
    # The lambda body fills the hole in an owned list result.
    g: Callable[[int32], Own[list[_]]] = lambda x: [x]  # tpyc: type(/Callable\[\[int32\], Own\[list\[int32\]\]\]/)
    g_t: Callable[[int32], Own[list[int32]]] = lambda x: [x]
    # A named function as a tuple element.
    t: tuple[int32, Callable[[int32], _]] = (1, inc)  # tpyc: type(/tuple\[int32, Callable\[\[int32\], int32\]\]/)
    t_t: tuple[int32, Callable[[int32], int32]] = (1, inc)
    print("callables:", f(1), f_t(1), g(2), g_t(2), t[1](3), t_t[1](3))


def elements() -> None:
    # The spelled `list[int64]` types the empty list.
    t: tuple[_, list[int64]] = (1, [])  # tpyc: type(/tuple\[int32, list\[int64\]\]/)
    t_t: tuple[int32, list[int64]] = (1, [])
    print("elements:", t, t_t, len(t[1]) + len(t_t[1]))


def selects(c: bool, d0: dict[str, list[int32]]) -> None:
    # Both arms of a conditional take the spelled value type.
    d: dict[_, list[int32]] = {"a": []} if c else {"b": [1]}  # tpyc: type(/dict\[str, list\[int32\]\]/)
    d_t: dict[str, list[int32]] = {"a": []} if c else {"b": [1]}
    # An `or` select binds the operand it picks: the write shows in `d0`.
    e: dict[_, list[int32]] = d0 or {"z": []}  # tpyc: type(/dict\[str, list\[int32\]\]/)
    e["w"] = [2]
    e_t: dict[str, list[int32]] = d0 or {"z": []}
    e_t["v"] = [3]
    # An `and` select likewise.
    a: dict[_, list[int32]] = d0 and {"y": []}  # tpyc: type(/dict\[str, list\[int32\]\]/)
    a_t: dict[str, list[int32]] = d0 and {"y": []}
    print("selects:", len(d), len(d_t), sorted(e), sorted(e_t), sorted(d0),
          sorted(a), sorted(a_t))


def markers() -> None:
    # A marker over a holed type asks its trait once the value fills it.
    xs: Send[list[_]] = [1]  # tpyc: type(/list\[int32\]/)
    xs.append(2)
    xs_t: Send[list[int32]] = [1]
    xs_t.append(2)
    t: Send[tuple[_, int32]] = (1, 2)  # tpyc: type(/tuple\[int32, int32\]/)
    n: Send[_] = 42  # tpyc: type(int32)
    print("markers:", xs, xs_t, t, n)


def nullable(p: Ptr[int32]) -> bool:
    # `_ | None` over a pointer warns as the spelled `Ptr[int32] | None`.
    a: _ | None = p  # tpyc: warning(/`Ptr\[int32\] \| None` is redundant/) type(/Ptr\[int32\]/)
    # `Optional[_]` warns in its own spelling, as `Optional[Ptr[int32]]`.
    b: Optional[_] = p  # tpyc: warning(/`Optional\[Ptr\[int32\]\]` is redundant/)
    return a is None and b is None


def wide() -> None:
    # A wide literal at a set's or a dict key's hole warns as `{5000000000}`.
    s: set[_] = {5000000000}  # tpyc: warning(/inferring int \(BigInt\)/) type(/set\[int\]/)
    s0 = {5000000000}  # tpyc: warning(/inferring int \(BigInt\)/)
    d: dict[_, int64] = {5000000000: 1}  # tpyc: warning(/inferring int \(BigInt\)/) type(/dict\[int, int64\]/)
    # The spelled `int64` takes the comprehension's values: no warning.
    e: dict[_, int64] = {i: 5000000000 for i in range(2)}  # tpyc: ok type(/dict\[int32, int64\]/)
    print("wide:", s == s0, d, e)


def main() -> None:
    print("underscore:", _())
    callables()
    elements()
    selects(True, {})
    selects(False, {"a": [1]})
    markers()
    print("nullable:", nullable(None))
    wide()
