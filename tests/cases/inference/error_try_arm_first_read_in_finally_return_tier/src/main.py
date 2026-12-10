# In a return-tier try (`@error_return`), as in a throw-tier one, a name the
# handler and the `else` first-bind is unbound in the `finally` on an
# exception the handler does not catch, so its read there is refused.
from tpy import int32, error_return, ReturnException


class Missing(Exception, ReturnException):
    pass


@error_return(Missing)
def lookup(n: int32) -> int32:
    if n == 1:
        raise Missing
    if n == 2:
        raise ValueError("unhandled")
    return n


def f(n: int32) -> None:
    try:
        v = lookup(n)
    except Missing:
        x: float = 6.5
    else:
        x = v
    finally:
        print("finally", x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f(3)
