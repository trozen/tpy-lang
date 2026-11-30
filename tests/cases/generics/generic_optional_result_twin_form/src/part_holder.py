# Methods of a generic class: a `-> T | None` result read off a storage
# field, a method's own type parameter, a property, an override and a field
# read from outside -- each the twin's copy at a value `T`, an alias at a
# class; and None at a generator / coroutine method's parameter.
import asyncio
from typing import Iterator
from tpy import int32, readonly, Send
from fixtures import C, show


class Holder[T]:
    def __init__(self, v: T | None) -> None:
        # the field stores a copy at a class T where CPython stores the
        # object itself: the generic owned-storage hedge, right here
        self._val = v  # tpyc: warning(/may copy T \| None into field/)

    def get(self) -> T | None:
        return self._val  # a copy at a value T, a pointer at a class  # tpyc: ok

    def put(self, v: T) -> None:
        # the same hedge for a bare T stored into the Optional field
        self._val = v  # tpyc: warning(/may copy T into field/)

    def clear(self) -> None:
        self._val = None

    def other[U](self, u: U) -> U | None:
        return u  # the method's own type parameter  # tpyc: ok

    def other_none[U](self, u: U) -> U | None:
        return None

    @property
    def val(self) -> T | None:
        return self._val  # tpyc: ok

    @property
    def val_if(self) -> T | None:
        if self._val is not None:
            return self._val
        return None  # a getter's None: the method form, not the field's


class Box[T]:
    _v: T | None

    def __init__(self, v: T) -> None:
        # the same hedge for a bare T stored into the Optional field
        self._v = v  # tpyc: warning(/may copy T into field/)

    def pick(self) -> T | None:
        return self._v


class K[T]:
    def f(self, x: T | None = None) -> T | None:
        return x  # a `None` default is the trait form's empty value


# static dispatch: a `Box` reference calls `Box.pick`, a real difference
# from CPython this section does not exercise (it calls through `D`)
class D(Box[int32]):  # tpyc: warning(/hides 'Box.pick'/)
    def pick(self) -> int32 | None:
        return 99


def holder() -> None:
    # method, class T: the result no longer aliases the field at a value T
    h = Holder[int32](3)
    r = h.get()  # tpyc: type(/int32 \| None/)
    h.put(4)
    print("holder i", r)
    print("holder i7", Holder[int32](7).get())
    hb = Holder[bool](False)
    rb = hb.get()
    hb.put(True)
    print("holder b", rb)
    hb.clear()
    print("holder bn", hb.get())
    hs = Holder[str]("s")
    rs = hs.get()
    hs.put("t")
    print("holder s", rs)
    hc = Holder[C](C(1))
    rc = hc.get()  # a class: the pointer into the field
    if rc is not None:
        rc.n = 2
    again = hc.get()
    if again is not None:
        print("holder c", again.n)
    hc.clear()
    cn = hc.get()
    print("holder cn", cn is None)


def method_u() -> None:
    # a method's own type parameter U
    h = Holder[int32](0)
    print("method_u", h.other(5), h.other(False), h.other_none(False))
    c = C(1)
    rc = h.other(c)
    if rc is not None:
        rc.n = 3
    print("method_u c", c.n)


def prop() -> None:
    # @property: the getter's result takes the method form
    hp = Holder[int32](3)
    pv = hp.val
    hp.put(9)
    print("prop i", pv)
    hpb = Holder[bool](False)
    pvb = hpb.val
    hpb.clear()
    print("prop b", pvb, hpb.val, hpb.val_if, Holder[bool](False).val_if)
    hc = Holder[C](C(1))
    pc = hc.val
    if pc is not None:
        pc.n = 6
    rc = hc.get()
    if rc is not None:
        print("prop c", rc.n)
    # a property read tested whole: the twin's test of the getter's form
    print("prop is", hp.val is None, hpb.val is None, hc.val is None,
          Holder[C](None).val_if is None)  # tpyc: ok


def override() -> None:
    # an override of a generic base agrees on the base's instantiated form
    print("override", D(1).pick(), Box[int32](2).pick())
    bb = Box[bool](False)
    print("override b", bb.pick())
    bb._v = None
    print("override bn", bb.pick())


def field() -> None:
    # a `T | None` field read from outside is a copy at a value T
    b = Box[int32](3)
    f = b._v
    b._v = 4
    print("field i", f)
    bb = Box[bool](False)
    fb = bb._v
    bb._v = None
    print("field b", fb, bb._v)
    bc = Box[C](C(1))
    fc = bc._v
    if fc is not None:
        fc.n = 7
    rc = bc.pick()
    if rc is not None:
        print("field c", rc.n)


def temp() -> None:
    # a temporary receiver: the value result outlives it
    print("temp i", Box[int32](8).pick(), Holder[int32](None).get())
    print("temp b", Box[bool](False).pick(), Holder[bool](None).get())


def default() -> None:
    # a `T | None = None` parameter default at a value and a class T
    print("default i", K[int32]().f(), K[int32]().f(3))
    print("default b", K[bool]().f(), K[bool]().f(False))
    c = C(1)
    rc = K[C]().f(c)
    if rc is not None:
        rc.n = 4
    cn = K[C]().f()
    print("default c", c.n, cn is None)


def main() -> None:
    default()
    holder()
    method_u()
    prop()
    override()
    field()
    temp()


# None at a generator / coroutine method's `T | None` (and `Send[T] | None`)
# parameter on `Taker[readonly[T]]`: the parameter's const is the
# parameter's own, not the class argument's readonly on the payload.
class Taker[T]:
    def __init__(self) -> None:
        pass

    def gen(self, o: T | None) -> Iterator[bool]:
        yield o is None

    def gen_send(self, o: Send[T] | None) -> Iterator[bool]:
        yield o is None

    async def coro(self, o: T | None) -> bool:
        await asyncio.sleep(0)
        return o is None


def ro_gen[T](x: readonly[T]) -> None:
    t = Taker[readonly[T]]()
    # the None the subject of the section, at each frame factory
    print("ro frame gen", list(t.gen(None)),  # tpyc: ok
          list(t.gen_send(None)))  # tpyc: ok


async def ro_coro[T](x: readonly[T]) -> None:
    t = Taker[readonly[T]]()
    print("ro frame coro", await t.coro(None))  # tpyc: ok


def main_ro_frame() -> None:
    c = C(1)
    n = 3
    ro_gen(c)
    ro_gen(n)
    asyncio.run(ro_coro(c))
    asyncio.run(ro_coro(n))
