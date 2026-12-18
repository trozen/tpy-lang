# del of parameters, an Optional loop variable and a function's global.
from tpy import Own, nocopy, nomove
from fixtures import Box


# an Own[T | None] parameter only unbinds, None or not: what it was handed
# dies at the caller's scope end (BUGS.md#del-readonly-holder-unbind-only)
# (the warning is master's: `del` of an Own parameter only unbinds it, so
# nothing consumes it -- BUGS.md#del-readonly-holder-unbind-only)
def own_opt_param(d: Own[Box | None]) -> None:  # tpyc: warning(/never consumed/)
    del d  # tpyc: ok
    print("own_opt_param after")


# its generic twin only unbinds too; a call of it is refused
# (BUGS.md#own-open-optional-param-refused), so it is pinned uncalled
# (the warning is master's: `del` of an Own parameter only unbinds it, so
# nothing consumes it -- BUGS.md#del-readonly-holder-unbind-only)
def gen_own_opt[T](d: Own[T | None]) -> None:  # tpyc: warning(/never consumed/)
    del d  # tpyc: ok
    print("gen_own_opt after")


# an Optional loop variable refers to the list's element: del only unbinds
def opt_loop(xs: list[Box | None]) -> None:
    for x in xs:
        if x is not None:
            x.v += 1
        del x  # tpyc: ok
    x0 = xs[0]
    if x0 is not None:
        print("opt_loop", x0.v)


# ... and so does a del of it while narrowed
def opt_loop_narrowed(xs: list[Box | None]) -> None:
    for x in xs:
        if x is not None:
            x.v += 1
            del x  # tpyc: ok
    x0 = xs[0]
    if x0 is not None:
        print("opt_loop_narrowed", x0.v)


# a borrowed parameter: del unbinds it, the caller's objects stay
def borrowed_tuple(t: tuple[Box, int]) -> None:
    del t  # tpyc: ok
    print("borrowed_tuple after")


def borrowed_rec(b: Box) -> None:
    del b  # tpyc: ok
    print("borrowed_rec after")


g = Box(30)


# a function's `global g; del g` unbinds the name only; a later read of g
# elsewhere still sees it (BUGS.md#global-del-leaves-g-readable)
def del_global() -> None:
    global g
    g.v += 1
    del g  # tpyc: ok
    print("del_global after")


class Holder:
    inner: Box

    def __init__(self, v: int) -> None:
        self.v = v
        self.inner = Box(v * 10)


# an Own parameter's field borrowed before the del stays readable: the del
# only unbinds the parameter (and so the parameter warns, as on master)
def own_field_borrow(d: Own[Holder]) -> None:  # tpyc: warning(/never consumed/)
    v = d.inner
    del d  # tpyc: ok
    v.v += 1
    print("own_field_borrow", v.v)


# ... and so does a name bound to it on one branch (the binding borrows, so
# the warning stands)
def own_branch_alias(d: Own[Holder | None], c: bool) -> None:  # tpyc: warning(/never consumed/)
    y: Holder | None = None
    if c:
        y = d
    del d  # tpyc: ok
    if y is not None:
        y.v += 1
        print("own_branch_alias", y.v)


# an `Own[T] | None` parameter only unbinds as well
def own_or_none(d: Own[Box] | None) -> None:
    del d  # tpyc: ok
    print("own_or_none after")


@nocopy
@nomove
class Pinned:
    def __init__(self, v: int) -> None:
        self.v = v


# an immovable payload: the del moves nothing, so it builds
def own_pinned(d: Own[Pinned | None]) -> None:
    del d  # tpyc: ok
    print("own_pinned after")


def main() -> None:
    own_opt_param(None)
    own_opt_param(Box(3))
    opt_loop([Box(1), None])
    opt_loop_narrowed([Box(4), None])
    b5 = Box(5)
    borrowed_tuple((b5, 1))
    b5.v += 1
    print("borrowed_tuple", b5.v)
    b6 = Box(6)
    borrowed_rec(b6)
    b6.v += 1
    print("borrowed_rec", b6.v)
    del_global()
    own_field_borrow(Holder(4))
    own_branch_alias(Holder(2), True)
    own_or_none(None)
    own_or_none(Box(7))
    own_pinned(None)
