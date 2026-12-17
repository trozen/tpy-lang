# Protocol locals at call arguments, Optional parameters, hoists, narrowing
# and a loop refill.
from tpy import int32, readonly

from fixtures import Shape, Sq, Dog, Ctx


def look(s: Shape) -> int32:
    return s.area()


def look_ro(s: readonly[Shape]) -> int32:
    return s.area()


# const sources as call arguments: an inferred-const parameter and a
# readonly one borrow through a const RefAdapter temp
def const_args(q: Sq, r: readonly[Sq], m: Sq) -> None:
    m.s += 1
    print("const_args", look(q), look_ro(r), m.s)  # tpyc: ok


def opt_look(s: Shape | None) -> int32:
    if s is None:
        return 0
    return s.area()


def opt_look_ro(s: readonly[Shape | None]) -> int32:
    if s is None:
        return 0
    return s.area()


# `Shape | None` parameter: a hoisted owned slot, a narrowed optional and a
# readonly source enter by the same rule
def optional_param(o: Sq | None, q: readonly[Sq], m: Sq) -> None:
    for _i in range(1):
        b = Sq(2)
    b.grow()
    print("optional_param", opt_look(b), b.s)  # tpyc: ok
    if o is not None:
        o.grow()
        print("optional_param", opt_look(o), o.s)  # tpyc: ok
    m.s += 1
    print("optional_param", opt_look_ro(q), m.s)  # tpyc: ok


# inheritance conformer first bound at try and with, rvalue and lvalue
def inherit_try_with(d: Dog) -> None:
    try:
        p: Shape = Dog(3)  # tpyc: ok
        k: Shape = d  # tpyc: ok
    except ValueError:
        p = Dog(0)
        k = Dog(0)
    p.grow()
    k.grow()
    print("inherit_try_with", p.area(), k.area(), d.s)
    with Ctx():
        p2: Shape = Dog(5)  # tpyc: ok
        k2: Shape = d  # tpyc: ok
    p2.grow()
    k2.grow()
    print("inherit_try_with", p2.area(), k2.area(), d.s)


# hoisted readonly source: the hoist predeclares a const pointer
def hoisted_readonly(q: readonly[Sq], m: Sq) -> None:
    for _i in range(1):
        s: readonly[Shape] = q  # tpyc: ok
    m.s += 1
    print("hoisted_readonly", s.area(), m.s)


# isinstance narrows a protocol local bound from a const source
def isinstance_const(q: readonly[Sq], m: Sq) -> None:
    s: readonly[Shape] = q
    m.s += 1
    if isinstance(s, Sq):  # tpyc: ok
        print("isinstance_const", s.s, s.area())


# loop refill: each pass refills the slot `s` names, which `t` still points
# at -- the warned divergence; the loop runs one pass, so the output matches
# CPython
def loop_refill(xs: list[Sq]) -> None:
    t: Shape = Sq(100)
    s: Shape = Sq(50)
    i = 0
    for q in xs:
        s = q  # tpyc: warning(/'t' will not keep the object it was given -- 's' is rebound here and both names share its storage; bind the new value to a name of its own/)
        if i == 0:
            t = s
        i += 1
    t.grow()
    print("loop_refill", xs[0].s, s.area(), len(xs))


def main() -> None:
    z = Sq(2)
    const_args(z, z, z)
    optional_param(Sq(3), z, z)
    inherit_try_with(Dog(2))
    h = Sq(3)
    hoisted_readonly(h, h)
    n = Sq(4)
    isinstance_const(n, n)
    loop_refill([Sq(2)])
