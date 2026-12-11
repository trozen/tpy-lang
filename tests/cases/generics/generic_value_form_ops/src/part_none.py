# None at a generic `T | None` slot -- a parameter default, a class-body
# default, a field store, a local rebind, a return, a yield, a `case None`
# arm, a `dict.get` miss -- and the `is None` / `is not None` test of one:
# the same answer at a reference `T` (`Rec`) and at value ones (`int32`,
# `str`), in a free function, a method, a generator, a coroutine and a lambda.
import asyncio
from typing import Iterator
from tpy import int32, Fn
from fixtures import Rec


# default/<form>/fn: `y` fixes `T`
def default_none[T](y: T, x: T | None = None) -> bool:
    return x is None  # tpyc: ok


# return/<form>/fn: the reference `T` hands back the caller's object
def ret_none[T](x: T, c: bool) -> T | None:
    if c:
        return None  # tpyc: ok
    return x


# rebind/<form>/fn
def rebind[T](x: T) -> bool:
    y: T | None = x
    y = None  # tpyc: ok
    return y is None


# test/<form>/fn
def is_set[T](x: T | None) -> bool:
    return x is not None  # tpyc: ok


# get/<form>/fn: the miss of `dict.get`
def miss[T](d: dict[str, T], k: str) -> bool:
    return d.get(k) is None  # tpyc: ok


def call(f: Fn[[], bool]) -> bool:
    return f()


# test/<form>/lambda
def lam_none[T](x: T | None) -> bool:
    return call(lambda: x is None)  # tpyc: ok


# yield/<form>/gen
def gen_none[T](x: T | None) -> Iterator[T | None]:
    if x is None:  # tpyc: ok
        yield None  # tpyc: ok


# return/<form>/async
async def anone[T](x: T | None) -> T | None:
    if x is None:  # tpyc: ok
        return None  # tpyc: ok
    return None


class Slot[T]:
    v: T | None = None  # tpyc: ok

    def __init__(self) -> None:
        pass

    # default/<form>/method
    def given(self, x: T | None = None) -> bool:
        return x is None  # tpyc: ok

    # The sections read only whether the field holds a value, so the
    # store's warned copy is not observed.
    def put(self, x: T) -> None:
        self.v = x  # tpyc: warning(/may copy T into field/)

    # store/<form>/method
    def clear(self) -> None:
        self.v = None  # tpyc: ok

    def empty(self) -> bool:
        return self.v is None  # tpyc: ok

    # match/<form>/method
    def kind(self) -> int32:
        match self.v:
            case None:  # tpyc: ok
                return 0
            case _:
                return 1


async def amain() -> None:
    no_rec: Rec | None = None
    print("return/rec/async", await anone(no_rec) is None,
          await anone(Rec(2)) is None)
    print("return/int/async", await anone(3) is None)


def main() -> None:
    r = Rec(1)
    no_rec: Rec | None = None
    no_int: int32 | None = None
    print("default/rec/fn", default_none(r), default_none(r, r))
    print("default/int/fn", default_none(3), default_none(3, 4))
    print("default/str/fn", default_none("s"), default_none("s", "t"))
    got = ret_none(r, False)
    if got is not None:
        # the result is the caller's object: the change shows through `r`
        got.n = 9
    print("return/rec/fn", ret_none(r, True) is None, r.n)
    print("return/int/fn", ret_none(3, True) is None,
          ret_none(3, False) is None)
    print("return/str/fn", ret_none("s", True) is None,
          ret_none("s", False) is None)
    print("rebind/rec/fn", rebind(r))
    print("rebind/int/fn", rebind(3))
    print("rebind/str/fn", rebind("s"))
    print("test/rec/fn", is_set(r), is_set(no_rec))
    print("test/int/fn", is_set(3), is_set(no_int))
    no_str: str | None = None
    print("test/str/fn", is_set("s"), is_set(no_str))
    recs: dict[str, Rec] = {"a": Rec(5)}
    nums: dict[str, int32] = {"a": 1}
    print("get/rec/fn", miss(recs, "a"), miss(recs, "b"))
    print("get/int/fn", miss(nums, "a"), miss(nums, "b"))
    strs: dict[str, str] = {"a": "x"}
    print("get/str/fn", miss(strs, "a"), miss(strs, "b"))
    print("test/rec/lambda", lam_none(r), lam_none(no_rec))
    print("test/int/lambda", lam_none(3), lam_none(no_int))
    print("test/str/lambda", lam_none("s"), lam_none(no_str))
    print("yield/rec/gen", [v is None for v in gen_none(no_rec)],
          [v is None for v in gen_none(r)])
    print("yield/int/gen", [v is None for v in gen_none(no_int)])
    print("yield/str/gen", list(gen_none(no_str)), list(gen_none("s")))
    asyncio.run(amain())
    s = Slot[Rec]()
    print("default/rec/method", s.given(), s.given(r), s.empty(), s.kind())
    # a value first, so the store of None below clears an engaged field
    s.put(r)
    print("store/rec/method", s.empty(), s.kind())
    s.clear()
    print("store/rec/method", s.empty(), s.kind())
    t = Slot[int32]()
    t.put(5)
    print("store/int/method", t.empty(), t.kind())
    t.clear()
    print("store/int/method", t.given(), t.given(2), t.empty(), t.kind())
    u = Slot[str]()
    u.put("x")
    print("store/str/method", u.empty(), u.kind())
    u.clear()
    print("store/str/method", u.given(), u.given("x"), u.empty(), u.kind())
