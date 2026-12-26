# The other `raise` forms: from a handler, with a cause, out of an
# `@error_return` body, in a generic.
from tpy import ReturnException, error_return, int32
from fixtures import E1, Store


class Refused(Exception, ReturnException):
    pass


def handler(s: Store) -> None:
    try:
        raise ValueError("first")
    except ValueError:
        e = E1([1, 2])
        s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
        raise e


def cause(s: Store) -> None:
    e = E1([1, 2])
    c = E1([5])
    s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
    raise e from c


# The body's own tier returns `Refused`; `E1` is thrown through it.
@error_return(Refused)
def error_return_body(s: Store, k: int32) -> int32:
    if k == 0:
        raise Refused
    e = E1([1, 2])
    s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
    raise e


def generic[T](x: T, s: Store) -> T:
    e = E1([1, 2])
    s.keep(e)  # tpyc: warning(/copies E1 into owned storage/)
    if len(s.n) == 2:
        raise e
    return x


def main() -> None:
    s = Store()
    try:
        handler(s)
    except E1 as x:
        print("handler", len(x.n))
    try:
        cause(s)
    except E1 as x:
        print("cause", len(x.n))
    try:
        try:
            print(error_return_body(s, 1))
        except Refused:
            print("refused")
    except E1 as x:
        print("error_return", len(x.n))
    try:
        print(generic(1, s))
    except E1 as x:
        print("generic", len(x.n))
