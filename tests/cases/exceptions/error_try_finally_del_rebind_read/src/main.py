# A finally's delete counts over its later rebind: the read after is refused,
# though CPython reads 4 (BUGS.md#region-entry-precision-refuses-safe-prefix).


def risky(c: bool) -> None:
    if c:
        raise ValueError("e")


def f(c: bool) -> None:
    try:
        risky(c)
    except ValueError:
        x = 2
    else:
        x = 1
    finally:
        if c:
            x = 3
            del x
            x = 4
    print(x)  # tpyc: error(/variable 'x' may not be assigned at this point/)


f(True)
