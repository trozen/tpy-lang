# Every parameter of a `@pure` or `@readonly` callable is const as declared,
# `*args` elements and `**kwargs` fields too, in its signature as at its calls.
from typing import Iterator, TypedDict, Unpack
from tpy import Own, int32, pure, readonly


class R:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x

    @readonly
    def get(self) -> int32:
        return self.x


@pure
def read_free(p: R) -> int32:
    return p.x  # tpyc: ok


@pure
def read_gen(p: R) -> Iterator[int32]:
    yield p.x


@pure
def read_opt(p: R | None) -> int32:
    return p.x if p is not None else 0


@pure
def via(p: R) -> int32:
    return p.get()  # tpyc: ok


@pure
def ident(p: R) -> readonly[R]:
    return p  # tpyc: ok


@pure
def fresh(p: R) -> Own[list[int32]]:
    return [p.x, p.x]  # tpyc: ok


@pure
def read_all(*ps: R) -> int32:
    t = 0
    for p in ps:
        t += p.x  # tpyc: ok
    return t


class Kw(TypedDict):
    r: R
    k: int32


@pure
def read_kw(**kw: Unpack[Kw]) -> int32:
    # The field reads as readonly[R], as a readonly record's field does.
    return kw["r"].x + kw["k"]  # tpyc: ok


def read_ro(p: readonly[R]) -> int32:
    return p.x


@pure
def read_kw_get(**kw: Unpack[Kw]) -> int32:
    fallback = R(0)
    # `.get` reads the field as readonly[R], as the subscript does.
    got = kw.get("r", fallback)  # tpyc: type(readonly[R])
    return read_ro(got) + kw["k"]  # tpyc: ok


@pure
def read_opt_gen(p: R | None) -> Iterator[int32]:
    if p is not None:
        yield p.x


def read_opt_twice(p: R | None) -> int32:
    # The `@pure` generator's frame holds the Optional as a const pointer.
    return sum(read_opt_gen(p)) * 2  # tpyc: ok


class Reader:
    @staticmethod
    @pure
    def read_static(p: R) -> int32:
        return p.x

    @readonly
    def read_method(self, p: R) -> int32:
        return p.x


def main() -> None:
    # Each callee is handed a temporary.
    print("pure free", read_free(R(1)), list(read_gen(R(2))), read_opt(R(3)))
    print("pure members", Reader.read_static(R(4)), Reader().read_method(R(5)))
    r = R(6)
    same = ident(r)
    print("pure reads", via(r), read_all(r, R(1)), read_opt_twice(r),
          read_opt_twice(None), read_kw(r=r, k=1), read_kw_get(r=r, k=1))
    # Each call read the caller's object, and `ident` handed it back.
    r.x = 7
    print("pure after", same.x, via(r), read_all(r), read_opt_twice(r))
    # The fresh list is the caller's own.
    xs = fresh(r)
    xs.append(1)
    print("pure fresh", xs, r.x)
