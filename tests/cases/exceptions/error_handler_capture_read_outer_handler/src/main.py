# An outer handler reads a name a nested try's `except ... as x` deleted
# inside the outer region (CPython: UnboundLocalError).


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def f(c: bool) -> None:
    x = 1
    try:
        try:
            risky(c)
        except ValueError as x:
            pass
        raise KeyError("k")
    except KeyError:
        print(x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f(True)
