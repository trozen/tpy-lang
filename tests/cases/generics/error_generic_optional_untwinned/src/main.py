# A generic `T | None` result or local is refused at each type argument whose
# trait form is not the concrete twin's, reported once per call that roots the
# instantiation, at every position (BUGS.md#runtime-value-type-disagrees).
from typing import Any, Callable, Iterator
from tpy import int32, Ptr, ValueType, take_ptr
import part_slots
import part_storage

type PTree[T] = T | Ptr[PTree[T]]


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


def opt[T](x: T) -> T | None:
    return x


def first[T](xs: list[T]) -> T | None:
    if len(xs) == 0:
        return None
    return xs[0]


def three() -> int32:
    return 3


def results() -> None:
    # a free function's result, at each refused argument kind
    print(opt(None) is None)  # tpyc: error(/'opt' does not yet support `T = None` for its `T \| None` result/)
    print(opt(None) is None)  # tpyc: error(/`T = None`/)
    a: Any = 3
    print(opt(a) is None)  # tpyc: error(/`T = Any`/)
    n = 4
    p: Ptr[int32] = take_ptr(n)
    print(opt(p) is None)  # tpyc: error(/`T = Ptr\[int32\]`/)
    cb: Callable[[], int32] = three
    print(opt(cb) is not None)  # tpyc: error(/`T = Callable\[\[\], int32\]`/)
    xs: list[int32 | None] = [None]
    print(first(xs) is None)  # tpyc: error(/'first' does not yet support `T = int32 \| None`/)
    pt: PTree[int32] = 1
    print(opt(pt) is not None)  # tpyc: error(/`T = PTree\[int32\]`/)


class H[T]:
    x: bool

    def __init__(self, v: T) -> None:
        p: T | None = v  # a constructor local
        self.x = p is not None


def outer[T](x: T) -> bool:
    def inner() -> bool:
        p: T | None = x  # a nested def's local
        return p is None
    return inner()


def held[T](x: T) -> bool:
    p: T | None = x  # a plain local
    return p is None


def show_opt[T](o: T | None) -> bool:
    return o is not None


def gen_walrus[T](x: T, o: T | None = None) -> Iterator[bool]:
    yield show_opt(p := o)  # a generator's walrus local
    p = x
    yield p is not None


def unpacked[T](o: T | None, n: int32) -> bool:
    p, q = (o, n + 1)  # an unpack target, named as written
    return p is None


def captured[T: ValueType](o: T | None) -> bool:
    match o:
        case p if True:  # a match capture
            return p is None
    return False


def locals_() -> None:
    print(H(None).x)  # tpyc: error(/'H.__init__' does not yet support `T = None` for its `T \| None` local 'p'/)
    print(outer(None))  # tpyc: error(/'outer' does not yet support `T = None` for its `T \| None` local 'p' of nested def 'inner'/)
    u: int32 | str = 1
    print(held(u))  # tpyc: error(/'held' does not yet support `T = int32 \| str` for its `T \| None` local 'p'/)
    print(list(gen_walrus(None)))  # tpyc: error(/'gen_walrus' does not yet support `T = None` for its `T \| None` local 'p'/)
    print(unpacked(None, 1))  # tpyc: error(/'unpacked' does not yet support `T = None` for its `T \| None` local 'p'/)
    m: int32 | None = None
    print(captured[int32 | None](m))  # tpyc: error(/'captured' does not yet support `T = int32 \| None` for its `T \| None` local 'p'/)


def via_get[V](d: dict[str, V]) -> V | None:
    return d.get("a")


def dict_get() -> None:
    # `dict.get`, a binding with no body: forming the dict is no call of it
    d: dict[str, int32 | None] = {"a": None}
    print(d.get("a") is None)  # tpyc: error(/'dict.get' does not yet support `V = int32 \| None` for its `V \| None` result/)
    print(d.get("b") is None)  # tpyc: error(/'dict.get' does not yet support `V = int32 \| None`/)
    # forwarded through a bodied generic: one report, the outermost body's
    print(via_get(d) is None)  # tpyc: error(/'via_get' does not yet support `V = int32 \| None` for its `V \| None` result/)
    dc: dict[str, C | None] = {"empty": None}
    print(dc.get("empty") is None)  # tpyc: error(/'dict.get' does not yet support `V = C \| None`/)
    dt: dict[str, tuple[C, int32]] = {"a": (C(1), 2)}
    print(dt.get("a") is None)  # tpyc: error(/'dict.get' does not yet support `V = tuple\[C, int32\]`/)


def main() -> None:
    results()
    locals_()
    dict_get()
    part_slots.main()
    part_storage.main()


main()
