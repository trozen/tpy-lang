# A `del` in the finally leaves the name unbound past the try, whatever the
# handlers and the `else` bound, so a read after it is refused.
def risky(c: bool) -> None:
    if c:
        raise ValueError("x")


def f(c: bool) -> None:
    try:
        risky(c)
    except ValueError:
        x = 3
    else:
        x: float = 0.5
    finally:
        x = 12
        del x
    print(x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f(True)
