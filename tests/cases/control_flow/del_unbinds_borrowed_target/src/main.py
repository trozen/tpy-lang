# `del` of a name that only refers to another name's object unbinds the name;
# the object stays, as in CPython. An owner's `del` still destroys its object.
from typing import Iterator

from tpy import Own
from fixtures import Box, Drop, first, first_box
import part_params
import part_positions


# free function: an unpack target bound by reference into a parameter tuple
def unpack_param(t: tuple[Box, int]) -> None:
    a, n = t
    a.v += 1
    del a  # tpyc: ok
    t[0].v += 10  # the element is still the caller's, and still alive
    print("unpack_param", t[0].v, n)


# free function: a for target bound to a list element
def for_target(bs: list[Box]) -> None:
    for b in bs:
        b.v += 1
        del b  # tpyc: ok
    print("for_target", bs[0].v)


# free function: a loop-head unpack target
def head_unpack(ps: list[tuple[Box, int]]) -> None:
    for a, n in ps:
        a.v += 1
        del a  # tpyc: ok
    print("head_unpack", ps[0][0].v)


# free function: a loop variable holding a tuple of references
def for_tuple(ps: list[tuple[Box, int]]) -> None:
    for t in ps:
        del t  # tpyc: ok
    ps[0][0].v += 1
    print("for_tuple", ps[0][0].v)


# generic call result refers into its argument, as its concrete twin's does
def generic_call[T](xs: list[T]) -> None:
    y = first(xs)
    del y  # tpyc: ok
    print("generic_call", len(xs))


def concrete_call(xs: list[Box]) -> None:
    y = first_box(xs)
    del y  # tpyc: ok
    xs[0].v += 1
    print("concrete_call", xs[0].v)


# an owner: its object is destroyed at the del, before what follows
def owned_local() -> None:
    o = Drop(1)
    del o  # tpyc: ok
    print("owned_local after")


# an Own parameter only unbinds: what it was handed dies at the caller's
# scope end (BUGS.md#del-readonly-holder-unbind-only)
# (the warning is master's: `del` of an Own parameter only unbinds it, so
# nothing consumes it -- BUGS.md#del-readonly-holder-unbind-only)
def own_param(d: Own[Box]) -> None:  # tpyc: warning(/never consumed/)
    del d  # tpyc: ok
    print("own_param after")


# an Optional owner rebound to None in a branch: the del only unbinds, the
# object dies at scope end (BUGS.md#del-readonly-holder-unbind-only)
def opt_none(c: bool) -> None:
    a: Box | None = Box(3)
    if c:
        a = None
    del a  # tpyc: ok
    print("opt_none after", c)


def mk(c: bool) -> Own[Drop | None]:
    if c:
        return Drop(1)
    return None


# an Optional owner bound from an owning call that may return None: the del
# destroys a held object and touches nothing when the call returned None
def opt_call(c: bool) -> None:
    p: Drop | None = mk(c)
    del p  # tpyc: ok
    print("opt_call after", c)


# a value copy: unbinding it leaves the source alone
def value_copy(ps: list[tuple[int, str]]) -> None:
    for n, s in ps:
        del s  # tpyc: ok
    print("value_copy", ps[0][1])


def gen_alias() -> Iterator[int]:
    bs = [Box(8)]
    for b in bs:
        del b  # generator: a for target  # tpyc: ok
    bs[0].v += 1
    yield bs[0].v


def main() -> None:
    unpack_param((Box(1), 2))
    for_target([Box(4)])
    head_unpack([(Box(5), 1)])
    for_tuple([(Box(6), 9)])
    gs = [Box(9)]
    generic_call(gs)
    print("generic_call after", gs[0].v)
    concrete_call([Box(10)])
    owned_local()
    own_param(Box(2))
    opt_none(True)
    opt_none(False)
    opt_call(True)
    opt_call(False)
    value_copy([(1, "s")])
    for v in gen_alias():
        print("gen_alias", v)
    part_positions.main()
    part_params.main()


main()

# module-level statements: an unpack target and an alias global only unbind
b1 = Box(10)
t1 = (b1, 2)
x1, n1 = t1
del x1  # tpyc: ok
b1.v += 1
print("mod_unpack", b1.v, t1[0].v)
xs1 = [1, 2, 3]
ys1 = xs1
del ys1  # tpyc: ok
xs1.append(4)
print("mod_alias", len(xs1))
# a module global that owns its object: destroyed at the del
d1 = Drop(20)
del d1  # tpyc: ok
print("mod_owner after")
# a module-level if arm's own object: destroyed at the del
if len(xs1) > 0:
    tmp = Drop(21)
    del tmp  # tpyc: ok
    print("mod_branch after")
