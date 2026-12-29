# The match in a constructor, `try` / `finally`, `with`, an `@error_return`
# function and the arm of another match.
from tpy import ReturnException, error_return, int32

from fixtures import A, find


class Total:
    n: int32

    def __init__(self, k: int32) -> None:
        self.n = 0
        m = find(k)
        match m:
            case A() as x:  # tpyc: ok
                x.n += 1
                self.n = m.n
            case None:
                self.n = -1


def try_finally(k: int32) -> None:
    m = find(k)
    try:
        match m:
            case A():  # tpyc: ok
                m.bump()
                print("try_finally", m.n)
            case _:
                print("try_finally other")
    finally:
        print("try_finally done")


class Section:
    def __init__(self) -> None:
        pass

    def __enter__(self) -> int32:
        return 5

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        print("with_body exit")


def with_body(k: int32) -> None:
    m = find(k)
    with Section() as s:
        match m:
            case A():  # tpyc: ok
                m.bump()
                print("with_body", m.n, s)
            case _:
                print("with_body other")


class Missing(Exception, ReturnException):
    pass


# the write through `x` is seen through `m` after the match
@error_return(Missing)
def error_result(k: int32) -> int32:
    m = find(k)
    match m:
        case A() as x:  # tpyc: ok
            x.n = 40 + k
        case None:
            print("error_result none")
    if m is None:
        raise Missing
    return m.n


# the inner arm's binding refers to the inner local, the outer one stays
def nested(k: int32) -> None:
    m = find(k)
    match m:
        case A() as x:  # tpyc: ok
            other = find(k - 1)
            match other:
                case A() as y:  # tpyc: ok
                    y.n = 90
                    x.n = 91
                    print("nested", m.n, other.n)
                case None:
                    print("nested inner none", m.n)
        case None:
            print("nested none")


def main() -> None:
    for k in [0, 1, 2]:
        print("constructor", Total(k).n)
        try_finally(k)
        with_body(k)
        try:
            v = error_result(k)
        except Missing:
            print("error_result missing")
        else:
            print("error_result", v)
        nested(k)
