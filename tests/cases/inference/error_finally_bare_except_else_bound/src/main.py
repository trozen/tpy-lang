# A name a bare `except:` and the `else` both bind, read in the `finally`,
# is refused although every path binds it: a finally is entered from any
# point of the try, so only a name assigned before the try counts as
# assigned there, a deliberate rule stricter than CPython (which prints
# `fin 2` / `fin 1`).
from tpy import int32


def f(c: int32) -> None:
    try:
        if c == 2:
            raise ValueError("v")
    except:
        x = 1
    else:
        x = 2
    finally:
        print("fin", x)  # tpyc: error(/variable 'x' may not be assigned at this point/)
    print("after", x)


f(1)
f(2)
