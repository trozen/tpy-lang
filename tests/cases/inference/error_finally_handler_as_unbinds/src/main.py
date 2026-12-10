# An `except E as x` nested in a finally unbinds `x` at the handler's end,
# as a `del x` there does: the handler / else first binding of the outer
# try is not bound after it (CPython raises UnboundLocalError at the read).
def f(c: bool) -> None:
    try:
        if c:
            raise ValueError("v")
    except ValueError:
        x = 1
    else:
        x = 2
    finally:
        try:
            raise KeyError("k")
        except KeyError as x:
            pass
    print(x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f(False)
