# A closure reading a `nonlocal` name a finally's loop rebinds after a path
# that deleted it, before assigning it itself, is refused as the read after
# the loop is.


def f(c: bool) -> None:
    y = 3
    try:
        if c:
            del y
            return
    finally:
        for y in [10]:
            pass

        def setter() -> None:
            nonlocal y
            print(y)  # tpyc: error(/variable 'y' may not be assigned at this point/)
            y = 12
        setter()


f(False)
