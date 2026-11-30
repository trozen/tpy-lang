# A ternary producing an Optional: in a generic body each arm converts into
# the `T | None` trait form, as a `return` of it does, wherever it lands in a
# result or a local; a concrete value `X | None` ternary reads an arm already
# of that Optional whole.
import asyncio
from typing import Iterator
from tpy import int32, ValueType
from fixtures import C, show


def first_c(xs: list[int32]) -> int32 | None:
    for x in xs:
        return x
    return None


def first[T](xs: list[T]) -> T | None:
    for x in xs:
        return x
    return None


def pick[T](x: T, c: bool) -> T | None:
    return x if c else None  # tpyc: ok


def pick_none_first[T](x: T, c: bool) -> T | None:
    return None if c else x  # tpyc: ok


def either[T](a: T | None, b: T | None, c: bool) -> T | None:
    # Two optional parameter arms, each moved as a `return` of it is.
    return a if c else b  # tpyc: ok


def pick_vt[T: ValueType](x: T, c: bool) -> T | None:
    # A bounded `T`'s result is a value Optional at every instantiation.
    return x if c else None  # tpyc: ok


async def apick_vt[T: ValueType](x: T, c: bool) -> T | None:
    return x if c else None  # the bounded coroutine result  # tpyc: ok


async def apick[T](x: T, c: bool) -> T | None:
    return x if c else None  # the open coroutine result  # tpyc: ok


def poke(r: C | None, n: int32) -> None:
    if r is not None:
        r.n = n


async def drive_apick(c: C) -> None:
    print("tern async", await apick(3, True), await apick(False, False),
          await apick_vt(4, True), await apick_vt(5, False))
    poke(await apick(c, True), 30)  # the class arm aliases the caller's object
    print("tern async class", c.n, await apick(c, False) is None)


def vt_yield[T: ValueType](x: T, c: bool) -> Iterator[T | None]:
    # A bounded `T`'s yielded `T | None` is a value Optional at every
    # instantiation.
    yield x if c else None  # tpyc: ok
    yield x if not c else None


def vt_local[T: ValueType](x: T, c: bool) -> bool:
    r: T | None = x if c else None  # a bounded declared local  # tpyc: ok
    return r is None


def nest_local[T](x: T, c: bool, d: bool) -> bool:
    r: T | None = (x if c else None) if d else None  # tpyc: ok
    return r is None


def reread[T](a: T | None, b: T | None, c: bool) -> T | None:
    r = a if c else b  # a parameter read again later is copied  # tpyc: ok
    show("tern reread a", a)
    return r


def gen_nested[T](x: T, c: bool) -> Iterator[bool]:
    def choose(y: T, d: bool) -> T | None:
        return y if d else None  # a generator's nested def result  # tpyc: ok
    yield choose(x, c) is None
    yield choose(x, not c) is None


def nest[T](x: T, c: bool, d: bool) -> T | None:
    # The inner ternary lands in the result as the outer one does.
    return (x if c else None) if d else None  # tpyc: ok


def ret_o[T](x: T, c: bool) -> T | None:
    o: T | None = x
    return o if c else None  # the local at its last use moves  # tpyc: ok


def via_local[T](x: T, c: bool) -> bool:
    p: T | None = x
    q = p if c else None  # an optional local arm  # tpyc: ok
    return q is None


class Pick[T]:
    empty: bool

    def __init__(self, x: T, c: bool) -> None:
        q = x if c else None  # a constructor local  # tpyc: ok
        self.empty = q is None

    def pick(self, x: T, c: bool) -> T | None:
        return x if c else None  # a method result  # tpyc: ok


def gen_pick[T](x: T, c: bool) -> Iterator[bool]:
    q = x if c else None  # a generator frame local  # tpyc: ok
    yield q is None
    yield q is None


def via_local_ref[T](x: T, c: bool) -> T | None:
    p: T | None = x
    q = p if c else None  # the optional local arm, handed back  # tpyc: ok
    return q


def concrete(xs: list[int32], c: bool) -> None:
    y = first_c(xs) if c else None  # a concrete call arm  # tpyc: ok
    o: int32 | None = first_c(xs)
    z = o if c else None  # a concrete optional local arm  # tpyc: ok
    w = first_c(xs) if c else first_c([7])  # two call arms  # tpyc: ok
    print("tern conc", y, z, w)


def ret_c(xs: list[int32], c: bool) -> int32 | None:
    return first_c(xs) if c else None  # tpyc: ok


def mk_s(n: int32) -> str | None:
    if n > 0:
        return str(n)
    return None


def ret_s(n: int32, c: bool) -> str | None:
    o = mk_s(n)
    return o if c else None  # the local at its last use moves  # tpyc: ok


def at_int(xs: list[int32], c: bool) -> None:
    y = first(xs) if c else None  # the generic call at a value T  # tpyc: ok
    print("tern gen int", y)


