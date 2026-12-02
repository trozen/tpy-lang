# The block positions beyond if / for / while: else, try (no finally),
# except handler, a try's else, with, match arm, @error_return body,
# nested def, generator. Each writes through the local and prints through
# the owner.
from typing import Iterator
from tpy import error_return, ReturnException
from fixtures import M, get, head


class Bad(Exception, ReturnException):
    pass


class Cm:
    def __enter__(self) -> int:
        return 1

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


def in_else(m: M, k: int) -> None:
    if k > 5:
        print("else unreachable")
    else:
        hi = m.first()  # tpyc: ok
        if hi is not None:
            hi.n = 3
    print("else", head(m))


def in_try(m: M) -> None:
    try:
        hi = m.first()  # tpyc: ok
        if hi is not None:
            hi.n = 4
    except ValueError:
        pass
    print("try", head(m))


def in_except(m: M, k: int) -> None:
    try:
        if k > 0:
            raise ValueError("x")
    except ValueError:
        hi = m.first()  # tpyc: ok
        if hi is not None:
            hi.n = 5
    print("except", head(m))


def in_try_else(m: M, k: int) -> None:
    try:
        if k > 5:
            raise ValueError("x")
    except ValueError:
        pass
    else:
        # the else body is its own C++ block, which the handlers jump past
        hi = m.first()  # tpyc: ok
        n = 6

        def twice() -> int:
            return n * 2
        if hi is not None:
            hi.n = n
        print("try_else def", twice())
    n = 60
    print("try_else", head(m), n)


def in_with(m: M) -> None:
    with Cm() as c:
        hi = m.first()  # tpyc: ok
        if hi is not None:
            hi.n += c
    print("with", head(m))


def in_match(m: M, k: int) -> None:
    match k:
        case 1:
            hi = get(m)  # tpyc: ok
            if hi is not None:
                hi.n = 6
        case _:
            pass
    print("match", head(m))


@error_return(Bad)
def in_error_return(m: M, k: int) -> int:
    if k > 0:
        hi = m.first()  # tpyc: ok
        if hi is None:
            raise Bad()
        hi.n = 7
    return k


def in_nested_def(m: M, k: int) -> None:
    def inner() -> None:
        if k > 0:
            hi = m.first()  # tpyc: ok
            if hi is not None:
                hi.n = 8
    inner()
    print("nested_def", head(m))


def in_generator(m: M, k: int) -> Iterator[int]:
    if k > 0:
        hi = m.first()  # tpyc: ok
        yield 1
        # the local stays live across the suspension
        if hi is not None:
            hi.n = 9
    yield 2


def main() -> None:
    in_else(M(), 1)
    in_try(M())
    in_except(M(), 1)
    in_try_else(M(), 1)
    in_with(M())
    in_match(M(), 1)
    m = M()
    try:
        print("error_return", in_error_return(m, 1), head(m))
    except Bad:
        print("error_return bad")
    in_nested_def(M(), 1)
    g = M()
    for v in in_generator(g, 1):
        print("generator", v, head(g))
