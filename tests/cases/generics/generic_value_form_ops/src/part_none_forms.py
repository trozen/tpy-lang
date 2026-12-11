# None at open slots whose C++ type is not the plain trait form: a
# `ValueType`-bounded `T` (a frame parameter held as storage, a sync result
# and parameter spelled through the trait), a readonly / `@pure` parameter
# (the const form), an owned one (`Own[T] | None`), and the
# None tests on a class pattern's field and on a narrowed field.
import asyncio
from typing import Iterator
from tpy import int32, Own, ValueType, readonly, pure
from fixtures import Rec


# vt_default/<form>/gen: the frame parameter holds its storage form
def vt_gen[T: ValueType](y: T, x: T | None = None) -> Iterator[bool]:  # tpyc: ok
    yield x is None


# vt_default/<form>/async
async def vt_async[T: ValueType](y: T, x: T | None = None) -> bool:  # tpyc: ok
    return x is None


# vt_return/<form>/fn: a result spelled through the trait
def vt_ret[T: ValueType](x: T, c: bool) -> T | None:
    if c:
        return None  # tpyc: ok
    return x


# vt_rebind/<form>/fn: a parameter spelled through the trait
def vt_rebind[T: ValueType](y: T, x: T | None = None) -> bool:
    x = None  # tpyc: ok
    return x is None


# vt_select/<form>/async: a select arm in the coroutine's storage result.
# vt_return, vt_rebind and vt_select at `T = int32 | str` are refused at
# the instantiating call (BUGS.md#runtime-value-type-disagrees);
# `str` is the other value form whose trait and storage spellings differ.
async def vt_pick[T: ValueType](x: T, c: bool) -> T | None:
    return x if c else None  # tpyc: ok


# ro_default/<form>/<pos>: the const form at every parameter position
def ro_fn[T](y: T, x: readonly[T | None] = None) -> bool:  # tpyc: ok
    return x is None


def ro_kw[T](y: T, *, x: readonly[T] | None = None) -> bool:  # tpyc: ok
    return x is None


@pure
def pure_fn[T](y: T, x: T | None = None) -> bool:  # tpyc: ok
    return x is None


def ro_gen[T](y: T, x: readonly[T | None] = None) -> Iterator[bool]:  # tpyc: ok
    yield x is None


async def ro_async[T](y: T, x: readonly[T | None] = None) -> bool:  # tpyc: ok
    return x is None


class RoBox[T]:
    seen: bool

    def __init__(self, y: T, x: readonly[T | None] = None) -> None:  # tpyc: ok
        self.seen = x is None

    def given(self, x: readonly[T | None] = None) -> bool:  # tpyc: ok
        return x is None


# own/<form>/fn: an owned parameter's default, rebind, test and match
def own_default[T](y: T, x: Own[T] | None = None) -> bool:  # tpyc: ok
    return x is None  # tpyc: ok


def own_rebind[T](x: Own[T] | None) -> bool:
    x = None  # tpyc: ok
    return x is None


def own_match[T](y: T, x: Own[T] | None) -> int32:
    match x:
        case None:  # tpyc: ok
            return 0
        case _:
            return 1


def own_take[T](y: T, x: Own[T] | None) -> bool:
    return x is None


def own_pass[T](y: T) -> bool:
    return own_take(y, None)  # tpyc: ok


class Holder[T]:
    v: T | None = None

    def __init__(self) -> None:
        pass

    # The sections read only whether the field holds a value, so the
    # store's warned copy is not observed.
    def put(self, x: T) -> None:
        self.v = x  # tpyc: warning(/may copy T into field/)

    # pattern/<form>/method: a class pattern's `v=None`
    def empty(self) -> bool:
        match self:
            case Holder(v=None):  # tpyc: ok
                return True
            case _:
                return False

    # narrowed/<form>/method: the field re-tested after narrowing
    def retest(self) -> bool:
        if self.v is not None:
            return self.v is None  # tpyc: ok
        return True


async def amain(u: int32 | str) -> None:
    print("vt_default/union/async", await vt_async(u))
    print("vt_default/int/async", await vt_async(1, 2))
    print("vt_select/int/async", await vt_pick(1, False) is None,
          await vt_pick(1, True) is None)
    print("ro_default/rec/async", await ro_async(Rec(1)))
    print("ro_default/int/async", await ro_async(1))


def main() -> None:
    u: int32 | str = 1
    print("vt_default/union/gen", list(vt_gen(u)), list(vt_gen(u, u)))
    print("vt_default/int/gen", list(vt_gen(1)), list(vt_gen(1, 2)))
    print("vt_return/int/fn", vt_ret(1, True) is None,
          vt_ret(1, False) is None)
    print("vt_return/str/fn", vt_ret("s", True) is None,
          vt_ret("s", False) is None)
    print("vt_rebind/int/fn", vt_rebind(1), vt_rebind(1, 2))
    print("vt_rebind/str/fn", vt_rebind("s"), vt_rebind("s", "t"))
    r = Rec(1)
    print("ro_default/rec/fn", ro_fn(r), ro_fn(r, r), ro_kw(r), pure_fn(r))
    print("ro_default/int/fn", ro_fn(1), ro_kw(1), pure_fn(1))
    print("ro_default/rec/gen", list(ro_gen(r)))
    print("ro_default/int/gen", list(ro_gen(1)))
    b = RoBox(r)
    print("ro_default/rec/method", b.seen, b.given(), b.given(r))
    print("ro_default/int/method", RoBox(1).given())
    asyncio.run(amain(u))
    # Awaited inside a coroutine, the `str` result is refused
    # (BUGS.md#await-open-optional-str-result-refused); run directly it lowers.
    print("vt_select/str/async", asyncio.run(vt_pick("s", False)) is None,
          asyncio.run(vt_pick("s", True)) is None)
    print("own/rec/fn", own_default(r), own_pass(r), own_match(r, None),
          own_match(r, Rec(2)), own_rebind(Rec(3)))
    print("own/int/fn", own_default(1), own_pass(1))
    h = Holder[Rec]()
    print("pattern/rec/method", h.empty(), h.retest())
    h.put(r)
    print("pattern/rec/method", h.empty(), h.retest())
    k = Holder[int32]()
    print("pattern/int/method", k.empty())
    k.put(3)
    print("pattern/int/method", k.empty(), k.retest())