class FieldPick[T]:
    def __init__(self, o: T | None, p: T | None, c: bool) -> None:
        # a copy at a class T, warned as every generic field is; `fields`
        # reads the stored objects back through the holder, never the source
        self.o = o  # tpyc: warning(/may copy T \| None into field/)
        self.p = p  # tpyc: warning(/may copy T \| None into field/)
        self.c = c

    def pick(self, c: bool) -> T | None:
        return self.o if c else None  # a field arm  # tpyc: ok

    def pick_none_first(self, c: bool) -> T | None:
        return None if c else self.o  # tpyc: ok

    def either(self, c: bool) -> T | None:
        return self.o if c else self.p  # two field arms  # tpyc: ok

    @property
    def chosen(self) -> T | None:
        c = self.c
        return self.o if c else self.p  # a getter, const twin too  # tpyc: ok


def peek_chosen[T](f: FieldPick[T]) -> bool:
    # A readonly receiver calls the getter's const twin.
    r = f.chosen
    return r is None


def fields(c: C) -> None:
    fi = FieldPick(1, None, False)
    print("tern field i", fi.pick(True), fi.pick(False),
          fi.pick_none_first(False), fi.either(False), fi.chosen)
    fs = FieldPick("a" * 2, "b" * 2, True)
    print("tern field s", fs.pick(True), fs.pick_none_first(True),
          fs.either(False), fs.chosen)
    fc = FieldPick(c, C(2), True)
    r1 = fc.pick(True)
    if r1 is not None:
        r1.n = 60  # the field arm aliases the stored object
    r2 = fc.pick_none_first(False)
    if r2 is not None:
        r2.n += 1
    r3 = fc.either(True)
    if r3 is not None:
        r3.n += 1
    r4 = fc.chosen
    if r4 is not None:
        r4.n += 1
    r5 = fc.pick(False)
    o = fc.o
    if o is not None:
        print("tern field class", o.n, r5 is None)
    print("tern field const", peek_chosen(fc), peek_chosen(fi))


def main() -> None:
    show("tern i", pick(3, True))
    show("tern in", pick(3, False))
    show("tern b", pick(False, True))
    show("tern bn", pick(False, False))
    show("tern s", pick("s", True))
    show("tern nf", pick_none_first(4, False))
    show("tern nfn", pick_none_first(4, True))
    t = pick((1, "a"), True)
    print("tern tuple", t is None)
    c = C(5)
    rc = pick(c, True)
    if rc is not None:
        rc.n = 9  # the class arm aliases the caller's object
    print("tern class", c.n, pick(c, False) is None)
    show("tern either", either(1, None, True))
    show("tern eithern", either(1, None, False))
    show("tern either s", either("p", "q", False))
    show("tern vt", pick_vt(5, True))
    show("tern vtn", pick_vt("v", False))
    show("tern vt s", pick_vt("w", True))
    asyncio.run(drive_apick(c))
    show("tern nest", nest(6, True, True))
    show("tern nest in", nest(6, False, True))
    show("tern nest out", nest(6, True, False))
    show("tern ret o", ret_o(7, True))
    show("tern ret o s", ret_o("o", True))
    show("tern ret on", ret_o("o", False))
    ro = ret_o(c, True)
    if ro is not None:
        ro.n = 40  # the moved local still aliases the caller's object
    print("tern ret o class", c.n, ret_o(c, False) is None)
    print("tern local", via_local(1, True), via_local(False, False),
          via_local(c, True))
    ra = either(c, None, True)
    if ra is not None:
        ra.n = 20  # either arm aliases the caller's object
    rv = via_local_ref(c, True)
    if rv is not None:
        rv.n += 1  # so does a local arm, through the local
    print("tern alias", c.n)
    concrete([10], True)
    concrete([10], False)
    print("tern ret", ret_c([10], True), ret_c([10], False))
    print("tern ret s", ret_s(3, True), ret_s(4, False), ret_s(0, True))
    at_int([10], True)
    at_int([10], False)
    print("tern ctor", Pick(1, True).empty, Pick(False, False).empty,
          Pick(c, True).empty)
    rm = Pick(c, True).pick(c, True)
    if rm is not None:
        rm.n = 11  # the method's class arm aliases the caller's object
    print("tern method", c.n, Pick(1, True).pick(2, False),
          Pick(False, True).pick(False, True))
    print("tern gen", list(gen_pick(1, True)), list(gen_pick(False, False)),
          list(gen_pick(c, True)))
    print("tern vt yield", list(vt_yield(2, True)), list(vt_yield("s", False)))
    print("tern vt local", vt_local(1, True), vt_local(1, False),
          vt_local("v", True))
    print("tern nest local", nest_local(1, True, True),
          nest_local(1, False, True), nest_local(1, True, False))
    s1 = "a" + str(1)
    s2 = "b" + str(2)
    show("tern reread", reread(s1, s2, True))
    show("tern reread b", reread(s1, s2, False))
    print("tern gen nested", list(gen_nested(1, True)),
          list(gen_nested("s", False)), list(gen_nested(c, True)))
    fields(c)
