# A name a try's handlers and `else` first-bind is unbound in the
# `finally` on an exception the handlers do not catch, so its read there
# is refused (CPython raises UnboundLocalError on that path).
from tpy import int32


def f(c: int32) -> None:
    try:
        if c == 2:
            raise TypeError("two")
    except ValueError:
        x = 1
    else:
        x: float = 2.5
    finally:
        print(x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f(1)
