# None at a parameter its callee declares `T | None`, at every call form:
# from a generic body the trait's empty value at the template argument the
# call emits for `T`; from a concrete caller the twin's spelling, or the
# trait's where the argument makes the two differ (a `readonly[C]`).
import asyncio
from typing import Iterator
from tpy import int32, readonly, Send, Sync, ValueType
import fixtures
from fixtures import C
from part_frame import take_none


class Taker[T]:
    seen: bool

    def __init__(self, x: T, o: T | None) -> None:
        self.seen = o is None

    def take(self, o: T | None) -> bool:
        return o is None

    def gen(self, o: T | None) -> Iterator[bool]:
        yield o is None

    async def coro(self, o: T | None) -> bool:
        await asyncio.sleep(0)
        return o is None


class Picker:
    def __init__(self) -> None:
        pass

    def pick[U](self, u: U, o: U | None) -> bool:
        return o is None

    @staticmethod
    def spick[U](u: U, o: U | None) -> bool:
        return o is None

    def emit[U](self, u: U) -> None:
        print("none emit", u)

    @staticmethod
    def semit[U](u: U) -> None:
        print("none semit", u)

    async def acoro[U](self, u: U, o: U | None) -> bool:
        await asyncio.sleep(0)
        return o is None

    def empty[U](self, u: U) -> U | None:
        return None


def none_for[T](x: T) -> T | None:
    return None


class Two[T]:
    def __init__(self) -> None:
        pass

    def pick[U](self, u: U, o: U | None) -> bool:
        return o is None

    @staticmethod
    def spick[U](u: U, o: U | None) -> bool:
        return o is None


class ValBox[U: ValueType](ValueType):
    v: U

    def __init__(self, v: U) -> None:
        self.v = v


def gen_none[T](x: T, o: T | None) -> Iterator[bool]:
    yield o is None


async def coro_none[T](x: T, o: T | None) -> bool:
    await asyncio.sleep(0)
    return o is None


def take_send_ro[T](x: T, o: Send[readonly[T]] | None) -> bool:
    return o is None


def take_sync_ro[T](x: T, o: Sync[readonly[T]] | None) -> bool:
    return o is None


def take_ro_send[T](x: T, o: readonly[Send[T]] | None) -> bool:
    return o is None


def open_none[T](x: T) -> None:
    # `T` still open: free, constructor, class method, a method with its
    # own `U`, a generator; and the marker-wrapped declarations
    t = Taker[T](x, None)  # tpyc: ok
    print("none open", take_none(x, None), t.take(None), t.seen,
          Picker().pick(x, None), list(gen_none(x, None)), list(t.gen(None)))
    print("none open markers", take_send_ro(x, None),  # tpyc: ok
          take_sync_ro(x, None), take_ro_send(x, None))
    print("none open static", Picker.spick(x, None),  # tpyc: ok
          fixtures.mod_take(x, None), fixtures.ModStat.take(x, None))


async def open_none_async[T](x: T) -> None:
    # ... and a coroutine, free and method
    t = Taker[T](x, None)
    print("none open async", await coro_none(x, None),
          await t.coro(None))  # tpyc: ok
    c = coro_none(x, None)  # a coroutine bound to a local first
    print("none open bound", await c,
          await Picker().acoro(x, None))  # a method's own `U`  # tpyc: ok


def open_valbox[U: ValueType](u: U) -> None:
    # a payload open in the caller through a value type: the trait at
    # `ValBox<U>`, an optional
    print("none valbox", take_none(ValBox[U](u), None))  # tpyc: ok


def nested_none[T](xs: list[T], x: T) -> None:
    # a method's own `U` bound to a type holding `T` (`list[T]`): None is
    # the trait at that argument, as at the free twin
    print("none nested", take_none(xs, None),
          Picker().pick(xs, None), list(gen_none(xs, None)))  # tpyc: ok


def ro_none[T](x: readonly[T]) -> None:
    # a `readonly[T]` argument instantiates the plain call at the twin's
    # `readonly[T]` (`const C` at a class): None is the trait's empty value
    # at THAT argument; a method instantiates at the storage form
    print("none ro", take_none(x, None),  # tpyc: ok
          Picker().pick(x, None),  # tpyc: ok
          list(gen_none(x, None)))


def ro_value_none[T](x: readonly[T]) -> None:
    # a `T | None` VALUE holding None at a `readonly[T]` argument's slot:
    # the slot is the twin's `readonly[T] | None`, so the None stays None
    p = Picker().empty(x)
    q = none_for(x)  # the result twin binds the same form  # tpyc: ok
    print("none ro value", take_none(x, p),  # tpyc: ok
          take_none(x, Picker().empty(x)), q is None, take_none(x, q))


