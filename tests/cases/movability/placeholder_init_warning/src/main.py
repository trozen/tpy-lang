# A slot declared ahead of its first value runs a zero-arg `__init__`; one
# that does real work warns, with the position's escape (LANGUAGE_FEATURES).
from typing import Iterator
from tpy import ValueType, error_return, ReturnException, int32
from fixtures import Noisy, Quiet
import part_classes
import part_frames
import part_positions
import part_unproven


class MyErr(Exception, ReturnException):
    pass


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Wrap[T: ValueType](ValueType):
    x: T

    def __init__(self, x: T) -> None:
        self.x = x


def walrus(c: bool) -> None:
    # walrus: declared ahead of the statement holding the `:=`.
    if c and (w := Noisy(2)).v > 0:  # tpyc: warning(/created empty/)
        print("walrus", w.v)


@error_return(MyErr)
def may_fail(flag: bool) -> Noisy:
    if flag:
        raise MyErr()
    return Noisy(4)


@error_return(MyErr)
def err_bind(flag: bool) -> int32:
    # @error_return: `x` is built from the checked result, no extra run.
    x = may_fail(flag)  # tpyc: ok
    return x.v


def bare_decl() -> None:
    # bare declaration: an annotation without a value.
    c: Noisy  # tpyc: warning(/created empty/)
    c = Noisy(5)
    print("decl", c.v)


def quiet(c: bool) -> None:
    # A field-storing `__init__` with a constant default: silent.
    if c:  # tpyc: ok
        q = Quiet(1)
    else:
        q = Quiet(2)
    print("quiet", q.v)


def hoist[T: ValueType](c: bool, a: T, b: T) -> int32:
    # generic: warns at the instantiation whose `__init__` does work.
    if c:  # tpyc: warning(/created empty/)
        z = Wrap[T](a)
    else:
        z = Wrap[T](b)
    return 1


def frame_tuple(p: P) -> Iterator[int32]:  # tpyc: ok
    # generator: a borrow tuple's value element is built with the frame,
    # unwarned (BUGS.md#frame-local-default-init-runs-user-init).
    t = (Noisy(6), p)
    yield t[0].v
    yield t[1].n


def main() -> None:
    walrus(True)
    try:
        e = err_bind(False)
        print("err", e)
    except MyErr:
        print("err caught")
    bare_decl()
    quiet(True)
    # Arguments bound first: C++ leaves their order unspecified.
    a = Noisy(7)
    b = Noisy(8)
    r = hoist(True, a, b)
    print("generic", r)
    print("generic int", hoist(True, 1, 2))
    for n in frame_tuple(P(9)):
        print("frame", n)
    part_classes.main()
    part_frames.main()
    part_positions.main()
    part_unproven.main()


main()
