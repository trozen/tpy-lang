# A handler reads a name the try body may have deleted before raising.


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def f(c: bool) -> None:
    x = 1
    try:
        del x
        risky(c)
        x = 2
    except ValueError:
        print(x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f(True)