def ro_value_none_conc(x: readonly[C]) -> None:
    # ... and its concrete caller
    p = Picker().empty(x)
    q = none_for(x)  # tpyc: ok
    print("none ro value conc", take_none(x, p),  # tpyc: ok
          take_none(x, Picker().empty(x)), q is None, take_none(x, q))


def some_for[T](x: T) -> T | None:
    return x  # at a `readonly[X]` argument: the caller's object


class Keep[T]:
    v: T | None

    def __init__(self, v: T | None) -> None:
        # the field stores its own copy at a value `T`, warned as for every
        # generic `T | None` field store
        self.v = v  # tpyc: warning(/may copy T \| None into field/)

    def get(self) -> T | None:
        return self.v


def kept[T](x: T, o: T | None) -> bool:
    return Keep[T](o).get() is None


def ro_value_some[T](x: readonly[T]) -> None:
    # a `T | None` built from the `readonly[T]` value itself, passed on
    q = some_for(x)  # tpyc: ok
    print("none ro some", q is None, take_none(x, q),
          take_none(x, some_for(x)))  # tpyc: ok


def ro_value_kept[T](x: readonly[T]) -> None:
    # ... through a field, at a value payload
    q = some_for(x)
    print("none ro kept", kept(x, q), kept(x, None))


def ro_value_some_conc(x: readonly[C], c: C) -> None:
    # ... and its concrete caller: the result aliases the argument
    q = some_for(x)  # tpyc: ok
    c.n = 9
    if q is not None:
        print("none ro some conc", q is x, q.n)


def ro_forward[T](x: T) -> None:
    # a `readonly` argument forwarded through another generic: the slot is
    # still the twin's
    ro_value_none(x)  # tpyc: ok
    ro_value_some(x)  # tpyc: ok


def ro_forward_kept[T](x: T) -> None:
    # ... and through a field, at a value payload
    ro_value_kept(x)


def ro_forward_conc(x: readonly[C], i: readonly[int32]) -> None:
    ro_forward(x)
    ro_forward(i)
    ro_forward_kept(i)


def ro_emit[T](x: readonly[T]) -> None:
    # a non-None `readonly[T]` through a method and a static method, at a
    # value payload
    Picker().emit(x)  # tpyc: ok
    Picker.semit(x)  # tpyc: ok
    print("none ro static", Picker.spick(x, None),  # tpyc: ok
          fixtures.mod_take(x, None), fixtures.ModStat.take(x, None))


async def ro_none_async[T](x: readonly[T]) -> None:
    # a direct `await` from a `readonly[T]` caller, at a value payload
    print("none ro await", await coro_none(x, None))  # tpyc: ok


def ro_member_class[T](x: readonly[T]) -> None:
    # a `readonly[T]` through a generic method and a static method, at a
    # class payload: the member's template argument keeps the const
    print("none ro member", Picker().pick(x, None),  # tpyc: ok
          Picker.spick(x, None), fixtures.ModStat.take(x, None))


async def ro_coro_local[T](x: readonly[T]) -> bool:
    # a coroutine object a `readonly[T]` caller binds to a local of its
    # frame, at a class payload
    co = coro_none(x, None)  # tpyc: ok
    return await co


async def concrete_async(c: C) -> None:
    print("none conc async", await coro_none(c, None),
          await coro_none(3, None), await coro_none(False, None))  # tpyc: ok


def main() -> None:
    c = C(1)
    open_none(3)
    open_none(False)
    asyncio.run(open_none_async(3))
    asyncio.run(open_none_async(False))
    ro_none(3)
    ro_none(False)
    ro_emit(3)
    ro_emit(False)
    asyncio.run(ro_none_async(3))
    asyncio.run(ro_none_async(False))
    open_none(c)
    asyncio.run(open_none_async(c))
    ro_none(c)
    ro_value_none(c)
    ro_value_none(3)
    ro_value_none(False)
    ro_value_none_conc(c)
    ro_value_some(c)
    ro_value_some(3)
    ro_value_kept(3)
    ro_value_some(False)
    ro_value_kept(False)
    ro_value_some_conc(c, c)
    ro_forward_conc(c, 2)
    # the list holds a copy of `c`, warned; the section only reads it
    nested_none([c], c)  # tpyc: warning(/copies C into owned storage/)
    nested_none([1], 1)
    open_valbox(7)
    open_valbox(False)
    asyncio.run(concrete_async(c))
    ro_member_class(c)
    asyncio.run(ro_none_async(c))
    print("none ro coro local", asyncio.run(ro_coro_local(c)),
          asyncio.run(ro_coro_local(3)))
