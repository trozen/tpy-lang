# A walrus binding a literal too wide for int32 takes its default width. A
# protocol subscript takes its key at the key parameter of `__getitem__`,
# further defaulted parameters or not, and hands it to the user's method as
# it is, a key wider than int32 or of another type included; the result
# aliases the element.
from typing import Protocol
from tpy import int32, int64, ValueType


class Seq(Protocol):
    def __getitem__(self, k: int64, extra: int = 0) -> int64: ...


class One(Protocol):
    def __getitem__(self, k: int64) -> int64: ...


class S:
    def __getitem__(self, k: int64, extra: int = 0) -> int64:
        return k * 2 + extra


class T:
    def __getitem__(self, k: int64) -> int64:
        return k * 3


def get(x: Seq) -> int64:
    # the key enters the key parameter and reaches the method whole
    return x[3000000000]  # tpyc: settled(3000000000: int64)


def get_one(x: One) -> int64:
    # the nearest shape: a one-key `__getitem__`
    return x[3000000001]  # tpyc: settled(3000000001: int64)


class BigKeyed(Protocol):
    def __getitem__(self, key: int) -> str: ...


class B:
    def __getitem__(self, key: int) -> str:
        return "big" + str(key)


class V(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class ValueKeyed(Protocol):
    def __getitem__(self, p: V) -> int32: ...


class VK:
    def __getitem__(self, p: V) -> int32:
        return p.n * 2


class StrKeyed(Protocol):
    def __getitem__(self, k: str) -> int32: ...


class SK:
    def __getitem__(self, k: str) -> int32:
        return len(k)


def keys(b: BigKeyed, v: ValueKeyed, s: StrKeyed) -> None:
    # keys of other types reach the user's `__getitem__` through a protocol
    print("f_keys", b[2 ** 70], v[V(2)], s["abc"])


class Item:
    def __init__(self, n: int32) -> None:
        self.n = n


class ByName(Protocol):
    def __getitem__(self, k: str) -> Item: ...


class Named:
    d: dict[str, Item]

    def __init__(self) -> None:
        self.d = {"a": Item(1), "b": Item(2)}

    def __getitem__(self, k: str) -> Item:
        return self.d[k]


class ByWide(Protocol):
    def __getitem__(self, k: int64, extra: int32 = 0) -> list[int64]: ...


class Wide:
    d: dict[int64, list[int64]]

    def __init__(self) -> None:
        self.d = {5000000000: [1, 2]}

    def __getitem__(self, k: int64, extra: int32 = 0) -> list[int64]:
        return self.d[k]


def mutate(x: ByName, w: ByWide) -> None:
    # a write through the result is seen by the next read of the key
    item = x["a"]
    item.n += 50
    row = w[5000000000]  # tpyc: settled(5000000000: int64)
    row.append(9)
    again = w[5000000000]
    print("f_mutate", x["a"].n, x["b"].n, x["a"] is item, again)


def walrus(v: int) -> None:
    # a walrus first binding a wide literal takes its default width
    y = (c := 2147483648)  # tpyc: settled(2147483648: int) warning(/outside default int32 range/)
    print("f_walrus", y, c)
    below = v > (d := 2147483649) > 0  # tpyc: settled(2147483649: int)
    print("f_walrus_chain", below, d)
    # the nearest shape: a literal that fits
    e = (f := 9)  # tpyc: settled(9: int32)
    print("f_walrus_fits", e, f)


def main() -> None:
    print("f_protocol", get(S()), get_one(T()))
    keys(B(), VK(), SK())
    named = Named()
    wide = Wide()
    mutate(named, wide)
    print("f_mutated", named.d["a"].n, wide.d[5000000000])
    walrus(3000000000)
