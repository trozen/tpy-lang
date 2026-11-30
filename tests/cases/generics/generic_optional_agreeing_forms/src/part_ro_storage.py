# At `T = readonly[C]` a generic's storage of `T` owns a `C`, as the twin's
# does (its copy warned); each section then clears the caller's list: ORIGINAL.
import asyncio
from typing import Callable
from tpy import readonly, Own, copy


class C:
    def __init__(self, s: str) -> None:
        self.s = s

    def __str__(self) -> str:
        return self.s


def clobber(ys: list[C]) -> None:
    ys.clear()
    ys.append(C("OVERWRITTEN"))


class Keep[T]:
    def __init__(self, v: T) -> None:
        self.v = v  # tpyc: warning(/may copy T into field/)


def field_kept[T](x: T, ys: list[C]) -> None:
    k = Keep(x)  # a class formed at the function's own `T`: `Keep<C>`  # tpyc: ok
    e = Keep[T](x)  # the same class, its argument spelled  # tpyc: ok
    clobber(ys)
    print("ro field", str(k.v))
    print("ro field explicit", str(e.v))


class OptKeep[T]:
    v: T | None

    def __init__(self, v: T | None) -> None:
        self.v = v  # tpyc: warning(/may copy T \| None into field/)


def some_for[T](x: T) -> T | None:
    return x


def opt_field_kept[T](o: T | None, ys: list[C]) -> None:
    k = OptKeep(o)  # a `T | None` field of a class formed at `T`  # tpyc: ok
    e = OptKeep[T](o)  # tpyc: ok
    clobber(ys)
    if k.v is not None:
        print("ro opt field", str(k.v))
    if e.v is not None:
        print("ro opt field explicit", str(e.v))


def list_kept[T](x: T, ys: list[C]) -> None:
    keep: list[T] = []
    keep.append(x)  # tpyc: warning(/may copy T into owned storage/)
    clobber(ys)
    print("ro list local", str(keep[0]))


def inner[A, B](x: A, c: B, ys: list[C], tag: str) -> None:
    keep: list[B] = []
    keep.append(c)  # tpyc: warning(/may copy B into owned storage/)
    clobber(ys)
    print(tag, str(keep[0]))


def forwarded[T](x: T, c: readonly[C], ys: list[C],
                 tag: str = "ro forwarded") -> None:
    inner(x, c, ys, tag)  # `x` handed on as `unowned_t<T>`, `const C` here  # tpyc: ok


def temp_list[T](o: T, ys: list[C]) -> None:
    for x in [o]:  # tpyc: warning(/may copy T into owned storage/)
        clobber(ys)
        print("ro temp list", str(x))


def temp_list_ro(c: readonly[C], ys: list[C]) -> None:
    temp_list(c, ys)


def captured[T](o: T, ys: list[C]) -> None:
    f: Callable[[], str] = lambda: str(o)  # tpyc: warning(/lambda at line \d+ may keep/)
    clobber(ys)
    print("ro capture", f())


class Hold[T]:
    def __init__(self, v: T) -> None:
        self.v = v  # tpyc: warning(/may copy T into field/)


def hold[T](x: T) -> Own[Hold[T]]:
    return Hold[T](x)  # the twin's `Hold[readonly[C]]`, returned  # tpyc: ok


class Pair[A, B]:
    def __init__(self, b: B) -> None:
        self.b = b  # tpyc: warning(/may copy B into field/)


class Outer[T]:
    p: Pair[T, readonly[C]]

    def __init__(self, c: readonly[C]) -> None:
        self.p = Pair[T, readonly[C]](c)


def sibling[T](x: T, c: readonly[C], ys: list[C]) -> None:
    a = Outer[T](c)  # `Pair[T, readonly[C]]` beside the open `T`  # tpyc: ok
    clobber(ys)
    print("ro sibling", a.p.b.s)


async def dup[T](x: T) -> Own[T]:
    await asyncio.sleep(0)
    return copy(x)


async def tasked(a: readonly[C], ys: list[C]) -> None:
    t = asyncio.create_task(dup(a))  # `Cancellable<C>`, the twin's  # tpyc: ok
    r = await t
    clobber(ys)
    print("ro create_task", r.s)


def ro_field(c: readonly[C], ys: list[C]) -> None:
    field_kept(c, ys)


def ro_opt_field(c: readonly[C], ys: list[C]) -> None:
    opt_field_kept(some_for(c), ys)


def ro_list(c: readonly[C], ys: list[C]) -> None:
    list_kept(c, ys)


def ro_forwarded(c: readonly[C], ys: list[C]) -> None:
    forwarded(c, c, ys)


def ro_forwarded_value(c: readonly[C], ys: list[C]) -> None:
    forwarded(5, c, ys, "ro forwarded value")  # the same forward at a value `T`


def ro_capture(c: readonly[C], ys: list[C]) -> None:
    captured(c, ys)


def ro_returned(c: readonly[C], ys: list[C]) -> None:
    h = hold(c)
    clobber(ys)
    print("ro class returned", h.v.s)


def ro_sibling(c: readonly[C], ys: list[C]) -> None:
    sibling(c, c, ys)


def main() -> None:
    ys = [C("ORIGINAL")]
    ro_field(ys[0], ys)
    ys = [C("ORIGINAL")]
    ro_opt_field(ys[0], ys)
    ys = [C("ORIGINAL")]
    ro_list(ys[0], ys)
    ys = [C("ORIGINAL")]
    ro_forwarded(ys[0], ys)
    ys = [C("ORIGINAL")]
    ro_forwarded_value(ys[0], ys)
    ys = [C("ORIGINAL")]
    temp_list_ro(ys[0], ys)
    ys = [C("ORIGINAL")]
    ro_capture(ys[0], ys)
    ys = [C("ORIGINAL")]
    ro_returned(ys[0], ys)
    ys = [C("ORIGINAL")]
    ro_sibling(ys[0], ys)
    ys = [C("ORIGINAL")]
    asyncio.run(tasked(ys[0], ys))
