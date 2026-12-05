# The return tier (a caller catching an @error_return callee) joins as the
# throw tier does.
from tpy import int32, error_return, ReturnException


class Missing(Exception, ReturnException):
    pass


@error_return(Missing)
def lookup(n: int32) -> int32:
    if n == 1:
        raise Missing()
    return n


def else_bound_as(n: int32) -> int32:
    # The handler's `as` name leaves with the handler; the else binds the
    # function local that the read after the try sees.
    try:
        v = lookup(n)
    except Missing as x:
        return -1
    else:
        x = v + 10
    return x  # tpyc: ok


def handler_and_else(n: int32) -> None:
    try:
        v = lookup(n)
    except Missing:
        w = -5
    else:
        w = v * 2
    print("rt join", n, w)  # tpyc: ok


def with_finally(n: int32) -> None:
    # A name bound before the try is assigned in the finally on every path.
    seen = 0
    try:
        seen = lookup(n)
    except Missing:
        seen = -1
    finally:
        print("rt fin", seen)
    print("rt after", seen)


def handler_loop(n: int32) -> int32:
    # The body binds the name, the handler binds it only in a loop: the
    # handler is a goto target, so the name is declared in front of the try.
    try:
        lookup(n)
        x = "hello"
    except Missing:
        while n > 0:
            x = "world"  # tpyc: ok
            break
    return 0


def main() -> None:
    r1 = else_bound_as(1)
    r2 = else_bound_as(2)
    print("rt as", r1, r2)
    handler_and_else(1)
    handler_and_else(3)
    with_finally(1)
    with_finally(4)
    print("rt handler_loop", handler_loop(1), handler_loop(2))
