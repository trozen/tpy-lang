# A name bound only by a walrus in an earlier `if` condition is no variable
# where the nested def is written, so `nonlocal` of it is refused (CPython
# accepts it).


def f(c: bool) -> None:
    if c and (y := 4) > 0:
        print("in arm", y)

    def g() -> None:
        nonlocal y  # tpyc: error(/No binding for nonlocal 'y' found in enclosing scope/)
        y = 15
        print(y)
    g()


f(True)
