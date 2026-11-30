# Dict, list-argument, tuple-result and generator-frame `T`s at
# `T = readonly[C]`: storage owns a `C` (the caller's list then cleared), a
# borrow sees the object change.
from typing import Iterator
from tpy import int32, readonly


class C:
    def __init__(self, s: str) -> None:
        self.s = s

    def __str__(self) -> str:
        return self.s


def clobber(ys: list[C]) -> None:
    ys.clear()
    ys.append(C("OVERWRITTEN"))


def dict_local[T](x: T, ys: list[C]) -> None:
    d: dict[str, T] = {}
    d["a"] = x  # a dict local holding `T` owns a `C`  # tpyc: warning(/may copy T into container/)
    clobber(ys)
    print("lifted dict local", str(d["a"]))


def count[T](xs: list[T], ys: list[C]) -> None:
    clobber(ys)
    print("lifted list arg", str(xs[0]))


def list_arg[T](x: T, ys: list[C]) -> None:
    count([x], ys)  # a temporary `list[T]` argument at `T = const C`  # tpyc: warning(/may copy T into owned storage/)


def pair_of[T](x: T) -> tuple[T, int32]:
    return (x, 2)  # tpyc: ok


def tuple_kept[T](x: T, m: C) -> None:
    a, n = pair_of(x)  # a tuple result holding `T` borrows `const C`  # tpyc: ok
    m.s = "CHANGED"
    print("lifted tuple local", str(a), n)


def frame_local[T](x: T, m: C) -> Iterator[int32]:
    p: T | None = x  # a generator frame's `T | None` local borrows `const C`  # tpyc: ok
    yield 1
    m.s = "CHANGED"
    if p is not None:
        print("lifted frame local", str(p))


def ro_dict(c: readonly[C], ys: list[C]) -> None:
    dict_local(c, ys)


def ro_list_arg(c: readonly[C], ys: list[C]) -> None:
    list_arg(c, ys)


def ro_tuple(c: readonly[C], m: C) -> None:
    tuple_kept(c, m)


def ro_frame(c: readonly[C], m: C) -> None:
    for _ in frame_local(c, m):
        pass


def main() -> None:
    ys = [C("ORIGINAL")]
    ro_dict(ys[0], ys)
    ys = [C("ORIGINAL")]
    ro_list_arg(ys[0], ys)
    ys = [C("ORIGINAL")]
    ro_tuple(ys[0], ys[0])
    ys = [C("ORIGINAL")]
    ro_frame(ys[0], ys[0])
